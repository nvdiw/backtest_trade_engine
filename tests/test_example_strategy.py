"""Reference plugin acceptance: hand-calculated long/short settlement."""
import ast
import csv
from dataclasses import asdict, FrozenInstanceError
from datetime import datetime, timedelta
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import example_strategy as plugin
from backtest_execution import BacktestExecution
from backtest_runner import BacktestRunner
from strategy_adapter import resolve_strategy
from strategy_contract import PositionSnapshot, StrategyContext, StrategyDecision
from trade_engine import Position


def fixture():
    # Signal closes differ from next opens: catches accidental same-candle fills.
    prices = [100.] * 20
    prices[6:9] = [100.] * 3
    prices[9:13] = [110.] * 4
    prices[13:16] = [100.] * 3
    prices[16:] = [90.] * 4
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

    def test_four_decisions_and_independent_financial_results(self):
        for fee in (0., .001):
            with self.subTest(fee=fee):
                engine = self.execution(fee)
                runner = BacktestRunner(engine, fixture(), trace=True)
                events = []
                original = engine.execute_decision

                def observe(decision, index, market):
                    result, position = original(decision, index, market)
                    if decision.action != 'hold':
                        events.append((index, decision, result, position, tuple(engine.positions)))
                    return result, position

                with patch.object(engine, 'execute_decision', side_effect=observe), \
                        patch.object(engine.csv_logger, 'log_trade') as journal:
                    result = runner.run(plugin.ExampleStrategy(plugin.build_strategy_config()))
                self.assertEqual([call.args[-1] for call in journal.call_args_list],
                                 ['example_close_long', 'example_close_short'])
                self.assertEqual([call.args[3] for call in journal.call_args_list],
                                 [fixture()['open_times'][9], fixture()['open_times'][16]])
                self.assertEqual([(i, d.action, d.side) for i, d, *_ in events],
                    [(5, 'open', 'long'), (8, 'close', 'long'),
                     (12, 'open', 'short'), (15, 'close', 'short')])
                self.assertEqual([d.action for _, _, d in runner.trace[:5]], ['hold'] * 5)
                self.assertEqual(sum(d.action == 'hold' for _, _, d in runner.trace), 15)
                self.assertEqual([len(e[4]) for e in events], [1, 0, 1, 0])
                self.assertTrue(all(isinstance(events[i][4][0], Position) for i in (0, 2)))
                self.assertTrue(all(events[i][4][0].closed for i in (0, 2)))
                self.assertEqual([events[i][3].entry_index for i in (0, 2)], [6, 13])
                self.assertEqual([events[i][2]['close_price'] for i in (1, 3)], [110., 90.])
                self.assertEqual([e[1].reason for e in events],
                    ['example_open_long', 'example_close_long',
                     'example_open_short', 'example_close_short'])
                self.assertEqual([events[i][3].reason for i in (0, 2)],
                                 ['example_open_long', 'example_open_short'])
                # Engine caps sizing at tactical capital (1000): each margin is
                # 100 even after a gain. Quantity = margin * leverage / entry.
                long_fee = 210 * fee
                after_long = 1000 + 10 - long_fee
                short_margin = 100
                short_quantity = short_margin / 100
                short_gross = short_quantity * 10
                short_fee = short_quantity * 190 * fee
                for i, margin, quantity, gross, fees in (
                        (0, 100, 1, 10, long_fee),
                        (2, short_margin, short_quantity, short_gross, short_fee)):
                    self.assertAlmostEqual(events[i][3].margin, margin)
                    self.assertAlmostEqual(events[i][3].position_size, quantity)
                    self.assertAlmostEqual(events[i+1][2]['pnl'], gross)
                    self.assertAlmostEqual(events[i+1][2]['total_fee'], fees)
                    self.assertAlmostEqual(events[i+1][2]['profit'], gross - fees)
                self.assertAlmostEqual(result['final_balance'], after_long + short_gross - short_fee)
                self.assertEqual(result['closed_trades'], 2)
                self.assertEqual((result['long_trades'], result['short_trades']), (1, 1))
                self.assertEqual(result['open_positions'], 0)
                self.assertEqual(engine.positions, [])

    def test_position_aware_guards_and_read_only_observations(self):
        engine = self.execution()
        strategy = plugin.ExampleStrategy(plugin.build_strategy_config())
        position = PositionSnapshot('existing', 'long', 100, 0, 100, 100, 1, 1, 'external', 't')
        for index, positions in ((8, ()), (15, ()), (5, (position,)),
                                 (12, (position,)), (15, (position,))):
            context = StrategyContext(index, 't', engine.account_snapshot, positions)
            self.assertEqual(next(strategy.on_candle(context)).action, 'hold')
        with self.assertRaises(FrozenInstanceError):
            position.margin = 0
        with self.assertRaises(FrozenInstanceError):
            engine.account_snapshot.balance = 0
        self.assertEqual(engine.account.balance, 1000)

    def test_custom_schedule_and_terminal_candle_do_not_force_fills(self):
        config = plugin.build_strategy_config(dict(open_long_candle=1, close_long_candle=3,
            open_short_candle=5, close_short_candle=19, allocation=.2, leverage=2))
        engine = self.execution()
        runner = BacktestRunner(engine, fixture(), trace=True)
        result = runner.run(plugin.create_strategy(config))
        self.assertEqual([i for i, _, d in runner.trace if d.action != 'hold'], [1, 3, 5])
        self.assertEqual(result['open_positions'], 1)

    def test_config_rejects_invalid_or_obsolete_settings(self):
        for params in ({'fast_period': 12}, {'open_long_candle': -1},
                       {'close_long_candle': 5}, {'open_short_candle': 2.5},
                       {'allocation': 0}, {'leverage': .5}, {'leverage': float('nan')},
                       {'fee_rate': -1}, {'balance': float('inf')}, {'optimize': 'false'}):
            with self.subTest(params=params):
                self.assertFalse(plugin.is_valid_candidate(params))
        self.assertEqual(plugin.required_indicator_warmup(plugin.build_strategy_config()), 0)

    def test_strategy_has_no_accounting_or_market_dependencies(self):
        tree = ast.parse(Path(plugin.__file__).read_text(encoding='utf-8'))
        prohibited = {'pandas', 'trade_engine', 'financial_accounting', 'indicators'}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, prohibited)
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                self.assertEqual(node.attr, 'config')
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'StrategyDecision':
                self.assertLessEqual({kw.arg for kw in node.keywords},
                    {'side', 'reason', 'allocation', 'leverage', 'position_id'})

    def test_adapter_build_create_run_and_real_optimizer_export_roundtrip(self):
        from optimize import _write_staged_ranking
        adapter = resolve_strategy('example_strategy:example_strategy')
        params = dict(allocation=.2, leverage=2., open_long_candle=2, close_long_candle=4,
                      open_short_candle=7, close_short_candle=10)
        self.assertEqual(adapter.parameter_domains, {'allocation': [.1, .2], 'leverage': [1., 2.]})
        adapter.validate_profile(adapter.parameter_domains, profile_name='full')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / 'candles.csv'
            write_fixture(data)
            _write_staged_ranking(root, [dict(candidate_id='example', robust_score=1,
                cycle=1, block=1, phase='risk', effective_params=params,
                stage_metrics={'final': {'score': 1}})], 1)
            loaded = adapter.load_tune(root / 'best_params.json')
            self.assertTrue(adapter.validate_candidate(loaded))
            strategy = adapter.create(adapter.build_config(loaded))
            self.assertEqual(asdict(strategy.config), asdict(adapter.build_config(params)))
            with patch.object(plugin, 'DATA_FILE', data):
                generic = adapter.evaluate(tune=params, start=0, end=20)
                direct = plugin.example_strategy({**params, 'optimize': True}, 0, 20)
            self.assertEqual(generic, direct)
            self.assertEqual(generic['closed_trades'], 2)


if __name__ == '__main__':
    unittest.main()
