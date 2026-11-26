from strategy_workspace import output_path, claim_output, assert_strategy_path, output_session
# NOTE: Strategy executes With candle Open prices, High prices, Low prices, Close prices

import argparse
from collections import OrderedDict
from dataclasses import asdict
import json
from pathlib import Path
import sys
import math
from time import perf_counter
import numpy as np

from indicators import Indicator
from fetch_calculate_data import DATA_FILE
from runtime_settings import add_runtime_arguments, configure_runtime, runtime_session, add_chart_arguments, chart_options
from strategy_contract import StrategyDecision
from run_reporting import serialize_result
from generate_reason_text import generate_entry_reason_text, generate_close_reason_text
from strategies.ma.config import (
    build_ma_strategy_config,
    build_validated_ma_strategy_config,
    load_ma_strategy_tune,
    normalize_ma_strategy_tune,
    directional_config,
    DIRECTIONAL_FIELDS,
    CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES, validate_parameter_grid,
    OPTIMIZER_PARAMETER_GROUPS, is_valid_shared_candidate, canonicalize_shared_candidate,
    STAGED_AUTO_PHASES,
    ma_phase_config, MA_PERIOD_FIELDS,
)

DEFAULT_BEST_PARAMS_PATH = output_path("ma_strategy:ma_strategy", "optimize") / "best_params.json"
TIMEFRAME = "auto"
DISPLAY_NAME = 'MA Strategy'
INDICATOR_MODEL_VERSION = 'ma-float64-v2'
SYMBOL = None
# Hypotheses for the bounded learner, not unconditional joint mutations.
OPTIMIZER_INTERACTION_HINTS = tuple(
    tuple(side + '_' + key for key in pair)
    for side in ('long', 'short') for pair in (
        ('entry_score_threshold', 'entry_score_cross'),
        ('entry_score_threshold', 'entry_score_adx'),
        ('period_atr', 'entry_atr_threshold'),
        ('trail_activate_pct', 'trail_retrace_pct'),
        ('ema_16_period', 'ma_50_period'),
        ('ma_50_period', 'ma_100_period'),
        ('leverage', 'trade_amount_percent'),
        ('exit_score_threshold', 'exit_score_trailing'),
        ('exit_ema_16_period', 'exit_ma_50_period')))

# Shared adapter hooks, matching every other strategy plug-in.
build_strategy_config = build_ma_strategy_config
build_runtime_config = build_validated_ma_strategy_config
load_strategy_tune = load_ma_strategy_tune


def resolve_parameter_source(source=None, *, params_file=None,
                             best_params=DEFAULT_BEST_PARAMS_PATH):
    """Return parameter overrides and a human-readable source description."""
    source = source or ('file' if params_file else 'config')
    if params_file and source != 'file':
        raise ValueError('use --params-file FILE alone, or --params-source config/best alone')
    if source == "config":
        return None, "ma_strategy_config.py"
    if source == "best":
        path = Path(best_params)
    elif source == "file":
        if not params_file:
            raise ValueError("--params-file is required when --params-source=file")
        path = Path(params_file)
    else:
        raise ValueError(f"unknown parameter source: {source}")

    if not path.is_file():
        raise FileNotFoundError(
            f"parameter file not found: {path}. Run optimize.py first or provide another path."
        )
    assert_strategy_path(path, "ma_strategy:ma_strategy")
    return load_ma_strategy_tune(path), str(path)


def validate_resume_campaign(directory, saved, state):
    """Never mix archived rounded observations with full-precision evaluations."""
    baselines = [saved.get('frozen_base_tune'), state.get('config', {}).get('base_tune')]
    modes = {base['indicator_precision'] for base in baselines
             if isinstance(base, dict) and 'indicator_precision' in base}
    if modes - {'full', 'legacy_rounded'} or len(modes) > 1:
        raise ValueError('Saved MA campaign has conflicting indicator precision settings')
    directory = Path(directory)
    has_observations = (directory / 'optimization_results.csv').is_file() or bool(
        state.get('cycle', 0) or state.get('cycles_completed', 0) or
        (directory / 'hall_of_fame.json').is_file())
    if modes == {'full'} and has_observations:
        versions = {value for value in (saved.get('indicator_model_version'),
                    state.get('config', {}).get('indicator_model_version')) if value is not None}
        if versions != {INDICATOR_MODEL_VERSION}:
            raise ValueError('Saved MA campaign predates or conflicts with the ADX tick-tie fix. '
                             'Create a NEW campaign; full-precision v1 and v2 observations cannot be mixed.')
    if modes:
        return
    if has_observations:
        raise ValueError('This MA campaign predates the indicator precision fix. '
                         'Create a NEW campaign; do not mix its rounded results with full-precision tests. '
                         'Use an explicit legacy_rounded parameter export only for archive replay.')


_INDICATOR_CACHE_LIMIT = 64
_INDICATOR_CACHE_MAX_BYTES = 256 * 1024 * 1024
_INDICATOR_CACHE_LRU = OrderedDict()
_INDICATOR_CACHE_STATS = dict(indicator_cache_hits=0, indicator_cache_misses=0,
                            indicator_cache_evictions=0, indicator_build_seconds=0.)
_INDICATOR_CACHE = {
    "ema": OrderedDict(),
    "ma": OrderedDict(),
    "adx": OrderedDict(),
    "atr": OrderedDict(),
    "atr_ma": OrderedDict(),
    "vol_avg": OrderedDict(),
    "rsi": OrderedDict(),
    "sharp_moves": OrderedDict(),
}


def required_indicator_warmup(config):
    """Return preceding candles required to seed every configured indicator."""
    if hasattr(config, 'long_enabled'):
        return max(required_indicator_warmup(directional_config(config, side))
                   for side in ('long', 'short'))
    return max(
        *(getattr(ma_phase_config(config, 'exit'), name) for name in MA_PERIOD_FIELDS),
        config.ema_16_period,
        config.ma_50_period,
        config.ma_100_period,
        config.ma_200_period,
        config.period_adx * 2,
        config.period_atr + config.period_atr_ma,
        config.period_vol_avg,
        config.period_rsi + max(
            config.lowest_rsi_last_n_value, config.highest_rsi_last_n_value
        ),
    )


def maximum_optimizer_warmup(parameter_grid, base_tune=None):
    """Resolve one fixed warmup shared by every candidate in an optimizer pool."""
    config = build_ma_strategy_config(base_tune)
    if any(key.startswith(('long_', 'short_')) for key in parameter_grid) or any(
        getattr(config, f'{side}_{name}') is not None
        for side in ('long', 'short') for name in DIRECTIONAL_FIELDS
    ):
        maxima = dict(base_tune or {})
        for name, values in parameter_grid.items():
            numeric = [v for v in values if isinstance(v, (int, float))]
            if numeric:
                current = maxima.get(name)
                maxima[name] = max(numeric + ([current] if current is not None else []))
        return required_indicator_warmup(build_ma_strategy_config(maxima))

    def largest(name):
        values = parameter_grid.get(name, ())
        return max([getattr(config, name), *values]) if values else getattr(config, name)

    return max(
        largest("ema_16_period"),
        largest("ma_50_period"),
        largest("ma_100_period"),
        largest("ma_200_period"),
        *(max([getattr(config, name.removeprefix('exit_')),
               getattr(config, name) or 0, *parameter_grid.get(name, ())])
          for name in ('exit_ema_16_period', 'exit_ma_50_period', 'exit_ma_100_period', 'exit_ma_200_period')),
        largest("period_adx") * 2,
        largest("period_atr") + largest("period_atr_ma"),
        largest("period_vol_avg"),
        largest("period_rsi") + max(
            largest("lowest_rsi_last_n_value"),
            largest("highest_rsi_last_n_value"),
        ),
    )


def _get_cached_indicator(kind, range_key, indicator_key, builder):
    """Keep reusable indicator arrays in each optimizer worker process."""
    cache = _INDICATOR_CACHE[kind]
    key = (range_key, indicator_key)
    if key in cache:
        _INDICATOR_CACHE_STATS['indicator_cache_hits'] += 1
        cache.move_to_end(key)
        entry = _INDICATOR_CACHE_LRU.get((kind, key))
        if entry is None or entry[0] != id(cache[key]):
            _INDICATOR_CACHE_LRU[kind, key] = (id(cache[key]), _indicator_bytes(cache[key]))
        _INDICATOR_CACHE_LRU.move_to_end((kind, key))
        return cache[key]
    _INDICATOR_CACHE_STATS['indicator_cache_misses'] += 1
    began = perf_counter()
    value = builder()
    _INDICATOR_CACHE_STATS['indicator_build_seconds'] += perf_counter() - began
    cache[key] = value
    cache.move_to_end(key)
    _INDICATOR_CACHE_LRU[kind, key] = (id(value), _indicator_bytes(value))
    _INDICATOR_CACHE_LRU.move_to_end((kind, key))
    if len(cache) > _INDICATOR_CACHE_LIMIT:
        removed, _ = cache.popitem(last=False)
        _INDICATOR_CACHE_LRU.pop((kind, removed), None)
        _INDICATOR_CACHE_STATS['indicator_cache_evictions'] += 1
    # A persistent worker can visit several ranges. Bound the retained NumPy
    # payload across kinds as well as the historical per-kind entry count.
    for entry in list(_INDICATOR_CACHE_LRU):
        if entry[1] not in _INDICATOR_CACHE[entry[0]]:
            _INDICATOR_CACHE_LRU.pop(entry)
    retained = sum(size for _, size in _INDICATOR_CACHE_LRU.values())
    while retained > _INDICATOR_CACHE_MAX_BYTES and _INDICATOR_CACHE_LRU:
        (old_kind, old_key), (_, size) = _INDICATOR_CACHE_LRU.popitem(last=False)
        _INDICATOR_CACHE[old_kind].pop(old_key)
        retained -= size
        _INDICATOR_CACHE_STATS['indicator_cache_evictions'] += 1
    return value


def _indicator_bytes(value):
    if isinstance(value, dict):
        return sys.getsizeof(value) + sum(sys.getsizeof(k) + _indicator_bytes(v) for k, v in value.items())
    if isinstance(value, list):
        # Indicator methods return flat numeric/None lists. Estimate retained
        # scalar storage in O(1), never rescan all candles on each cache lookup.
        return sys.getsizeof(value) + 32 * len(value)
    if isinstance(value, tuple):
        return sys.getsizeof(value) + sum(_indicator_bytes(v) for v in value)
    return int(value.nbytes) if hasattr(value, 'nbytes') else sys.getsizeof(value)


def optimizer_cache_info():
    """Read-only counters; scalar-list bytes are conservative estimates, not RSS."""
    return dict(_INDICATOR_CACHE_STATS,
                indicator_payload_bytes=sum(entry[1] for (kind, key), entry in _INDICATOR_CACHE_LRU.items()
                    if key in _INDICATOR_CACHE[kind] and entry[0] == id(_INDICATOR_CACHE[kind][key])),
                indicator_payload_limit_bytes=_INDICATOR_CACHE_MAX_BYTES)


def _side_indicators(config, market, cached, fixed_warmup=None):
    """Reuse identical arrays between directions; different periods have distinct keys."""
    # A longer SHORT period must not silently change the LONG EMA seed.
    # A pool-wide explicit warmup remains fixed for fair optimizer comparisons.
    history_start = max(0, market['warmup_offset'] - max(required_indicator_warmup(config), int(fixed_warmup or 0)))
    close = market['history_close_prices'][history_start:]
    high, low = market['history_high_prices'][history_start:], market['history_low_prices'][history_start:]
    offset = market['warmup_offset'] - history_start
    original_cache = cached
    def cached(kind, key, builder):
        return original_cache(kind, (INDICATOR_MODEL_VERSION, config.indicator_precision, history_start, key), builder)
    indicator = Indicator(close, period=None,
                          legacy_rounding=config.indicator_precision == 'legacy_rounded')
    arrays = {}
    for name, kind in (('ema_16', 'ema'), ('ma_50', 'ma'), ('ma_100', 'ma'), ('ma_200', 'ma')):
        period = getattr(config, name + '_period')
        method = indicator.get_EMA if kind == 'ema' else indicator.get_MA
        arrays[name] = cached(kind, period, lambda p=period, m=method: m(p))[offset:]
    arrays['adx'] = cached('adx', config.period_adx, lambda: indicator.get_ADX(high, low, close, period=config.period_adx))[offset:]
    history_atr = cached('atr', config.period_atr, lambda: indicator.get_ATR(high, low, close, period=config.period_atr))
    arrays['atr'] = history_atr[offset:]
    arrays['atr_ma'] = cached('atr_ma', (config.period_atr, config.period_atr_ma),
                            lambda: indicator.get_ATR_MA(history_atr, period=config.period_atr_ma))[offset:]
    arrays['vol_avg_15_list'] = cached('vol_avg', config.period_vol_avg,
                                     lambda: indicator.get_volume_avg(market['history_volume_prices'][history_start:], period=config.period_vol_avg))[offset:]
    arrays['rsi_list'] = cached('rsi', config.period_rsi, lambda: indicator.get_RSI(close, period=config.period_rsi))[offset:]
    return arrays


def _new_cross_state():
    return dict(cross_seen=False, last_cross_dir=None, last_cross_index=None,
                last_trade_cross_index=None, last_cross_strongest_up_move_pct=0.0,
                last_cross_strongest_down_move_pct=0.0)


def _update_side_cross(state, arrays, i, prices, lookback):
    fast, slow = arrays['ema_16'], arrays['ma_50']
    if i <= 0 or any(v is None for v in (fast[i-1], slow[i-1], fast[i], slow[i])):
        return
    direction = ('bull' if fast[i-1] <= slow[i-1] and fast[i] > slow[i]
                 else 'bear' if fast[i-1] >= slow[i-1] and fast[i] < slow[i] else None)
    if direction:
        window = np.asarray(prices[max(0, i-max(2, lookback)+1):i+1], dtype=float)
        window = window[np.isfinite(window) & (window > 0)]
        up = float(np.max(window / np.minimum.accumulate(window) - 1) * 100) if len(window) else 0.0
        down = float(np.max(np.maximum.accumulate(window) / window - 1) * 100) if len(window) else 0.0
        state.update(cross_seen=True, last_cross_dir=direction, last_cross_index=i,
                     last_cross_strongest_up_move_pct=up, last_cross_strongest_down_move_pct=down)


def _directional_leverage(config, capital, tactical_balance):
    for tier in ('low', 'med', 'high'):
        if max(0.0, capital) <= tactical_balance * getattr(config, f'safe_leverage_balance_pct_{tier}') / 100:
            return getattr(config, f'safe_leverage_{tier}')
    return config.leverage


def _side_cross_events(arrays, prices, lookback):
    """Locate crosses in NumPy once, then cache only the sparse cross events."""
    fast = np.asarray(arrays['ema_16'], dtype=float)
    slow = np.asarray(arrays['ma_50'], dtype=float)
    indices = np.flatnonzero(((fast[:-1] <= slow[:-1]) & (fast[1:] > slow[1:])) |
                             ((fast[:-1] >= slow[:-1]) & (fast[1:] < slow[1:]))) + 1
    state, events = _new_cross_state(), {}
    for index in indices:
        _update_side_cross(state, arrays, int(index), prices, lookback)
        events[int(index)] = {k: v for k, v in state.items() if k != 'last_trade_cross_index'}
    return events


def is_valid_candidate(params):
    """Reject invalid side-specific periods and leverage tiers before evaluation."""
    if not is_valid_shared_candidate(params):
        return False
    config = build_ma_strategy_config(params)
    for side in ('long', 'short'):
        for phase in ('entry', 'exit'):
            resolved = ma_phase_config(directional_config(config, side), phase)
            periods = [getattr(resolved, name) for name in MA_PERIOD_FIELDS]
            if any(v < 1 for v in periods) or periods != sorted(periods):
                return False
    for side in ('long', 'short'):
        for names in (('ema_16_period', 'ma_50_period', 'ma_100_period', 'ma_200_period'),
                      ('safe_leverage_low', 'safe_leverage_med', 'safe_leverage_high', 'leverage')):
            values = [params.get(f'{side}_{name}') if params.get(f'{side}_{name}') is not None
                      else params.get(name) for name in names]
            if all(v is not None for v in values) and values != sorted(values):
                return False
        for name in DIRECTIONAL_FIELDS:
            value = params.get(f'{side}_{name}')
            if value is not None and (name.startswith('period_') or name.endswith('_period')) and value < 1:
                return False
    return not (params.get('long_enabled') is False and params.get('short_enabled') is False)


def canonicalize_candidate(params, baseline):
    """Collapse inactive side parameters without altering the executed strategy."""
    candidate = canonicalize_shared_candidate(params, baseline)
    for side in ('long', 'short'):
        prefix = side + '_'
        for key in candidate:
            if not key.startswith(prefix) or key not in baseline:
                continue
            name = key[len(prefix):]
            inactive = candidate.get(prefix + 'enabled') is False and name != 'enabled'
            inactive |= candidate.get(prefix + 'scale_in_enabled') is False and name.startswith(('scale_entry_', 'profit_scale_'))
            inactive |= candidate.get(prefix + 'atr_filter') is False and name == 'entry_atr_threshold'
            inactive |= candidate.get(prefix + 'volume_filter') is False and name in ('volume_spike_multiplier', 'entry_score_volume')
            inactive |= candidate.get(prefix + 'adx_filter') is False and name in ('entry_adx_threshold', 'entry_score_adx')
            if inactive:
                candidate[key] = baseline[key]
    return candidate

class MAStrategy:
    """MA signals, scores, cooldowns and per-position trailing observations.

    Configuration is validated once by the plugin boundary. Account snapshots
    and execution receipts are observations; only decisions cross back out.
    """
    def __init__(self, config):
        self.config = config

    def on_start(self, features):
        prepared = dict(features)
        prepared['cfg'] = self.config
        (self.before_candle, self.on_candle, self.on_protective_exit,
         self.on_finish, self.position_metadata) = _make_handlers(prepared)
        self.events = []
        if prepared.get('chart_data') is not None:
            from .presentation import observe_executions
            self.on_candle, self.on_protective_exit = observe_executions(
                self.on_candle, self.on_protective_exit, prepared, self.events)


create_strategy = MAStrategy


def prepare_backtest(config, **options):
    from strategies.ma.backtest import prepare_ma_backtest
    options.setdefault('data_file', DATA_FILE)
    options.setdefault('timeframe', TIMEFRAME)
    return prepare_ma_backtest(config, **options)


def _display(enabled, message):
    if enabled:
        print(message)


def _record_side_cooldown(cooldowns, side, result):
    """Only a close that actually starts a cooldown may update its own side.

    The account retains its last cooldown for capital-policy compatibility;
    an unchanged account value can belong to the opposite direction.
    """
    if result is not None and result.get('cooldown_triggered', False):
        cooldowns[side] = result['cooldown_until_index']


def _positive_finite(value):
    return value is not None and math.isfinite(value) and value > 0


def _ready_price_indicators(*values):
    return all(_positive_finite(value) for value in values)


def _make_handlers(prepared):
    atr_ratio = prepared.get('atr_ratio')
    cfg = prepared.get('cfg')
    close_prices = prepared.get('close_prices')
    consecutive_losses = prepared.get('consecutive_losses')
    consecutive_losses_month_stop_filter = prepared.get('consecutive_losses_month_stop_filter')
    consecutive_losses_stop_until_month = prepared.get('consecutive_losses_stop_until_month')
    cooldowns = prepared.get('cooldowns')
    high_prices = prepared.get('high_prices')
    long_adx = prepared.get('long_adx')
    long_atr = prepared.get('long_atr')
    long_atr_ma = prepared.get('long_atr_ma')
    long_cfg = prepared.get('long_cfg')
    long_close_points = prepared.get('long_close_points')
    long_close_reasons = prepared.get('long_close_reasons')
    long_cross_events = prepared.get('long_cross_events')
    long_ema_16 = prepared.get('long_ema_16')
    long_filtered_profit_scale_entries = prepared.get('long_filtered_profit_scale_entries')
    long_loss_scale_entries = prepared.get('long_loss_scale_entries')
    long_loss_scale_entry_attempts = prepared.get('long_loss_scale_entry_attempts')
    long_ma_100 = prepared.get('long_ma_100')
    long_ma_200 = prepared.get('long_ma_200')
    long_ma_50 = prepared.get('long_ma_50')
    long_open_points = prepared.get('long_open_points')
    long_open_reasons = prepared.get('long_open_reasons')
    long_profit_scale_entries = prepared.get('long_profit_scale_entries')
    long_profit_scale_entry_attempts = prepared.get('long_profit_scale_entry_attempts')
    long_ready = prepared.get('long_ready')
    long_rsi_list = prepared.get('long_rsi_list')
    long_state = prepared.get('long_state')
    long_vol_avg_15_list = prepared.get('long_vol_avg_15_list')
    loss_streak_until_month_stop = prepared.get('loss_streak_until_month_stop')
    low_prices = prepared.get('low_prices')
    lst_month_starts = prepared.get('lst_month_starts')
    monthly_loss_close_filter = prepared.get('monthly_loss_close_filter')
    monthly_profit_close_filter = prepared.get('monthly_profit_close_filter')
    open_prices = prepared.get('open_prices')
    penalty_long_points = prepared.get('penalty_long_points')
    penalty_long_reasons = prepared.get('penalty_long_reasons')
    penalty_short_points = prepared.get('penalty_short_points')
    penalty_short_reasons = prepared.get('penalty_short_reasons')
    rsi_cooldowns = prepared.get('rsi_cooldowns')
    rsi_long_close_monthly_profit = prepared.get('rsi_long_close_monthly_profit')
    rsi_long_open_monthly_profit = prepared.get('rsi_long_open_monthly_profit')
    rsi_long_sl_pct = prepared.get('rsi_long_sl_pct')
    rsi_long_tp_pct = prepared.get('rsi_long_tp_pct')
    rsi_short_close_monthly_profit = prepared.get('rsi_short_close_monthly_profit')
    rsi_short_open_monthly_profit = prepared.get('rsi_short_open_monthly_profit')
    rsi_short_sl_pct = prepared.get('rsi_short_sl_pct')
    rsi_short_tp_pct = prepared.get('rsi_short_tp_pct')
    short_adx = prepared.get('short_adx')
    short_atr = prepared.get('short_atr')
    short_atr_ma = prepared.get('short_atr_ma')
    short_cfg = prepared.get('short_cfg')
    short_close_points = prepared.get('short_close_points')
    short_close_reasons = prepared.get('short_close_reasons')
    short_cross_events = prepared.get('short_cross_events')
    short_ema_16 = prepared.get('short_ema_16')
    short_filtered_profit_scale_entries = prepared.get('short_filtered_profit_scale_entries')
    short_loss_scale_entries = prepared.get('short_loss_scale_entries')
    short_loss_scale_entry_attempts = prepared.get('short_loss_scale_entry_attempts')
    short_ma_100 = prepared.get('short_ma_100')
    short_ma_200 = prepared.get('short_ma_200')
    short_ma_50 = prepared.get('short_ma_50')
    short_open_points = prepared.get('short_open_points')
    short_open_reasons = prepared.get('short_open_reasons')
    short_profit_scale_entries = prepared.get('short_profit_scale_entries')
    short_profit_scale_entry_attempts = prepared.get('short_profit_scale_entry_attempts')
    short_ready = prepared.get('short_ready')
    short_rsi_list = prepared.get('short_rsi_list')
    short_state = prepared.get('short_state')
    short_vol_avg_15_list = prepared.get('short_vol_avg_15_list')
    skip_logic = prepared.get('skip_logic')
    skip_trades_left = prepared.get('skip_trades_left')
    start = prepared.get('start')
    stop_trading_until_new_month_by_losses = prepared.get('stop_trading_until_new_month_by_losses')
    verbose = prepared.get('verbose')
    volume_prices = prepared.get('volume_prices')
    exit_arrays = prepared['exit_arrays']
    long_exit_ema, long_exit_ma50, long_exit_ma100, long_exit_ma200 = (exit_arrays['long'][k] for k in ('ema_16', 'ma_50', 'ma_100', 'ma_200'))
    short_exit_ema, short_exit_ma50, short_exit_ma100, short_exit_ma200 = (exit_arrays['short'][k] for k in ('ema_16', 'ma_50', 'ma_100', 'ma_200'))
    long_exit_state, short_exit_state = _new_cross_state(), _new_cross_state()
    exit_events = prepared['exit_cross_events']
    position_tracking = {}
    def build_score_reason_text(title, reasons, total_score, threshold):
        lines = [title]
        if reasons:
            for reason_label, pts in reasons:
                sign = "+" if pts >= 0 else ""
                lines.append(f"{sign}{pts} | {reason_label}")
        else:
            lines.append("No score components recorded.")
        lines.append("-" * 20)
        lines.append(f"Total Score: {total_score}")
        lines.append(f"Threshold: {threshold}\n")
        return "\n".join(lines)



    def before_candle(context):
        nonlocal long_ready, loss_streak_until_month_stop, short_ready, stop_trading_until_new_month_by_losses
        i = context.index
        execution_i = i + 1
        long_ready = _ready_price_indicators(long_ema_16[i], long_ma_50[i], long_ma_100[i], long_ma_200[i])
        short_ready = _ready_price_indicators(short_ema_16[i], short_ma_50[i], short_ma_100[i], short_ma_200[i])
        if not long_ready and (not short_ready):
            # Do not suppress the runner's protective exits for existing positions.
            return bool(context.positions)
        for p in context.positions:
            if position_tracking[p.trade_id]['target_close_price_loss'] is None:
                position_tracking[p.trade_id]['target_close_price_loss'] = p.entry_price
            if p.side == 'long':
                if close_prices[i] >= position_tracking[p.trade_id]['target_close_price_loss'] * (1 + long_cfg.loss_lock_step_pct):
                    position_tracking[p.trade_id]['target_close_price_loss'] *= 1 + long_cfg.loss_lock_step_pct
            elif p.side == 'short':
                if close_prices[i] <= position_tracking[p.trade_id]['target_close_price_loss'] * (1 - short_cfg.loss_lock_step_pct):
                    position_tracking[p.trade_id]['target_close_price_loss'] *= 1 - short_cfg.loss_lock_step_pct
        if i in exit_events['long']:
            long_exit_state.update(exit_events['long'][i])
        if i in exit_events['short']:
            short_exit_state.update(exit_events['short'][i])
        if i in long_cross_events:
            long_state.update(long_cross_events[i])
        if short_state is not long_state and i in short_cross_events:
            short_state.update(short_cross_events[i])
        if consecutive_losses_month_stop_filter and stop_trading_until_new_month_by_losses:
            if int(start + i) in lst_month_starts:
                stop_trading_until_new_month_by_losses = False
                loss_streak_until_month_stop = 0
            elif len(context.positions) == 0:
                return False
        # A flat, active portfolio cannot act until a direction has an unused
        # cross. All cross observations above still advance on every candle.
        # Avoid allocating an empty decision generator for these HOLD candles.
        if not context.positions and context.account.trade_power:
            long_pending = (cfg.long_enabled and long_ready and long_state['cross_seen']
                            and long_state['last_trade_cross_index'] != long_state['last_cross_index'])
            short_pending = (cfg.short_enabled and short_ready and short_state['cross_seen']
                             and short_state['last_trade_cross_index'] != short_state['last_cross_index'])
            if not long_pending and not short_pending:
                return False
        return True

    def on_candle(context):
        nonlocal atr_ratio, consecutive_losses, long_filtered_profit_scale_entries
        nonlocal long_loss_scale_entries, long_loss_scale_entry_attempts, long_profit_scale_entries, long_profit_scale_entry_attempts
        nonlocal loss_streak_until_month_stop, short_filtered_profit_scale_entries, short_loss_scale_entries, short_loss_scale_entry_attempts
        nonlocal short_profit_scale_entries, short_profit_scale_entry_attempts, skip_trades_left, stop_trading_until_new_month_by_losses
        i = context.index
        execution_i = i + 1
        if long_cfg.rsi_trade_monthly_filter_on or short_cfg.rsi_trade_monthly_filter_on:
            long_positions_to_close = [p for p in context.positions[:] if p.side == 'long' and p.reason == 'rsi_ma_strategy' and long_cfg.rsi_trade_monthly_filter_on]
            for p in long_positions_to_close:
                if (
                    long_rsi_list[i] >= rsi_long_close_monthly_profit
                    or close_prices[i] >= p.entry_price * (1 + rsi_long_tp_pct)
                    or close_prices[i] <= p.entry_price * (1 - rsi_long_sl_pct)
                ):
                    close_price = open_prices[execution_i]
                    receipt = (yield StrategyDecision(
                        'close',
                        side=p.side,
                        reason=p.reason,
                        position_id=p.trade_id,
                        cooldown=long_cfg.cooldown_after_big_pnl,
                        settle_policy=False,
                        profit_bucket='monthly',
                        report_group='rsi',
                        metadata=position_tracking[p.trade_id],
                    ))
                    context = receipt.context
                    updates = receipt.result
                    _record_side_cooldown(cooldowns, 'long', updates)
                    profit_order = updates['profit']
                    if long_close_points is not None:
                        long_close_points.append((execution_i, close_price))
                        if long_close_reasons is not None:
                            long_exit_reason_text = f'closed long when monthly filter is on and rsi is upper than: {rsi_long_close_monthly_profit}\n'
                            long_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            long_close_reasons[execution_i] = long_exit_reason_text
                    if long_cfg.rsi_cooldown_filter:
                        if profit_order < 0:
                            rsi_cooldowns['long']['rsi_in_cooldown'] = True
                            rsi_cooldowns['long']['rsi_last_index_stop_loss_bar'] = i
                    updates = None
            short_positions_to_close = [p for p in context.positions[:] if p.side == 'short' and p.reason == 'rsi_ma_strategy' and short_cfg.rsi_trade_monthly_filter_on]
            for p in short_positions_to_close:
                if (
                    short_rsi_list[i] <= rsi_short_close_monthly_profit
                    or close_prices[i] <= p.entry_price * (1 - rsi_short_tp_pct)
                    or close_prices[i] >= p.entry_price * (1 + rsi_short_sl_pct)
                ):
                    close_price = open_prices[execution_i]
                    receipt = (yield StrategyDecision(
                        'close',
                        side=p.side,
                        reason=p.reason,
                        position_id=p.trade_id,
                        cooldown=short_cfg.cooldown_after_big_pnl,
                        settle_policy=False,
                        profit_bucket='monthly',
                        report_group='rsi',
                        metadata=position_tracking[p.trade_id],
                    ))
                    context = receipt.context
                    updates = receipt.result
                    _record_side_cooldown(cooldowns, 'short', updates)
                    profit_order = updates['profit']
                    if short_close_points is not None:
                        short_close_points.append((execution_i, close_price))
                        if short_close_reasons is not None:
                            short_exit_reason_text = f'closed short when monthly filter is on and rsi is lower than: {rsi_short_close_monthly_profit}\n'
                            short_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            short_close_reasons[execution_i] = short_exit_reason_text
                    if short_cfg.rsi_cooldown_filter:
                        if profit_order < 0:
                            rsi_cooldowns['short']['rsi_in_cooldown'] = True
                            rsi_cooldowns['short']['rsi_last_index_stop_loss_bar'] = i
                    updates = None
        if monthly_profit_close_filter or monthly_loss_close_filter:
            if context.account.trade_power == False:
                if int(start + i) in lst_month_starts:
                    receipt = (yield StrategyDecision('reset_period', profit_bucket='monthly'))
                    context = receipt.context
                if cfg.long_enabled and long_cfg.rsi_trade_monthly_filter_on:
                    momentum_up = close_prices[i] > close_prices[i - 1] and close_prices[i - 1] > close_prices[i - 2]
                    lowest_rsi_last_n = min(long_rsi_list[i - long_cfg.lowest_rsi_last_n_value:i])
                    rsi_now = long_rsi_list[i]
                    rsi_prev = long_rsi_list[i - 1]
                    rsi_rejection_up = rsi_prev < rsi_now
                    rsi_distance_up = rsi_now - lowest_rsi_last_n
                    if rsi_cooldowns['long']['rsi_in_cooldown']:
                        if i > rsi_cooldowns['long']['rsi_last_index_stop_loss_bar'] + long_cfg.rsi_cooldown_bars:
                            rsi_cooldowns['long']['rsi_in_cooldown'] = False
                    if (
                        lowest_rsi_last_n <= rsi_long_open_monthly_profit
                        and rsi_now <= min(100, rsi_long_open_monthly_profit + long_cfg.rsi_entry_buffer)
                        and rsi_rejection_up
                        and rsi_distance_up >= long_cfg.rsi_distance_threshold
                        and momentum_up
                        and len(context.positions) < long_cfg.rsi_max_open_trades
                        and not rsi_cooldowns['long']['rsi_in_cooldown']
                    ):
                        receipt = (yield StrategyDecision(
                            'open',
                            side='long',
                            reason='rsi_ma_strategy',
                            allocation=long_cfg.rsi_trade_amount_percent,
                            leverage=long_cfg.rsi_leverage,
                        ))
                        context = receipt.context
                        updates = receipt.result
                        _record_side_cooldown(cooldowns, 'long', updates)
                        if updates is not None:
                            trade_reason = 'rsi_ma_strategy'
                            position = receipt.position
                            position_tracking[position.trade_id] = dict(
                                target_close_price_loss=position.entry_price,
                                highest_since_entry=max(position.entry_price, open_prices[execution_i]),
                                lowest_since_entry=min(position.entry_price, open_prices[execution_i]),
                            )
                            if long_open_points is not None:
                                long_open_points.append((execution_i, position.entry_price))
                                if long_open_reasons is not None:
                                    entry_reason_text = f'opened long when monthly filter is on and rsi is lower than: {rsi_long_open_monthly_profit}\n'
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    long_open_reasons[execution_i] = entry_reason_text
                            long_state['last_trade_cross_index'] = long_state['last_cross_index']
                            updates = None
                if cfg.short_enabled and short_cfg.rsi_trade_monthly_filter_on:
                    momentum_down = close_prices[i] < close_prices[i - 1] and close_prices[i - 1] < close_prices[i - 2]
                    highest_rsi_last_n = max(short_rsi_list[i - short_cfg.highest_rsi_last_n_value:i])
                    rsi_now = short_rsi_list[i]
                    rsi_prev = short_rsi_list[i - 1]
                    rsi_rejection_down = rsi_prev > rsi_now
                    rsi_distance_down = highest_rsi_last_n - rsi_now
                    if rsi_cooldowns['short']['rsi_in_cooldown']:
                        if i > rsi_cooldowns['short']['rsi_last_index_stop_loss_bar'] + short_cfg.rsi_cooldown_bars:
                            rsi_cooldowns['short']['rsi_in_cooldown'] = False
                    if (
                        highest_rsi_last_n >= rsi_short_open_monthly_profit
                        and rsi_now >= max(0, rsi_short_open_monthly_profit - short_cfg.rsi_entry_buffer)
                        and rsi_rejection_down
                        and rsi_distance_down >= short_cfg.rsi_distance_threshold
                        and momentum_down
                        and len(context.positions) < short_cfg.rsi_max_open_trades
                        and not rsi_cooldowns['short']['rsi_in_cooldown']
                    ):
                        receipt = (yield StrategyDecision(
                            'open',
                            side='short',
                            reason='rsi_ma_strategy',
                            allocation=short_cfg.rsi_trade_amount_percent,
                            leverage=short_cfg.rsi_leverage,
                        ))
                        context = receipt.context
                        updates = receipt.result
                        _record_side_cooldown(cooldowns, 'short', updates)
                        if updates is not None:
                            trade_reason = 'rsi_ma_strategy'
                            position = receipt.position
                            position_tracking[position.trade_id] = dict(
                                target_close_price_loss=position.entry_price,
                                highest_since_entry=max(position.entry_price, open_prices[execution_i]),
                                lowest_since_entry=min(position.entry_price, open_prices[execution_i]),
                            )
                            if short_open_points is not None:
                                short_open_points.append((execution_i, position.entry_price))
                                if short_open_reasons is not None:
                                    entry_reason_text = f'opened short when monthly filter is on and rsi is upper than: {rsi_short_open_monthly_profit}\n'
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    short_open_reasons[execution_i] = entry_reason_text
                            short_state['last_trade_cross_index'] = short_state['last_cross_index']
                            updates = None
                if not any((p.reason != 'rsi_ma_strategy' for p in context.positions)):
                    return False
        if i < min(cooldowns.values()) and len(context.positions) == 0:
            return False
        long_ma_distance = abs(long_ema_16[i] - long_ma_50[i]) / long_ma_50[i] if long_ready and _positive_finite(long_ma_50[i]) else 0.0
        short_ma_distance = abs(short_ema_16[i] - short_ma_50[i]) / short_ma_50[i] if short_ready and _positive_finite(short_ma_50[i]) else 0.0
        if i > 0:
            last_candle_move = abs(close_prices[i] - open_prices[i]) / open_prices[i]
        else:
            last_candle_move = 0
        for _long_pass in (None,):
            if not long_ready:
                break
            if cfg.long_enabled and (not context.positions) and (i >= cooldowns['long']):
                if (
                    long_state['cross_seen']
                    and long_state['last_trade_cross_index'] != long_state['last_cross_index']
                ):
                    entry_score = 0
                    entry_reasons = []
                    if long_cfg.atr_filter == True:
                        if not _positive_finite(long_atr[i]) or not _positive_finite(long_atr_ma[i]):
                            continue
                        atr_ratio = long_atr[i] / long_atr_ma[i]
                        if atr_ratio < long_cfg.entry_atr_threshold:
                            continue
                    if long_state['last_cross_dir'] == 'bull' and long_state['last_cross_index'] is not None:
                        if i > long_state['last_cross_index']:
                            if close_prices[i] > long_ema_16[i]:
                                entry_score += long_cfg.entry_score_cross
                                entry_reasons.append(
                                    ('Bull cross confirmed above EMA16', long_cfg.entry_score_cross),
                                )
                    if long_ema_16[i] > long_ma_50[i]:
                        entry_score += long_cfg.entry_score_ema_vs_ma50
                        entry_reasons.append(('EMA16 above MA50', long_cfg.entry_score_ema_vs_ma50))
                    if long_ma_100[i] >= long_ma_200[i]:
                        entry_score += long_cfg.entry_score_ma_trend
                        entry_reasons.append(('MA100 above/equal MA200', long_cfg.entry_score_ma_trend))
                    if (
                        long_ma_distance > long_cfg.ma_distance_threshold
                        or last_candle_move > long_cfg.candle_move_threshold
                    ):
                        entry_score += long_cfg.entry_score_ma_distance_or_candle
                        entry_reasons.append(
                            ('Momentum strength (MA distance or candle move)', long_cfg.entry_score_ma_distance_or_candle),
                        )
                    if long_cfg.adx_filter == True:
                        if long_adx[i] != None and long_adx[i] >= long_cfg.entry_adx_threshold:
                            entry_score += long_cfg.entry_score_adx
                            entry_reasons.append(('ADX strength confirmation', long_cfg.entry_score_adx))
                    if long_cfg.volume_filter:
                        vol_now = volume_prices[i]
                        vol_avg15 = long_vol_avg_15_list[i]
                        if _positive_finite(vol_avg15) and vol_now >= long_cfg.volume_spike_multiplier * vol_avg15:
                            entry_score += long_cfg.entry_score_volume
                            entry_reasons.append(('Volume spike confirmation', long_cfg.entry_score_volume))
                    if i >= long_cfg.impulse_lookback:
                        impulse_pct = (close_prices[i] / close_prices[i - long_cfg.impulse_lookback] - 1.0) * 100
                        if impulse_pct > long_cfg.impulse_move_threshold_pct:
                            if long_atr[i] is not None and long_atr[i] > 0:
                                extension = (close_prices[i] - long_ema_16[i]) / long_atr[i]
                                overextended = extension > long_cfg.late_entry_atr_mult
                            else:
                                extension = (close_prices[i] - long_ema_16[i]) / long_ema_16[i]
                                overextended = extension > long_cfg.late_entry_ema_pct
                            body_now = close_prices[i] - open_prices[i]
                            body_prev = close_prices[i - 1] - open_prices[i - 1]
                            cooling = (
                                body_now <= 0
                                or body_prev > 0 and body_now < body_prev * long_cfg.late_entry_body_ratio
                            )
                            if overextended and cooling:
                                entry_score -= long_cfg.entry_late_penalty
                                entry_reasons.append(
                                    ('Late-entry penalty: overextended + cooling', -long_cfg.entry_late_penalty),
                                )
                    if entry_score >= long_cfg.entry_score_threshold:
                        if skip_logic and skip_trades_left > 0:
                            skip_trades_left -= 1
                            long_state['last_trade_cross_index'] = long_state['last_cross_index']
                            _display(verbose, f'⏭️ SKIP LONG | skips left: {skip_trades_left}')
                            continue
                        entry_reason_text = build_score_reason_text(
                            'LONG ENTRY SCORE REASONS',
                            entry_reasons,
                            entry_score,
                            long_cfg.entry_score_threshold,
                        )
                        receipt = (yield StrategyDecision(
                            'open',
                            side='long',
                            reason='ma_strategy',
                            allocation=long_cfg.trade_amount_percent,
                            leverage=_directional_leverage(
                                long_cfg,
                                context.account.balance + sum((p.margin for p in context.positions)),
                                context.account.tactical_balance,
                            ),
                        ))
                        context = receipt.context
                        updates = receipt.result
                        _record_side_cooldown(cooldowns, 'long', updates)
                        if updates is not None:
                            trade_reason = 'ma_strategy'
                            position = receipt.position
                            position_tracking[position.trade_id] = dict(
                                target_close_price_loss=position.entry_price,
                                highest_since_entry=max(position.entry_price, open_prices[execution_i]),
                                lowest_since_entry=min(position.entry_price, open_prices[execution_i]),
                            )
                            if long_open_points is not None:
                                long_open_points.append((execution_i, position.entry_price))
                                if long_open_reasons is not None:
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    long_open_reasons[execution_i] = entry_reason_text
                            long_state['last_trade_cross_index'] = long_state['last_cross_index']
                            updates = None
            if (
                long_cfg.scale_in_enabled
                and len(context.positions) < long_cfg.max_open_trades
                and context.positions
                and all((p.side == 'long' for p in context.positions))
                and i >= cooldowns['long']
            ):
                first_long_position = min(
                    (p for p in context.positions if p.side == 'long' and p.entry_index <= i),
                    key=lambda x: x.entry_index,
                    default=None,
                )
                if first_long_position is not None:
                    first_long_entry_price = first_long_position.entry_price
                    long_scale_entry_profit_trigger_price = first_long_entry_price * (1 + long_cfg.scale_entry_profit_trigger_pct)
                    long_scale_entry_loss_trigger_price = first_long_entry_price * (1 - long_cfg.scale_entry_loss_trigger_pct)
                    long_scale_entry_reason = None
                    if (
                        long_cfg.scale_entry_on_profit_enabled
                        and close_prices[i] >= long_scale_entry_profit_trigger_price
                    ):
                        long_scale_entry_reason = 'profit'
                    elif (
                        long_cfg.scale_entry_on_loss_enabled
                        and close_prices[i] <= long_scale_entry_loss_trigger_price
                    ):
                        long_scale_entry_reason = 'loss'
                    if long_scale_entry_reason == 'profit':
                        long_profit_scale_entry_attempts += 1
                    elif long_scale_entry_reason == 'loss':
                        long_loss_scale_entry_attempts += 1
                    long_profit_scale_entry_score = 0
                    if long_scale_entry_reason == 'profit' and long_cfg.profit_scale_entry_filter_enabled:
                        if long_ema_16[i] > long_ma_50[i]:
                            long_profit_scale_entry_score += 1
                        if long_ma_100[i] > long_ma_200[i]:
                            long_profit_scale_entry_score += 1
                        if i > 0 and close_prices[i] > open_prices[i] and (close_prices[i] > close_prices[i - 1]):
                            long_profit_scale_entry_score += 1
                        if long_atr[i] is not None and long_atr_ma[i] is not None and (long_atr_ma[i] > 0):
                            long_scale_entry_atr_ratio = long_atr[i] / long_atr_ma[i]
                            if long_scale_entry_atr_ratio >= long_cfg.profit_scale_entry_atr_ratio_min:
                                long_profit_scale_entry_score += 1
                        if long_cfg.volume_filter:
                            vol_now = volume_prices[i]
                            vol_avg15 = long_vol_avg_15_list[i]
                            if vol_now >= long_cfg.volume_spike_multiplier * vol_avg15:
                                long_profit_scale_entry_score += 2
                        if long_profit_scale_entry_score < long_cfg.profit_scale_entry_min_score:
                            long_filtered_profit_scale_entries += 1
                            long_scale_entry_reason = None
                    if long_scale_entry_reason is not None:
                        receipt = (yield StrategyDecision(
                            'scale',
                            side='long',
                            reason='scale_ma_strategy',
                            allocation=long_cfg.scale_entry_amount_percent,
                            leverage=_directional_leverage(
                                long_cfg,
                                context.account.balance + sum((p.margin for p in context.positions)),
                                context.account.tactical_balance,
                            ),
                        ))
                        context = receipt.context
                        updates = receipt.result
                        _record_side_cooldown(cooldowns, 'long', updates)
                        if updates is not None:
                            if long_scale_entry_reason == 'profit':
                                long_profit_scale_entries += 1
                            elif long_scale_entry_reason == 'loss':
                                long_loss_scale_entries += 1
                            trade_reason = 'scale_ma_strategy'
                            position = receipt.position
                            position_tracking[position.trade_id] = dict(
                                target_close_price_loss=position.entry_price,
                                highest_since_entry=max(position.entry_price, open_prices[execution_i]),
                                lowest_since_entry=min(position.entry_price, open_prices[execution_i]),
                            )
                            if long_open_points is not None:
                                long_open_points.append((execution_i, position.entry_price))
                                if long_open_reasons is not None:
                                    long_scale_entry_text = f'LONG SCALE ENTRY\nOrder size: {long_cfg.scale_entry_amount_percent * 100:.2f}%\n'
                                    if long_scale_entry_reason == 'profit':
                                        long_scale_entry_text += f'Price moved +{long_cfg.scale_entry_profit_trigger_pct * 100:.2f}% from first LONG entry.'
                                        if long_cfg.profit_scale_entry_filter_enabled:
                                            long_scale_entry_text += f'\nProfit filter score: {long_profit_scale_entry_score}/{long_cfg.profit_scale_entry_min_score}'
                                    elif long_scale_entry_reason == 'loss':
                                        long_scale_entry_text += f'Price moved -{long_cfg.scale_entry_loss_trigger_pct * 100:.2f}% from first LONG entry.'
                                    long_scale_entry_text += '\n\n' + generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    long_open_reasons[execution_i] = long_scale_entry_text
                        updates = None
            close_all_longs = False
            long_exit_reason_text = None
            for p in context.positions[:]:
                if p.side != 'long':
                    continue
                if p.entry_index is not None and p.entry_index > i:
                    continue
                exit_score = 0
                exit_reasons = []
                entry_price = p.entry_price
                if position_tracking[p.trade_id]['highest_since_entry'] is None:
                    position_tracking[p.trade_id]['highest_since_entry'] = entry_price
                if high_prices[i] > position_tracking[p.trade_id]['highest_since_entry']:
                    position_tracking[p.trade_id]['highest_since_entry'] = high_prices[i]
                if position_tracking[p.trade_id]['target_close_price_loss'] is not None:
                    loss_pct = (position_tracking[p.trade_id]['target_close_price_loss'] - close_prices[i]) / position_tracking[p.trade_id]['target_close_price_loss']
                    if loss_pct >= long_cfg.loss_exit_pct_2:
                        exit_score += long_cfg.exit_score_loss_guard_2
                        exit_reasons.append(
                            (f'Loss guard triggered ({long_cfg.loss_exit_pct_2 * 100:.0f}%+ loss)', long_cfg.exit_score_loss_guard_2),
                        )
                    if loss_pct >= long_cfg.loss_exit_pct_1:
                        exit_score += long_cfg.exit_score_loss_guard_1
                        exit_reasons.append(
                            (f'Loss guard triggered ({long_cfg.loss_exit_pct_1 * 100:.0f}%+ loss)', long_cfg.exit_score_loss_guard_1),
                        )
                profit_pct = (close_prices[i] - entry_price) / entry_price
                if profit_pct >= long_cfg.profit_exit_pct_2:
                    exit_score += long_cfg.exit_score_profit_guard_2
                    exit_reasons.append(
                        (f'Profit guard triggered ({long_cfg.profit_exit_pct_2 * 100:.0f}%+ profit)', long_cfg.exit_score_profit_guard_2),
                    )
                if profit_pct >= long_cfg.profit_exit_pct_1:
                    exit_score += long_cfg.exit_score_profit_guard_1
                    exit_reasons.append(
                        (f'Profit guard triggered ({long_cfg.profit_exit_pct_1 * 100:.0f}%+ profit)', long_cfg.exit_score_profit_guard_1),
                    )
                if long_exit_ema[i] is not None and i - long_cfg.slope_window >= 0 and long_exit_ema[i - long_cfg.slope_window] is not None and long_exit_ema[i] < long_exit_ema[i - long_cfg.slope_window]:
                    exit_score += long_cfg.exit_score_ema_slope
                    exit_reasons.append(('EMA16 slope weakness', long_cfg.exit_score_ema_slope))
                if long_exit_ema[i] is not None and long_exit_ma50[i] is not None and long_exit_ema[i] < long_exit_ma50[i]:
                    exit_score += long_cfg.exit_score_ema_cross
                    exit_reasons.append(('EMA16 crossed below MA50', long_cfg.exit_score_ema_cross))
                if long_exit_ma100[i] is not None and long_exit_ma200[i] is not None and long_exit_ma100[i] < long_exit_ma200[i]:
                    exit_score += long_cfg.exit_score_ma_trend
                    exit_reasons.append(('MA100 below MA200', long_cfg.exit_score_ma_trend))
                if p.entry_index is not None and i > p.entry_index:
                    if position_tracking[p.trade_id]['highest_since_entry'] >= entry_price * (1 + long_cfg.trail_activate_pct):
                        if close_prices[i] <= position_tracking[p.trade_id]['highest_since_entry'] * (1 - long_cfg.trail_retrace_pct):
                            exit_score += long_cfg.exit_score_trailing
                            exit_reasons.append(('Trailing retrace exit', long_cfg.exit_score_trailing))
                if i - long_cfg.adx_exit_lookback >= 0:
                    adx_now = long_adx[i]
                    adx_prev = long_adx[i - long_cfg.adx_exit_lookback]
                    if adx_now is not None and adx_prev is not None:
                        if np.isfinite(adx_now) and np.isfinite(adx_prev):
                            if adx_now < long_cfg.adx_exit_threshold and adx_now < adx_prev:
                                exit_score += long_cfg.exit_score_adx
                                exit_reasons.append(('ADX weakening', long_cfg.exit_score_adx))
                if long_atr[i] is not None and long_atr[i] > 0:
                    if close_prices[i] < open_prices[i]:
                        body = open_prices[i] - close_prices[i]
                        if body >= long_atr[i] * long_cfg.opposite_atr_body_mult:
                            exit_score += long_cfg.exit_score_opposite_candle
                            exit_reasons.append(
                                ('Strong opposite bearish candle', long_cfg.exit_score_opposite_candle),
                            )
                if (
                    long_exit_state['last_cross_index'] is not None
                    and i > long_exit_state['last_cross_index']
                    and long_cfg.post_cross_penalty_candles > 0
                ):
                    candles_since_cross = i - long_exit_state['last_cross_index']
                    if (
                        long_exit_state['last_cross_strongest_up_move_pct'] >= long_cfg.sharp_move_threshold_pct
                        and candles_since_cross < long_cfg.post_cross_penalty_candles
                        and long_exit_ema[i] < long_exit_ma50[i]
                    ):
                        exit_score -= long_cfg.post_cross_penalty_score
                        penalty_reason_text = f"Post-cross sharp-move penalty ({candles_since_cross} candles since cross, up-move={long_exit_state['last_cross_strongest_up_move_pct']:.2f}%)"
                        exit_reasons.append((penalty_reason_text, -long_cfg.post_cross_penalty_score))
                        if penalty_long_points is not None:
                            penalty_long_points.append((i, close_prices[i]))
                            if penalty_long_reasons is not None:
                                penalty_long_reasons[i] = f'LONG penalty marker\n{penalty_reason_text}\nScore impact: -{long_cfg.post_cross_penalty_score}'
                if exit_score >= long_cfg.exit_score_threshold:
                    long_exit_reason_text = build_score_reason_text(
                        'LONG EXIT SCORE REASONS',
                        exit_reasons,
                        exit_score,
                        long_cfg.exit_score_threshold,
                    )
                    close_all_longs = True
                    break
            if close_all_longs:
                long_positions_to_close = [p for p in context.positions[:] if p.side == 'long' and p.entry_index <= i]
                for p in long_positions_to_close:
                    close_price = open_prices[execution_i]
                    receipt = (yield StrategyDecision(
                        'close',
                        side=p.side,
                        reason=p.reason,
                        position_id=p.trade_id,
                        cooldown=long_cfg.cooldown_after_big_pnl,
                        settle_policy=True,
                        report_group='scale' if p.reason == 'scale_ma_strategy' else '',
                        metadata=position_tracking[p.trade_id],
                    ))
                    context = receipt.context
                    updates = receipt.result
                    _record_side_cooldown(cooldowns, 'long', updates)
                    if long_close_points is not None:
                        long_close_points.append((execution_i, close_price))
                        if long_close_reasons is not None:
                            long_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            if len(long_positions_to_close) > 1:
                                long_close_reasons[execution_i] = f'\n{long_exit_reason_text}\nBatch close: all open LONG positions closed together.'
                            else:
                                long_close_reasons[execution_i] = long_exit_reason_text
                    updates = None
                    if context.account.last_profit < 0:
                        consecutive_losses += 1
                        if consecutive_losses_month_stop_filter:
                            loss_streak_until_month_stop += 1
                            if (
                                consecutive_losses_stop_until_month > 0
                                and loss_streak_until_month_stop >= consecutive_losses_stop_until_month
                            ):
                                stop_trading_until_new_month_by_losses = True
                                loss_streak_until_month_stop = 0
                    else:
                        consecutive_losses = 0
                        if consecutive_losses_month_stop_filter:
                            loss_streak_until_month_stop = 0
                    if consecutive_losses >= 2:
                        skip_trades_left = 2
                        consecutive_losses = 0
                    if not context.account.trade_power:
                        cooldowns[p.side] = context.account.cooldown_until_index
        for _short_pass in (None,):
            if not short_ready:
                break
            if cfg.short_enabled and (not context.positions) and (i >= cooldowns['short']):
                if (
                    short_state['cross_seen']
                    and short_state['last_trade_cross_index'] != short_state['last_cross_index']
                ):
                    entry_score = 0
                    entry_reasons = []
                    if short_cfg.atr_filter == True:
                        if not _positive_finite(short_atr[i]) or not _positive_finite(short_atr_ma[i]):
                            continue
                        atr_ratio = short_atr[i] / short_atr_ma[i]
                        if atr_ratio < short_cfg.entry_atr_threshold:
                            continue
                    if short_state['last_cross_dir'] == 'bear' and short_state['last_cross_index'] is not None:
                        if i > short_state['last_cross_index']:
                            if close_prices[i] < short_ema_16[i]:
                                entry_score += short_cfg.entry_score_cross
                                entry_reasons.append(
                                    ('Bear cross confirmed below EMA16', short_cfg.entry_score_cross),
                                )
                    if short_ema_16[i] <= short_ma_50[i]:
                        entry_score += short_cfg.entry_score_ema_vs_ma50
                        entry_reasons.append(('EMA16 below/equal MA50', short_cfg.entry_score_ema_vs_ma50))
                    if short_ma_100[i] < short_ma_200[i]:
                        entry_score += short_cfg.entry_score_ma_trend
                        entry_reasons.append(('MA100 below MA200', short_cfg.entry_score_ma_trend))
                    if (
                        short_ma_distance > short_cfg.ma_distance_threshold
                        or last_candle_move > short_cfg.candle_move_threshold
                    ):
                        entry_score += short_cfg.entry_score_ma_distance_or_candle
                        entry_reasons.append(
                            ('Momentum strength (MA distance or candle move)', short_cfg.entry_score_ma_distance_or_candle),
                        )
                    if short_cfg.adx_filter == True:
                        if short_adx[i] != None and short_adx[i] >= short_cfg.entry_adx_threshold:
                            entry_score += short_cfg.entry_score_adx
                            entry_reasons.append(('ADX strength confirmation', short_cfg.entry_score_adx))
                    if short_cfg.volume_filter:
                        vol_now = volume_prices[i]
                        vol_avg15 = short_vol_avg_15_list[i]
                        if _positive_finite(vol_avg15) and vol_now >= short_cfg.volume_spike_multiplier * vol_avg15:
                            entry_score += short_cfg.entry_score_volume
                            entry_reasons.append(('Volume spike confirmation', short_cfg.entry_score_volume))
                    if i >= short_cfg.impulse_lookback:
                        impulse_pct = (close_prices[i - short_cfg.impulse_lookback] / close_prices[i] - 1.0) * 100
                        if impulse_pct > short_cfg.impulse_move_threshold_pct:
                            if short_atr[i] is not None and short_atr[i] > 0:
                                extension = (short_ema_16[i] - close_prices[i]) / short_atr[i]
                                overextended = extension > short_cfg.late_entry_atr_mult
                            else:
                                extension = (short_ema_16[i] - close_prices[i]) / short_ema_16[i]
                                overextended = extension > short_cfg.late_entry_ema_pct
                            body_now = close_prices[i] - open_prices[i]
                            body_prev = close_prices[i - 1] - open_prices[i - 1]
                            cooling = (
                                body_now >= 0
                                or (
                                    body_prev < 0
                                    and abs(body_now) < abs(body_prev) * short_cfg.late_entry_body_ratio
                                )
                            )
                            if overextended and cooling:
                                entry_score -= short_cfg.entry_late_penalty
                                entry_reasons.append(
                                    ('Late-entry penalty: overextended + cooling', -short_cfg.entry_late_penalty),
                                )
                    if entry_score >= short_cfg.entry_score_threshold:
                        if skip_logic and skip_trades_left > 0:
                            skip_trades_left -= 1
                            short_state['last_trade_cross_index'] = short_state['last_cross_index']
                            _display(verbose, f'⏭️ SKIP SHORT | skips left: {skip_trades_left}')
                            continue
                        entry_reason_text = build_score_reason_text(
                            'SHORT ENTRY SCORE REASONS',
                            entry_reasons,
                            entry_score,
                            short_cfg.entry_score_threshold,
                        )
                        receipt = (yield StrategyDecision(
                            'open',
                            side='short',
                            reason='ma_strategy',
                            allocation=short_cfg.trade_amount_percent,
                            leverage=_directional_leverage(
                                short_cfg,
                                context.account.balance + sum((p.margin for p in context.positions)),
                                context.account.tactical_balance,
                            ),
                        ))
                        context = receipt.context
                        updates = receipt.result
                        _record_side_cooldown(cooldowns, 'short', updates)
                        if updates is not None:
                            trade_reason = 'ma_strategy'
                            position = receipt.position
                            position_tracking[position.trade_id] = dict(
                                target_close_price_loss=position.entry_price,
                                highest_since_entry=max(position.entry_price, open_prices[execution_i]),
                                lowest_since_entry=min(position.entry_price, open_prices[execution_i]),
                            )
                            if short_open_points is not None:
                                short_open_points.append((execution_i, position.entry_price))
                                if short_open_reasons is not None:
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    short_open_reasons[execution_i] = entry_reason_text
                            short_state['last_trade_cross_index'] = short_state['last_cross_index']
                            updates = None
            if (
                short_cfg.scale_in_enabled
                and len(context.positions) < short_cfg.max_open_trades
                and context.positions
                and all((p.side == 'short' for p in context.positions))
                and i >= cooldowns['short']
            ):
                first_short_position = min(
                    (p for p in context.positions if p.side == 'short' and p.entry_index <= i),
                    key=lambda x: x.entry_index,
                    default=None,
                )
                if first_short_position is not None:
                    first_short_entry_price = first_short_position.entry_price
                    short_scale_entry_profit_trigger_price = first_short_entry_price * (1 - short_cfg.scale_entry_profit_trigger_pct)
                    short_scale_entry_loss_trigger_price = first_short_entry_price * (1 + short_cfg.scale_entry_loss_trigger_pct)
                    short_scale_entry_reason = None
                    if (
                        short_cfg.scale_entry_on_profit_enabled
                        and close_prices[i] <= short_scale_entry_profit_trigger_price
                    ):
                        short_scale_entry_reason = 'profit'
                    elif (
                        short_cfg.scale_entry_on_loss_enabled
                        and close_prices[i] >= short_scale_entry_loss_trigger_price
                    ):
                        short_scale_entry_reason = 'loss'
                    if short_scale_entry_reason == 'profit':
                        short_profit_scale_entry_attempts += 1
                    elif short_scale_entry_reason == 'loss':
                        short_loss_scale_entry_attempts += 1
                    short_profit_scale_entry_score = 0
                    if short_scale_entry_reason == 'profit' and short_cfg.profit_scale_entry_filter_enabled:
                        if short_ema_16[i] < short_ma_50[i]:
                            short_profit_scale_entry_score += 1
                        if short_ma_100[i] < short_ma_200[i]:
                            short_profit_scale_entry_score += 1
                        if i > 0 and close_prices[i] < open_prices[i] and (close_prices[i] < close_prices[i - 1]):
                            short_profit_scale_entry_score += 1
                        if short_atr[i] is not None and short_atr_ma[i] is not None and (short_atr_ma[i] > 0):
                            short_scale_entry_atr_ratio = short_atr[i] / short_atr_ma[i]
                            if short_scale_entry_atr_ratio >= short_cfg.profit_scale_entry_atr_ratio_min:
                                short_profit_scale_entry_score += 1
                        if short_cfg.volume_filter:
                            vol_now = volume_prices[i]
                            vol_avg15 = short_vol_avg_15_list[i]
                            if vol_now >= short_cfg.volume_spike_multiplier * vol_avg15:
                                short_profit_scale_entry_score += 2
                        if short_profit_scale_entry_score < short_cfg.profit_scale_entry_min_score:
                            short_filtered_profit_scale_entries += 1
                            short_scale_entry_reason = None
                    if short_scale_entry_reason is not None:
                        receipt = (yield StrategyDecision(
                            'scale',
                            side='short',
                            reason='scale_ma_strategy',
                            allocation=short_cfg.scale_entry_amount_percent,
                            leverage=_directional_leverage(
                                short_cfg,
                                context.account.balance + sum((p.margin for p in context.positions)),
                                context.account.tactical_balance,
                            ),
                        ))
                        context = receipt.context
                        updates = receipt.result
                        _record_side_cooldown(cooldowns, 'short', updates)
                        if updates is not None:
                            if short_scale_entry_reason == 'profit':
                                short_profit_scale_entries += 1
                            elif short_scale_entry_reason == 'loss':
                                short_loss_scale_entries += 1
                            trade_reason = 'scale_ma_strategy'
                            position = receipt.position
                            position_tracking[position.trade_id] = dict(
                                target_close_price_loss=position.entry_price,
                                highest_since_entry=max(position.entry_price, open_prices[execution_i]),
                                lowest_since_entry=min(position.entry_price, open_prices[execution_i]),
                            )
                            if short_open_points is not None:
                                short_open_points.append((execution_i, position.entry_price))
                                if short_open_reasons is not None:
                                    short_scale_entry_text = f'SHORT SCALE ENTRY\nOrder size: {short_cfg.scale_entry_amount_percent * 100:.2f}%\n'
                                    if short_scale_entry_reason == 'profit':
                                        short_scale_entry_text += f'Price moved -{short_cfg.scale_entry_profit_trigger_pct * 100:.2f}% from first SHORT entry.'
                                        if short_cfg.profit_scale_entry_filter_enabled:
                                            short_scale_entry_text += f'\nProfit filter score: {short_profit_scale_entry_score}/{short_cfg.profit_scale_entry_min_score}'
                                    elif short_scale_entry_reason == 'loss':
                                        short_scale_entry_text += f'Price moved +{short_cfg.scale_entry_loss_trigger_pct * 100:.2f}% from first SHORT entry.'
                                    short_scale_entry_text += '\n\n' + generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    short_open_reasons[execution_i] = short_scale_entry_text
                        updates = None
            close_all_shorts = False
            short_exit_reason_text = None
            for p in context.positions[:]:
                if p.side != 'short':
                    continue
                if p.entry_index is not None and p.entry_index > i:
                    continue
                exit_score = 0
                exit_reasons = []
                entry_price = p.entry_price
                if position_tracking[p.trade_id]['lowest_since_entry'] is None:
                    position_tracking[p.trade_id]['lowest_since_entry'] = entry_price
                if low_prices[i] < position_tracking[p.trade_id]['lowest_since_entry']:
                    position_tracking[p.trade_id]['lowest_since_entry'] = low_prices[i]
                if position_tracking[p.trade_id]['target_close_price_loss'] is not None:
                    loss_pct = (close_prices[i] - position_tracking[p.trade_id]['target_close_price_loss']) / position_tracking[p.trade_id]['target_close_price_loss']
                    if loss_pct >= short_cfg.loss_exit_pct_2:
                        exit_score += short_cfg.exit_score_loss_guard_2
                        exit_reasons.append(
                            (f'Loss guard triggered ({short_cfg.loss_exit_pct_2 * 100:.0f}%+ loss)', short_cfg.exit_score_loss_guard_2),
                        )
                    if loss_pct >= short_cfg.loss_exit_pct_1:
                        exit_score += short_cfg.exit_score_loss_guard_1
                        exit_reasons.append(
                            (f'Loss guard triggered ({short_cfg.loss_exit_pct_1 * 100:.0f}%+ loss)', short_cfg.exit_score_loss_guard_1),
                        )
                profit_pct = (entry_price - close_prices[i]) / entry_price
                if profit_pct >= short_cfg.profit_exit_pct_2:
                    exit_score += short_cfg.exit_score_profit_guard_2
                    exit_reasons.append(
                        (f'Profit guard triggered ({short_cfg.profit_exit_pct_2 * 100:.0f}%+ profit)', short_cfg.exit_score_profit_guard_2),
                    )
                if profit_pct >= short_cfg.profit_exit_pct_1:
                    exit_score += short_cfg.exit_score_profit_guard_1
                    exit_reasons.append(
                        (f'Profit guard triggered ({short_cfg.profit_exit_pct_1 * 100:.0f}%+ profit)', short_cfg.exit_score_profit_guard_1),
                    )
                if short_exit_ema[i] is not None and i - short_cfg.slope_window >= 0 and short_exit_ema[i - short_cfg.slope_window] is not None and short_exit_ema[i] > short_exit_ema[i - short_cfg.slope_window]:
                    exit_score += short_cfg.exit_score_ema_slope
                    exit_reasons.append(('EMA16 slope weakness (short)', short_cfg.exit_score_ema_slope))
                if short_exit_ema[i] is not None and short_exit_ma50[i] is not None and short_exit_ema[i] > short_exit_ma50[i]:
                    exit_score += short_cfg.exit_score_ema_cross
                    exit_reasons.append(('EMA16 crossed above MA50', short_cfg.exit_score_ema_cross))
                if short_exit_ma100[i] is not None and short_exit_ma200[i] is not None and short_exit_ma100[i] >= short_exit_ma200[i]:
                    exit_score += short_cfg.exit_score_ma_trend
                    exit_reasons.append(('MA100 above/equal MA200', short_cfg.exit_score_ma_trend))
                if p.entry_index is not None and i > p.entry_index:
                    if position_tracking[p.trade_id]['lowest_since_entry'] <= entry_price * (1 - short_cfg.trail_activate_pct):
                        if close_prices[i] >= position_tracking[p.trade_id]['lowest_since_entry'] * (1 + short_cfg.trail_retrace_pct):
                            exit_score += short_cfg.exit_score_trailing
                            exit_reasons.append(('Trailing retrace exit', short_cfg.exit_score_trailing))
                if i - short_cfg.adx_exit_lookback >= 0:
                    adx_now = short_adx[i]
                    adx_prev = short_adx[i - short_cfg.adx_exit_lookback]
                    if adx_now is not None and adx_prev is not None:
                        if np.isfinite(adx_now) and np.isfinite(adx_prev):
                            if adx_now < short_cfg.adx_exit_threshold and adx_now < adx_prev:
                                exit_score += short_cfg.exit_score_adx
                                exit_reasons.append(('ADX weakening', short_cfg.exit_score_adx))
                if short_atr[i] is not None and short_atr[i] > 0:
                    if close_prices[i] > open_prices[i]:
                        body = close_prices[i] - open_prices[i]
                        if body >= short_atr[i] * short_cfg.opposite_atr_body_mult:
                            exit_score += short_cfg.exit_score_opposite_candle
                            exit_reasons.append(
                                ('Strong opposite bullish candle', short_cfg.exit_score_opposite_candle),
                            )
                if (
                    short_exit_state['last_cross_index'] is not None
                    and i > short_exit_state['last_cross_index']
                    and short_cfg.post_cross_penalty_candles > 0
                ):
                    candles_since_cross = i - short_exit_state['last_cross_index']
                    if (
                        short_exit_state['last_cross_strongest_down_move_pct'] >= short_cfg.sharp_move_threshold_pct
                        and candles_since_cross < short_cfg.post_cross_penalty_candles
                        and short_exit_ema[i] > short_exit_ma50[i]
                    ):
                        exit_score -= short_cfg.post_cross_penalty_score
                        penalty_reason_text = f"Post-cross sharp-move penalty ({candles_since_cross} candles since cross, down-move={short_exit_state['last_cross_strongest_down_move_pct']:.2f}%)"
                        exit_reasons.append((penalty_reason_text, -short_cfg.post_cross_penalty_score))
                        if penalty_short_points is not None:
                            penalty_short_points.append((i, close_prices[i]))
                            if penalty_short_reasons is not None:
                                penalty_short_reasons[i] = f'SHORT penalty marker\n{penalty_reason_text}\nScore impact: -{short_cfg.post_cross_penalty_score}'
                if exit_score >= short_cfg.exit_score_threshold:
                    short_exit_reason_text = build_score_reason_text(
                        'SHORT EXIT SCORE REASONS',
                        exit_reasons,
                        exit_score,
                        short_cfg.exit_score_threshold,
                    )
                    close_all_shorts = True
                    break
            if close_all_shorts:
                short_positions_to_close = [p for p in context.positions[:] if p.side == 'short' and p.entry_index <= i]
                for p in short_positions_to_close:
                    close_price = open_prices[execution_i]
                    receipt = (yield StrategyDecision(
                        'close',
                        side=p.side,
                        reason=p.reason,
                        position_id=p.trade_id,
                        cooldown=short_cfg.cooldown_after_big_pnl,
                        settle_policy=True,
                        report_group='scale' if p.reason == 'scale_ma_strategy' else '',
                        metadata=position_tracking[p.trade_id],
                    ))
                    context = receipt.context
                    updates = receipt.result
                    _record_side_cooldown(cooldowns, 'short', updates)
                    if short_close_points is not None:
                        short_close_points.append((execution_i, close_price))
                        if short_close_reasons is not None:
                            short_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            if len(short_positions_to_close) > 1:
                                short_close_reasons[execution_i] = f'\n{short_exit_reason_text}\nBatch close: all open SHORT positions closed together.'
                            else:
                                short_close_reasons[execution_i] = short_exit_reason_text
                    updates = None
                    if context.account.last_profit < 0:
                        consecutive_losses += 1
                        if consecutive_losses_month_stop_filter:
                            loss_streak_until_month_stop += 1
                            if (
                                consecutive_losses_stop_until_month > 0
                                and loss_streak_until_month_stop >= consecutive_losses_stop_until_month
                            ):
                                stop_trading_until_new_month_by_losses = True
                                loss_streak_until_month_stop = 0
                    else:
                        consecutive_losses = 0
                        if consecutive_losses_month_stop_filter:
                            loss_streak_until_month_stop = 0
                    if consecutive_losses >= 2:
                        skip_trades_left = 2
                        consecutive_losses = 0
                    if not context.account.trade_power:
                        cooldowns[p.side] = context.account.cooldown_until_index

    def on_protective_exit(context, receipt):
        nonlocal loss_streak_until_month_stop, stop_trading_until_new_month_by_losses
        i = context.index
        execution_i = i + 1
        p = receipt.position
        _record_side_cooldown(cooldowns, p.side, receipt.result)
        liq_updates = receipt.result
        if p.side == 'long':
            if consecutive_losses_month_stop_filter:
                loss_streak_until_month_stop += 1
                if (
                    consecutive_losses_stop_until_month > 0
                    and loss_streak_until_month_stop >= consecutive_losses_stop_until_month
                ):
                    stop_trading_until_new_month_by_losses = True
                    loss_streak_until_month_stop = 0
            if long_close_points is not None:
                long_close_points.append((i, liq_updates['close_price']))
                if long_close_reasons is not None:
                    liq_reason_text = 'LONG CLOSE - LIQUIDATION\nReason: position was force-closed by the liquidation rule.\n\n' + generate_close_reason_text(p.trade_id, {**p.to_dict(), **liq_updates})
                    long_close_reasons[i] = liq_reason_text
        elif p.side == 'short':
            if consecutive_losses_month_stop_filter:
                loss_streak_until_month_stop += 1
                if (
                    consecutive_losses_stop_until_month > 0
                    and loss_streak_until_month_stop >= consecutive_losses_stop_until_month
                ):
                    stop_trading_until_new_month_by_losses = True
                    loss_streak_until_month_stop = 0
            if short_close_points is not None:
                short_close_points.append((i, liq_updates['close_price']))
                if short_close_reasons is not None:
                    liq_reason_text = 'SHORT CLOSE - LIQUIDATION\nReason: position was force-closed by the liquidation rule.\n\n' + generate_close_reason_text(p.trade_id, {**p.to_dict(), **liq_updates})
                    short_close_reasons[i] = liq_reason_text

    def on_finish():
        return {
            'long_filtered_profit_scale_entries': long_filtered_profit_scale_entries,
            'long_loss_scale_entries': long_loss_scale_entries,
            'long_loss_scale_entry_attempts': long_loss_scale_entry_attempts,
            'long_profit_scale_entries': long_profit_scale_entries,
            'long_profit_scale_entry_attempts': long_profit_scale_entry_attempts,
            'short_filtered_profit_scale_entries': short_filtered_profit_scale_entries,
            'short_loss_scale_entries': short_loss_scale_entries,
            'short_loss_scale_entry_attempts': short_loss_scale_entry_attempts,
            'short_profit_scale_entries': short_profit_scale_entries,
            'short_profit_scale_entry_attempts': short_profit_scale_entry_attempts,
        }

    return before_candle, on_candle, on_protective_exit, on_finish, position_tracking.get

@output_session
def ma_strategy(
    tune: dict = None,
    start="2025-01-01",
    end="2026-02-23",
    *,
    show_chart=None,
    chart_file=None,
    verbose=None,
    write_trades=None,
    write_excel=True,
    output_dir="outputs/ma/backtest",
    use_indicator_warmup=True,
    indicator_warmup_candles=None,
    research=False,
    data_file=None,
    timeframe=None,
    trace=False,
    plot_max_candles=None,
):
    from strategies.ma.backtest import run_ma_backtest
    return run_ma_backtest(tune, start, end, show_chart=show_chart, chart_file=chart_file,
        verbose=verbose, write_trades=write_trades, write_excel=write_excel,
        output_dir=output_dir, use_indicator_warmup=use_indicator_warmup,
        indicator_warmup_candles=indicator_warmup_candles, research=research,
        data_file=data_file or DATA_FILE, timeframe=timeframe or TIMEFRAME,
        trace=trace, plot_max_candles=plot_max_candles)

def _parse_bound(value):
    """Accept either a signed candle index or an ISO date string."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _parse_set_overrides(items):
    overrides = {}
    for item in items or ():
        if "=" not in item:
            raise ValueError(f"--set expects NAME=VALUE, got: {item}")
        name, raw_value = item.split("=", 1)
        name = name.strip()
        if not name:
            raise ValueError("--set parameter name cannot be empty")
        try:
            value = json.loads(raw_value)
        except json.JSONDecodeError:
            value = raw_value
        overrides[name] = value
    return normalize_ma_strategy_tune(overrides, source="--set")


def _json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"cannot serialize {type(value).__name__}")


CLI_DEFAULTS = {'start': '2025-01-01', 'end': '2026-02-23'}


def build_parser():
    from strategies._shared.cli import build_parser as shared_parser
    return shared_parser('ma')


def main(argv=None):
    from strategies._shared.cli import main as shared_main
    shared_main('ma', argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


# Legacy imports delegate to lazy, detached config views.
def __getattr__(name):
    if name in {"FULL_PARAM_GRID", "FOCUSED_PARAM_GRID", "LEGACY_FOCUSED_PARAM_GRID", "PARAMETER_PROFILES", "PHASE_A_GRID", "param_grid"}:
        import strategies.ma.config as config
        return getattr(config, name)
    raise AttributeError(name)


# Strategy-owned optimizer capabilities; no execution or signal changes.
from strategies.ma.config import (
    optimizer_candidate_defaults, optimizer_directional_keys,
    optimizer_materialize_search_space, optimizer_auto_search_space,
    OPTIMIZER_CAPABILITIES,
)
STAGED_PHASES = STAGED_AUTO_PHASES
from optimizer_defaults import DEFAULT_EXECUTION_SCENARIOS as EXECUTION_SCENARIOS

REQUIRES_PROFILE_SOURCES = True

from strategies.ma.config import optimizer_inherited_parameter, optimizer_scope_search
