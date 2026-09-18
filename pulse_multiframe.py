"""Closed higher-timeframe breakouts mapped to their last execution candle.

Only complete UTC-aligned buckets participate. EMA restarts after missing
signal candles; no incomplete bucket or future execution candle is consulted.
"""
import numpy as np
import pandas as pd
from pulse_features import rolling_features
from pulse_strategy_config import side_value

MINUTE_NS = 60_000_000_000


def signal_features(prices, ns, execution_ns, cfg):
    signal_ns = cfg.signal_timeframe_minutes * MINUTE_NS
    if execution_ns < MINUTE_NS or signal_ns <= execution_ns or signal_ns % execution_ns:
        raise ValueError('Signal timeframe must be a whole multiple of execution timeframe, strictly larger; execution must be >= 1 minute')
    ratio = signal_ns // execution_ns
    opens, high, low, close = prices
    buckets = ns // signal_ns
    starts = np.r_[0, np.flatnonzero(np.diff(buckets)) + 1]
    stops = np.r_[starts[1:], len(ns)]
    good = ((stops-starts == ratio) & (ns[starts] % signal_ns == 0)
            & (ns[stops-1] + execution_ns == (buckets[starts]+1)*signal_ns))
    # Caller validates monotonic spacing in whole execution intervals; counts
    # and endpoints therefore prove there is no missing candle in a bucket.
    first, last = starts[good], stops[good]-1
    count = len(ns)
    empty = np.full(count, np.nan)
    ready_out = np.zeros(count, dtype=bool)
    quality = {key: empty for key in ('efficiency','relative_volume','atr_expansion',
               'long_trend','short_trend','long_trend_previous','short_trend_previous')}
    if not len(first):
        return empty, empty, empty, ready_out, quality
    aggregate_high = np.maximum.reduceat(high, starts)[good]
    aggregate_low = np.minimum.reduceat(low, starts)[good]
    aggregate_close = close[last]
    aggregate_ns = ns[first]
    upper, lower, atr, ready = rolling_features(aggregate_high, aggregate_low, aggregate_close,
        aggregate_ns, side_value(cfg,'long','breakout_lookback_bars'),
        side_value(cfg,'short','breakout_lookback_bars'), signal_ns)
    segments = np.cumsum(np.r_[True, np.diff(aggregate_ns) != signal_ns])
    series = pd.Series(aggregate_close)
    trend = series.groupby(segments, sort=False).transform(
        lambda part: part.ewm(span=cfg.signal_ema_period, adjust=False,
                              min_periods=cfg.signal_ema_period).mean()).to_numpy()
    previous = np.r_[np.nan, trend[:-1]]
    previous[np.r_[True, np.diff(aggregate_ns) != signal_ns]] = np.nan
    ready &= np.isfinite(trend) & np.isfinite(previous)
    ready_out[last] = ready
    def align(values):
        output = np.full(count, np.nan)
        output[last] = values
        return output
    quality['long_trend'] = quality['short_trend'] = align(trend)
    quality['long_trend_previous'] = quality['short_trend_previous'] = align(previous)
    return align(upper), align(lower), align(atr), ready_out, quality
