"""Compute the same closed-candle votes for live replay, charts and Smart."""
import numpy as np

from indicators import atr_wilder, ema_unrounded, prior_volume_ratio, rolling_extreme
from strategies._shared.features import validated_history

VOLUME_PERIOD = 96
ACTIVE_VOLUME = 1.25
MIN_ATR_FRACTION = .001

ENTRY_VOTES = {
    'trend_price': 'قیمت هم‌جهت با روند کند',
    'trend_ema': 'هم‌جهتی دو EMA',
    'active_volume': 'حجم حداقل ۱٫۲۵ برابر میانگین قبلی',
    'strong_candle': 'بسته‌شدن کندل قوی در جهت ورود',
}
EXIT_VOTES = {
    'momentum_loss': 'عبور قیمت از EMA سریع خلاف جهت موقعیت',
    'channel_loss': 'شکست کانال کوتاه خلاف جهت موقعیت',
    'opposing_volume': 'کندل قوی مخالف همراه با افزایش حجم',
}


def score_segment(opening, high, low, close, volume, config):
    atr = atr_wilder(high, low, close, config.atr_period)
    fast = ema_unrounded(close, config.fast_ema_period)
    slow = ema_unrounded(close, config.slow_ema_period)
    ratio = prior_volume_ratio(volume, VOLUME_PERIOD)
    width = high - low
    location = np.divide(close - low, width, out=np.full(len(close), .5), where=width > 0)
    active = ratio >= ACTIVE_VOLUME
    exit_lookback = max(8, config.breakout_lookback // 3)
    values = dict(atr=atr, fast_ema=fast, slow_ema=slow, volume_ratio=ratio,
        range_upper=rolling_extreme(high, config.breakout_lookback),
        range_lower=rolling_extreme(low, config.breakout_lookback, maximum=False),
        exit_upper=rolling_extreme(high, exit_lookback),
        exit_lower=rolling_extreme(low, exit_lookback, maximum=False))
    enter_ready = np.isfinite(slow) & np.isfinite(fast) & np.isfinite(ratio) & (atr / close >= MIN_ATR_FRACTION)
    for side, sign in (('long', 1), ('short', -1)):
        favorable = (sign * (close - opening) > 0) & (sign * (location - .5) >= .15)
        opposing = (sign * (close - opening) < 0) & (sign * (location - .5) < -.20)
        entries = (sign * (close - slow) > 0, sign * (fast - slow) > 0, active, favorable)
        exit_level = values['exit_lower' if side == 'long' else 'exit_upper']
        exits = (sign * (close - fast) < 0, sign * (close - exit_level) < 0, opposing & active)
        values.update({f'{side}_{key}': votes for key, votes in zip(ENTRY_VOTES, entries)})
        values.update({f'{side}_{key}': votes for key, votes in zip(EXIT_VOTES, exits)})
        values[f'entry_score_{side}'] = np.where(enter_ready, np.sum(entries, axis=0), np.nan)
        values[f'exit_score_{side}'] = np.where(np.isfinite(exit_level), np.sum(exits, axis=0), np.nan)
    return values


def prepare_scores(market, config, interval_ns):
    arrays, opened = validated_history(market, interval_ns)
    boundaries = np.r_[0, np.flatnonzero(np.diff(opened) != interval_ns) + 1, len(opened)]
    features = {}
    for start, end in zip(boundaries[:-1], boundaries[1:]):
        window = slice(start, end)
        values = score_segment(*(arrays[key][window] for key in ('open', 'high', 'low', 'close', 'volume')), config)
        for key, values_in_segment in values.items():
            if key not in features:
                features[key] = np.empty(len(opened), dtype=values_in_segment.dtype)
            features[key][window] = values_in_segment
    offset = market['warmup_offset']
    return {key: values[offset:] for key, values in features.items()}
