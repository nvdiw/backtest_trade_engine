"""Causal Pulse features and entry filters; signal formulas preserved."""
from indicators import (contiguous_bars, atr_sma, rolling_extreme, prior_average_ratio,
                        efficiency_ratio, prior_volume_ratio, gap_sma)
import numpy as np
from strategies.pulse.config import side_value

MINUTE_NS = 60_000_000_000

def rolling_features(high,low,close,times_ns,n_long,n_short,interval_ns=MINUTE_NS, wick_long=1.0, wick_short=1.0):
    count = contiguous_bars(times_ns, interval_ns)
    atr = atr_sma(high, low, close, 20)
    upper = rolling_extreme(close + wick_long * (high - close), n_long)
    lower = rolling_extreme(close + wick_short * (low - close), n_short, maximum=False)
    return upper, lower, atr, count >= max(n_long, n_short, 20) + 1

def raw_breakouts(close,upper,lower):
    return bool(close > upper),bool(close < lower)

def atr_expansion(atr, times_ns, interval_ns=MINUTE_NS):
    ratio = prior_average_ratio(atr, 60)
    ratio[contiguous_bars(times_ns, interval_ns) < 81] = np.nan
    return ratio

def quality_features(close, volume, times_ns, trend_long, trend_short, interval_ns=MINUTE_NS):
    count = contiguous_bars(times_ns, interval_ns)
    efficiency = efficiency_ratio(close, 20)
    relative_volume = prior_volume_ratio(volume, 20, zero_value=0.)
    efficiency[count < 21] = relative_volume[count < 21] = np.nan
    result = {'efficiency': efficiency, 'relative_volume': relative_volume}
    for side, period in (('long', trend_long), ('short', trend_short)):
        result[side + '_trend'], result[side + '_trend_previous'] = gap_sma(close, period, times_ns, interval_ns)
    return result

def entry_quality_score(side, i, close, high, low, upper, lower, atr, quality, boundary_override=None):
    """0..100, four equal closed-bar confirmations; a heuristic, not a probability."""
    direction = 1 if side == 'long' else -1
    boundary = upper[i] if side == 'long' else lower[i]
    if boundary_override is not None:
        boundary = boundary_override
    span = high[i] - low[i]
    location = ((close[i] - low[i]) if side == 'long' else (high[i] - close[i])) / span if span > 0 else 0.
    strength = direction * (close[i] - boundary) / atr[i] if atr[i] > 0 else 0.
    components = np.asarray([location, strength, quality['efficiency'][i],
                             quality['relative_volume'][i] / 2.], dtype=float)
    if not np.isfinite(components).all():
        return 0.
    return float(np.clip(components, 0., 1.).sum() * 25.)

def entry_filter_reason(cfg, side, i, close, high, low, upper, lower, atr, quality, opens=None, settings=None, boundary_override=None):
    """Return one explainable rejection, using information available at signal close."""
    setting = settings.__getitem__ if settings is not None else lambda key: side_value(cfg, side, key)
    direction = 1 if side == 'long' else -1
    boundary = upper[i] if side == 'long' else lower[i]
    if boundary_override is not None:
        boundary = boundary_override
    if direction * (close[i] - boundary) <= setting('breakout_buffer_atr') * atr[i]:
        return 'breakout_buffer'
    distance_limit = setting('max_breakout_distance_atr')
    if distance_limit and direction * (close[i] - boundary) > distance_limit * atr[i]:
        return 'breakout_extension_filter'
    span = high[i] - low[i]
    location = (close[i] - low[i] if side == 'long' else high[i] - close[i]) / span if span > 0 else 0.
    if setting('min_close_location') and location < setting('min_close_location'):
        return 'close_location_filter'
    if setting('min_body_ratio'):
        body = direction * (close[i] - opens[i]) / span if opens is not None and span > 0 else 0.
        if body < setting('min_body_ratio'):
            return 'candle_body_filter'
    if setting('trend_ma_bars'):
        trend, previous = quality[side + '_trend'][i], quality[side + '_trend_previous'][i]
        if not np.isfinite(trend + previous) or direction * (close[i] - trend) <= 0 or direction * (trend - previous) < 0:
            return 'trend_filter'
    for key, feature in (('min_efficiency_ratio', 'efficiency'), ('min_volume_ratio', 'relative_volume')):
        if setting(key) and (not np.isfinite(quality[feature][i]) or quality[feature][i] < setting(key)):
            return key
    estimated_cost = close[i] * 2 * (cfg.fee_rate + cfg.slippage_rate)
    reward_ratio = setting('min_reward_cost_ratio')
    if reward_ratio:
        target = setting('take_profit_r')
        projected_reward = target * setting('stop_atr_mult') * atr[i]
        if not target or projected_reward < reward_ratio * estimated_cost:
            return 'reward_cost_filter'
    if atr[i] < setting('min_atr_cost_ratio') * estimated_cost:
        return 'cost_filter'
    if setting('max_signal_range_atr') and high[i] - low[i] > setting('max_signal_range_atr') * atr[i]:
        return 'signal_spike_filter'
    if setting('entry_score_min') and entry_quality_score(side, i, close, high, low, upper, lower, atr, quality, boundary_override) < setting('entry_score_min'):
        return 'entry_score_filter'
    expansion_limit = setting('max_atr_expansion')
    if expansion_limit and (not np.isfinite(quality['atr_expansion'][i]) or quality['atr_expansion'][i] > expansion_limit):
        return 'volatility_expansion_filter'
    return None
