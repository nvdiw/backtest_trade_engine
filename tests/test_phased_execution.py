"""The new clock/risk capability is generic and requires no Pulse imports."""
import unittest
import numpy as np
from backtest_runner import BacktestRunner, ExecutionPolicy
from strategy_contract import StrategyDecision, RiskOrder
from tests.test_backtest_runner import engine, market


class PhasedStrategy:
    def on_start(self, features):
        self.pending = False
        self.fills = []
        self.exits = []

    def on_open(self, context):
        if self.pending:
            self.pending = False
            receipt = yield StrategyDecision('open', side='long', leverage=5, allocation=.2,
                reason='generic', risk=RiskOrder(2., .01, 2., target_multiple=2))
            self.fills.append(receipt)
        elif context.index == 3 and context.positions:
            receipt = yield StrategyDecision('close', position_id=context.positions[0].trade_id,
                                             reason='queued_exit')
            self.fills.append(receipt)

    def on_candle(self, context):
        if context.index == 0:
            self.pending = True
        if context.index == 1 and context.positions:
            return StrategyDecision('update_stop', position_id=context.positions[0].trade_id,
                                    stop_price=100., reason='raised_stop')

    def on_protective_exit(self, context, receipt):
        self.exits.append(receipt)

    def on_finish(self):
        return {}


class PhasedExecutionTests(unittest.TestCase):
    def run_strategy(self, low=(100, 99.5, 101, 80, 103, 104), opening=None):
        data = market(opening or (100., 101., 102., 103., 104., 105.))
        data['open_time_ns'] = np.arange(6) * 60_000_000_000
        data['low_prices'] = low
        strategy = PhasedStrategy()
        execution = engine()
        runner = BacktestRunner(execution, data, policy=ExecutionPolicy(
            phased_execution=True, exit_on_data_gap=True, interval_ns=60_000_000_000))
        result = runner.run(strategy)
        return strategy, result

    def test_closed_signal_next_open_and_pending_close_before_intrabar_stop(self):
        strategy, result = self.run_strategy()
        self.assertEqual(strategy.fills[0].position.entry_index, 1)
        self.assertEqual(strategy.fills[0].position.entry_price, 101)
        # Bar 1 touched 99.5, but its new stop at 100 only applies to bar 2.
        self.assertEqual(len(strategy.exits), 0)
        self.assertEqual(strategy.fills[-1].result['close_price'], 103)
        self.assertEqual(result['closed_trades'], 1)
        self.assertNotIn('profits_lst', strategy.fills[-1].result)

    def test_gap_liquidation_precedes_gap_stop_and_pending_close(self):
        strategy, result = self.run_strategy(opening=(100., 101., 102., 70., 104., 105.))
        self.assertEqual(result['liquidations'], 1)
        self.assertEqual(strategy.exits[0].event['reason'], 'liquidation_exit')
        self.assertEqual(strategy.exits[0].event['execution_phase'], 'open')

    def test_intrabar_stop_precedes_liquidation(self):
        strategy, result = self.run_strategy(low=(100, 70, 101, 102, 103, 104))
        self.assertEqual(result['liquidations'], 0)
        self.assertEqual(strategy.exits[0].event['reason'], 'stop_exit')
        self.assertEqual(strategy.exits[0].event['reference'], 99.)
