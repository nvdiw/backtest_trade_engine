import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from strategies.daily_channel.config import CANDLES_PER_DAY, build_strategy_config
from strategies.daily_channel.features import daily_features
from strategies.daily_channel.strategy import run


INTERVAL = pd.Timedelta(minutes=15)
TUNE = {'entry_days': 2, 'exit_days': 1, 'atr_period': 2, 'stop_atr_mult': 5.}


def bars(count=5 * CANDLES_PER_DAY):
    timestamps = pd.date_range('2025-01-01', periods=count, freq=INTERVAL)
    close = np.full(count, 100.)
    close[3 * CANDLES_PER_DAY - 1:4 * CANDLES_PER_DAY - 1] = 105.
    close[4 * CANDLES_PER_DAY - 1:] = 98.
    opening = np.r_[close[0], close[:-1]]
    return pd.DataFrame({
        'Open time': timestamps, 'Close time': timestamps + INTERVAL - pd.Timedelta(milliseconds=1),
        'Open': opening, 'High': np.maximum(opening, close) + 1,
        'Low': np.minimum(opening, close) - 1, 'Close': close, 'Volume': 1.,
    })


def features(frame, offset=0):
    market = {
        **{f'history_{name.lower()}_prices': frame[name].to_numpy()
           for name in ('Open', 'High', 'Low', 'Close', 'Volume')},
        'history_open_time_ns': frame['Open time'].to_numpy(dtype='datetime64[ns]').astype('int64'),
        'warmup_offset': offset,
    }
    return daily_features(market, build_strategy_config(TUNE), INTERVAL.value)


class DailyChannelTests(unittest.TestCase):
    def test_channels_exclude_signal_day_and_only_publish_on_completed_days(self):
        frame = bars()
        whole = features(frame)
        signal = 3 * CANDLES_PER_DAY - 1
        self.assertFalse(whole['daily_close'][signal - 1])
        self.assertTrue(whole['daily_close'][signal])
        self.assertTrue(np.isnan(whole['range_upper'][signal - 1]))
        self.assertEqual(whole['range_upper'][signal], 101.)
        for cutoff in (signal, signal + 1, signal + 35):
            prefix = features(frame.iloc[:cutoff])
            for key, values in whole.items():
                np.testing.assert_allclose(prefix[key], values[:cutoff], equal_nan=True, err_msg=key)
        for key, values in features(frame, offset=signal).items():
            np.testing.assert_allclose(values, whole[key][signal:], equal_nan=True, err_msg=key)

    def test_missing_candle_discards_the_day_and_restarts_lookback(self):
        day = CANDLES_PER_DAY
        frame = bars(7 * day).drop(3 * day + 12)
        output = features(frame)
        np.testing.assert_array_equal(np.flatnonzero(output['daily_close']),
                                      [day - 1, 2 * day - 1, 3 * day - 1, 5 * day - 2, 6 * day - 2, 7 * day - 2])
        self.assertTrue(np.isnan(output['range_upper'][3 * day + 12:7 * day - 2]).all())
        self.assertTrue(np.isfinite(output['range_upper'][-1]))

    def test_public_backtest_fills_signals_at_next_open_and_cancels_on_gap(self):
        frame = bars()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            frame.to_csv(path, index=False)
            result = run({**TUNE, 'optimize': True}, 0, len(frame), data_file=path, trace=True)
            end_signal = 3 * CANDLES_PER_DAY - 1
            exit_signal = 4 * CANDLES_PER_DAY - 1
            entry, exit_trade = result['events']
            self.assertEqual((entry['kind'], entry['signal']['bar'], entry['bar']),
                             ('open', end_signal, end_signal + 1))
            self.assertAlmostEqual(entry['price'], 105 * 1.0002)
            self.assertEqual((exit_trade['reason'], exit_trade['signal']['bar'], exit_trade['bar']),
                             ('daily_channel_exit', exit_signal, exit_signal + 1))
            self.assertAlmostEqual(exit_trade['price'], 98 * .9998)
            self.assertEqual(result['closed_trades'], 1)

            gap_path = Path(directory) / 'gap.csv'
            frame.drop(end_signal + 1).to_csv(gap_path, index=False)
            gap = run({**TUNE, 'optimize': True}, 0, len(frame) - 1, data_file=gap_path, trace=True)
            self.assertEqual(gap['diagnostics']['long_signals'], 1)
            self.assertEqual(gap['events'], [])
