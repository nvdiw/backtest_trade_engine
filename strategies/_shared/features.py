"""Select shared indicators, restart at gaps, and cache aligned feature arrays."""
from indicators import (wilder, atr_wilder, ema_unrounded, rsi_wilder, adx_wilder,
                        bollinger, keltner, squeeze_state, rolling_extreme, prior_volume_ratio)
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path
from strategies._shared.directional import directional_config, SIDES
import numpy as np

_CACHE = OrderedDict()

def segment_features(high, low, close, volume, cfg):
    result = {'atr': atr_wilder(high, low, close, cfg.atr_period)}
    for name in ('fast_ema_period', 'slow_ema_period'):
        if hasattr(cfg, name):
            result[name.replace('_period', '')] = ema_unrounded(close, getattr(cfg, name))
    if hasattr(cfg, 'rsi_period'):
        result['rsi'] = rsi_wilder(close, cfg.rsi_period)
    if hasattr(cfg, 'bb_period'):
        result['bb_middle'], result['bb_upper'], result['bb_lower'] = bollinger(close, cfg.bb_period, cfg.bb_std_mult)
    if hasattr(cfg, 'adx_period'):
        result['adx'] = adx_wilder(high, low, close, cfg.adx_period)
    if hasattr(cfg, 'kc_period'):
        result['kc'], result['kc_upper'], result['kc_lower'] = keltner(close, result['atr'], cfg.kc_period, cfg.kc_atr_mult)
        result['squeeze'], result['squeeze_bars'] = squeeze_state(result['bb_upper'], result['bb_lower'],
                                                               result['kc_upper'], result['kc_lower'])
        result['range_upper'] = rolling_extreme(high, cfg.breakout_lookback)
        result['range_lower'] = rolling_extreme(low, cfg.breakout_lookback, maximum=False)
        result['volume_ratio'] = prior_volume_ratio(volume, cfg.volume_period)
    return result


def prepare_features(market, cfg, interval_ns):
    if hasattr(cfg, 'DIRECTIONAL_FIELDS'):
        shared = cfg.__shared_config_type__
        result = prepare_features(market, shared(**{key: getattr(cfg, key)
                                  for key in shared.__dataclass_fields__}), interval_ns)
        for side in SIDES:
            result.update({f'{side}_{key}': values for key, values in
                           prepare_features(market, directional_config(cfg, side), interval_ns).items()})
        return result
    indicator_keys = ('atr_period', 'fast_ema_period', 'slow_ema_period', 'rsi_period', 'bb_period',
                      'bb_std_mult', 'adx_period', 'kc_period', 'kc_atr_mult', 'volume_period', 'breakout_lookback')
    stat = Path(market['data_file']).stat()
    key = (str(market['data_file']), stat.st_mtime_ns, stat.st_size, market['data_start'], market['end'],
           interval_ns, type(cfg).__name__, tuple((k, v) for k, v in asdict(cfg).items() if k in indicator_keys))
    if key not in _CACHE:
        arrays = {name: np.asarray(market[f'history_{name}_prices'], dtype=float)
                  for name in ('open', 'high', 'low', 'close', 'volume')}
        if any(not np.isfinite(v).all() for v in arrays.values()):
            raise ValueError('OHLCV must be finite')
        if (any((arrays[k] <= 0).any() for k in ('open', 'high', 'low', 'close'))
            or (arrays['volume'] < 0).any() or (arrays['high'] < np.maximum(arrays['open'], arrays['close'])).any()
            or (arrays['low'] > np.minimum(arrays['open'], arrays['close'])).any()):
            raise ValueError('invalid positive OHLC / nonnegative volume geometry')
        ns = market['history_open_time_ns']
        if (np.diff(ns) <= 0).any() or (np.diff(ns) % interval_ns).any():
            raise ValueError('candles must increase on the 15-minute grid')
        edges = np.r_[0, np.flatnonzero(np.diff(ns) != interval_ns) + 1, len(ns)]
        combined = {}
        for start, end in zip(edges[:-1], edges[1:]):
            chunk = segment_features(*(arrays[name][start:end] for name in ('high', 'low', 'close', 'volume')), cfg)
            for name, values in chunk.items():
                combined.setdefault(name, np.full(len(ns), np.nan))[start:end] = values
        for values in combined.values():
            values.flags.writeable = False
        _CACHE[key] = combined
        while len(_CACHE) > 4:
            _CACHE.popitem(last=False)
    _CACHE.move_to_end(key)
    offset = market['warmup_offset']
    return {name: values[offset:] for name, values in _CACHE[key].items()}
