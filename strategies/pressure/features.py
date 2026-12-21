"""Causal ATR, compression, range and base-asset taker-volume features."""
from threading import local

import numpy as np
import pandas as pd

from indicators import atr_wilder, ema_unrounded, rolling_extreme
from strategies._shared.directional import SIDES


VALID_VOLUME, ZERO_VOLUME, INVALID_VOLUME, INVALID_TAKER_VOLUME = range(4)
VOLUME_REASONS = {
    ZERO_VOLUME: 'zero_volume',
    INVALID_VOLUME: 'invalid_base_volume',
    INVALID_TAKER_VOLUME: 'missing_or_invalid_taker_buy_base_volume',
}


def nearest_confirmed_level(market, index, entry, direction, lookback, pivot, interval_ns):
    """Find the nearest pivot ahead of an entry using strictly earlier candles."""
    end = market['warmup_offset'] + index
    start = max(0, end - lookback - pivot)
    if end - start < 2 * pivot + 1:
        return None, None
    times = market['history_open_time_ns'][start:end]
    gaps = np.flatnonzero(np.diff(times) != interval_ns)
    if len(gaps):
        start += int(gaps[-1]) + 1
    if end - start < 2 * pivot + 1:
        return None, None
    prices = market['history_high_prices' if direction == 1 else 'history_low_prices']
    windows = np.lib.stride_tricks.sliding_window_view(direction * prices[start:end], 2 * pivot + 1)
    center = windows[:, pivot]
    # A plateau counts once, at the first qualifying center.
    confirmed = ((center > windows[:, :pivot].max(axis=1)) &
                 (center >= windows[:, pivot + 1:].max(axis=1)))
    ahead = np.flatnonzero(confirmed & (center >= direction * entry))
    if not len(ahead):
        return None, None
    chosen = int(ahead[center[ahead].argmin()])
    pivot_index = start + chosen + pivot
    return float(prices[pivot_index]), str(market['history_open_times'][pivot_index])


def consecutive_bars(mask):
    bars = np.arange(1, len(mask) + 1)
    last_reset = np.maximum.accumulate(np.where(mask, 0, bars))
    return bars - last_reset


def price_features(high, low, close, rules, confirm_bars, adaptive):
    atr = atr_wilder(high, low, close, rules.atr_period)
    normalized = pd.Series(atr / close)
    prior_atr = normalized.shift(1).to_numpy()
    # For signal t the observation is t-1, and its reference ends at t-2.
    threshold = normalized.rolling(rules.compression_window).quantile(
        rules.compression_percentile / 100).shift(2).to_numpy()
    observed = np.isfinite(prior_atr) & np.isfinite(threshold)
    ready = consecutive_bars(observed) >= confirm_bars
    # Every closed candle in the streak must pass its own earlier threshold.
    streak = consecutive_bars(observed & (prior_atr <= threshold))
    # The breakout compares its close to a range made entirely of prior candles.
    upper = rolling_extreme(high, rules.range_bars, prior=True)
    lower = rolling_extreme(low, rules.range_bars, maximum=False, prior=True)
    values = dict(atr=atr, prior_normalized_atr=prior_atr, compression_threshold=threshold,
                  compression_streak=np.where(ready, streak, np.nan), range_upper=upper, range_lower=lower)
    if adaptive:
        closed = pd.Series(close)
        previous_close = closed.shift(1).to_numpy()
        reference_atr = threshold * previous_close
        width_atr = np.divide(upper - lower, reference_atr, out=np.full(len(close), np.nan), where=reference_atr > 0)
        # Compare net movement with the entire close-to-close path inside the prior box.
        # Both endpoints and every step exclude the breakout candle.
        efficiency = np.zeros(len(close))
        if rules.range_bars > 1:
            movement = closed.diff().abs().rolling(rules.range_bars - 1).sum().shift(1).to_numpy()
            displacement = (closed.shift(1) - closed.shift(rules.range_bars)).abs().to_numpy()
            efficiency = np.divide(displacement, movement, out=np.zeros(len(close)), where=movement > 0)
        values.update(previous_atr=prior_atr * previous_close, box_width_atr=width_atr,
                      box_efficiency=np.where(np.isfinite(upper), efficiency, np.nan))
    return values


_worker = local()


def _price_cache(high, low, close):
    """Keep up to two price transforms per worker for one contiguous input."""
    data = tuple((v.dtype.str, v.shape, v.tobytes()) for v in (high, low, close))
    if getattr(_worker, 'data', None) != data:
        _worker.data, _worker.prices = data, {}
    return _worker.prices


def prior_breakout_failures(close, level, direction, bars):
    """After one hour, did the close lose the original edge? Exclude bar t."""
    edge = pd.Series(level)
    prices = pd.Series(close)
    attempts = (direction * (prices - edge) > 0).shift(5, fill_value=False)
    failed = attempts & (direction * (prices.shift(1) - edge.shift(5)) <= 0)
    count = attempts.rolling(bars).sum().to_numpy()
    losses = failed.rolling(bars).sum().to_numpy()
    # Thin history cannot veto a breakout. Wait for four mature observations.
    return np.divide(losses, count, out=np.full(len(close), np.nan), where=count >= 4)


def pressure_segment(high, low, close, volume, taker_buy, config):
    buy_share, volume_status = taker_volume_features(volume, taker_buy)
    features = dict(taker_buy_share=buy_share, volume_status=volume_status)
    shared_price_features = {}
    trend_averages = {}
    prior_efficiency = {}
    adaptive = config.execution_model == 'adaptive'
    cache = _price_cache(high, low, close) if config.optimize else None
    refinements = {side: config.refinements(side) for side in SIDES} if adaptive else {}
    if config.volume_filter and any(getattr(config, f'enable_{side}') and rules.entry_score_threshold
            and rules.entry_weight_relative_volume for side, rules in refinements.items()):
        features['relative_volume'] = relative_volume(volume, config.entry_relative_volume_bars)
    for side in SIDES:
        rules = config.rules(side)
        confirm_bars = rules.compression_confirm_bars
        key = (rules.atr_period, rules.compression_window, rules.compression_percentile, rules.range_bars, confirm_bars)
        if key not in shared_price_features:
            cache_key = (adaptive, *key)
            if cache is not None and cache_key in cache:
                shared_price_features[key] = cache[cache_key]
            else:
                values = price_features(high, low, close, rules, confirm_bars, adaptive)
                shared_price_features[key] = values
                if cache is not None:
                    if len(cache) >= 2:
                        cache.pop(next(iter(cache)))
                    for array in values.values():
                        array.setflags(write=False)
                    cache[cache_key] = values
        price = shared_price_features[key]
        ready = (np.isfinite(price['compression_streak'])
                 & np.isfinite(price['range_upper']) & np.isfinite(price['range_lower']))
        compressed = ready & (price['compression_streak'] >= confirm_bars)
        if side == 'long':
            distance = close - price['range_upper']
            directional_close = close - low
            volume_pass = buy_share >= rules.buy_share
        else:
            distance = price['range_lower'] - close
            directional_close = high - close
            volume_pass = buy_share <= rules.buy_share
        breakout = distance > 0
        zone_pass, breakout_pass = compressed, breakout
        quality = {}
        if adaptive:
            ema_bars = refinements[side].trend_ema_bars
            atr = price['previous_atr']
            strength = np.divide(distance, atr, out=np.full(len(close), np.nan), where=atr > 0)
            location = np.divide(directional_close, high - low, out=np.full(len(close), np.nan), where=high > low)
            zone_pass = compressed & (price['box_width_atr'] <= rules.max_box_width_atr) & (
                price['box_efficiency'] <= rules.max_box_efficiency)
            breakout_pass = breakout & (strength >= rules.min_breakout_atr) & (
                location >= rules.min_breakout_close_location)
            quality = dict(breakout_atr=strength, breakout_close_location=location,
                           zone_pass=zone_pass, breakout_pass=breakout_pass)
            refinement = refinements[side]
            if refinement.regime_bars:
                bars = refinement.regime_bars
                direction = 1 if side == 'long' else -1
                if bars not in prior_efficiency:
                    prior_efficiency[bars] = prior_directional_efficiency(close, bars)
                efficiency = direction * prior_efficiency[bars]
                edge = price['range_upper' if direction == 1 else 'range_lower']
                failures = prior_breakout_failures(close, edge, direction, bars)
                ready_regime = np.arange(len(close)) >= bars + rules.range_bars + 5
                regime_pass = (ready_regime & (efficiency >= refinement.regime_min_efficiency)
                               & ~(failures > refinement.regime_max_failure_rate))
                breakout_pass &= regime_pass
                quality.update(regime_ready=ready_regime, regime_pass=regime_pass,
                               regime_efficiency=efficiency, regime_failure_rate=failures)
            # Use the same pre-breakout volatility reference as the upper box limit.
            if refinement.min_box_width_atr:
                zone_pass &= price['box_width_atr'] >= refinement.min_box_width_atr
            if refinement.min_atr_to_cost:
                # Both fills pay fees and slippage. Holding time is still unknown.
                floor = refinement.min_atr_to_cost * 2 * (config.fee_rate + config.slippage_rate)
                zone_pass &= price['prior_normalized_atr'] >= floor
            if getattr(config, f'enable_{side}') and refinement.countertrend_retest_min_retention:
                bars = refinement.countertrend_lookback_bars
                if bars not in prior_efficiency:
                    prior_efficiency[bars] = prior_directional_efficiency(close, bars)
                quality['countertrend_efficiency'] = prior_efficiency[bars]
            if ema_bars:
                if ema_bars not in trend_averages:
                    trend_averages[ema_bars] = ema_unrounded(close, ema_bars)
                average = trend_averages[ema_bars]
                trend_pass = close > average if side == 'long' else close < average
                breakout_pass &= trend_pass
                quality.update(trend_ema=average, trend_pass=trend_pass)
            if refinement.entry_context_bars and getattr(config, f'enable_{side}'):
                # The breakout candle cannot create the trend used to qualify itself.
                prior = pd.Series(close)
                drift = (prior.shift(1) - prior.shift(refinement.entry_context_bars + 1)).to_numpy()
                direction = 1 if side == 'long' else -1
                context_atr = np.divide(direction * drift, atr, out=np.full(len(close), np.nan), where=atr > 0)
                context_pass = context_atr >= refinement.entry_context_min_atr
                breakout_pass &= context_pass
                quality.update(entry_context_atr=context_atr, entry_context_pass=context_pass)
        score = zone_pass.astype(np.int8) + breakout_pass + (config.volume_filter & volume_pass)
        values = {**price, **quality, 'entry_candidate': compressed & breakout, 'volume_pass': volume_pass,
                  'entry_score': np.where(ready, score, np.nan)}
        features.update({f'{side}_{name}': value for name, value in values.items()})
    return features


def prior_directional_efficiency(close, bars):
    """Signed net price movement divided by total movement of prior closed candles."""
    closed = pd.Series(close)
    path = closed.diff().abs().rolling(bars).sum().shift(1).to_numpy()
    displacement = (closed.shift(1) - closed.shift(bars + 1)).to_numpy()
    # Flat history has no direction. Incomplete history stays unavailable.
    ratio = np.divide(displacement, path, out=np.full(len(close), np.nan), where=path > 0)
    ratio[path == 0] = 0.
    return np.clip(ratio, -1., 1.)


def relative_volume(volume, bars):
    valid = np.isfinite(volume) & (volume > 0)
    history = pd.Series(np.where(valid, volume, np.nan))
    # The breakout's own volume never influences its baseline. The caller
    # computes each continuous market segment separately, so gaps restart it.
    baseline = history.rolling(bars).median().shift(1).to_numpy()
    return np.divide(volume, baseline, out=np.full(len(volume), np.nan), where=valid & (baseline > 0))


def taker_volume_features(volume, taker_buy):
    volume_status = np.full(len(volume), VALID_VOLUME, dtype=np.int8)
    invalid_taker = ~np.isfinite(taker_buy) | (taker_buy < 0) | (taker_buy > volume)
    volume_status[invalid_taker] = INVALID_TAKER_VOLUME
    volume_status[volume == 0] = ZERO_VOLUME
    volume_status[~np.isfinite(volume) | (volume < 0)] = INVALID_VOLUME
    # Use base-asset volume for both sides of the ratio and retain the rejection cause.
    buy_share = np.divide(taker_buy, volume, out=np.full(len(volume), np.nan),
                          where=volume_status == VALID_VOLUME)
    return buy_share, volume_status


def prepare_pressure(market, config, interval_ns):
    opened = market['history_open_time_ns']
    # Gaps restart the recursive ATR, rolling windows and compression streak.
    edges = np.r_[0, np.flatnonzero(np.diff(opened) != interval_ns) + 1, len(opened)]
    columns = ('high_prices', 'low_prices', 'close_prices', 'raw_base_volume', 'taker_buy_base_volume')
    arrays = [market[f'history_{name}'] for name in columns]
    features = {}
    for start, end in zip(edges[:-1], edges[1:]):
        window = slice(start, end)
        derived = pressure_segment(*(values[window] for values in arrays), config)
        for key, values in derived.items():
            if key not in features:
                features[key] = np.empty(len(opened), dtype=values.dtype)
            features[key][window] = values
    offset = market['warmup_offset']
    return {key: values[offset:] for key, values in features.items()}
