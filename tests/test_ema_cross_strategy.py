"""Tutorial acceptance: timing, causal features, adapter, and both intervals."""
import csv
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
import numpy as np

import ema_cross_strategy as plugin
from strategy_adapter import resolve_strategy


def write_market(path, minutes=1, tail=0):
    prices = [100.] * 60 + list(np.linspace(100, 120, 35)) + list(np.linspace(120, 80, 50))
    prices += [80. + tail] * 20
    origin = datetime(2025, 1, 1)
    with path.open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['Open time', 'Close time', 'Open', 'High', 'Low', 'Close', 'Volume'])
        for i, price in enumerate(prices):
            start = origin + timedelta(minutes=i * minutes)
            writer.writerow([start, start + timedelta(minutes=minutes, milliseconds=-1),
                             price + .1, price + 1, price - 1, price, 10])


class EmaCrossTests(unittest.TestCase):
    def test_crossover_next_open_and_engine_settlement(self):
        with tempfile.TemporaryDirectory() as directory:
            for minutes in (1, 15):
                path = Path(directory) / f'candles_{minutes}m.csv'
                write_market(path, minutes)
                fee = .001
                config = plugin.build_strategy_config({'fee_rate': fee, 'liquidation_fee_rate': 0})
                job = plugin.prepare_backtest(config, data_file=path, timeframe=f'{minutes}m',
                                             optimize=True, trace=True)
                fills = []
                original = job.runner.engine.execute_decision
                def observe(decision, index, market):
                    result, position = original(decision, index, market)
                    if decision.action != 'hold':
                        fills.append((decision.action, index, result, position))
                    return result, position
                job.runner.engine.execute_decision = observe
                result = job.run(plugin.create_strategy(config))
                self.assertEqual([f[0] for f in fills], ['open', 'close'])
                entry, exit_ = fills
                market = job.runner.market
                entry_price = market['open_prices'][entry[1] + 1]
                exit_price = market['open_prices'][exit_[1] + 1]
                self.assertEqual(entry[3].entry_index, entry[1] + 1)
                self.assertEqual(entry[3].entry_price, entry_price)
                self.assertEqual(exit_[2]['close_price'], exit_price)
                quantity = 100 / entry_price
                expected = 1000 + quantity * (exit_price - entry_price) - quantity * (entry_price + exit_price) * fee
                self.assertAlmostEqual(result['final_balance'], expected, places=5)
                self.assertEqual(result['closed_trades'], 1)

    def test_future_prices_do_not_change_past_features(self):
        with tempfile.TemporaryDirectory() as directory:
            jobs = []
            for tail in (0, 500):
                path = Path(directory) / f'candles_{tail}.csv'
                write_market(path, tail=tail)
                jobs.append(plugin.prepare_backtest(plugin.build_strategy_config(),
                    data_file=path, timeframe='1m', optimize=True))
            for key in ('fast', 'slow'):
                np.testing.assert_equal(jobs[0].features[key][:145], jobs[1].features[key][:145])

    def test_adapter_and_validation(self):
        adapter = resolve_strategy('ema_cross_strategy:ema_cross_strategy')
        self.assertEqual(adapter.default_values()['fast_period'], 14)
        self.assertEqual(len(adapter.discovered_profiles()['focused']['slow_period']), 3)
        for params in ({'fast_period': True}, {'fast_period': 50, 'slow_period': 14},
                       {'allocation': 2}, {'fee_rate': float('nan')}, {'unknown': 1}):
            self.assertFalse(adapter.validate_candidate(params))


if __name__ == '__main__':
    unittest.main()
