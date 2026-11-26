"""Shared indicator calculations.

Signals use full floating-point precision. Historical rounded calculations are
available only through ``legacy_rounding=True`` for explicit archive replay.
EMA and ATR retain their original SMA seed; display rounding never feeds back
into their recurrences.
"""
import pandas as pd
import numpy as np
from math import isnan
from operator import index as integer_index


def _round_2(value):
    # float64.__round__ dispatches through np.round. Keep its exact elementwise
    # scale/rint/divide arithmetic, scalar type and signed zero without dispatch.
    # Python floats (and other NumPy dtypes) retain their own rounding contract.
    if type(value) is np.float64:
        return np.rint(value * 100.) / 100.
    return round(value, 2)


def _round_6(value):
    if type(value) is np.float64:
        return np.rint(value * 1000000.) / 1000000.
    return round(value, 6)


class Indicator:
    def __init__(self, close_prices, period=None, *, legacy_rounding=False):
        self.close_prices = close_prices
        self.period = period
        self.legacy_rounding = legacy_rounding

    def _period(self, value):
        if self.legacy_rounding:
            return value
        try:
            period = integer_index(value)
        except TypeError as exc:
            raise ValueError('indicator period must be a positive integer') from exc
        if isinstance(value, (bool, np.bool_)) or period < 1:
            raise ValueError('indicator period must be a positive integer')
        return period

    # Calculate Moving Average
    def get_MA(self, period):
        period = self._period(period)
        rolling = pd.Series(self.close_prices, dtype=float).rolling(
            window=period,
            min_periods=period,
        ).mean()
        # rolling.mean() emits floats; scalar NaN checks avoid pandas dispatch.
        return [None if isnan(value) else round(float(value), 2) if self.legacy_rounding
                else float(value) for value in rolling]


    # Calculate Exponential Moving Average
    def get_EMA(self, period):
        period = self._period(period)
        ema_lst = []
        k = 2 / (period + 1)
        ema_prev = None

        for price in self.close_prices:

            if ema_prev is None:
                ema = None
            else:
                ema = (price * k) + (ema_prev * (1 - k))
                if self.legacy_rounding:
                    ema = _round_2(ema)

            ema_lst.append(ema)

            if ema is not None:
                ema_prev = ema

            # مقدار اولیه EMA بعد از پر شدن دوره
            if ema_prev is None and len(ema_lst) == period:
                sma = sum(self.close_prices[:period]) / period
                ema_prev = _round_2(sma) if self.legacy_rounding else sma
                ema_lst[-1] = ema_prev

        return ema_lst


    # calculate: ADX --> Average Directional Index
    def get_ADX(self, high, low, close, period=14):
        period = self._period(period)
        high = np.asarray(high, dtype=float)
        low = np.asarray(low, dtype=float)
        close = np.asarray(close, dtype=float)
        length = len(close)
        if not (len(high) == len(low) == length):
            raise ValueError("high, low, and close must have the same length")
        if length == 0:
            return []

        tr = np.full(length, np.nan, dtype=float)
        plus_dm = np.full(length, np.nan, dtype=float)
        minus_dm = np.full(length, np.nan, dtype=float)
        if length > 1:
            tr[1:] = np.maximum.reduce((
                high[1:] - low[1:],
                np.abs(high[1:] - close[:-1]),
                np.abs(low[1:] - close[:-1]),
            ))
            up_move = high[1:] - high[:-1]
            down_move = low[:-1] - low[1:]
            if self.legacy_rounding:
                up_stronger = up_move > down_move
                down_stronger = down_move > up_move
            else:
                # Equal decimal tick movements can differ by a few binary ULPs
                # after subtraction, especially when PEPE quotes are rescaled.
                # Resolve only that subtraction uncertainty as a tie; never use
                # a fixed price epsilon which would suppress small real ticks.
                scale = np.maximum.reduce((np.abs(high[1:]), np.abs(high[:-1]),
                                           np.abs(low[1:]), np.abs(low[:-1])))
                tolerance = 4 * np.finfo(float).eps * scale
                up_stronger = (up_move - down_move) > tolerance
                down_stronger = (down_move - up_move) > tolerance
            plus_dm[1:] = np.where(up_stronger & (up_move > 0), up_move, 0.0)
            minus_dm[1:] = np.where(down_stronger & (down_move > 0), down_move, 0.0)

        alpha = 1 / period
        tr_smooth = pd.Series(tr).ewm(alpha=alpha, adjust=False).mean()
        plus_smooth = pd.Series(plus_dm).ewm(alpha=alpha, adjust=False).mean()
        minus_smooth = pd.Series(minus_dm).ewm(alpha=alpha, adjust=False).mean()
        plus_di = 100 * plus_smooth / tr_smooth
        minus_di = 100 * minus_smooth / tr_smooth
        denominator = plus_di + minus_di
        if self.legacy_rounding:
            dx = 100 * (plus_di - minus_di).abs() / denominator
        else:
            # A fully flat market has zero directional movement, not NaN trend
            # strength. Keep the initial unavailable bar unavailable.
            dx = (100 * (plus_di - minus_di).abs() / denominator.replace(0, np.nan))
            dx = dx.mask((denominator == 0) | (tr_smooth == 0), 0.)
        return dx.ewm(alpha=alpha, adjust=False).mean().tolist()


    # Calculate ATR (Average True Range) using True Range and Wilder smoothing
    # Returns a list aligned with input candles. Values are None until ATR is fully formed.
    def get_ATR(self, high, low, close, period=14):
        period = self._period(period)
        tr_list = []

        # Build True Range list (first entry None to keep alignment)
        for i in range(len(high)):
            if i == 0:
                tr_list.append(None)
                continue

            tr = max(
                high[i] - low[i],
                abs(high[i] - close[i-1]),
                abs(low[i] - close[i-1])
            )
            tr_list.append(tr)

        # ATR calculation using Wilder's smoothing (seed with simple average)
        atr_list = [None] * len(tr_list)

        # need at least `period` TR values to seed the ATR
        if len(tr_list) <= period:
            return atr_list

        # find first index with full period of TRs (skip initial None at index 0)
        # the first usable TR index is 1, so the seed ATR will be at index `period`
        seed_start = 1
        seed_end = period + seed_start  # exclusive

        seed_trs = [t for t in tr_list[seed_start:seed_end] if t is not None]
        if len(seed_trs) < period:
            return atr_list

        # First ATR value is the simple average of the first `period` TRs
        first_atr = sum(seed_trs) / period
        first_atr_index = seed_end - 1
        atr_list[first_atr_index] = _round_6(first_atr) if self.legacy_rounding else first_atr

        # Wilder smoothing for subsequent ATR values
        prev_atr = first_atr
        for i in range(first_atr_index + 1, len(tr_list)):
            tr = tr_list[i]
            if tr is None:
                atr_list[i] = None
                continue

            atr = (prev_atr * (period - 1) + tr) / period
            if self.legacy_rounding:
                atr = _round_6(atr)
            atr_list[i] = atr
            prev_atr = atr

        return atr_list


    # Calculate ATR Moving Average (for entry filter)
    def get_ATR_MA(self, atr, period=20):
        period = self._period(period)
        atr_ma = []
        last_none = -1
        sliceable = isinstance(atr, (list, tuple, np.ndarray))
        numpy_rounding = all(value is None or type(value) is np.float64 for value in atr)

        for i in range(len(atr)):
            if atr[i] is None:
                last_none = i
                atr_ma.append(None)
                continue

            start = max(0, i - period + 1)
            # A complete window needs no filtering. Keep sum order/scalar types.
            values = atr[start:i + 1] if sliceable else [atr[j] for j in range(start, i + 1)]
            if last_none >= start:
                values = [value for value in values if value is not None]

            if len(values) == 0:
                atr_ma.append(None)
            else:
                mean = sum(values) / len(values)
                atr_ma.append(mean if numpy_rounding or not self.legacy_rounding else round(mean, 6))

        if numpy_rounding and self.legacy_rounding:
            # float64.__round__ uses NumPy rounding. Batch that same elementwise
            # operation, after each unchanged ordered sum; Python floats keep
            # Python's distinct rounding semantics above.
            rounded = np.round(np.asarray(atr_ma, dtype=np.float64), 6)
            return [None if value is None else rounded[i] for i, value in enumerate(atr_ma)]

        return atr_ma


    # Calculate rolling average volume
    def get_volume_avg(self, volumes, period=15):
        period = self._period(period)
        vol_avg = []
        for i in range(len(volumes)):
            start = max(0, i - period + 1)
            window = volumes[start:i + 1]
            vol_avg.append(sum(window) / len(window))

        return vol_avg


    # Calculate Relative Strength Index (RSI - Wilder's Method)
    def get_RSI(self, close_prices: list, period=14):
        """
        Calculate RSI using Wilder's Smoothing method (industry standard)
        
        Parameters:
            period: RSI calculation period (default = 14)
        
        Returns:
            List of RSI values (float or None) with same length as close_prices
            - First 'period' values are None (insufficient data)
            - Then RSI values between 0 and 100
        """
        period = self._period(period)
        rsi_lst = []

        # Check if we have enough data
        if len(close_prices) < period + 1:
            return [None] * len(close_prices)
        
        # Calculate daily price changes
        changes = []
        for i in range(1, len(close_prices)):
            changes.append(close_prices[i] - close_prices[i - 1])
        
        # Initial averages - simple average for first period
        initial_gains = [max(0, c) for c in changes[:period]]
        initial_losses = [max(0, -c) for c in changes[:period]]
        
        avg_gain = sum(initial_gains) / period
        avg_loss = sum(initial_losses) / period
        
        # Calculate initial RSI
        if avg_loss == 0:
            current_rsi = 100 if self.legacy_rounding or avg_gain > 0 else 50
        else:
            current_rsi = 100 - (100 / (1 + (avg_gain / avg_loss)))
        
        # Append None for the initial period (insufficient data)
        for i in range(period):
            rsi_lst.append(None)
        
        rsi_lst.append(_round_2(current_rsi) if self.legacy_rounding else current_rsi)
        
        # Calculate RSI for remaining values using Wilder's smoothing method
        for i in range(period, len(changes)):
            change = changes[i]
            
            gain = max(0, change)
            loss = max(0, -change)
            
            # Wilder's smoothing formula
            avg_gain = ((avg_gain * (period - 1)) + gain) / period
            avg_loss = ((avg_loss * (period - 1)) + loss) / period
            
            if avg_loss == 0:
                rsi = 100 if self.legacy_rounding or avg_gain > 0 else 50
            else:
                rs = avg_gain / avg_loss
                rsi = 100 - (100 / (1 + rs))
            
            rsi_lst.append(_round_2(rsi) if self.legacy_rounding else rsi)
        
        return rsi_lst


def wilder(values, period):
    """Unrounded Wilder smoothing, seeded by the first full simple average."""
    values = pd.Series(values, dtype=float)
    result = pd.Series(np.nan, index=values.index)
    valid = np.flatnonzero(values.notna())
    if len(valid) >= period:
        first = valid[period - 1]
        seeded = values.iloc[first:].copy()
        seeded.iloc[0] = values.iloc[valid[0]:first + 1].mean()
        result.iloc[first:] = seeded.ewm(alpha=1 / period, adjust=False).mean()
    return result


def ema_unrounded(close, period):
    """First-price EMA seed; emit only after period candles, without rounding."""
    return pd.Series(close, dtype=float).ewm(span=period, adjust=False, min_periods=period).mean().to_numpy()


def true_range(high, low, close):
    high, low, close = (np.asarray(values, dtype=float) for values in (high, low, close))
    previous = np.r_[np.nan, close[:-1]]
    return np.maximum.reduce((high - low, np.abs(high - previous), np.abs(low - previous)))


def atr_wilder(high, low, close, period=14):
    return wilder(true_range(high, low, close), period).to_numpy()


def atr_sma(high, low, close, period=20):
    """SMA of true range; this is the historical Pulse ATR method."""
    return pd.Series(true_range(high, low, close)).rolling(period, min_periods=period).mean().to_numpy()


def rsi_wilder(close, period=14):
    delta = pd.Series(close, dtype=float).diff()
    gain, loss = wilder(delta.clip(lower=0), period), wilder(-delta.clip(upper=0), period)
    values = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    return values.mask((loss == 0) & (gain > 0), 100).mask((loss == 0) & (gain == 0), 50).to_numpy()


def adx_wilder(high, low, close, period=14):
    high, low = pd.Series(high, dtype=float), pd.Series(low, dtype=float)
    up, down = high.diff(), -low.diff()
    plus = up.where((up > down) & (up > 0), 0.)
    minus = down.where((down > up) & (down > 0), 0.)
    plus.iloc[0] = minus.iloc[0] = np.nan
    atr = wilder(true_range(high, low, close), period)
    plus_di, minus_di = 100 * wilder(plus, period) / atr, 100 * wilder(minus, period) / atr
    denom = plus_di + minus_di
    dx = (100 * (plus_di - minus_di).abs() / denom.replace(0, np.nan)).mask(denom == 0, 0.)
    return wilder(dx, period).to_numpy()


def bollinger(close, period=20, multiplier=2.):
    series = pd.Series(close, dtype=float)
    middle = series.rolling(period).mean()
    deviation = series.rolling(period).std(ddof=0) * multiplier
    return middle.to_numpy(), (middle + deviation).to_numpy(), (middle - deviation).to_numpy()


def keltner(close, atr, period=20, multiplier=1.5):
    middle = ema_unrounded(close, period)
    return middle, middle + multiplier * atr, middle - multiplier * atr


def squeeze_state(bb_upper, bb_lower, kc_upper, kc_lower):
    upper, lower, ku, kl = map(pd.Series, (bb_upper, bb_lower, kc_upper, kc_lower))
    ready = upper.notna() & ku.notna()
    state = ready & (upper < ku) & (lower > kl)
    duration = state.groupby((~state).cumsum()).cumsum().astype(float).where(ready)
    return state.astype(float).where(ready).to_numpy(), duration.to_numpy()


def rolling_extreme(values, period, *, maximum=True, prior=True):
    series = pd.Series(values, dtype=float)
    if prior:
        series = series.shift()
    rolling = series.rolling(period, min_periods=period)
    return (rolling.max() if maximum else rolling.min()).to_numpy()


def prior_volume_ratio(volume, period=20, *, zero_value=np.nan):
    volume = np.asarray(volume, dtype=float)
    average = pd.Series(volume).shift(1).rolling(period, min_periods=period).mean().to_numpy()
    return np.divide(volume, average, out=np.full(len(volume), zero_value), where=average > 0)


def contiguous_bars(times_ns, interval_ns):
    length = len(times_ns)
    starts = np.maximum.accumulate(np.where(np.r_[True, np.diff(times_ns) != interval_ns], np.arange(length), 0))
    return np.arange(length) - starts + 1


def prior_average_ratio(values, period=60):
    values = np.asarray(values, dtype=float)
    average = pd.Series(values).shift(1).rolling(period, min_periods=period).mean().to_numpy()
    return np.divide(values, average, out=np.full(len(values), np.nan), where=average > 0)


def efficiency_ratio(close, period=20):
    series = pd.Series(close)
    path = series.diff().abs().rolling(period, min_periods=period).sum().to_numpy()
    displacement = series.diff(period).abs().to_numpy()
    return np.divide(displacement, path, out=np.zeros(len(close)), where=path > 0)


def gap_sma(close, period, times_ns, interval_ns):
    count = contiguous_bars(times_ns, interval_ns)
    average = (pd.Series(close).rolling(period, min_periods=period).mean().to_numpy(copy=True)
               if period else np.full(len(close), np.nan))
    previous = np.r_[np.nan, average[:-1]]
    average[count < period + 1] = np.nan
    previous[count < period + 1] = np.nan
    return average, previous


def segmented_ema(close, period, times_ns, interval_ns):
    segments = np.cumsum(np.r_[True, np.diff(times_ns) != interval_ns])
    series = pd.Series(close)
    return series.groupby(segments, sort=False).transform(
        lambda part: part.ewm(span=period, adjust=False, min_periods=period).mean()).to_numpy()


def stochastic_oscillator(high, low, close, period=14, smooth_k=3, smooth_d=3):
    """Slow stochastic K/D, full rolling windows, flat range neutral at 50.

    K = SMA(100 * (close - lowest(low, n)) / range(n), smooth_k).
    D = SMA(K, smooth_d). Inputs must be one contiguous OHLC segment.
    """
    if any(type(p) is not int or p < 1 for p in (period, smooth_k, smooth_d)):
        raise ValueError('Stochastic periods must be positive integers')
    high, low, close = (np.asarray(v, dtype=float) for v in (high, low, close))
    if not (high.ndim == low.ndim == close.ndim == 1 and len(high) == len(low) == len(close)):
        raise ValueError('Stochastic needs aligned one-dimensional OHLC')
    upper = pd.Series(high).rolling(period, min_periods=period).max()
    lower = pd.Series(low).rolling(period, min_periods=period).min()
    width = upper-lower
    raw = (100*(pd.Series(close)-lower)/width.replace(0, np.nan)).mask(width == 0, 50.)
    k = raw.rolling(smooth_k, min_periods=smooth_k).mean()
    d = k.rolling(smooth_d, min_periods=smooth_d).mean()
    return k.to_numpy(), d.to_numpy()


def choppiness_index(high, low, close, period=14):
    """100*log10(sum(TR,n)/(highest(high,n)-lowest(low,n)))/log10(n).

    First segment TR is high-low. A fully flat window is assigned 100;
    incomplete windows remain NaN. No future values or smoothing seeds.
    """
    if type(period) is not int or period < 2:
        raise ValueError('Choppiness period must be an integer >=2')
    high, low, close = (np.asarray(v, dtype=float) for v in (high, low, close))
    if not (high.ndim == low.ndim == close.ndim == 1 and len(high) == len(low) == len(close)):
        raise ValueError('Choppiness needs aligned one-dimensional OHLC')
    if not len(close):
        return np.array([], dtype=float)
    tr = true_range(high, low, close)
    tr[0] = high[0]-low[0]
    path = pd.Series(tr).rolling(period, min_periods=period).sum()
    width = (pd.Series(high).rolling(period, min_periods=period).max()
             - pd.Series(low).rolling(period, min_periods=period).min())
    ratio = path/width.replace(0, np.nan)
    return (100*np.log10(ratio)/np.log10(period)).mask((path == 0) & (width == 0), 100.).to_numpy()
