import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from market_data import MarketDataSource, clear_market_data_cache


class MarketDataTimestampUnitTests(unittest.TestCase):
    def test_csv_precision_preserves_nanosecond_execution_clock(self):
        for precision in ('s', 'us', 'ns'):
            with self.subTest(precision=precision), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'candles.csv'
                opens = np.array(['2025-01-01T00:00:00', '2025-01-01T00:01:00',
                                  '2025-01-01T00:02:00'], dtype='datetime64[ns]')
                closes = opens + np.timedelta64(59999, 'ms')
                pd.DataFrame({
                    'Open time': np.datetime_as_string(opens, unit=precision),
                    'Close time': np.datetime_as_string(closes, unit='us' if precision == 's' else precision),
                    'Open': 100., 'High': 102., 'Low': 99., 'Close': 101., 'Volume': 1.,
                }).to_csv(path, index=False)
                try:
                    data = MarketDataSource(path, '1m').load(1, 3, warmup_candles=1)
                    np.testing.assert_array_equal(data['open_time_ns'], opens[1:].astype('int64'))
                    np.testing.assert_array_equal(data['history_open_time_ns'], opens.astype('int64'))
                    self.assertEqual(data['open_times'][0], '2025-01-01 00:01:00.000000')
                    self.assertEqual(data['close_times'][0], '2025-01-01 00:02:00.000000')
                    frame = pd.read_csv(path)
                    frame.loc[1, 'Close time'] = '2025-01-01 00:02:00.000000'
                    frame.to_csv(path, index=False)
                    clear_market_data_cache()
                    with self.assertRaisesRegex(ValueError, 'Close time'):
                        MarketDataSource(path, '1m').load(0, 3)
                finally:
                    clear_market_data_cache()
