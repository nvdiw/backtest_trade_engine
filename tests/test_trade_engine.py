import ast
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from ma_strategy import _parse_bound, _parse_set_overrides, build_parser
from trade_engine import AccountState, Position, TradeEngine, trade_duration


OPEN_TIME = "2026-01-01 00:00:00"
CLOSE_TIME = "2026-01-01 00:15:00"


class TradeEngineStateTests(unittest.TestCase):
    def setUp(self):
        self.engine = TradeEngine(optimize=True, verbose=False)

    def test_trade_duration_handles_leap_days_and_offsets(self):
        self.assertEqual(
            trade_duration("2024-02-28T23:00:00Z", "2024-03-01T01:30:00+00:00"),
            (1, 2, 30),
        )

    def make_position(self, opened, side="long"):
        return Position.from_open_result(
            opened,
            trade_id="test_0001",
            side=side,
            entry_index=0,
            high_price=10.0,
            low_price=10.0,
            reason="test",
        )

    def test_open_defaults_use_all_balance_at_one_x(self):
        account = AccountState(balance=100.0)
        opened = self.engine.open_long(0, [10.0], [OPEN_TIME], account)

        self.assertEqual(opened["margin"], 100.0)
        self.assertEqual(opened["leverage"], 1.0)
        self.assertEqual(opened["position_value"], 100.0)
        self.assertEqual(account.balance, 0.0)

    def test_open_allows_custom_size_and_leverage(self):
        account = AccountState(balance=100.0)
        opened = self.engine.open_short(
            0,
            [10.0],
            [OPEN_TIME],
            account,
            trade_amount_percent=0.25,
            leverage=3,
        )

        self.assertEqual(opened["margin"], 25.0)
        self.assertEqual(opened["leverage"], 3)
        self.assertEqual(opened["position_value"], 75.0)
        self.assertEqual(account.balance, 75.0)

    def test_close_mutates_account_state(self):
        account = AccountState(balance=100.0)
        position = self.make_position(
            self.engine.open_long(0, [10.0], [OPEN_TIME], account)
        )

        closed = self.engine.close_long(
            0,
            [11.0],
            [CLOSE_TIME],
            position,
            account,
            fee_rate=0.0005,
            cooldown_after_big_pnl=12,
        )

        self.assertAlmostEqual(closed["profit"], 9.895)
        self.assertAlmostEqual(account.balance, 109.895)
        self.assertEqual(account.count_closed_orders, 1)
        self.assertEqual(account.total_wins, 1)
        self.assertEqual(account.total_wins_long, 1)
        self.assertEqual(account.long_profits, [closed["profit"]])
        self.assertEqual(account.short_profits, [])
        self.assertEqual(account.long_durations_minutes, [15])

    def test_position_is_mutable_strategy_state(self):
        account = AccountState(balance=100.0)
        position = self.make_position(
            self.engine.open_long(0, [10.0], [OPEN_TIME], account)
        )

        position.target_close_price_loss = 10.5
        self.assertEqual(position["target_close_price_loss"], 10.5)
        self.assertEqual(position.side, "long")

    def test_position_can_be_merged_with_liquidation_details(self):
        account = AccountState(balance=100.0)
        position = self.make_position(
            self.engine.open_long(0, [10.0], [OPEN_TIME], account)
        )

        merged = {**position.to_dict(), **{"close_price": 9.0, "liquidated": True}}

        self.assertEqual(merged["trade_id"], position.trade_id)
        self.assertEqual(merged["margin"], position.margin)
        self.assertEqual(merged["close_price"], 9.0)

    def test_open_position_mark_to_market_includes_unrealized_pnl(self):
        account = AccountState(balance=100.0)
        position = self.make_position(
            self.engine.open_long(0, [10.0], [OPEN_TIME], account)
        )

        self.assertAlmostEqual(self.engine.position_equity(position, 11.0), 110.0)
        self.assertAlmostEqual(
            self.engine.position_equity_no_fee(position, 11.0), 110.0
        )

    def test_short_close_and_liquidation_use_state_api(self):
        short_account = AccountState(balance=100.0)
        short_position = self.make_position(
            self.engine.open_short(0, [10.0], [OPEN_TIME], short_account),
            side="short",
        )
        closed = self.engine.close_short(
            0,
            [9.0],
            [CLOSE_TIME],
            short_position,
            short_account,
            fee_rate=0.0005,
            cooldown_after_big_pnl=12,
        )
        self.assertAlmostEqual(closed["profit"], 9.905)
        self.assertEqual(short_account.total_wins_short, 1)

        liquid_account = AccountState(balance=100.0)
        liquid_position = self.make_position(
            self.engine.open_long(
                0,
                [10.0],
                [OPEN_TIME],
                liquid_account,
                leverage=2,
            )
        )
        liquidation = self.engine.check_liquidation_long(
            0,
            [5.0],
            [CLOSE_TIME],
            liquid_position,
            liquid_account,
        )
        self.assertTrue(liquidation["liquidated"])
        self.assertEqual(liquid_account.total_liquids, 1)
        self.assertEqual(liquid_account.total_losses, 1)
        self.assertEqual(liquid_account.profits_lst, [-100.0])
        self.assertEqual(liquid_account.long_profits, [-100.0])
        self.assertEqual(liquid_account.long_liquidations, 1)

    def test_directional_metrics_compare_profit_quality_and_drawdown(self):
        metrics = TradeEngine.calculate_directional_metrics(
            first_balance=1000,
            long_profits=[100, -25, 50],
            short_profits=[-40, -10],
            long_fees=[2, 1, 1],
            short_fees=[1, 1],
            long_durations_minutes=[60, 30, 90],
            short_durations_minutes=[15, 45],
            short_liquidations=1,
        )

        self.assertEqual(metrics["stronger_side"], "LONG")
        self.assertEqual(metrics["long_profit"], 125)
        self.assertEqual(metrics["short_profit"], -50)
        self.assertEqual(metrics["long_profit_factor"], 6)
        self.assertEqual(metrics["long_win_rate"], 200 / 3)
        self.assertLess(metrics["short_maximum_drawdown"], 0)
        self.assertEqual(metrics["short_liquidations"], 1)

    def test_slippage_is_adverse_on_both_sides_of_a_round_trip(self):
        baseline = TradeEngine(optimize=True, verbose=False, slippage_rate=0.0)
        adverse = TradeEngine(optimize=True, verbose=False, slippage_rate=0.01)

        baseline_account = AccountState(balance=100.0)
        baseline_position = self.make_position(
            baseline.open_long(0, [10.0], [OPEN_TIME], baseline_account)
        )
        baseline_close = baseline.close_long(
            0, [11.0], [CLOSE_TIME], baseline_position, baseline_account,
            fee_rate=0.0, cooldown_after_big_pnl=12,
        )

        adverse_account = AccountState(balance=100.0)
        adverse_position = self.make_position(
            adverse.open_long(0, [10.0], [OPEN_TIME], adverse_account)
        )
        adverse_close = adverse.close_long(
            0, [11.0], [CLOSE_TIME], adverse_position, adverse_account,
            fee_rate=0.0, cooldown_after_big_pnl=12,
        )

        self.assertGreater(adverse_position.entry_price, baseline_position.entry_price)
        self.assertLess(adverse_close["close_price"], baseline_close["close_price"])
        self.assertLess(adverse_close["profit"], baseline_close["profit"])

    def test_funding_and_maintenance_margin_are_accounted_for(self):
        funding_engine = TradeEngine(
            optimize=True, verbose=False, funding_rate_per_8h=0.001
        )
        account = AccountState(balance=100.0)
        position = self.make_position(
            funding_engine.open_long(0, [10.0], [OPEN_TIME], account)
        )
        closed = funding_engine.close_long(
            0,
            [10.0],
            ["2026-01-01 08:00:00"],
            position,
            account,
            fee_rate=0.0,
            cooldown_after_big_pnl=12,
        )
        self.assertAlmostEqual(closed["total_fee"], 0.1)
        self.assertAlmostEqual(account.balance, 99.9)

        maintenance_engine = TradeEngine(
            optimize=True, verbose=False, maintenance_margin_rate=0.10
        )
        liquid_account = AccountState(balance=100.0)
        liquid_position = self.make_position(
            maintenance_engine.open_long(
                0, [10.0], [OPEN_TIME], liquid_account, leverage=2
            )
        )
        result = maintenance_engine.check_liquidation_long(
            0, [5.5], [CLOSE_TIME], liquid_position, liquid_account
        )
        self.assertTrue(result["liquidated"])
        self.assertAlmostEqual(result["close_price"], 6.0)


class ProtectiveExitTests(unittest.TestCase):
    def setUp(self):
        self.engine = TradeEngine(optimize=True, verbose=False, maintenance_margin_rate=.01)

    def position(self, side, **kwargs):
        account = AccountState(balance=1000.)
        position, stop, rejected = self.engine.open_risk_position(
            0, [100.], [OPEN_TIME], account, side=side, stop_distance=5.,
            risk_per_trade=.01, max_gross_exposure=3., trade_id='protective',
            leverage=10., **kwargs)
        self.assertIsNone(rejected)
        return position, stop, account

    def resolve(self, side, opening, adverse, stop=True):
        position, stop_price, account = self.position(side)
        before = copy.deepcopy((position, account))
        # Mirror all prices around 100, including high/low, stop and liquidation.
        opening = opening if side == 'long' else 200 - opening
        if opening in (91., 109.):
            opening = self.engine.liquidation_price(side, position.entry_price, position.leverage)
        high, low = (101., adverse) if side == 'long' else (200 - adverse, 99.)
        event = self.engine.resolve_intrabar_exit(
            position=position, open_price=opening, high_price=high, low_price=low,
            stop_price=stop_price if stop else None, stop_reason='trailing_stop_exit')
        self.assertEqual((position, account), before)
        return event

    def test_gap_liquidation_both_sides(self):
        for side, price in [('long', 91.), ('short', 109.)]:
            for opening in (89., 91.):
                with self.subTest(side=side, opening=opening):
                    event = self.resolve(side, opening, 89.)
                    self.assertEqual((event.kind, event.execution_phase), ('liquidation', 'open'))
                    self.assertAlmostEqual(event.reference_price, price)
                    self.assertEqual(event.reason, 'liquidation_exit')

    def test_gap_stop_both_sides(self):
        for side, price in [('long', 93.), ('short', 107.)]:
            with self.subTest(side=side):
                event = self.resolve(side, 93., 89.)
                self.assertEqual((event.kind, event.execution_phase), ('stop', 'open'))
                self.assertEqual(event.reference_price, price)

    def test_intrabar_stop_precedes_liquidation_both_sides(self):
        for side, price in [('long', 95.), ('short', 105.)]:
            with self.subTest(side=side):
                event = self.resolve(side, 100., 89.)
                self.assertEqual((event.kind, event.execution_phase), ('stop', 'intrabar'))
                self.assertEqual(event.reference_price, price)
                self.assertEqual(event.reason, 'trailing_stop_exit')

    def test_intrabar_liquidation_without_stop_both_sides(self):
        for side in ('long', 'short'):
            with self.subTest(side=side):
                event = self.resolve(side, 100., 89., stop=False)
                self.assertEqual((event.kind, event.execution_phase), ('liquidation', 'intrabar'))

    def test_no_event_both_sides(self):
        for side in ('long', 'short'):
            self.assertIsNone(self.resolve(side, 100., 96.))
            self.assertIsNone(self.resolve(side, 100., 96., stop=False))

    def test_long_short_symmetry_including_exact_stop_touch(self):
        for opening, adverse, stop in [(89., 89., True), (95., 89., True),
                                       (100., 95., True), (100., 89., False)]:
            long = self.resolve('long', opening, adverse, stop)
            short = self.resolve('short', opening, adverse, stop)
            self.assertEqual((long.kind, long.execution_phase, long.reason),
                             (short.kind, short.execution_phase, short.reason))
            self.assertAlmostEqual(long.reference_price + short.reference_price, 200.)

    def test_invalid_stop_does_not_mask_liquidation(self):
        for side in ('long', 'short'):
            position, _, _ = self.position(side)
            liq = self.engine.liquidation_price(side, 100., 10.)
            for stop in (liq, liq - 1 if side == 'long' else liq + 1, float('nan')):
                event = self.engine.resolve_intrabar_exit(
                    position=position, open_price=100., high_price=111., low_price=89., stop_price=stop)
                self.assertEqual((event.kind, event.execution_phase), ('liquidation', 'intrabar'))

    def test_entry_reason_default_and_caller_override(self):
        for side in ('long', 'short'):
            self.assertEqual(self.position(side)[0].reason, 'strategy_entry')
            self.assertEqual(self.position(side, entry_reason='range_breakout')[0].reason, 'range_breakout')

    def test_stop_at_or_beyond_liquidation_rejected_without_account_mutation(self):
        for side in ('long', 'short'):
            for distance in (10., 11.):
                account = AccountState(balance=1000.)
                before = copy.deepcopy(account)
                engine = TradeEngine(optimize=True, verbose=False)
                position, stop, rejected = engine.open_risk_position(
                    0, [100.], [OPEN_TIME], account, side=side, stop_distance=distance,
                    risk_per_trade=.01, max_gross_exposure=3., trade_id='invalid', leverage=10.)
                self.assertEqual((position, stop, rejected), (None, None, 'stop_beyond_liquidation'))
                self.assertEqual(account, before)

    def test_box_stop_at_exact_leveraged_boundary_is_rejected(self):
        engine = TradeEngine(optimize=True, verbose=False)
        fill = 100.01
        for side in ('long', 'short'):
            with self.subTest(side=side):
                account = AccountState(balance=1000.)
                before = copy.deepcopy(account)
                boundary = engine.liquidation_price(side, fill, 5.)
                result = engine.open_risk_position(
                    0, [fill], [OPEN_TIME], account, side=side, stop_distance=None,
                    stop_price=boundary, risk_per_trade=1., max_gross_exposure=5.,
                    trade_id='boundary', leverage=5., fixed_notional=500.)
                self.assertEqual(result, (None, None, 'stop_beyond_liquidation'))
                self.assertEqual(account, before)

    def test_execution_reuses_stop_and_liquidation_ledgers(self):
        self.engine.fee_rate = .001
        self.engine.slippage_rate = .001
        self.engine.funding_rate_per_8h = .001
        self.engine.liquidation_fee_rate = .002
        for side in ('long', 'short'):
            for opening, stop_enabled in [(100., True), (100., False),
                                          (80. if side == 'long' else 120., True)]:
                position, stop, account = self.position(side)
                expected_account = copy.deepcopy(account)
                expected_position = copy.deepcopy(position)
                event = self.engine.resolve_intrabar_exit(
                    position=position, open_price=opening, high_price=120., low_price=80.,
                    stop_price=stop if stop_enabled else None)
                time = '2026-01-01 08:00:00'
                if event.kind == 'stop':
                    expected = self.engine.close_at_reference(expected_position, expected_account,
                        event.reference_price, time, reason=event.reason)
                else:
                    check = self.engine.check_liquidation_long if side == 'long' else self.engine.check_liquidation_short
                    expected = check(0, [80. if side == 'long' else 120.], [time],
                                     expected_position, expected_account, reason_to_close=event.reason)
                actual = self.engine.execute_protective_exit(event, position, account, time)
                self.assertEqual(actual, expected)
                self.assertEqual(account, expected_account)
                self.assertEqual(account.count_closed_orders, 1)
                self.assertEqual(account.total_liquids, int(event.kind == 'liquidation'))


class MarketDataWarmupTests(unittest.TestCase):
    @staticmethod
    def fake_data(start, end):
        values = np.arange(start, end, dtype=float)
        return {
            "Open time": [f"open-{i}" for i in range(start, end)],
            "Close time": ["2026-01-01 00:00:00" for _ in values],
            "Open": values,
            "Close": values,
            "Low": values,
            "High": values,
            "Volume": values,
        }

    @patch("trade_engine.get_month_start_indices", return_value=[])
    @patch("trade_engine.fetch_all_data", side_effect=fake_data.__func__)
    def test_warmup_uses_preceding_rows_without_expanding_trade_range(
        self, fetch_mock, _month_mock
    ):
        TradeEngine.load_market_data.cache_clear()
        market = TradeEngine.load_market_data(500, 510, warmup_candles=200)

        fetch_mock.assert_called_once_with(300, 510)
        self.assertEqual(market["data_start"], 300)
        self.assertEqual(market["warmup_offset"], 200)
        self.assertEqual(market["close_prices"].tolist(), list(range(500, 510)))
        self.assertEqual(len(market["history_close_prices"]), 210)

    @patch("trade_engine.get_month_start_indices", return_value=[])
    @patch("trade_engine.fetch_all_data", side_effect=fake_data.__func__)
    def test_warmup_is_clamped_at_first_available_candle(
        self, fetch_mock, _month_mock
    ):
        TradeEngine.load_market_data.cache_clear()
        market = TradeEngine.load_market_data(0, 10, warmup_candles=200)

        fetch_mock.assert_called_once_with(0, 10)
        self.assertEqual(market["warmup_offset"], 0)
        self.assertEqual(len(market["history_close_prices"]), 10)


class StrategyExecutionTimingTests(unittest.TestCase):
    # Ownership moved from MA source calls to the generic runner/session.
    # Verify observed execution arguments instead of asserting a code spelling.
    def test_strategy_orders_execute_at_next_candle_open(self):
        from tests.test_backtest_runner import TinyStrategy, engine, market
        from backtest_runner import BacktestRunner
        for side in ('long', 'short'):
            execution, data = engine(), market()
            with patch.object(execution, 'open_' + side, wraps=getattr(execution, 'open_' + side)) as opened, \
                 patch.object(execution, 'close_' + side, wraps=getattr(execution, 'close_' + side)) as closed:
                BacktestRunner(execution, data).run(TinyStrategy({'side': side}))
            self.assertEqual(opened.call_args.args[:3], (1, data['open_prices'], data['open_times']))
            self.assertEqual(closed.call_args.args[:3], (4, data['open_prices'], data['open_times']))

    def test_new_positions_are_timestamped_at_execution_candle(self):
        from tests.test_backtest_runner import TinyStrategy, engine, market
        from backtest_runner import BacktestRunner
        from trade_engine import Position
        for side in ('long', 'short'):
            data = market()
            with patch.object(Position, 'from_open_result', wraps=Position.from_open_result) as create:
                BacktestRunner(engine(), data).run(TinyStrategy({'side': side}))
            self.assertEqual(create.call_args.kwargs['entry_index'], 1)
            self.assertEqual(create.call_args.args[0]['open_time_value'], data['open_times'][1])


class StrategyCliTests(unittest.TestCase):
    def test_bounds_accept_dates_and_candle_indices(self):
        self.assertEqual(_parse_bound("123"), 123)
        self.assertEqual(_parse_bound("-5"), -5)
        self.assertEqual(_parse_bound("2025-01-01"), "2025-01-01")

    def test_set_overrides_are_validated_and_coerced(self):
        overrides = _parse_set_overrides([
            "leverage=7", "adx_filter=false", "trail_activate_pct=0.01"
        ])
        self.assertEqual(overrides["leverage"], 7.0)
        self.assertFalse(overrides["adx_filter"])
        self.assertEqual(overrides["trail_activate_pct"], 0.01)
        with self.assertRaisesRegex(ValueError, "unknown_setting"):
            _parse_set_overrides(["unknown_setting=1"])

    def test_runtime_output_flags_parse_together(self):
        args = build_parser().parse_args([
            "--no-chart", "--quiet", "--no-trade-log", "--excel",
            "--save-chart", "chart.png", "--result-json", "result.json",
        ])
        self.assertTrue(args.no_chart)
        self.assertTrue(args.quiet)
        self.assertTrue(args.no_trade_log)
        self.assertTrue(args.excel)
        self.assertEqual(args.save_chart, "chart.png")

        defaults = build_parser().parse_args([])
        csv_only = build_parser().parse_args(["--no-excel"])
        self.assertTrue(defaults.excel)
        self.assertFalse(csv_only.excel)


if __name__ == "__main__":
    unittest.main()
