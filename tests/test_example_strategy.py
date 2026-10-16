"""Small reference plugin exercised through real execution and exports."""
import csv
from dataclasses import asdict, FrozenInstanceError
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import example_strategy as plugin
from backtest_execution import BacktestExecution
from backtest_runner import BacktestRunner
from strategy_adapter import resolve_strategy
from strategy_contract import PositionSnapshot, StrategyContext


def fixture():
    prices = [100.] * 9 + [110.] * 11
    times = [datetime(2026, 1, 1) + timedelta(minutes=i) for i in range(20)]
    return dict(open_prices=prices, close_prices=[p + .25 for p in prices],
        high_prices=[p + 1 for p in prices], low_prices=[p - 1 for p in prices],
        open_times=[str(t) for t in times],
        close_times=[str(t + timedelta(seconds=59, milliseconds=999)) for t in times])


def write_fixture(path):
    data = fixture()
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['Open time', 'Close time', 'Open', 'High', 'Low', 'Close', 'Volume'])
        writer.writerows(zip(data['open_times'], data['close_times'], data['open_prices'],
            data['high_prices'], data['low_prices'], data['close_prices'], [10] * 20))


class ExampleStrategyTests(unittest.TestCase):
    def execution(self, fee=.001):
        engine = BacktestExecution(first_balance=1000, fee_rate=fee,
            slippage_rate=0, funding_rate_per_8h=0, optimize=True, verbose=False)
        engine.start_account(1000)
        return engine

    def test_open_close_next_open_settlement_and_csv(self):
        for fee in (0., .001):
            engine = self.execution(fee)
            runner = BacktestRunner(engine, fixture(), trace=True)
            with patch.object(engine.csv_logger, 'log_trade') as journal:
                result = runner.run(plugin.create_strategy(plugin.build_strategy_config()))
            self.assertEqual([(i, d.action) for i, _, d in runner.trace if d.action != 'hold'],
                             [(5, 'open'), (8, 'close')])
            self.assertEqual(journal.call_args.args[-1], 'example_close_long')
            self.assertEqual(journal.call_args.args[3], fixture()['open_times'][9])
            self.assertAlmostEqual(result['final_balance'], 1010 - 210 * fee)
            self.assertEqual(result['closed_trades'], 1)
            self.assertEqual((result['long_trades'], result['short_trades']), (1, 0))
            self.assertEqual(engine.positions, [])
            self.assertEqual(result['objective_policy'], 'monthly-targets-v6')
            self.assertIn('objective_score', result)
            self.assertIn('monthly_reliability_score', result)

    def test_positions_are_read_only_and_guard_entry(self):
        engine = self.execution()
        strategy = plugin.create_strategy(plugin.build_strategy_config())
        position = PositionSnapshot('existing', 'long', 100, 0, 100, 100, 1, 1, 'external', 't')
        self.assertEqual(strategy.on_candle(StrategyContext(5, 't', engine.account_snapshot,
                                                          (position,))).action, 'hold')
        self.assertEqual(strategy.on_candle(StrategyContext(8, 't', engine.account_snapshot,
                                                          ())).action, 'hold')
        with self.assertRaises(FrozenInstanceError):
            position.margin = 0
        with self.assertRaises(FrozenInstanceError):
            engine.account_snapshot.balance = 0

    def test_period_and_terminal_candle(self):
        runner = BacktestRunner(self.execution(), {k: v[:9] for k, v in fixture().items()}, trace=True)
        result = runner.run(plugin.create_strategy(plugin.build_strategy_config({'period': 3})))
        self.assertEqual([d.action for _, _, d in runner.trace if d.action != 'hold'], ['open'])
        self.assertEqual(result['open_positions'], 1)
        for period in (2, 4, 5):
            runner = BacktestRunner(self.execution(), fixture(), trace=True)
            runner.run(plugin.create_strategy(plugin.build_strategy_config({'period': period})))
            self.assertEqual([i for i, _, d in runner.trace if d.action == 'close'], [5 + period])

    def test_minimal_config_and_hooks(self):
        for params in ({'period': -1}, {'period': True}, {'period': 3.5}, {'unknown': 1}):
            with self.assertRaises((TypeError, ValueError)):
                plugin.build_strategy_config(params)
        for hook in ('STAGED_PHASES', 'optimizer_scope_search', 'optimizer_inherited_parameter',
                     'maximum_optimizer_warmup', 'load_strategy_tune', 'canonicalize_candidate'):
            self.assertFalse(hasattr(plugin, hook), hook)

    def test_adapter_export_roundtrip_matches_public_run(self):
        from optimize import _write_staged_ranking
        adapter = resolve_strategy('example')
        params = {'period': 3}
        self.assertEqual(adapter.parameter_domains, {'period': [2, 3, 4, 5]})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / 'candles.csv'
            write_fixture(data)
            _write_staged_ranking(root, [dict(candidate_id='example', robust_score=1,
                cycle=1, block=1, phase='fixture', effective_params=params,
                stage_metrics={'final': {'score': 1}})], 1)
            loaded = adapter.load_tune(root / 'best_params.json')
            self.assertEqual(asdict(adapter.build_config(loaded)), asdict(adapter.build_config(params)))
            with patch.object(plugin, 'DATA_FILE', data):
                generic = adapter.evaluate(tune=params, start=0, end=20)
                direct = plugin.run({**params, 'optimize': True}, 0, 20)
            self.assertEqual(generic, direct)
            self.assertEqual(generic['closed_trades'], 1)
