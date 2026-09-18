import unittest

import numpy as np

from pulse_features import quality_features


class PulseFeatureBufferTests(unittest.TestCase):
    def test_trend_masks_warmup_and_gaps_without_changing_prices(self):
        close = np.arange(100, dtype=float) + 100
        original = close.copy()
        times = np.arange(100, dtype=np.int64) * 60_000_000_000
        times[50:] += 60_000_000_000
        for periods in ((3, 5), (0, 5), (3, 0)):
            with self.subTest(periods=periods):
                result = quality_features(close, np.ones(100), times, *periods)
                for side, period in zip(('long', 'short'), periods):
                    trend = result[side + '_trend']
                    previous = result[side + '_trend_previous']
                    if period == 0:
                        self.assertTrue(np.isnan(trend).all())
                        self.assertTrue(np.isnan(previous).all())
                        continue
                    self.assertTrue(np.isnan(trend[:period]).all())
                    self.assertTrue(np.isnan(previous[:period]).all())
                    self.assertTrue(np.isnan(trend[50:50 + period]).all())
                    self.assertTrue(np.isnan(previous[50:50 + period]).all())
                    for index in (period, 49, 50 + period, 99):
                        self.assertAlmostEqual(trend[index], close[index-period+1:index+1].mean())
                        self.assertAlmostEqual(previous[index], close[index-period:index].mean())
                np.testing.assert_array_equal(close, original)
