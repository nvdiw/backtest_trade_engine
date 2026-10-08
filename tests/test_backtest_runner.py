import ast
import json
import sys
import tempfile
import types
import unittest
from dataclasses import FrozenInstanceError, asdict
from pathlib import Path
from unittest.mock import patch

from backtest_execution import BacktestExecution
from backtest_runner import BacktestJob, BacktestRunner
from strategy_adapter import resolve_strategy
from strategy_contract import StrategyDecision, HOLD, read_only
from trade_engine import TradeEngine


def market(prices=(100., 101., 102., 103., 104., 105.)):
    times = [f'2025-01-01 0{i}:00:00' for i in range(len(prices))]
    return dict(open_prices=prices, close_prices=prices, high_prices=prices,
                low_prices=prices, open_times=times, close_times=times)


def engine():
    result = BacktestExecution(first_balance=1000, fee_rate=0, slippage_rate=0,
        funding_rate_per_8h=0, optimize=True, verbose=False)
    result.start_account(1000)
    return result


class TinyStrategy:
    """Only test logic: open on candle 0, close on candle 3."""
    def __init__(self, config=None):
        self.config = config or {}
        self.receipts = []

    def on_start(self, features):
        pass

    def on_candle(self, context):
        if context.index == 0:
            receipt = yield StrategyDecision('open', side=self.config.get('side', 'long'),
                reason='test', allocation=.1, leverage=2)
            self.receipts.append(receipt)
        if context.index == 3:
            receipt = yield StrategyDecision('close', position_id=context.positions[0].trade_id,
                reason='test_close')
            self.receipts.append(receipt)

    def on_finish(self):
        return {}


class BacktestRunnerTests(unittest.TestCase):
    def test_next_open_prices_and_positions_use_execution_candle(self):
        execution = engine()
        strategy = TinyStrategy()
        result = BacktestRunner(execution, market()).run(strategy)
        opened, closed = strategy.receipts
        self.assertEqual(opened.position.entry_index, 1)
        self.assertEqual(opened.position.entry_price, 101)
        self.assertEqual(opened.position.open_time_value, '2025-01-01 01:00:00')
        self.assertEqual(closed.result['close_price'], 104)
        self.assertEqual(result['closed_trades'], 1)
        self.assertAlmostEqual(result['final_balance'], 1000 + 200 / 101 * 3, places=5)
        self.assertEqual(execution.positions, [])

    def test_snapshot_and_receipt_cannot_mutate_financial_state(self):
        execution, strategy = engine(), TinyStrategy()
        BacktestRunner(execution, market()).run(strategy)
        receipt = strategy.receipts[0]
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            receipt.context.account.balance = 0
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            receipt.position.margin = 0
        with self.assertRaises(TypeError):
            receipt.result['balance'] = 0
        value = read_only({'profits': [1., 2.]})
        with self.assertRaises(TypeError):
            value['profits'][0] = 0
        self.assertEqual(receipt.context.account.balance, 900)

    def test_scale_receipt_updates_context_before_next_decision(self):
        class Scale(TinyStrategy):
            def on_candle(self, context):
                if context.index == 0:
                    first = yield StrategyDecision('open', side='long', allocation=.1, leverage=1)
                    assert len(first.context.positions) == 1
                    second = yield StrategyDecision('scale', side='long', allocation=.1, leverage=1)
                    assert len(second.context.positions) == 2
        execution = engine()
        result = BacktestRunner(execution, market()).run(Scale())
        self.assertEqual(len(execution.positions), 2)
        self.assertEqual(result['closed_trades'], 0)
        self.assertEqual(execution.account.balance, 800)

    def test_final_candle_does_not_manufacture_next_open_or_close(self):
        class Final(TinyStrategy):
            def on_candle(self, context):
                if context.index == 0:
                    yield StrategyDecision('open', side='long', allocation=.1)
                if context.index == 5:
                    raise AssertionError('no next open exists')
        execution = engine()
        result = BacktestRunner(execution, market()).run(Final())
        self.assertEqual(result['closed_trades'], 0)
        self.assertEqual(len(execution.positions), 1)
        self.assertGreater(result['final_balance'], 1000)

    def test_trace_is_optional_and_deterministic(self):
        def run(enabled):
            runner = BacktestRunner(engine(), market(), trace=enabled)
            result = runner.run(TinyStrategy())
            return runner.trace, result
        self.assertIsNone(run(False)[0])
        first, result = run(True)
        self.assertEqual((first, result), run(True))
        self.assertEqual([entry[2].action for entry in first], ['open', 'close'])

    def test_single_and_iterable_decisions_use_same_execution_path(self):
        class Single(TinyStrategy):
            def on_candle(self, context):
                if context.index == 0:
                    return StrategyDecision('open', side='long', allocation=.1)
                if context.index == 3:
                    return [StrategyDecision('close', position_id=context.positions[0].trade_id)]
                return [HOLD]
        result = BacktestRunner(engine(), market()).run(Single())
        self.assertEqual(result['closed_trades'], 1)
        self.assertGreater(result['total_profit'], 0)

    def test_hard_stop_uses_existing_protective_ordering_both_sides(self):
        for side in ('long', 'short'):
            class Protected(TinyStrategy):
                def on_candle(self, context):
                    if context.index == 0:
                        receipt = yield StrategyDecision('open', side=side, allocation=.1, leverage=10)
                        yield StrategyDecision('update_stop', position_id=receipt.position.trade_id,
                                               stop_price=95 if side == 'long' else 105)
            for gap, expected in ((False, 95 if side == 'long' else 105), (True, 94 if side == 'long' else 106)):
                data = market([100.] * 6)
                data['low_prices'] = [100., 100., 89., 100., 100., 100.] if side == 'long' else [100.] * 6
                data['high_prices'] = [100., 100., 111., 100., 100., 100.] if side == 'short' else [100.] * 6
                if gap:
                    data['open_prices'][2] = expected
                execution = engine()
                result = BacktestRunner(execution, data).run(Protected())
                self.assertEqual(result['liquidations'], 0)
                self.assertEqual(result['closed_trades'], 1)
                self.assertAlmostEqual(result['final_balance'], 1000 - abs(expected - 100) * 10)

    def test_invalid_stop_leaves_account_unchanged(self):
        execution, data = engine(), market()
        _, position = execution.execute_decision(StrategyDecision('open', side='long', leverage=10), 0, data)
        before = asdict(execution.account)
        with self.assertRaises(ValueError):
            execution.execute_decision(StrategyDecision('update_stop', position_id=position.trade_id,
                                                       stop_price=1), 0, data)
        self.assertEqual(asdict(execution.account), before)

    def test_invalid_initial_stop_and_scale_are_rejected_before_mutation(self):
        execution, data = engine(), market()
        for decision in (StrategyDecision('open', side='long', leverage=10, stop_price=1),
                         StrategyDecision('scale', side='short')):
            with self.assertRaises(ValueError):
                execution.execute_decision(decision, 0, data)
            self.assertEqual(execution.account.balance, 1000)
            self.assertEqual(execution.positions, [])

    def test_protective_close_preserves_other_tranche_equity(self):
        class TwoTranches(TinyStrategy):
            def on_candle(self, context):
                if context.index == 0:
                    yield StrategyDecision('open', side='long', allocation=.1, stop_price=95)
                    yield StrategyDecision('scale', side='long', allocation=.1)
        data = market([100.] * 6)
        data['low_prices'] = [100., 100., 95., 100., 100., 100.]
        execution = engine()
        result = BacktestRunner(execution, data).run(TwoTranches())
        self.assertEqual(result['final_balance'], 995)
        self.assertEqual(result['closed_trades'], 1)
        self.assertEqual(result['maximum_drawdown'], -1)
        self.assertEqual(len(execution.positions), 1)

    def test_session_timestamp_cache_preserves_shared_funding_boundaries(self):
        execution = engine()
        execution.funding_rate_per_8h = .001
        reference = TradeEngine(optimize=True, verbose=False, funding_rate_per_8h=.001)
        for start, end in (
            ('2026-01-01', '2026-01-01 08:00:00'),
            ('2026-01-01', '2026-01-01 08:00:00.000000001'),
            ('2026-01-01T03:30:00+03:30', '2026-01-01T08:00:00Z'),
            ('invalid', '2026-01-01'), ('NaT', '2026-01-01'),
        ):
            self.assertEqual(execution._funding_cost(1000, start, end),
                             reference._funding_cost(1000, start, end))
        self.assertEqual(execution._funding_timestamp.cache_info().maxsize, 4096)
        self.assertGreater(execution._funding_timestamp.cache_info().hits, 0)

    def test_market_clock_is_reused_and_no_array_parser_enters_candle_loop(self):
        data = market()
        execution = engine()
        execution.funding_rate_per_8h = .001
        BacktestRunner(execution, data)
        with patch('backtest_execution.pd.to_datetime', side_effect=AssertionError('repeated clock parsing')):
            other = engine()
            other.funding_rate_per_8h = .001
            runner = BacktestRunner(other, data)
            result = runner.run(TinyStrategy())
        self.assertEqual(result['closed_trades'], 1)
        self.assertGreater(result['total_fees'], 0)

    def test_test_only_plugin_runs_through_generic_optimizer_adapter(self):
        module = types.ModuleType('tiny_contract_plugin')
        module.param_grid = {'side': ['long', 'short']}
        module.build_strategy_config = lambda params: dict(params)
        module.create_strategy = TinyStrategy
        module.prepare_backtest = lambda config, **options: BacktestJob(BacktestRunner(engine(), market()))
        # Callable retained for existing CLI identifiers. Adapter uses hooks.
        module.run = lambda **kwargs: self.fail('legacy callable should not execute')
        with patch.dict(sys.modules, {module.__name__: module}):
            adapter = resolve_strategy('tiny_contract_plugin:run')
            self.assertEqual(adapter.parameter_domains, module.param_grid)
            result = adapter.evaluate(tune={'side': 'short'}, start=0, end=6)
            self.assertEqual(result['short_trades'], 1)
            self.assertLess(result['total_profit'], 0)

    def test_strategy_has_no_canonical_account_mutation_or_engine_calls(self):
        tree = ast.parse(Path(resolve_strategy('ma').module.__file__).read_text(encoding='utf-8'))
        prohibited = {'balance', 'balance_without_fee', 'margin', 'save_money', 'realized_pnl', 'fees', 'equity'}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                self.assertNotIn(node.attr, prohibited)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                self.assertNotIn(node.func.attr, {'open_long', 'open_short', 'close_long', 'close_short',
                    'transfer_savings', 'finalize_backtest', 'apply_result'})

    def test_decision_rejects_invalid_actions_and_detaches_metadata(self):
        for options in ({'action': 'unknown'}, {'action': 'open', 'side': 'other'}, {'action': 'close'}):
            with self.assertRaises(ValueError):
                StrategyDecision(**options)
        metadata = {'label': 'first'}
        decision = StrategyDecision('hold', metadata=metadata)
        metadata['label'] = 'changed'
        self.assertEqual(decision.metadata['label'], 'first')
        self.assertEqual(HOLD.action, 'hold')
