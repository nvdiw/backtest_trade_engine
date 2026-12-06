"""A new candle-file revision or runtime source must never hit stale OHLCV."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from market_data import MarketDataSource, clear_market_data_cache
from trade_engine import TradeEngine


class MarketCacheInvalidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(TradeEngine.load_market_data.cache_clear)
        self.addCleanup(clear_market_data_cache)
        self.path = Path(self.temp.name) / 'candles.csv'
        self.other = Path(self.temp.name) / 'other.csv'
        times = pd.date_range('2025-01-01', periods=12, freq='15min')
        self.frame = pd.DataFrame({
            'Open time': times,
            'Close time': times + pd.Timedelta(minutes=15) - pd.Timedelta(milliseconds=1),
            'Open': [100.] * 12, 'High': [101.] * 12, 'Low': [99.] * 12,
            'Close': [100.] * 12, 'Volume': [1.] * 12})
        self.frame.to_csv(self.path, index=False)
        other = self.frame.copy()
        for column in ('Open', 'High', 'Low', 'Close'):
            other[column] += 100
        other.to_csv(self.other, index=False)
        self.environment = patch.dict('os.environ', {'BTE_DATA_FILE': '', 'BTE_TIMEFRAME': ''})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        TradeEngine.load_market_data.cache_clear()
        clear_market_data_cache()
        self.source = MarketDataSource(self.path, '15m')

    def rewrite(self, frame):
        previous = self.path.stat().st_mtime_ns
        frame.to_csv(self.path, index=False)
        # Guarantee a revision even on filesystems with coarse timestamp updates.
        os.utime(self.path, ns=(previous + 1_000_000_000, previous + 1_000_000_000))

    def load(self):
        return TradeEngine.load_market_data(0, 8, data_file=self.path, timeframe='15m')

    def test_unchanged_source_reuses_market_window(self):
        self.assertIs(self.load(), self.load())

    def test_invalid_price_or_volume_in_warmup_is_rejected(self):
        for column, value in (('Close', float('nan')), ('Low', 102.), ('Volume', -1.)):
            with self.subTest(column=column):
                frame = self.frame.copy()
                frame.loc[0, column] = value
                self.rewrite(frame)
                with self.assertRaisesRegex(ValueError, 'OHLC'):
                    self.source.load(1, 8, warmup_candles=1)

    def test_different_explicit_sources_never_share_market_windows(self):
        first = self.load()
        second = TradeEngine.load_market_data(0, 8, data_file=self.other, timeframe='15m')
        self.assertEqual(first['close_prices'][0], 100.)
        self.assertEqual(second['close_prices'][0], 200.)
        self.assertEqual(Path(second['data_file']), self.other.resolve())

    def test_rewriting_prices_refreshes_direct_and_engine_windows(self):
        first = self.load()
        frame = self.frame.copy()
        for column in ('Open', 'High', 'Low', 'Close'):
            frame[column] += 40
        self.rewrite(frame)
        direct = self.source.load(0, 8)
        engine = self.load()
        self.assertEqual(direct['close_prices'][0], 140.)
        self.assertEqual(engine['close_prices'][0], 140.)
        self.assertEqual(first['close_prices'][0], 100.)

    def test_appending_candles_refreshes_coverage_and_date_bounds(self):
        self.assertEqual(len(self.source.open_times()), 12)
        added = self.frame.iloc[-1:].copy()
        added['Open time'] += pd.Timedelta(minutes=15)
        added['Close time'] += pd.Timedelta(minutes=15)
        self.rewrite(pd.concat([self.frame, added], ignore_index=True))
        self.assertEqual(len(self.source.open_times()), 13)
        self.assertEqual(self.source.resolve_index('2025-01-01 03:15:00'), 13)
        self.assertEqual(self.source.load(12, 13)['close_prices'].tolist(), [100.])

    def test_replacing_timestamps_refreshes_index_and_timeframe_inference(self):
        auto = MarketDataSource(self.path)
        self.assertEqual(auto.interval(), pd.Timedelta(minutes=15))
        self.assertEqual(auto.resolve_index('2025-01-01'), 0)
        frame = self.frame.copy()
        frame['Open time'] = pd.date_range('2024-12-31', periods=12, freq='30min')
        frame['Close time'] = frame['Open time'] + pd.Timedelta(minutes=30) - pd.Timedelta(milliseconds=1)
        self.rewrite(frame)
        self.assertEqual(auto.interval(), pd.Timedelta(minutes=30))
        self.assertEqual(auto.resolve_index('2025-01-01'), 12)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.source.load(0, 8)

    def test_runtime_file_override_is_resolved_before_cache_lookup(self):
        self.assertEqual(self.load()['close_prices'][0], 100.)
        with patch.dict('os.environ', {'BTE_DATA_FILE': str(self.other)}):
            selected = self.load()
        self.assertEqual(Path(selected['data_file']), self.other.resolve())
        self.assertEqual(selected['close_prices'][0], 200.)
        self.assertEqual(self.load()['close_prices'][0], 100.)

    def test_runtime_timeframe_override_cannot_skip_validation_on_cache_hit(self):
        self.load()
        with patch.dict('os.environ', {'BTE_TIMEFRAME': '1m'}):
            with self.assertRaisesRegex(ValueError, 'does not match'):
                self.load()


if __name__ == '__main__':
    unittest.main()
