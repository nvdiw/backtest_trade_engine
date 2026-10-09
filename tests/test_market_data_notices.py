"""Candle timing notices stay readable and do not interrupt worker progress."""
import contextlib
from concurrent.futures import ProcessPoolExecutor
import io
import multiprocessing
from pathlib import Path
import tempfile
import unittest
import warnings

import pandas as pd

from market_data import MarketDataSource, clear_market_data_cache


def load_in_worker(path):
    output = io.StringIO()
    with contextlib.redirect_stdout(output), warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        source = MarketDataSource(path, '15m')
        source.report_data_notices()
        result = source.load(0, 4)
        warnings.warn('unrelated worker warning', UserWarning)
    return output.getvalue(), [str(w.message) for w in caught], result['close_times']


class MarketDataNoticeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(clear_market_data_cache)
        clear_market_data_cache()
        self.path = Path(self.temp.name) / 'candles.csv'
        times = pd.date_range('2025-01-01', periods=4, freq='15min')
        self.frame = pd.DataFrame({'Open time': times,
            'Close time': times + pd.Timedelta(minutes=15) - pd.Timedelta(milliseconds=1),
            'Open': [100.] * 4, 'High': [101.] * 4, 'Low': [99.] * 4,
            'Close': [100.] * 4, 'Volume': [1.] * 4})
        self.frame.loc[0, 'Close time'] = times[0] + pd.Timedelta(seconds=14.838)
        self.frame.to_csv(self.path, index=False)
        self.source = MarketDataSource(self.path, '15m')

    def test_one_parent_notice_across_preflight_and_multiple_windows(self):
        original_csv = self.path.read_bytes()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            self.source.report_data_notices()
            self.source.report_data_notices()
            self.source.load(0, 2)
            self.source.load(0, 4)
        text = output.getvalue()
        self.assertEqual(text.count('Market data:'), 1)
        self.assertIn('1 nonstandard candle close timestamps in candles.csv', text)
        self.assertIn('full 15m candles', text)
        self.assertNotIn(str(self.path.parent), text)
        self.assertEqual(caught, [])
        self.assertEqual(self.path.read_bytes(), original_csv)

    def test_trend_pullback_results_unchanged_for_early_historical_close(self):
        from tests.test_research_strategies import candles
        from backtest_execution import BacktestExecution
        from strategy_adapter import resolve_strategy
        frame = candles(700)
        frame.to_csv(self.path, index=False)
        clear_market_data_cache()
        BacktestExecution.load_market_data.cache_clear()
        self.addCleanup(BacktestExecution.load_market_data.cache_clear)
        function = resolve_strategy('trend_pullback').function
        baseline = function({'optimize': True}, 300, 700, data_file=self.path, timeframe='15m')
        frame.loc[10, 'Close time'] = frame.loc[10, 'Open time'] + pd.Timedelta(seconds=14.838)
        frame.to_csv(self.path, index=False)
        clear_market_data_cache()
        BacktestExecution.load_market_data.cache_clear()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            actual = function({'optimize': True}, 300, 700, data_file=self.path, timeframe='15m')
        self.assertEqual(output.getvalue().count('Market data:'), 1)
        for key in ('total_profit', 'closed_trades', 'maximum_drawdown', 'liquidations'):
            self.assertEqual(actual[key], baseline[key], key)

    def test_spawned_workers_stay_quiet_but_keep_unrelated_warnings(self):
        with ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context('spawn')) as pool:
            results = list(pool.map(load_in_worker, [str(self.path)] * 2))
        for output, warnings_seen, close_times in results:
            self.assertEqual(output, '')
            self.assertEqual(warnings_seen, ['unrelated worker warning'])
            self.assertEqual(close_times[0], '2025-01-01 00:15:00.000000')

    def test_cache_reset_reports_updated_source_and_standard_data_is_quiet(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.source.report_data_notices()
        self.frame.loc[1, 'Close time'] = self.frame.loc[1, 'Open time'] + pd.Timedelta(seconds=1)
        self.frame.to_csv(self.path, index=False)
        clear_market_data_cache()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.source.report_data_notices()
        self.assertIn('2 nonstandard candle close timestamps', output.getvalue())
        self.frame['Close time'] = self.frame['Open time'] + pd.Timedelta(minutes=15) - pd.Timedelta(milliseconds=1)
        self.frame.to_csv(self.path, index=False)
        clear_market_data_cache()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.source.report_data_notices()
            self.source.load(0, 4)
        self.assertEqual(output.getvalue(), '')

    def test_invalid_close_time_still_fails_after_notice_preflight(self):
        self.frame.loc[0, 'Close time'] = self.frame.loc[0, 'Open time']
        self.frame.to_csv(self.path, index=False)
        clear_market_data_cache()
        self.source.report_data_notices()
        with self.assertRaisesRegex(ValueError, 'Close time.*CSV row 2'):
            self.source.load(0, 4)


if __name__ == '__main__':
    unittest.main()
