"""Shared close semantics across execution clocks and protective exit routes."""
from dataclasses import asdict
import unittest

import numpy as np

from backtest_runner import BacktestRunner, ExecutionPolicy
from strategy_contract import RiskOrder, StrategyDecision
from tests.test_backtest_runner import engine, market
from trade_csv_logger import TradeCSVLogger


class ExecutionLifecycleTests(unittest.TestCase):
    def protected_position(self, side):
        execution = engine()
        execution.csv_logger = TradeCSVLogger(write_excel=False)
        data = market([100.] * 6)
        _, position = execution.execute_decision(StrategyDecision(
            'open', side=side, allocation=.5, leverage=2, reason='entry',
            risk=RiskOrder(5., .1, 3., target_multiple=8.)), 0, data, at_open=True)
        execution.execute_decision(StrategyDecision(
            'update_stop', position_id=position.trade_id,
            stop_price=95. if side == 'long' else 105., reason='custom_stop'), 0, data)
        return execution, data, position

    def test_open_already_beyond_target_precedes_later_intrabar_stop(self):
        for side, opening, extreme, target in (
                ('long', 145., 'low_prices', 140.), ('short', 55., 'high_prices', 60.)):
            execution, data, _ = self.protected_position(side)
            execution.slippage_rate = .01
            execution.fee_rate = .001
            data['open_prices'][2] = opening
            data[extreme] = [50. if side == 'long' else 150.] * 6
            (position, result, event), = execution.phase_exits(2, data, phase='open')
            self.assertEqual(event['execution_phase'], 'open')
            self.assertEqual(event['reason'], 'fixed_target_exit')
            self.assertEqual(result['close_price'], target)
            self.assertAlmostEqual(result['profit'], 400 - (100 + target) * .01)
            self.assertEqual(result['close_time_value'], data['open_times'][2])
            self.assertEqual(result['cooldown_until_index'], 2)
            self.assertEqual(execution.phase_exits(2, data, phase='intrabar'), [])

    def test_missing_data_exit_uses_observed_open_with_adverse_slippage(self):
        for side, opening, fill in (('long', 110., 108.9), ('short', 90., 90.9)):
            execution, data, _ = self.protected_position(side)
            execution.slippage_rate = .01
            data['open_prices'][2] = opening
            (_, result, event), = execution.phase_exits(2, data, phase='open', gap=True)
            self.assertEqual(event, dict(execution_phase='open', reason='data_gap_exit', reference=opening))
            self.assertAlmostEqual(result['close_price'], fill)
            self.assertAlmostEqual(result['profit'], 89. if side == 'long' else 91.)

    def test_queued_close_beyond_liquidation_settles_as_liquidation(self):
        for side, opening in (('long', 40.), ('short', 160.)):
            execution, data, position = self.protected_position(side)
            execution.account.profit_percent_per_month = 3.
            data['open_prices'][2] = opening
            result, _ = execution.execute_decision(
                StrategyDecision('close', position_id=position.trade_id, reason='signal_exit'), 1, data)
            self.assertTrue(result['liquidated'])
            self.assertEqual(execution.account.balance, 500.)
            self.assertEqual(execution.account.profit_percent_per_month, -50.)
            self.assertEqual(execution.csv_logger.rows[-1]['profit_percent_per_month'], -50.)
            self.assertEqual(execution.csv_logger.rows[-1]['reason'], 'liquidation_exit')

    def test_scale_is_cancelled_if_every_existing_tranche_must_exit_at_open(self):
        for side, opening in (('long', 40.), ('short', 160.)):
            execution, data, position = self.protected_position(side)
            data['open_prices'][2] = opening
            result = execution.execute_decision(
                StrategyDecision('scale', side=side, allocation=.1), 1, data)
            self.assertEqual(result, (None, None))
            self.assertEqual(execution.position_snapshots, (position,))
            self.assertEqual(execution.account.balance, 500.)
            self.assertEqual(len(execution.phase_exits(2, data, phase='open')), 1)
            self.assertEqual(execution.account.total_liquids, 1)

    def test_liquidation_at_open_marks_other_positions_at_the_observed_price(self):
        execution, data, first = self.protected_position('long')
        _, second = execution.execute_decision(
            StrategyDecision('scale', side='long', allocation=.5, leverage=1.), 0, data, at_open=True)
        execution.stops.pop(first.trade_id)
        data['open_prices'][2] = 40.
        data['close_times'][2] = '2025-01-01 03:00:00'
        (_, result), = execution.protective_exits(2, data, legacy_liquidation=True)
        self.assertEqual(result['close_time_value'], data['open_times'][2])
        self.assertEqual(execution.position_snapshots, (second,))
        self.assertEqual(execution.csv_logger.rows[-1]['total_assets'], 200.)

    def test_monthly_savings_can_only_move_available_cash(self):
        execution, _, _ = self.protected_position('long')
        original_liquid_cash = execution.account.balance
        execution.profit_buckets['monthly'] = original_liquid_cash + 100.
        execution.reset_period('monthly')
        self.assertEqual(execution.account.balance, 0.)
        self.assertEqual(execution.account.save_money, original_liquid_cash)
        self.assertEqual(execution.marked_equity(100., '2025-01-02'), 1000.)

    def test_close_options_and_accounting_match_across_clocks(self):
        for side in ('long', 'short'):
            outcomes = []
            for at_open in (False, True):
                with self.subTest(side=side, at_open=at_open):
                    execution, data, position = self.protected_position(side)
                    live_position = execution.positions[0]
                    data['open_prices'][3] = 120. if side == 'long' else 80.
                    result, closed = execution.execute_decision(StrategyDecision(
                        'close', position_id=position.trade_id, reason='signal_exit',
                        cooldown=7, profit_bucket='monthly', report_group='custom',
                        metadata={'target_close_price_loss': 97.}),
                        3 if at_open else 2, data, at_open=at_open)
                    outcomes.append((asdict(execution.account), dict(result), closed,
                                     execution.csv_logger.rows))
                    self.assertEqual(execution.account.cooldown_until_index, 10)
                    self.assertAlmostEqual(execution.profit_buckets['monthly'], 200.)
                    self.assertEqual(execution.group_metrics[('custom', side)],
                                     dict(total=1, wins=1, losses=0, total_profit=200.))
                    self.assertEqual(execution.positions, [])
                    self.assertEqual(execution.position_snapshots, ())
                    self.assertEqual(live_position.target_close_price_loss, 97.)
                    self.assertEqual(execution.stops, {})
                    self.assertEqual(execution.stop_reasons, {})
                    self.assertEqual(execution.targets, {})
                    self.assertEqual(execution.csv_logger.rows[-1]['reason'], 'signal_exit')
            self.assertEqual(*outcomes)

    def test_open_phase_close_applies_capital_policy_and_refreshes_snapshot(self):
        for side in ('long', 'short'):
            with self.subTest(side=side):
                execution, data, position = self.protected_position(side)
                data['open_prices'][3] = 120. if side == 'long' else 80.
                execution.execute_decision(StrategyDecision(
                    'close', position_id=position.trade_id, settle_policy=True),
                    3, data, at_open=True)
                self.assertFalse(execution.account_snapshot.trade_power)
                self.assertAlmostEqual(execution.account_snapshot.balance, 1030.)
                self.assertAlmostEqual(execution.account_snapshot.save_money, 170.)
                self.assertEqual(execution.account_snapshot.cooldown_until_index, 3)
                self.assertEqual(execution.pending_monthly_stop_reason, 'profit')
                self.assertAlmostEqual(execution.pending_monthly_stop_value, 20.)

    def test_explicit_open_reference_retains_costs_time_and_real_cooldown_index(self):
        for side in ('long', 'short'):
            with self.subTest(side=side):
                execution, data, position = self.protected_position(side)
                execution.fee_rate = .001
                execution.slippage_rate = .001
                execution.funding_rate_per_8h = .001
                reference = 115. if side == 'long' else 85.
                result, _ = execution.execute_decision(StrategyDecision(
                    'close', position_id=position.trade_id, reference_price=reference,
                    cooldown=7), 3, data, at_open=True)
                fill = reference * (.999 if side == 'long' else 1.001)
                pnl = 10. * (fill - 100.) * (1 if side == 'long' else -1)
                fees = 10. * (100. + fill) * .001 + 1.
                self.assertAlmostEqual(result['close_price'], fill)
                self.assertAlmostEqual(result['profit'], pnl - fees)
                self.assertEqual(result['close_time_value'], data['open_times'][3])
                self.assertEqual(execution.account.cooldown_until_index, 10)
                self.assertEqual(data['open_prices'][3], 100.)

    def test_next_open_close_uses_market_open_despite_explicit_reference(self):
        execution, data, position = self.protected_position('long')
        data['open_prices'][3] = 120.
        result, _ = execution.execute_decision(StrategyDecision(
            'close', position_id=position.trade_id, reference_price=115.), 2, data)
        self.assertEqual(result['close_price'], 120.)
        self.assertEqual(result['close_time_value'], data['open_times'][3])

    def test_rejected_close_retains_position_and_protective_state(self):
        execution, data, position = self.protected_position('long')
        before = asdict(execution.account)
        with self.assertRaisesRegex(ValueError, 'price must be finite and positive'):
            execution.execute_decision(StrategyDecision(
                'close', position_id=position.trade_id, reference_price=float('nan')),
                3, data, at_open=True)
        self.assertEqual(asdict(execution.account), before)
        self.assertEqual(execution.position_snapshots, (position,))
        self.assertFalse(execution.positions[0].closed)
        self.assertEqual(execution.stops, {position.trade_id: 95.})
        self.assertEqual(execution.stop_reasons, {position.trade_id: 'custom_stop'})
        self.assertEqual(execution.targets, {position.trade_id: 140.})

    def test_every_exit_route_releases_all_position_controls(self):
        routes = ('reference', 'protective', 'legacy_liquidation',
                  'phased_stop', 'phased_target', 'phased_liquidation', 'data_gap')
        for side in ('long', 'short'):
            for route in routes:
                with self.subTest(side=side, route=route):
                    execution, data, _ = self.protected_position(side)
                    if route == 'reference':
                        execution.close_reference(execution.positions[0], 100.,
                                                  data['open_times'][2], 'manual_exit')
                    elif route == 'legacy_liquidation':
                        data['low_prices'] = [40.] * 6
                        data['high_prices'] = [160.] * 6
                        execution.protective_exits(2, data, legacy_liquidation=True)
                    else:
                        data['low_prices'] = [94. if side == 'long' else 100.] * 6
                        data['high_prices'] = [106. if side == 'short' else 100.] * 6
                        if route == 'protective':
                            execution.protective_exits(2, data)
                            self.assertEqual(execution.csv_logger.rows[-1]['reason'], 'custom_stop')
                        elif route == 'phased_target':
                            data['low_prices'] = [59. if side == 'short' else 100.] * 6
                            data['high_prices'] = [141. if side == 'long' else 100.] * 6
                            execution.phase_exits(2, data, phase='intrabar')
                        elif route == 'phased_liquidation':
                            data['open_prices'][2] = 40. if side == 'long' else 160.
                            execution.phase_exits(2, data, phase='open')
                        else:
                            execution.phase_exits(2, data,
                                phase='open' if route == 'data_gap' else 'intrabar',
                                gap=route == 'data_gap')
                    self.assertEqual(execution.account.count_closed_orders, 1)
                    self.assertEqual(execution.positions, [])
                    self.assertEqual(execution.position_snapshots, ())
                    self.assertEqual(execution._liquidation_prices, {})
                    self.assertEqual(execution.stops, {})
                    self.assertEqual(execution.stop_reasons, {})
                    self.assertEqual(execution.targets, {})

    def test_closing_one_tranche_keeps_the_other_tranches_controls(self):
        execution, data, first = self.protected_position('long')
        _, second = execution.execute_decision(StrategyDecision(
            'scale', side='long', allocation=.1, leverage=2, stop_price=90.),
            1, data, at_open=True)
        execution.execute_decision(StrategyDecision(
            'update_stop', position_id=second.trade_id, stop_price=91., reason='second_stop'),
            1, data)
        execution.execute_decision(StrategyDecision('close', position_id=first.trade_id),
                                   2, data, at_open=True)
        self.assertEqual([p.trade_id for p in execution.positions], [second.trade_id])
        self.assertEqual(execution.stops, {second.trade_id: 91.})
        self.assertEqual(execution.stop_reasons, {second.trade_id: 'second_stop'})
        self.assertEqual(execution.targets, {})
        self.assertAlmostEqual(execution.marked_equity(100., data['open_times'][2]), 1000.)

    def test_phased_receipt_exposes_applied_capital_policy(self):
        class PolicyStrategy:
            def on_start(self, features):
                self.closed = None

            def on_open(self, context):
                if context.index == 0:
                    yield StrategyDecision('open', side='long', allocation=.5, leverage=2)
                elif context.index == 3:
                    self.closed = yield StrategyDecision('close',
                        position_id=context.positions[0].trade_id, settle_policy=True)

            def on_candle(self, context):
                pass

            def on_finish(self):
                return {}

        data = market([100., 100., 100., 120., 120., 120.])
        data['open_time_ns'] = np.arange(6) * 3_600_000_000_000
        strategy = PolicyStrategy()
        result = BacktestRunner(engine(), data, policy=ExecutionPolicy(
            phased_execution=True, interval_ns=3_600_000_000_000)).run(strategy)
        self.assertEqual(result['closed_trades'], 1)
        self.assertEqual(strategy.closed.monthly_stop_reason, 'profit')
        self.assertAlmostEqual(strategy.closed.monthly_stop_value, 20.)
        self.assertFalse(strategy.closed.context.account.trade_power)


if __name__ == '__main__':
    unittest.main()
