import unittest
import struct
from collections import deque
from pathlib import Path

import numpy as np
import pandas as pd

from indicators import Indicator


def reference_atr_ma(atr, period):
    output = []
    for i in range(len(atr)):
        if atr[i] is None:
            output.append(None)
            continue
        values = []
        for j in range(max(0, i-period+1), i+1):
            if atr[j] is not None:
                values.append(atr[j])
        output.append(round(sum(values)/len(values),6) if values else None)
    return output


def legacy_adx(high, low, close, period):
    frame = pd.DataFrame({"high": high, "low": low, "close": close})
    previous_close = frame["close"].shift(1)
    previous_high = frame["high"].shift(1)
    previous_low = frame["low"].shift(1)
    true_range = [None]
    plus_dm = [None]
    minus_dm = [None]
    for index in range(1, len(frame)):
        true_range.append(max(
            frame["high"].iloc[index] - frame["low"].iloc[index],
            abs(frame["high"].iloc[index] - previous_close.iloc[index]),
            abs(frame["low"].iloc[index] - previous_close.iloc[index]),
        ))
        up_move = frame["high"].iloc[index] - previous_high.iloc[index]
        down_move = previous_low.iloc[index] - frame["low"].iloc[index]
        plus_dm.append(up_move if up_move > down_move and up_move > 0 else 0)
        minus_dm.append(down_move if down_move > up_move and down_move > 0 else 0)

    tr_smooth = pd.Series(true_range).ewm(alpha=1 / period, adjust=False).mean()
    plus_smooth = pd.Series(plus_dm).ewm(alpha=1 / period, adjust=False).mean()
    minus_smooth = pd.Series(minus_dm).ewm(alpha=1 / period, adjust=False).mean()
    plus_di = 100 * plus_smooth / tr_smooth
    minus_di = 100 * minus_smooth / tr_smooth
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
    return dx.ewm(alpha=1 / period, adjust=False).mean().tolist()


class VectorizedIndicatorTests(unittest.TestCase):
    def assert_atr_exact(self, atr, period):
        actual = Indicator([], legacy_rounding=True).get_ATR_MA(atr,period)
        expected = reference_atr_ma(atr,period)
        self.assertEqual(len(actual),len(expected))
        for left,right in zip(actual,expected):
            self.assertIs(type(left),type(right))
            if right is None:
                self.assertIsNone(left)
            else:
                self.assertEqual(struct.pack('d',left),struct.pack('d',right))

    def test_atr_ma_exact_order_types_warmup_and_nan(self):
        rng=np.random.default_rng(71)
        inputs=[[],[None]*20,[None,1.,None,2.,-0.,None],
                [None,np.nan,1.,np.inf,-np.inf,0.,-0.],
                [1.e16,1.,-1.e16,1.]*25,
                list(rng.normal(100,50,2000)),rng.normal(100,50,2000),
                np.array([None,1.,None,np.float64(2.)],dtype=object)]
        inputs.extend([deque([None,1.,None,2.]),
                       pd.Series([None,1.,None,2.],dtype=object),
                       pd.Series([1.,2.,3.],index=[2,1,0]),
                       rng.normal(10,3,200).astype(np.float32),
                       [None,*np.array([0xfff8abcd12345678,0x7ff8abcd12345678],
                                       dtype=np.uint64).view(np.float64)],
                       [np.float64(v) for v in (0.,-0.,1.0000005,1.0000015,
                                               9999999.125,-9999999.125,1.e200,-1.e200)],
                       [float(1.e16),np.float64(1.),float(-1.e16),np.float64(1.)]])
        for atr in inputs:
            for period in (-1,0,1,2,14,50,2001):
                with self.subTest(period=period,length=len(atr)):
                    self.assert_atr_exact(atr,period)

    def test_atr_ma_full_btc_market_array_exact(self):
        path=Path('data_candle/btc_15m_data_2018_to_2026.csv')
        if not path.exists():
            self.skipTest('local representative BTC dataset unavailable')
        frame=pd.read_csv(path,usecols=['High','Low','Close'])
        atr=Indicator([], legacy_rounding=True).get_ATR(frame.High.to_numpy(),frame.Low.to_numpy(),
                                frame.Close.to_numpy(),period=14)
        for period in (1,7,14,21,35,100):
            with self.subTest(period=period,rows=len(atr)):
                self.assert_atr_exact(atr,period)

    def test_atr_ma_float64_rounding_exact_across_raw_bit_patterns(self):
        rng=np.random.default_rng(714)
        atr=rng.integers(0,np.iinfo(np.uint64).max,size=16384,dtype=np.uint64).view(np.float64)
        with np.errstate(all='ignore'):
            for period in (1,7,21):
                with self.subTest(period=period):
                    self.assert_atr_exact(atr,period)

    def test_moving_average_scalar_conversion_exact_parity(self):
        rng=np.random.default_rng(42)
        inputs=[[],[None,1,2,3],rng.normal(100,50,4000),
                [np.nan,np.inf,-np.inf,1.,0.,-0.,1.125,1.135],
                np.array([1.005,1.015,9999999.125,-9999999.125]*50)]
        for prices in inputs:
            for period in (1,2,7,50,4010):
                with self.subTest(length=len(prices),period=period):
                    rolling=pd.Series(prices,dtype=float).rolling(period,min_periods=period).mean()
                    expected=[None if pd.isna(v) else round(float(v),2) for v in rolling]
                    self.assertEqual(Indicator(prices, legacy_rounding=True).get_MA(period),expected)

    def test_moving_average_alignment_and_values(self):
        result = Indicator([1, 2, 3, 4, 5]).get_MA(3)
        self.assertEqual(result, [None, None, 2.0, 3.0, 4.0])

    def test_vectorized_adx_matches_previous_algorithm(self):
        high = np.array([10, 12, 11, 14, 15, 14, 17, 18], dtype=float)
        low = np.array([8, 9, 9.5, 10, 12, 11, 13, 15], dtype=float)
        close = np.array([9, 11, 10, 13, 13.5, 12, 16, 16.5], dtype=float)
        expected = legacy_adx(high, low, close, period=3)
        actual = Indicator(close).get_ADX(high, low, close, period=3)
        np.testing.assert_allclose(actual, expected, equal_nan=True)


if __name__ == "__main__":
    unittest.main()
