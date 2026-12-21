"""Hand-derived cash/quantity examples; never use production arithmetic as an oracle."""
import copy
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from check_monthly_data import summarize_monthly
from financial_accounting import transfer_savings
from strategy_output import dumps, result_from_row
from trade_csv_logger import TradeCSVLogger
from trade_engine import AccountState, Position, TradeEngine


OPEN = '2026-01-31 23:00:00'
CLOSE = '2026-02-01 00:00:00'


class FinancialAccountingTests(unittest.TestCase):
    def engine(self, **kwargs):
        return TradeEngine(first_balance=1000., optimize=True, verbose=False, **kwargs)

    def open(self, engine, account, side='long', price=100., fraction=.1, leverage=10.):
        method = engine.open_long if side == 'long' else engine.open_short
        opened = method(0, [price], [OPEN], account, trade_amount_percent=fraction, leverage=leverage)
        return Position.from_open_result(opened, trade_id='audit', side=side, entry_index=0,
                                         high_price=price, low_price=price, reason='audit')

    def finish(self, engine, account, positions=(), price=100.):
        return engine.finalize_account(account, first_balance=1000., open_positions=positions,
            ending_mark_price=price, start_time=OPEN, end_time=CLOSE, accrue_open_costs=True)

    def test_flat_price_zero_and_nonzero_fees_both_sides(self):
        for side in ('long', 'short'):
            for fee, expected in [(0., 1000.), (.001, 998.)]:
                engine, account = self.engine(fee_rate=fee), AccountState(1000.)
                position = self.open(engine, account, side)
                self.assertEqual((position.margin, position.position_size, account.balance), (100., 10., 900.))
                result = engine.close_at_reference(position, account, 100., CLOSE, reason='flat')
                self.assertEqual(result['pnl'], 0.)
                self.assertAlmostEqual(account.balance, expected)
                self.assertAlmostEqual(result['total_fee'], 1000. - expected)
                self.assertEqual(account.balance_without_fee, 1000.)

    def test_leverage_applied_once_and_exit_notional_fees(self):
        for side in ('long', 'short'):
            for leverage in (5., 10.):
                for price in (90., 110.):
                    with self.subTest(side=side, leverage=leverage, price=price):
                        engine, account = self.engine(fee_rate=.001), AccountState(1000.)
                        position = self.open(engine, account, side, leverage=leverage)
                        result = engine.close_at_reference(position, account, price, CLOSE, reason='audit')
                        expected_gross = (50. if leverage == 5 else 100.)
                        if (side == 'long' and price == 90) or (side == 'short' and price == 110):
                            expected_gross = -expected_gross
                        expected_fee = (1.9 if price == 90 else 2.1) * leverage / 10
                        self.assertAlmostEqual(result['pnl'], expected_gross)
                        self.assertAlmostEqual(result['entry_fee'], leverage / 10)
                        self.assertAlmostEqual(result['exit_fee'], price / 100 * leverage / 10)
                        self.assertEqual(result['funding_fee'], 0.)
                        self.assertAlmostEqual(result['total_fee'], expected_fee)
                        self.assertAlmostEqual(account.balance, 1000 + expected_gross - expected_fee)
                        self.assertAlmostEqual(account.balance_without_fee, 1000 + expected_gross)

    def test_margin_cap_and_fraction_are_applied_once(self):
        account, engine = AccountState(1000.), self.engine()
        first = self.open(engine, account, fraction=.8)
        second = self.open(engine, account, fraction=.8)
        self.assertEqual((first.margin, second.margin, account.balance), (800., 200., 0.))
        self.assertIsNone(engine.open_long(0, [100.], [OPEN], account))

    def test_full_close_releases_collateral_once(self):
        account, engine = AccountState(1000.), self.engine()
        position = self.open(engine, account)
        engine.close_at_reference(position, account, 100., CLOSE, reason='audit')
        self.assertTrue(position.closed)
        self.assertEqual(position.reserved_margin, 0.)
        self.assertEqual(position.reserved_margin_no_fee, 0.)
        self.assertEqual(engine.position_equity(position, 100.), 0.)
        before = copy.deepcopy(account)
        with self.assertRaisesRegex(ValueError, 'already closed'):
            engine.close_at_reference(position, account, 100., CLOSE, reason='duplicate')
        self.assertEqual(account, before)
        self.assertEqual(self.finish(engine, account, [position])['open_positions'], 0)

    def test_gap_stop_fill_fees_and_slippage_both_sides(self):
        for side, opening, extreme, fill, pnl, fee in [
            ('long', 93., 89., 92.07, -79.3, 1.9207),
            ('short', 107., 111., 108.07, -80.7, 2.0807)]:
            engine, account = self.engine(fee_rate=.001, maintenance_margin_rate=.01), AccountState(1000.)
            position = self.open(engine, account, side)
            engine.slippage_rate = .01
            event = engine.resolve_intrabar_exit(position=position, open_price=opening,
                high_price=111., low_price=89., stop_price=95. if side == 'long' else 105.)
            self.assertEqual((event.kind, event.execution_phase), ('stop', 'open'))
            result = engine.execute_protective_exit(event, position, account, CLOSE)
            self.assertAlmostEqual(result['close_price'], fill)
            self.assertAlmostEqual(result['pnl'], pnl)
            self.assertAlmostEqual(result['total_fee'], fee)
            self.assertAlmostEqual(account.balance, 1000 + pnl - fee)

    def test_entry_slippage_used_for_quantity_exactly_once(self):
        for side, fill in [('long', 101.), ('short', 99.)]:
            engine, account = self.engine(slippage_rate=.01), AccountState(1000.)
            position = self.open(engine, account, side)
            self.assertEqual(position.entry_price, fill)
            self.assertAlmostEqual(position.position_size, 1000. / fill)
            self.assertAlmostEqual(position.position_size * fill, 1000.)

    def test_liquidation_wipes_margin_not_price_pnl_both_sides(self):
        for side, trigger in [('long', 91.), ('short', 109.)]:
            logger = TradeCSVLogger(optimize=False, write_excel=False)
            engine = self.engine(fee_rate=.001, liquidation_fee_rate=.002,
                                 maintenance_margin_rate=.01, csv_logger=logger)
            account = AccountState(1000.)
            position = self.open(engine, account, side)
            event = engine.resolve_intrabar_exit(position=position, open_price=80. if side == 'long' else 120.,
                                                 high_price=120., low_price=80.)
            result = engine.execute_protective_exit(event, position, account, CLOSE)
            self.assertAlmostEqual(result['close_price'], trigger)
            self.assertEqual(result['pnl'], -100.)
            self.assertEqual((result['entry_fee'], result['exit_fee'], result['funding_fee']), (1., 2., 0.))
            self.assertEqual(result['total_fee'], 3.)
            self.assertEqual(account.balance, 897.)
            self.assertEqual(account.balance_without_fee, 900.)
            self.assertAlmostEqual(account.total_profit_percent, -10.3)
            self.assertEqual(account.total_liquids, 1)
            metadata = logger.rows[0]['metadata']
            self.assertAlmostEqual(metadata['price_pnl'], -90.)
            self.assertAlmostEqual(metadata['liquidation_adjustment'], -10.)
            self.assertEqual(metadata['close_price_role'], 'trigger_not_fill')

    def test_liquidation_uses_shadow_margin_after_cash_ledgers_diverge(self):
        for side in ('long', 'short'):
            engine = self.engine(fee_rate=.01)
            account = AccountState(1000.)
            first = self.open(engine, account, side, fraction=1., leverage=1.)
            engine.close_at_reference(first, account, 100., CLOSE, reason='flat')
            self.assertEqual((account.balance, account.balance_without_fee), (980., 1000.))
            position = self.open(engine, account, side, fraction=1., leverage=2.)
            result = (engine.check_liquidation_long if side == 'long' else engine.check_liquidation_short)(
                0, [50. if side == 'long' else 150.], [CLOSE], position, account)
            self.assertEqual(result['pnl_no_fee'], -1000.)
            self.assertEqual(account.balance_without_fee, 0.)
            self.assertAlmostEqual(account.balance, -19.6)  # explicit fee debt, never silently clamped

    def test_no_fee_ledger_matches_zero_fee_replay_of_same_requests(self):
        for side in ('long', 'short'):
            accounts = []
            for fee in (.01, 0.):
                engine, account = self.engine(fee_rate=fee), AccountState(1000.)
                for exit_price in (100., 110., 90.):
                    position = self.open(engine, account, side, fraction=1., leverage=1.)
                    engine.close_at_reference(position, account, exit_price, CLOSE, reason='replay')
                accounts.append(account)
            self.assertAlmostEqual(accounts[0].balance_without_fee, accounts[1].balance)

    def test_risk_sized_shadow_does_not_inherit_actual_fee_cash_cap(self):
        accounts = []
        for fee in (.01, 0.):
            engine, account = self.engine(fee_rate=fee), AccountState(1000.)
            for _ in range(2):
                position, _, rejected = engine.open_risk_position(0, [100.], [OPEN], account,
                    side='long', stop_distance=5., risk_per_trade=1., max_gross_exposure=10.,
                    leverage=10., trade_amount_percent=1., trade_id='risk')
                self.assertIsNone(rejected)
                engine.close_at_reference(position, account, 110., CLOSE, reason='replay')
            accounts.append(account)
        self.assertAlmostEqual(accounts[0].balance_without_fee, accounts[1].balance)

    def test_savings_transfers_conserve_both_ledgers(self):
        self.assertEqual(transfer_savings(-30., 0., 100., -20.), (-10., 20., 80.))
        with self.assertRaises(ValueError):
            transfer_savings(-30., 0., 100., -101.)
        cash, shadow, savings = transfer_savings(1100., 1120., 0., 100.)
        self.assertEqual((cash, shadow, savings), (1000., 1020., 100.))
        self.assertEqual(cash + savings, 1100.)
        self.assertEqual(shadow + savings, 1120.)
        self.assertEqual(transfer_savings(cash, shadow, savings, -40.), (1040., 1060., 60.))

    def test_legacy_and_execution_duration_agree_across_leap_day(self):
        from fetch_calculate_data import trade_duration as legacy_duration
        from trade_engine import trade_duration
        for duration in (legacy_duration, trade_duration):
            self.assertEqual(duration('2024-02-29 01:00:00+01:00', '2024-03-01 00:01:00Z'), (1, 0, 1))

    def test_first_loss_drawdown_is_measured_from_initial_capital(self):
        engine, account = self.engine(), AccountState(1000.)
        position = self.open(engine, account)
        engine.close_at_reference(position, account, 90., CLOSE, reason='loss')
        self.assertAlmostEqual(account.max_drawdown, -10.)

    def test_separate_scale_tranches_conserve_weighted_exposure_and_release(self):
        engine, account = self.engine(), AccountState(1000.)
        first = self.open(engine, account, price=100., fraction=.1, leverage=2.)  # qty 2
        second = self.open(engine, account, price=200., fraction=.2, leverage=2.)  # qty 2
        self.assertEqual(first.position_size + second.position_size, 4.)
        self.assertEqual((first.entry_price*first.position_size + second.entry_price*second.position_size) / 4, 150.)
        self.assertEqual(account.balance, 700.)
        close = engine.close_long(0, [150.], [CLOSE], first, account, fee_rate=0.,
                                  cooldown_after_big_pnl=0, remaining_open_margin=second.margin,
                                  remaining_open_equity=100.)
        self.assertEqual(close['pnl'], 100.)
        self.assertEqual(account.balance, 900.)
        self.assertEqual(engine.position_equity(second, 150.), 100.)
        engine.close_at_reference(second, account, 150., CLOSE, reason='last tranche')
        self.assertEqual(account.balance, 1000.)
        self.assertEqual(sum(account.profits_lst), 0.)

    def test_open_finalization_marks_without_orphaning_margin_or_forced_close(self):
        engine, account = self.engine(fee_rate=.001, funding_rate_per_8h=.001), AccountState(1000.)
        position = self.open(engine, account)
        result = self.finish(engine, account, [position], price=110.)
        self.assertEqual(result['final_balance'], 1098.)  # 900 cash + 100 margin + 100 PnL - entry 1 - funding 1
        self.assertEqual(result['final_balance_without_fee'], 1100.)
        self.assertEqual(result['total_fees'], 2.)
        self.assertEqual(result['unrealized_profit'], 98.)
        self.assertEqual(result['closed_trades'], 0)
        self.assertFalse(position.closed)
        self.assertEqual(account.balance, 900.)

    def test_csv_monthly_result_and_optimizer_payload_reconcile(self):
        logger = TradeCSVLogger(optimize=False, write_excel=False)
        engine, account = self.engine(fee_rate=.001, csv_logger=logger), AccountState(1000.)
        position = self.open(engine, account)
        engine.close_at_reference(position, account, 110., CLOSE, reason='audit')
        row = logger.rows[0]
        self.assertAlmostEqual(row['profit'], 97.9)
        self.assertAlmostEqual(row['fee_paid'], 2.1)
        self.assertAlmostEqual(row['balance_after'] - row['balance_before'], row['profit'])
        month = summarize_monthly(pd.DataFrame(logger.rows)).iloc[0]
        self.assertEqual(month['month'], '2026-02')
        self.assertAlmostEqual(month['monthly_profit'], 97.9)
        result = self.finish(engine, account)
        self.assertEqual(result['final_balance'], 1097.9)
        self.assertEqual(result['realized_profit'], 97.9)
        self.assertEqual(result['total_profit_percent'], 9.79)
        self.assertEqual(result['total_fees'], 2.1)
        restored = result_from_row({'result_json': dumps(result)}, [])
        for key in ('final_balance', 'total_profit', 'total_fees', 'realized_profit', 'total_profit_percent'):
            self.assertEqual(restored[key], result[key])

    def test_invalid_financial_inputs_fail_before_mutation(self):
        for name in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h', 'maintenance_margin_rate', 'liquidation_fee_rate'):
            for invalid in (-.01, float('nan'), float('inf')):
                with self.subTest(name=name, invalid=invalid), self.assertRaises(ValueError):
                    self.engine(**{name: invalid})
        for leverage in (0., -1., float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                self.open(self.engine(), AccountState(1000.), leverage=leverage)
        for price in (0., -1., float('nan'), float('inf')):
            account = AccountState(1000.)
            with self.assertRaises(ValueError):
                self.open(self.engine(), account, price=price)
            self.assertEqual(account.balance, 1000.)

    def test_liquidation_threshold_monotonicity_and_symmetry(self):
        engine = self.engine(maintenance_margin_rate=.005)
        previous = 0.
        for leverage in (1., 2., 5., 10., 100.):
            long = engine.liquidation_price('long', 100., leverage)
            short = engine.liquidation_price('short', 100., leverage)
            self.assertAlmostEqual(long + short, 200.)
            self.assertGreater(long, previous)
            previous = long

    def test_fractional_csv_amounts_are_not_rounded_before_reconciliation(self):
        logger = TradeCSVLogger(optimize=False, write_excel=False)
        engine, account = self.engine(fee_rate=.001, csv_logger=logger), AccountState(1000.)
        position = self.open(engine, account)
        engine.close_at_reference(position, account, 100.0123, CLOSE, reason='fractional')
        row = logger.rows[0]
        self.assertAlmostEqual(row['profit'], -1.877123)
        self.assertAlmostEqual(row['balance_after'], 998.122877)
        self.assertAlmostEqual(row['balance_after']-row['balance_before'], row['profit'])

    def test_funding_is_charged_once_per_started_eight_hour_interval(self):
        for hours, expected in [(0, 0.), (1, 1.), (8, 1.), (9, 2.)]:
            engine, account = self.engine(funding_rate_per_8h=.001), AccountState(1000.)
            position = self.open(engine, account)
            closed_at = str(pd.Timestamp(OPEN) + pd.Timedelta(hours=hours))
            result = engine.close_at_reference(position, account, 100., closed_at, reason='funding')
            self.assertAlmostEqual(result['funding_fee'], expected)
            self.assertAlmostEqual(result['total_fee'], expected)
            self.assertAlmostEqual(account.balance, 1000.-expected)
            self.assertEqual(account.balance_without_fee, 1000.)


class StrategyLedgerAuditTests(unittest.TestCase):
    def test_shared_insolvency_preserves_debt_and_reconciles_cash(self):
        engine = TradeEngine(first_balance=1000., fee_rate=.001,
            liquidation_fee_rate=.002, optimize=True, verbose=False)
        account = AccountState(1000.)
        opened = engine.open_long(0, [100.], [OPEN], account,
                                 trade_amount_percent=1., leverage=10.)
        position = Position.from_open_result(opened, trade_id='debt', side='long',
            entry_index=0, high_price=100., low_price=100., reason='fixture')
        event = engine.resolve_intrabar_exit(position=position, open_price=80.,
                                            high_price=100., low_price=80.)
        result = engine.execute_protective_exit(event, position, account, CLOSE)
        self.assertEqual(result['pnl'], -1000.)
        self.assertEqual(result['total_fee'], 30.)
        self.assertEqual(account.balance, -30.)
        self.assertEqual(account.balance_without_fee, 0.)
        self.assertEqual(account.balance - 1000., result['profit'])

    def test_shared_shadow_sizing_replays_without_fee_cash_cap(self):
        def replay(fee):
            engine = TradeEngine(first_balance=1000., fee_rate=fee,
                                optimize=True, verbose=False)
            account = AccountState(1000.)
            for i in range(2):
                opened = engine.open_long(0, [100.], [OPEN], account,
                                         trade_amount_percent=1., leverage=1.)
                position = Position.from_open_result(opened, trade_id=str(i), side='long',
                    entry_index=0, high_price=100., low_price=100., reason='fixture')
                engine.close_at_reference(position, account, 110., CLOSE, reason='fixture')
            return account
        charged, free = replay(.01), replay(0.)
        self.assertLess(charged.balance, free.balance)
        self.assertAlmostEqual(charged.balance_without_fee, free.balance)
        # Shared execution caps each allocation at the initial tactical capital.
        self.assertAlmostEqual(free.balance, 1200.)

    def test_ma_savings_and_monthly_equity_reconcile_at_zero_cost(self):
        import ma_strategy as ma
        from market_data import clear_market_data_cache
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'candles.csv'
            times = pd.date_range('2025-01-25', periods=1800, freq='15min')
            price = 100 + 8*np.sin(np.arange(len(times))/18)
            pd.DataFrame({'Open time': times, 'Close time': times+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1),
                'Open': price, 'Close': price, 'High': price+1, 'Low': price-1, 'Volume': 100.}).to_csv(path,index=False)
            try:
                with patch.object(ma, 'DATA_FILE', path), patch.object(TradeEngine, 'transfer_savings',
                        wraps=transfer_savings) as transfer:
                    result = ma.ma_strategy(dict(optimize=True, atr_filter=False, volume_filter=False,
                        monthly_profit_close_filter=True, monthly_profit_percent_stop_trade=.1, monthly_compound=0.,
                        rsi_trade_monthly_filter_on=False, entry_score_threshold=4, exit_score_threshold=3,
                        leverage=1., safe_leverage_low=1., safe_leverage_med=1., safe_leverage_high=1.,
                        fee_rate=0., slippage_rate=0., funding_rate_per_8h=0.), start=300, end=1800, research=True)
                self.assertGreater(result['closed_trades'], 0)
                self.assertTrue(transfer.called)
                self.assertGreater(result['monthly_profit_stop_months'], 0)
                self.assertAlmostEqual(result['final_balance_without_fee'], result['final_balance'])
                self.assertAlmostEqual(result['total_profit'], result['realized_profit']+result['unrealized_profit'], places=5)
                self.assertAlmostEqual(math.prod(1+r for r in result['monthly_returns']),
                                       result['final_balance']/1000., places=6)
            finally:
                clear_market_data_cache()
                TradeEngine.load_market_data.cache_clear()

    def test_ma_month_end_snapshot_includes_that_candles_liquidation(self):
        import ma_strategy as ma
        from market_data import clear_market_data_cache
        settlements = []
        original_long = TradeEngine.check_liquidation_long
        original_short = TradeEngine.check_liquidation_short

        def observe(method):
            def settle(engine, i, prices, times, position, account, **kwargs):
                result = method(engine, i, prices, times, position, account, **kwargs)
                if result['liquidated'] and str(times[i]).startswith('2025-02-01 00:00'):
                    settlements.append((account.balance+account.save_money, kwargs['remaining_open_margin']))
                return result
            return settle

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'candles.csv'
            times = pd.date_range('2025-01-25', periods=900, freq='15min')
            prices = 100+8*np.sin(np.arange(len(times))/18)
            highs, lows = prices+1, prices-1
            boundary = times.get_loc(pd.Timestamp('2025-01-31 23:45'))
            highs[boundary], lows[boundary] = 100000., .001
            pd.DataFrame({'Open time': times, 'Close time': times+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1),
                'Open': prices, 'Close': prices, 'High': highs, 'Low': lows, 'Volume': 100.}).to_csv(path,index=False)
            try:
                with patch.object(ma, 'DATA_FILE', path), patch.object(TradeEngine, 'check_liquidation_long',
                        observe(original_long)), patch.object(TradeEngine, 'check_liquidation_short', observe(original_short)):
                    result = ma.ma_strategy(dict(optimize=True, atr_filter=False, volume_filter=False,
                        monthly_profit_close_filter=False, monthly_loss_close_filter=False,
                        rsi_trade_monthly_filter_on=False, entry_score_threshold=4, exit_score_threshold=100,
                        leverage=2., safe_leverage_low=2., safe_leverage_med=2., safe_leverage_high=2.,
                        fee_rate=.001, slippage_rate=0., funding_rate_per_8h=0.), start=300, end=900, research=True)
                self.assertTrue(settlements, 'fixture must exercise a month-end liquidation')
                cash, remaining_margin = settlements[-1]
                self.assertEqual(remaining_margin, 0.)
                self.assertAlmostEqual(result['monthly_returns'][0], cash/1000.-1, places=6)
            finally:
                clear_market_data_cache()
                TradeEngine.load_market_data.cache_clear()


if __name__ == '__main__':
    unittest.main()
