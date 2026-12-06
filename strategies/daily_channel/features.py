"""Build UTC daily indicators from complete 15-minute candles."""
import numpy as np

from indicators import atr_wilder, rolling_extreme
from strategies._shared.features import validated_history
from strategies.daily_channel.config import CANDLES_PER_DAY


def daily_features(market, config, interval_ns):
    arrays, ns = validated_history(market, interval_ns)
    day_ns = CANDLES_PER_DAY * interval_ns
    day = ns // day_ns
    starts = np.r_[0, np.flatnonzero(np.diff(day)) + 1]
    stops = np.r_[starts[1:], len(ns)]
    complete = ((stops - starts == CANDLES_PER_DAY) & (ns[starts] % day_ns == 0)
                & ((ns[stops - 1] + interval_ns) % day_ns == 0))
    last = stops[complete] - 1
    day_close = np.zeros(len(ns), dtype=bool)
    day_close[last] = True

    high = np.maximum.reduceat(arrays['high'], starts)[complete]
    low = np.minimum.reduceat(arrays['low'], starts)[complete]
    close = arrays['close'][last]
    features = {key: np.full(len(ns), np.nan) for key in ('atr', 'range_upper', 'range_lower')}
    features['daily_close'] = day_close
    offset = market['warmup_offset']
    if last.size:
        # The input is strictly increasing on the execution grid. The count
        # and endpoints above prove a complete day. A missing day resets ATR
        # and both channels; no rolling window bridges that day.
        boundaries = np.r_[0, np.flatnonzero(np.diff(day[last]) != 1) + 1, len(last)]
        for start, end in zip(boundaries[:-1], boundaries[1:]):
            span = slice(start, end)
            bars = last[span]
            features['atr'][bars] = atr_wilder(high[span], low[span], close[span], config.atr_period)
            features['range_upper'][bars] = rolling_extreme(high[span], config.entry_days)
            features['range_lower'][bars] = rolling_extreme(low[span], config.exit_days, maximum=False)

        # Between daily closes expose only the last known values. Clear them
        # after a gap or a closed day whose indicators are still warming up.
        indices = np.arange(len(ns))
        last_close = np.maximum.accumulate(np.where(day_close, indices, -1))
        gaps = np.r_[True, np.diff(ns) != interval_ns]
        last_gap = np.maximum.accumulate(np.where(gaps, indices, 0))
        known = last_close >= last_gap
        for name in ('atr', 'range_upper', 'range_lower'):
            features[name][known] = features[name][last_close[known]]

    return {name: values[offset:] for name, values in features.items()}
