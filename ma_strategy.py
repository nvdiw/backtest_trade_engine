from strategy_workspace import output_path, claim_output, assert_strategy_path, output_session
# NOTE: Strategy executes With candle Open prices, High prices, Low prices, Close prices

import argparse
from collections import OrderedDict
from dataclasses import asdict
import json
from pathlib import Path
import sys
import numpy as np

from indicators import Indicator
from fetch_calculate_data import DATA_FILE
from runtime_settings import add_runtime_arguments, configure_runtime, runtime_session, add_chart_arguments, chart_options
from trade_engine import AccountState, Position, TradeEngine
from run_reporting import serialize_result
from generate_reason_text import generate_entry_reason_text, generate_close_reason_text
from ma_strategy_config import (
    build_ma_strategy_config,
    load_ma_strategy_tune,
    normalize_ma_strategy_tune,
    directional_config,
    DIRECTIONAL_FIELDS,
    FULL_PARAM_GRID, FOCUSED_PARAM_GRID, PARAMETER_PROFILES, param_grid,
    STAGED_AUTO_PHASES,
)

OPTIMIZER_PARAMETER_GROUPS = {
    'moving_averages': tuple(key for key in FULL_PARAM_GRID if key.startswith(('ema_', 'ma_'))),
    'atr_adx': tuple(key for key in FULL_PARAM_GRID if 'atr' in key or 'adx' in key),
    **{name: tuple(PARAMETER_PROFILES[profile]) for name, profile in STAGED_AUTO_PHASES},
}

DEFAULT_BEST_PARAMS_PATH = output_path("ma_strategy:ma_strategy", "optimize") / "best_params.json"
TIMEFRAME = "auto"
DISPLAY_NAME = 'MA Strategy'
SYMBOL = None

# Shared adapter hooks, matching every other strategy plug-in.
build_strategy_config = build_ma_strategy_config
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


_INDICATOR_CACHE_LIMIT = 64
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
        cache.move_to_end(key)
        return cache[key]
    value = builder()
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > _INDICATOR_CACHE_LIMIT:
        cache.popitem(last=False)
    return value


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
        return original_cache(kind, (history_start, key), builder)
    indicator = Indicator(close, period=None)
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
    candidate = dict(params)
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

# Main Trading Logic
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
):
    """Run the MA strategy over ``start`` (inclusive) to ``end`` (exclusive).

    ``start`` and ``end`` may be date strings (``YYYY-MM-DD``) or candle indices.
    """

    # detect optimization mode early so we can disable I/O and heavy bookkeeping
    optimize = bool(tune.get('optimize')) if tune else False
    if verbose is None:
        verbose = not optimize
    if show_chart is None:
        show_chart = not optimize
    if write_trades is None:
        write_trades = not optimize
    show_chart = bool(show_chart) and not optimize
    write_trades = bool(write_trades) and not optimize
    if show_chart and not chart_file:
        chart_file = str(Path(output_dir) / 'chart.png')
    render_chart = (show_chart or bool(chart_file)) and not optimize
    if not optimize:
        claim_output(output_dir, 'ma_strategy:ma_strategy', 'backtest')

    cfg = build_ma_strategy_config(tune)
    long_cfg = directional_config(cfg, 'long')
    short_cfg = directional_config(cfg, 'short')
    independent_directions = long_cfg != short_cfg or not (cfg.long_enabled and cfg.short_enabled)
    cooldowns = {'long': -1, 'short': -1}
    # Load preceding candles only to seed rolling/Wilder indicators. They are
    # excluded from trading, reporting, charts, and performance statistics.
    required_warmup = required_indicator_warmup(cfg)
    indicator_warmup = (
        max(required_warmup, int(indicator_warmup_candles or 0))
        if use_indicator_warmup else 0
    )
    market = TradeEngine.load_market_data(
        start=start,
        end=end,
        warmup_candles=indicator_warmup,
        data_file=data_file or DATA_FILE,
        timeframe=timeframe or TIMEFRAME,
    )
    start = market["start"]
    end = market["end"]
    lst_month_starts = market["month_starts"]
    open_prices = market["open_prices"]
    close_prices = market["close_prices"]
    open_times = market["open_times"]
    close_times = market["close_times"]
    low_prices = market["low_prices"]
    high_prices = market["high_prices"]
    volume_prices = market["volume_prices"]
    history_close_prices = market["history_close_prices"]
    history_low_prices = market["history_low_prices"]
    history_high_prices = market["history_high_prices"]
    history_volume_prices = market["history_volume_prices"]
    warmup_offset = market["warmup_offset"]

    market_file = Path(market.get('data_file', data_file or DATA_FILE))
    data_stat = market_file.stat()
    range_key = (str(market_file.resolve()), data_stat.st_mtime_ns, data_stat.st_size, market["data_start"], market["end"], warmup_offset)

    def _cached_indicator(kind, key, builder):
        return _get_cached_indicator(kind, range_key, key, builder)

    # ---- settings ----
    balance = cfg.balance
    leverage = cfg.leverage
    trade_amount_percent = cfg.trade_amount_percent
    scale_entry_amount_percent = cfg.scale_entry_amount_percent
    scale_entry_profit_trigger_pct = cfg.scale_entry_profit_trigger_pct
    scale_entry_loss_trigger_pct = cfg.scale_entry_loss_trigger_pct
    save_money = cfg.save_money
    safe_leverage_low = cfg.safe_leverage_low
    safe_leverage_med = cfg.safe_leverage_med
    safe_leverage_high = cfg.safe_leverage_high
    safe_leverage_balance_pct_low = cfg.safe_leverage_balance_pct_low
    safe_leverage_balance_pct_med = cfg.safe_leverage_balance_pct_med
    safe_leverage_balance_pct_high = cfg.safe_leverage_balance_pct_high
    save_money_recover_trigger_pct = cfg.save_money_recover_trigger_pct
    monthly_profit_percent_stop_trade = cfg.monthly_profit_percent_stop_trade
    monthly_loss_percent_stop_trade = cfg.monthly_loss_percent_stop_trade
    monthly_compound = cfg.monthly_compound
    monthly_profit_close_filter = cfg.monthly_profit_close_filter
    monthly_loss_close_filter = cfg.monthly_loss_close_filter
    scale_entry_on_profit_enabled = cfg.scale_entry_on_profit_enabled
    scale_entry_on_loss_enabled = cfg.scale_entry_on_loss_enabled
    scale_in_enabled = cfg.scale_in_enabled
    profit_scale_entry_filter_enabled = cfg.profit_scale_entry_filter_enabled
    profit_scale_entry_min_score = cfg.profit_scale_entry_min_score
    profit_scale_entry_atr_ratio_min = cfg.profit_scale_entry_atr_ratio_min
    adx_filter = cfg.adx_filter
    volume_filter = cfg.volume_filter
    atr_filter = cfg.atr_filter
    consecutive_losses_month_stop_filter = cfg.consecutive_losses_month_stop_filter
    skip_logic = cfg.skip_logic
    max_open_trades = cfg.max_open_trades
    cooldown_after_big_pnl = cfg.cooldown_after_big_pnl
    cooldown_until_index = -1
    ma_distance_threshold = cfg.ma_distance_threshold
    candle_move_threshold = cfg.candle_move_threshold
    impulse_move_threshold_pct = cfg.impulse_move_threshold_pct
    impulse_lookback = cfg.impulse_lookback
    late_entry_atr_mult = cfg.late_entry_atr_mult
    late_entry_body_ratio = cfg.late_entry_body_ratio
    late_entry_ema_pct = cfg.late_entry_ema_pct
    entry_score_threshold = cfg.entry_score_threshold
    exit_score_threshold = cfg.exit_score_threshold
    slope_window = cfg.slope_window
    trail_activate_pct = cfg.trail_activate_pct
    trail_retrace_pct = cfg.trail_retrace_pct
    loss_exit_pct_1 = cfg.loss_exit_pct_1
    loss_exit_pct_2 = cfg.loss_exit_pct_2
    profit_exit_pct_1 = cfg.profit_exit_pct_1
    profit_exit_pct_2 = cfg.profit_exit_pct_2
    loss_lock_step_pct = cfg.loss_lock_step_pct
    adx_exit_threshold = cfg.adx_exit_threshold
    adx_exit_lookback = cfg.adx_exit_lookback
    entry_adx_threshold = cfg.entry_adx_threshold
    entry_atr_threshold = cfg.entry_atr_threshold
    opposite_atr_body_mult = cfg.opposite_atr_body_mult
    sharp_move_threshold_pct = cfg.sharp_move_threshold_pct
    sharp_move_lookback_candles = cfg.sharp_move_lookback_candles
    post_cross_penalty_candles = cfg.post_cross_penalty_candles
    consecutive_losses_stop_until_month = cfg.consecutive_losses_stop_until_month
    period_adx = cfg.period_adx
    period_atr = cfg.period_atr
    period_atr_ma = cfg.period_atr_ma
    period_vol_avg = cfg.period_vol_avg
    period_rsi = cfg.period_rsi
    volume_spike_multiplier = cfg.volume_spike_multiplier
    plot_max_candles = cfg.plot_max_candles
    plot_end_offset = cfg.plot_end_offset
    plot_step_candles = cfg.plot_step_candles
    plot_min_zoom_candles = cfg.plot_min_zoom_candles
    plot_max_render_candles = cfg.plot_max_render_candles
    plot_zoom_in_factor = cfg.plot_zoom_in_factor
    plot_zoom_out_factor = cfg.plot_zoom_out_factor
    plot_window_width_scale = cfg.plot_window_width_scale
    plot_window_height_scale = cfg.plot_window_height_scale
    plot_drag_preview_factor = cfg.plot_drag_preview_factor
    plot_drag_update_interval_ms = cfg.plot_drag_update_interval_ms
    plot_yscale_drag_sensitivity = cfg.plot_yscale_drag_sensitivity
    plot_post_cross_penalty_markers = cfg.plot_post_cross_penalty_markers
    entry_score_cross = cfg.entry_score_cross
    entry_score_ema_vs_ma50 = cfg.entry_score_ema_vs_ma50
    entry_score_ma_trend = cfg.entry_score_ma_trend
    entry_score_ma_distance_or_candle = cfg.entry_score_ma_distance_or_candle
    entry_score_adx = cfg.entry_score_adx
    entry_score_volume = cfg.entry_score_volume
    entry_late_penalty = cfg.entry_late_penalty
    exit_score_loss_guard_1 = cfg.exit_score_loss_guard_1
    exit_score_loss_guard_2 = cfg.exit_score_loss_guard_2
    exit_score_profit_guard_1 = cfg.exit_score_profit_guard_1
    exit_score_profit_guard_2 = cfg.exit_score_profit_guard_2
    exit_score_ema_slope = cfg.exit_score_ema_slope
    exit_score_ema_cross = cfg.exit_score_ema_cross
    exit_score_ma_trend = cfg.exit_score_ma_trend
    exit_score_trailing = cfg.exit_score_trailing
    exit_score_adx = cfg.exit_score_adx
    exit_score_opposite_candle = cfg.exit_score_opposite_candle
    post_cross_penalty_score = cfg.post_cross_penalty_score
    fee_rate = cfg.fee_rate
    slippage_rate = cfg.slippage_rate
    funding_rate_per_8h = cfg.funding_rate_per_8h
    maintenance_margin_rate = cfg.maintenance_margin_rate
    liquidation_fee_rate = cfg.liquidation_fee_rate
    rsi_trade_monthly_filter_on = cfg.rsi_trade_monthly_filter_on
    rsi_long_open_monthly_profit = cfg.rsi_long_open_monthly_profit
    rsi_long_close_monthly_profit = cfg.rsi_long_close_monthly_profit
    rsi_short_open_monthly_profit = cfg.rsi_short_open_monthly_profit
    rsi_short_close_monthly_profit = cfg.rsi_short_close_monthly_profit
    rsi_long_tp_pct = cfg.rsi_long_tp_pct
    rsi_long_sl_pct = cfg.rsi_long_sl_pct
    rsi_short_tp_pct = cfg.rsi_short_tp_pct
    rsi_short_sl_pct = cfg.rsi_short_sl_pct
    rsi_max_open_trades = cfg.rsi_max_open_trades
    rsi_trade_amount_percent = cfg.rsi_trade_amount_percent
    rsi_leverage = cfg.rsi_leverage
    rsi_cooldown_bars = cfg.rsi_cooldown_bars
    rsi_cooldown_filter = cfg.rsi_cooldown_filter
    lowest_rsi_last_n_value = cfg.lowest_rsi_last_n_value
    highest_rsi_last_n_value = cfg.highest_rsi_last_n_value
    rsi_entry_buffer = cfg.rsi_entry_buffer
    rsi_distance_threshold = cfg.rsi_distance_threshold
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

    def strongest_directional_moves_pct(prices, start_idx, end_idx):
        """Measure strongest ordered up/down moves with vectorized accumulators."""
        if end_idx <= start_idx:
            return 0.0, 0.0

        window = np.asarray(prices[start_idx:end_idx + 1], dtype=float)
        window = window[np.isfinite(window) & (window > 0)]
        if window.size < 2:
            return 0.0, 0.0

        running_min = np.minimum.accumulate(window)
        running_max = np.maximum.accumulate(window)
        max_up_move_pct = float(np.max(window / running_min - 1.0) * 100.0)
        max_down_move_pct = float(np.max(running_max / window - 1.0) * 100.0)
        return max_up_move_pct, max_down_move_pct

    # ---- setting end ----
    multi_position_enabled = max_open_trades > 1
    TradeEngine.display(
        multi_position_enabled and verbose,
        f"ℹ️ Multi-position mode enabled (max_open_trades={max_open_trades}).",
    )


    total_wins = 0
    total_liquids = 0
    total_wins_long = 0
    total_wins_short = 0
    total_losses = 0
    total_long = 0
    total_short = 0
    total_profit_percent = 0
    deducting_fee_total = 0
    count_closed_orders = 0
    profit_percent_per_month = 0
    consecutive_losses = 0
    loss_streak_until_month_stop = 0
    stop_trading_until_new_month_by_losses = False
    skip_trades_left = 0
    max_drawdown = 0

    # ===================== SCALE VARIABLES =====================
    # SCALE ENTRY STATISTICS - LONG
    # ==========================================================

    # Triggered opportunities
    long_profit_scale_entry_attempts = 0
    long_loss_scale_entry_attempts = 0

    # Rejected by filters
    long_filtered_profit_scale_entries = 0

    # Executed entries
    long_profit_scale_entries = 0
    long_loss_scale_entries = 0


    # ==========================================================
    # SCALE ENTRY STATISTICS - SHORT
    # ==========================================================

    # Triggered opportunities
    short_profit_scale_entry_attempts = 0
    short_loss_scale_entry_attempts = 0

    # Rejected by filters
    short_filtered_profit_scale_entries = 0

    # Executed entries
    short_profit_scale_entries = 0
    short_loss_scale_entries = 0


    # ==========================================================
    # SCALE PERFORMANCE - LONG
    # ==========================================================

    scale_ma_long_total = 0
    scale_ma_long_wins = 0
    scale_ma_long_losses = 0
    scale_ma_long_total_profit = 0.0


    # ==========================================================
    # SCALE PERFORMANCE - SHORT
    # ==========================================================

    scale_ma_short_total = 0
    scale_ma_short_wins = 0
    scale_ma_short_losses = 0
    scale_ma_short_total_profit = 0.0



    # ========== RSI LONG STATS INIT ==========
    rsi_long_total = 0
    rsi_long_wins = 0
    rsi_long_losses = 0
    rsi_long_total_profit = 0.0

    # ========== RSI SHORT STATS INIT ==========
    rsi_short_total = 0
    rsi_short_wins = 0
    rsi_short_losses = 0
    rsi_short_total_profit = 0.0

    # rsi_profit_calculator
    rsi_profit_calculator = 0

    lst_profit_percent_per_month = []
    monthly_stop_reasons = []
    pending_monthly_stop_reason = None
    pending_monthly_stop_value = 0.0

    equity_curve = []
    profits_lst = []
    long_profits = []
    short_profits = []
    long_fees = []
    short_fees = []
    long_durations_minutes = []
    short_durations_minutes = []
    long_liquidations = 0
    short_liquidations = 0
    research_month_end_equity = {}
    chart_state = TradeEngine.create_chart_state(
        optimize=optimize,
        plot_penalties=plot_post_cross_penalty_markers,
        enabled=render_chart,
    )
    chart_data = chart_state["chart_data"]
    long_open_points = chart_state["long_open_points"]
    long_close_points = chart_state["long_close_points"]
    short_open_points = chart_state["short_open_points"]
    short_close_points = chart_state["short_close_points"]
    long_open_reasons = chart_state["long_open_reasons"]
    long_close_reasons = chart_state["long_close_reasons"]
    short_open_reasons = chart_state["short_open_reasons"]
    short_close_reasons = chart_state["short_close_reasons"]
    penalty_long_points = chart_state["penalty_long_points"]
    penalty_short_points = chart_state["penalty_short_points"]
    penalty_long_reasons = chart_state["penalty_long_reasons"]
    penalty_short_reasons = chart_state["penalty_short_reasons"]

    open_positions = []
    next_trade_id = 1
    atr_ratio = None

    # ---- Cross & Exit state and parameters ----
    cross_seen = False               # whether EMA16/MA50 have crossed at least once
    last_cross_dir = None           # 'bull' or 'bear'
    last_cross_index = None
    last_cross_strongest_up_move_pct = 0.0
    last_cross_strongest_down_move_pct = 0.0
    last_trade_cross_index = None   # index of the cross used to open the last trade
    trade_power = True

    # variables of rsi on monthly filter
    rsi_last_index_stop_loss_bar = 0
    rsi_in_cooldown = False
    rsi_cooldowns = {'long': dict(rsi_in_cooldown=False, rsi_last_index_stop_loss_bar=0)}
    rsi_cooldowns['short'] = dict(rsi_cooldowns['long']) if independent_directions else rsi_cooldowns['long']

    balance_without_fee = balance
    first_balance = balance
    tactical_balance = first_balance

    first_open_time = open_times[0]
    last_close_time = close_times[-1]

    long_arrays = _side_indicators(long_cfg, market, _cached_indicator, indicator_warmup_candles)
    short_arrays = _side_indicators(short_cfg, market, _cached_indicator, indicator_warmup_candles)
    long_ema_16 = long_arrays['ema_16']
    long_ma_50 = long_arrays['ma_50']
    long_ma_100 = long_arrays['ma_100']
    long_ma_200 = long_arrays['ma_200']
    long_adx = long_arrays['adx']
    long_atr = long_arrays['atr']
    long_atr_ma = long_arrays['atr_ma']
    long_vol_avg_15_list = long_arrays['vol_avg_15_list']
    long_rsi_list = long_arrays['rsi_list']
    short_ema_16 = short_arrays['ema_16']
    short_ma_50 = short_arrays['ma_50']
    short_ma_100 = short_arrays['ma_100']
    short_ma_200 = short_arrays['ma_200']
    short_adx = short_arrays['adx']
    short_atr = short_arrays['atr']
    short_atr_ma = short_arrays['atr_ma']
    short_vol_avg_15_list = short_arrays['vol_avg_15_list']
    short_rsi_list = short_arrays['rsi_list']
    long_state = _new_cross_state()
    shared_cross = all(getattr(long_cfg, name) == getattr(short_cfg, name) for name in ('ema_16_period', 'ma_50_period', 'sharp_move_lookback_candles'))
    short_state = long_state if shared_cross and not independent_directions else _new_cross_state()

    ema_16 = long_ema_16
    ma_50 = long_ma_50
    ma_100 = long_ma_100
    ma_200 = long_ma_200
    adx = long_adx
    atr = long_atr
    atr_ma = long_atr_ma
    vol_avg_15_list = long_vol_avg_15_list
    rsi_list = long_rsi_list
    ema_16_period = long_cfg.ema_16_period
    ma_50_period = long_cfg.ma_50_period
    ma_100_period = long_cfg.ma_100_period
    ma_200_period = long_cfg.ma_200_period
    long_cross_events = _cached_indicator('sharp_moves', (long_cfg.ema_16_period, long_cfg.ma_50_period, long_cfg.sharp_move_lookback_candles, required_indicator_warmup(long_cfg), int(indicator_warmup_candles or 0)), lambda: _side_cross_events(long_arrays, close_prices, long_cfg.sharp_move_lookback_candles))
    short_cross_events = _cached_indicator('sharp_moves', (short_cfg.ema_16_period, short_cfg.ma_50_period, short_cfg.sharp_move_lookback_candles, required_indicator_warmup(short_cfg), int(indicator_warmup_candles or 0)), lambda: _side_cross_events(short_arrays, close_prices, short_cfg.sharp_move_lookback_candles))

    # ---- MANAGE TRADES ----
    trade_engine = TradeEngine(
        market=market, strategy_name=DISPLAY_NAME, symbol=SYMBOL,
        first_balance=first_balance,
        monthly_profit_percent_stop_trade=monthly_profit_percent_stop_trade,
        monthly_loss_percent_stop_trade=monthly_loss_percent_stop_trade,
        tactical_balance=tactical_balance,
        monthly_profit_close_filter=monthly_profit_close_filter,
        monthly_loss_close_filter=monthly_loss_close_filter,
        monthly_compound=monthly_compound,
        leverage=leverage,
        safe_leverage_low=safe_leverage_low,
        safe_leverage_med=safe_leverage_med,
        safe_leverage_high=safe_leverage_high,
        safe_leverage_balance_pct_low=safe_leverage_balance_pct_low,
        safe_leverage_balance_pct_med=safe_leverage_balance_pct_med,
        safe_leverage_balance_pct_high=safe_leverage_balance_pct_high,
        save_money_recover_trigger_pct=save_money_recover_trigger_pct,
        verbose=verbose,
        optimize=optimize,
        write_trades=write_trades,
        write_excel=write_excel,
        output_dir=output_dir,
        track_equity_curve=render_chart,
        fee_rate=fee_rate,
        slippage_rate=slippage_rate,
        funding_rate_per_8h=funding_rate_per_8h,
        maintenance_margin_rate=maintenance_margin_rate,
        liquidation_fee_rate=liquidation_fee_rate,
    )

    def capture_account_state():
        return AccountState(
            balance=balance,
            balance_without_fee=balance_without_fee,
            tactical_balance=tactical_balance,
            deducting_fee_total=deducting_fee_total,
            profits_lst=profits_lst,
            total_profit_percent=total_profit_percent,
            count_closed_orders=count_closed_orders,
            equity_curve=equity_curve,
            max_drawdown=max_drawdown,
            total_wins=total_wins,
            total_wins_long=total_wins_long,
            total_wins_short=total_wins_short,
            total_losses=total_losses,
            total_long=total_long,
            total_short=total_short,
            cooldown_until_index=cooldown_until_index,
            profit_percent_per_month=profit_percent_per_month,
            save_money=save_money,
            trade_power=trade_power,
            total_liquids=total_liquids,
            long_profits=long_profits,
            short_profits=short_profits,
            long_fees=long_fees,
            short_fees=short_fees,
            long_durations_minutes=long_durations_minutes,
            short_durations_minutes=short_durations_minutes,
            long_liquidations=long_liquidations,
            short_liquidations=short_liquidations,
        )

    def apply_account_state(account, side=None):
        nonlocal balance, balance_without_fee, tactical_balance
        nonlocal deducting_fee_total, profits_lst, total_profit_percent
        nonlocal count_closed_orders, equity_curve, max_drawdown
        nonlocal total_wins, total_wins_long, total_wins_short, total_losses
        nonlocal total_long, total_short, cooldown_until_index
        nonlocal profit_percent_per_month, save_money, trade_power, total_liquids
        nonlocal long_profits, short_profits, long_fees, short_fees
        nonlocal long_durations_minutes, short_durations_minutes
        nonlocal long_liquidations, short_liquidations
        balance = account.balance
        balance_without_fee = account.balance_without_fee
        tactical_balance = account.tactical_balance
        deducting_fee_total = account.deducting_fee_total
        profits_lst = account.profits_lst
        total_profit_percent = account.total_profit_percent
        count_closed_orders = account.count_closed_orders
        equity_curve = account.equity_curve
        max_drawdown = account.max_drawdown
        total_wins = account.total_wins
        total_wins_long = account.total_wins_long
        total_wins_short = account.total_wins_short
        total_losses = account.total_losses
        total_long = account.total_long
        total_short = account.total_short
        cooldown_until_index = account.cooldown_until_index
        if side is not None:
            cooldowns[side] = account.cooldown_until_index
            if not independent_directions:
                cooldowns['long'] = cooldowns['short'] = account.cooldown_until_index
        profit_percent_per_month = account.profit_percent_per_month
        save_money = account.save_money
        trade_power = account.trade_power
        total_liquids = account.total_liquids
        long_profits = account.long_profits
        short_profits = account.short_profits
        long_fees = account.long_fees
        short_fees = account.short_fees
        long_durations_minutes = account.long_durations_minutes
        short_durations_minutes = account.short_durations_minutes
        long_liquidations = account.long_liquidations
        short_liquidations = account.short_liquidations

    # you can use times for open/close orders
    # # ---- time filter mask (13:30 UTC close time) ----
    # close_times_utc = pd.to_datetime(close_times, utc=True)
    # time_1330_mask = (close_times_utc.hour == 13) & (close_times_utc.minute == 30)

    #   # check data loaded correctly :
    # print(len(open_prices), "candles loaded.")
    # print("len(ema_16):", len(ema_16))
    # print("len(ma_50):", len(ma_50))
    # print("len adx:", len(adx))

    def record_month_equity(index):
        marked_equity = balance + save_money
        for position in open_positions:
            marked_equity += trade_engine.position_equity(position, close_prices[index])
            marked_equity -= trade_engine.accrued_position_costs(position, close_times[index])
        research_month_end_equity[str(open_times[index])[:7]] = marked_equity

    # ---- MAIN ----
    for i in range(len(close_prices)):
        # Sample before scheduling next-open executions; do this before any
        # cooldown/monthly-stop continue so inactive months are also represented.
        if i == len(close_prices) - 1 or str(open_times[i])[:7] != str(open_times[i + 1])[:7]:
            record_month_equity(i)
        if not independent_directions:
            cooldowns['long'] = cooldowns['short'] = cooldown_until_index
        # A signal exists only after candle i closes, so it can be filled no
        # earlier than the next candle's open.
        execution_i = i + 1
        # print(start+i)

        # margin static
        if open_positions:
            total_open_margin_static = 0.0
            total_open_margin_dynamic = 0.0
            mark_price = close_prices[i]
            for position in open_positions:
                total_open_margin_static += position.margin
                if position.side == "long":
                    pnl_percent = (
                        (mark_price - position.entry_price)
                        / position.entry_price * 100
                    )
                else:
                    pnl_percent = (
                        (position.entry_price - mark_price)
                        / position.entry_price * 100
                    )
                total_open_margin_dynamic += (
                    position.margin
                    + position.margin * pnl_percent * position.leverage / 100
                )
        else:
            total_open_margin_static = 0.0
            total_open_margin_dynamic = 0.0

        total_money_static = balance + total_open_margin_static + save_money
        total_money_dynamic = balance + total_open_margin_dynamic + save_money
        # This is the hottest call in optimization runs. Inline the exact
        # TradeEngine drawdown update to avoid ~40k Python method calls/test.
        if trade_engine.track_equity_curve:
            equity_curve.append(total_money_dynamic)
        if trade_engine.equity_peak is None or total_money_dynamic > trade_engine.equity_peak:
            trade_engine.equity_peak = total_money_dynamic
        equity_peak = trade_engine.equity_peak
        if equity_peak > 0:
            current_drawdown = (
                (total_money_dynamic - equity_peak) / equity_peak * 100
            )
            if current_drawdown < max_drawdown:
                max_drawdown = current_drawdown

        if chart_data is not None:
            chart_data.append([i, total_money_static, total_money_dynamic])

        long_ready = (long_ema_16[i] is not None and long_ma_50[i] is not None
                      and long_ma_100[i] is not None and long_ma_200[i] is not None)
        short_ready = (short_ema_16[i] is not None and short_ma_50[i] is not None
                       and short_ma_100[i] is not None and short_ma_200[i] is not None)
        if not long_ready and not short_ready:
            continue

        for p in open_positions:
            if p.target_close_price_loss is None:
                p.target_close_price_loss = p.entry_price
            if p.side == "long":
                if close_prices[i] >= p.target_close_price_loss * (1 + long_cfg.loss_lock_step_pct):
                    p.target_close_price_loss *= 1 + long_cfg.loss_lock_step_pct
            elif p.side == "short":
                if close_prices[i] <= p.target_close_price_loss * (1 - short_cfg.loss_lock_step_pct):
                    p.target_close_price_loss *= 1 - short_cfg.loss_lock_step_pct

        if i in long_cross_events:
            long_state.update(long_cross_events[i])
        if short_state is not long_state and i in short_cross_events:
            short_state.update(short_cross_events[i])

        # stop trading after N consecutive losses until next month starts
        if consecutive_losses_month_stop_filter and stop_trading_until_new_month_by_losses:
            if int(start + i) in lst_month_starts:
                stop_trading_until_new_month_by_losses = False
                loss_streak_until_month_stop = 0
            elif len(open_positions) == 0:
                continue

        # ===================== CHECK LIQUIDATION =====================
        liquidated_any = False
        for p in open_positions[:]:
            if p.side == "long":
                # Avoid constructing AccountState and a result dict on virtually
                # every candle when the liquidation condition is not reachable.
                if low_prices[i] > p.entry_price * (
                    1 - 1 / p.leverage + trade_engine.maintenance_margin_rate
                ):
                    continue
                remaining_open_margin = sum(x.margin for x in open_positions if x is not p)
                remaining_open_margin_no_fee = sum(x.margin_no_fee for x in open_positions if x is not p)
                # remaining_open_equity = _open_positions_equity(close_prices[i], p)
                account = capture_account_state()
                liq_updates = trade_engine.check_liquidation_long(
                    i, low_prices, close_times, p, account,
                    remaining_open_margin=remaining_open_margin,
                    remaining_open_margin_no_fee=remaining_open_margin_no_fee,
                    balance_before_close_snapshot=balance_before_close_batch,
                    balance_before_close_no_fee_snapshot=balance_before_close_batch_no_fee,
                    balance_before_log_override=p.balance_before_trade,
                    balance_before_log_override_no_fee=p.balance_before_trade_no_fee,
                    remaining_open_equity=remaining_open_margin,
                )
                apply_account_state(account, 'long')
                if liq_updates['liquidated']:
                    open_positions.remove(p)
                    liquidated_any = True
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
                            liq_reason_text = (
                                "LONG CLOSE - LIQUIDATION\n"
                                "Reason: position was force-closed by the liquidation rule.\n\n"
                                + generate_close_reason_text(
                                    p.trade_id,
                                    {**p.to_dict(), **liq_updates},
                                )
                            )
                            long_close_reasons[i] = liq_reason_text
            elif p.side == "short":
                if high_prices[i] < p.entry_price * (
                    1 + 1 / p.leverage - trade_engine.maintenance_margin_rate
                ):
                    continue
                remaining_open_margin = sum(x.margin for x in open_positions if x is not p)
                remaining_open_margin_no_fee = sum(x.margin_no_fee for x in open_positions if x is not p)
                # remaining_open_equity = _open_positions_equity(close_prices[i], p)
                account = capture_account_state()
                liq_updates = trade_engine.check_liquidation_short(
                    i, high_prices, close_times, p, account,
                    remaining_open_margin=remaining_open_margin,
                    remaining_open_margin_no_fee=remaining_open_margin_no_fee,
                    balance_before_close_snapshot=balance_before_close_batch,
                    balance_before_close_no_fee_snapshot=balance_before_close_batch_no_fee,
                    balance_before_log_override=p.balance_before_trade,
                    balance_before_log_override_no_fee=p.balance_before_trade_no_fee,
                    remaining_open_equity=remaining_open_margin,
                )
                apply_account_state(account, 'short')
                if liq_updates['liquidated']:
                    open_positions.remove(p)
                    liquidated_any = True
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
                            liq_reason_text = (
                                "SHORT CLOSE - LIQUIDATION\n"
                                "Reason: position was force-closed by the liquidation rule.\n\n"
                                + generate_close_reason_text(
                                    p.trade_id,
                                    {**p.to_dict(), **liq_updates},
                                )
                            )
                            short_close_reasons[i] = liq_reason_text
        if liquidated_any:
            continue

        # Keep final-candle mark-to-market/liquidation checks, but do not create
        # an order when the dataset contains no following open price.
        if execution_i >= len(open_prices):
            continue

        if long_cfg.rsi_trade_monthly_filter_on or short_cfg.rsi_trade_monthly_filter_on:
            # ---- close long when monthly filter is on
            long_positions_to_close = [
                p for p in open_positions[:]
                if p.side == "long" and p.reason == 'rsi_ma_strategy' and long_cfg.rsi_trade_monthly_filter_on
            ]
            for p in long_positions_to_close:
                if long_rsi_list[i] >= rsi_long_close_monthly_profit or close_prices[i] >= p.entry_price * (1 + rsi_long_tp_pct) or close_prices[i] <= p.entry_price * (1 - rsi_long_sl_pct):
                    remaining_open_margin = sum(x.margin for x in open_positions if x is not p)
                    remaining_open_margin_no_fee = sum(x.margin_no_fee for x in open_positions if x is not p)
                    # remaining_open_equity = _open_positions_equity(close_prices[i], p)
                    close_price = open_prices[execution_i]
                    # ---- close long ----
                    account = capture_account_state()
                    updates = trade_engine.close_long(
                        execution_i, open_prices, open_times, p, account,
                        fee_rate=fee_rate,
                        cooldown_after_big_pnl=long_cfg.cooldown_after_big_pnl,
                        remaining_open_margin=remaining_open_margin,
                        remaining_open_margin_no_fee=remaining_open_margin_no_fee,
                        balance_before_close_snapshot=balance_before_close_batch,
                        balance_before_close_no_fee_snapshot=balance_before_close_batch_no_fee,
                        balance_before_log_override=p.balance_before_trade,
                        balance_before_log_override_no_fee=p.balance_before_trade_no_fee,
                        remaining_open_equity=remaining_open_margin,
                    )
                    apply_account_state(account, 'long')

                    profit_order = updates['profit']
                    # remove position
                    open_positions.remove(p)

                    # sum all profits
                    rsi_profit_calculator += profit_order

                    # close point on chart
                    if long_close_points is not None:
                        long_close_points.append((execution_i, close_price))
                        # close reason text
                        if long_close_reasons is not None:
                            long_exit_reason_text = f"closed long when monthly filter is on and rsi is upper than: {rsi_long_close_monthly_profit}\n"
                            long_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            long_close_reasons[execution_i] = long_exit_reason_text

                    # calculate last stop loss with rsi on mothly filter
                    if long_cfg.rsi_cooldown_filter:
                        if profit_order < 0:
                            rsi_cooldowns['long']['rsi_in_cooldown'] = True
                            rsi_cooldowns['long']['rsi_last_index_stop_loss_bar'] = i

                    # ---- RSI LONG STATS ----
                    rsi_long_total += 1

                    if profit_order > 0:
                        rsi_long_wins += 1
                    else:
                        rsi_long_losses += 1

                    rsi_long_total_profit += profit_order


                    updates = None


            # ---- close short when monthly filter is on
            short_positions_to_close = [
                p for p in open_positions[:]
                if p.side == "short" and p.reason == 'rsi_ma_strategy' and short_cfg.rsi_trade_monthly_filter_on
            ]
            for p in short_positions_to_close:
                if short_rsi_list[i] <= rsi_short_close_monthly_profit or close_prices[i] <= p.entry_price * (1 - rsi_short_tp_pct) or close_prices[i] >= p.entry_price * (1 + rsi_short_sl_pct):
                    remaining_open_margin = sum(x.margin for x in open_positions if x is not p)
                    remaining_open_margin_no_fee = sum(x.margin_no_fee for x in open_positions if x is not p)
                    # remaining_open_equity = _open_positions_equity(close_prices[i], p)
                    close_price = open_prices[execution_i]
                    # ---- close short ----
                    account = capture_account_state()
                    updates = trade_engine.close_short(
                        execution_i, open_prices, open_times, p, account,
                        fee_rate=fee_rate,
                        cooldown_after_big_pnl=short_cfg.cooldown_after_big_pnl,
                        remaining_open_margin=remaining_open_margin,
                        remaining_open_margin_no_fee=remaining_open_margin_no_fee,
                        balance_before_close_snapshot=balance_before_close_batch,
                        balance_before_close_no_fee_snapshot=balance_before_close_batch_no_fee,
                        balance_before_log_override=p.balance_before_trade,
                        balance_before_log_override_no_fee=p.balance_before_trade_no_fee,
                        remaining_open_equity=remaining_open_margin,
                    )
                    apply_account_state(account, 'short')

                    profit_order = updates['profit']
                    # remove position
                    open_positions.remove(p)

                    rsi_profit_calculator += profit_order

                    # close point on chart
                    if short_close_points is not None:
                        short_close_points.append((execution_i, close_price))
                        # close reason text
                        if short_close_reasons is not None:
                            short_exit_reason_text = f"closed short when monthly filter is on and rsi is lower than: {rsi_short_close_monthly_profit}\n"
                            short_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            short_close_reasons[execution_i] = short_exit_reason_text

                    # calculate last stop loss with rsi on mothly filter
                    if short_cfg.rsi_cooldown_filter:
                        if profit_order < 0:
                            rsi_cooldowns['short']['rsi_in_cooldown'] = True
                            rsi_cooldowns['short']['rsi_last_index_stop_loss_bar'] = i

                    # ---- RSI SHORT STATS ----
                    rsi_short_total += 1

                    if profit_order > 0:
                        rsi_short_wins += 1
                    else:
                        rsi_short_losses += 1

                    rsi_short_total_profit += profit_order


                    updates = None


        # monthly filter if profit/loss monthly stop toggles are active
        if monthly_profit_close_filter or monthly_loss_close_filter:
            if trade_power == False:
                if int(start+i) in lst_month_starts:
                    if pending_monthly_stop_reason == "profit":
                        stop_val = pending_monthly_stop_value if pending_monthly_stop_value is not None else profit_percent_per_month
                        lst_profit_percent_per_month.append(abs(stop_val))
                        monthly_stop_reasons.append("profit")
                    elif pending_monthly_stop_reason == "loss":
                        stop_val = pending_monthly_stop_value if pending_monthly_stop_value is not None else profit_percent_per_month
                        lst_profit_percent_per_month.append(-abs(stop_val))
                        monthly_stop_reasons.append("loss")
                    else:
                        lst_profit_percent_per_month.append(profit_percent_per_month)
                    profit_percent_per_month = 0
                    pending_monthly_stop_reason = None
                    pending_monthly_stop_value = 0.0
                    if rsi_profit_calculator > 0:
                        save_money += rsi_profit_calculator
                        balance -= rsi_profit_calculator
                    rsi_profit_calculator = 0.0
                    trade_power = True


                # ==== RSI OPEN LONG ====
                if cfg.long_enabled and long_cfg.rsi_trade_monthly_filter_on:

                    momentum_up = (
                        close_prices[i] > close_prices[i-1]
                        and close_prices[i-1] > close_prices[i-2]
                    )

                    lowest_rsi_last_n = min(long_rsi_list[i - long_cfg.lowest_rsi_last_n_value : i])

                    rsi_now = long_rsi_list[i]
                    rsi_prev = long_rsi_list[i-1]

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
                        and len(open_positions) < long_cfg.rsi_max_open_trades
                        and not rsi_cooldowns['long']['rsi_in_cooldown']
                    ):
                        # ---- open long ----
                        account = capture_account_state()
                        updates = trade_engine.open_long(
                            execution_i, open_prices, open_times, account,
                            trade_amount_percent=long_cfg.rsi_trade_amount_percent,
                            margin_balance=balance + sum(p.margin for p in open_positions),
                            margin_balance_no_fee=balance_without_fee + sum(p.margin_no_fee for p in open_positions),
                            leverage=long_cfg.rsi_leverage,
                        )
                        apply_account_state(account, 'long')
                        if updates is not None:
                            trade_reason = 'rsi_ma_strategy'
                            position = Position.from_open_result(
                                updates,
                                trade_id=f"{trade_reason}_{next_trade_id:04d}",
                                side="long",
                                entry_index=execution_i,
                                high_price=open_prices[execution_i],
                                low_price=open_prices[execution_i],
                                reason=trade_reason,
                            )
                            open_positions.append(position)

                            # open point on chart
                            if long_open_points is not None:
                                long_open_points.append((execution_i, position.entry_price))
                                # open reason text
                                if long_open_reasons is not None:
                                    # default texts
                                    entry_reason_text = f"opened long when monthly filter is on and rsi is lower than: {rsi_long_open_monthly_profit}\n"
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    long_open_reasons[execution_i] = entry_reason_text

                            next_trade_id += 1
                            # record which cross enabled this trade and init trailing state
                            long_state['last_trade_cross_index'] = long_state['last_cross_index']
                            updates = None

                # ==== RSI OPEN SHORT ====
                if cfg.short_enabled and short_cfg.rsi_trade_monthly_filter_on:

                    momentum_down = (
                        close_prices[i] < close_prices[i-1]
                        and close_prices[i-1] < close_prices[i-2]
                    )

                    highest_rsi_last_n = max(short_rsi_list[i - short_cfg.highest_rsi_last_n_value : i])

                    rsi_now = short_rsi_list[i]
                    rsi_prev = short_rsi_list[i-1]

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
                        and len(open_positions) < short_cfg.rsi_max_open_trades
                        and not rsi_cooldowns['short']['rsi_in_cooldown']
                    ):
                        # ---- open short ----
                        account = capture_account_state()
                        updates = trade_engine.open_short(
                            execution_i, open_prices, open_times, account,
                            trade_amount_percent=short_cfg.rsi_trade_amount_percent,
                            margin_balance=balance + sum(p.margin for p in open_positions),
                            margin_balance_no_fee=balance_without_fee + sum(p.margin_no_fee for p in open_positions),
                            leverage=short_cfg.rsi_leverage,
                        )
                        apply_account_state(account, 'short')
                        if updates is not None:
                            trade_reason = 'rsi_ma_strategy'
                            position = Position.from_open_result(
                                updates,
                                trade_id=f"{trade_reason}_{next_trade_id:04d}",
                                side="short",
                                entry_index=execution_i,
                                high_price=open_prices[execution_i],
                                low_price=open_prices[execution_i],
                                reason=trade_reason,
                            )
                            open_positions.append(position)

                            # open point on chart
                            if short_open_points is not None:
                                short_open_points.append((execution_i, position.entry_price))
                                # open reason text
                                if short_open_reasons is not None:
                                    # default texts
                                    entry_reason_text = f"opened short when monthly filter is on and rsi is upper than: {rsi_short_open_monthly_profit}\n"
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    short_open_reasons[execution_i] = entry_reason_text

                            next_trade_id += 1
                            # record which cross enabled this trade and init trailing state
                            short_state['last_trade_cross_index'] = short_state['last_cross_index']
                            updates = None


                if not any(p.reason != "rsi_ma_strategy" for p in open_positions):
                    continue

        # cooldown after good profit
        if i < min(cooldowns.values()) and len(open_positions) == 0:
            continue

        # Calculate MA Distance
        long_ma_distance = abs(long_ema_16[i] - long_ma_50[i]) / long_ma_50[i] if long_ready else 0.0
        short_ma_distance = abs(short_ema_16[i] - short_ma_50[i]) / short_ma_50[i] if short_ready else 0.0

        # Calculate Distance New Candle Move and Last Candle Move
        if i > 0:
            last_candle_move = abs(close_prices[i] - open_prices[i]) / open_prices[i]
        else:
            last_candle_move = 0

        # Calculate total balance (if we have order we have: margin + balance)
        margin_balance = balance + sum(p.margin for p in open_positions)
        balance_before_close_batch = balance
        balance_before_close_batch_no_fee = balance_without_fee
        balance_before_close_batch_total = balance_before_close_batch + sum(
            p.margin for p in open_positions
        )



        skip_remaining_candle = False
        for _long_pass in (None,):
            if not long_ready:
                break
            # ===================== OPEN LONG =====================
            # Require that EMA/MA50 have crossed and the last cross was bullish,
            # and avoid opening multiple trades for the same cross.
            if cfg.long_enabled and not open_positions and i >= cooldowns['long']:
                if long_state['cross_seen'] and long_state['last_trade_cross_index'] != long_state['last_cross_index']:

                    entry_score = 0
                    entry_reasons = []

                    # ===== ATR ENTRY FILTER =====
                    if long_cfg.atr_filter == True:
                        if long_atr[i] is None or long_atr_ma[i] is None:
                            skip_remaining_candle = not independent_directions
                            continue

                        atr_ratio = long_atr[i] / long_atr_ma[i]

                        if atr_ratio < long_cfg.entry_atr_threshold:
                            skip_remaining_candle = not independent_directions
                            continue

                    # ---- Positive Scores ----
                    # 1) CONFIRMED BULL CROSS
                    if long_state['last_cross_dir'] == 'bull' and long_state['last_cross_index'] is not None:
                        # wait at least 1 candle after cross
                        if i > long_state['last_cross_index']:
                            # price acceptance above EMA after cross
                            if close_prices[i] > long_ema_16[i]:
                                entry_score += long_cfg.entry_score_cross
                                entry_reasons.append(("Bull cross confirmed above EMA16", long_cfg.entry_score_cross))
                    # 2) EMA 14 > Ma 50
                    if long_ema_16[i] > long_ma_50[i]:
                        entry_score += long_cfg.entry_score_ema_vs_ma50
                        entry_reasons.append(("EMA16 above MA50", long_cfg.entry_score_ema_vs_ma50))
                    # 3) Ma 130 > Ma 200
                    if long_ma_100[i] >= long_ma_200[i]:
                        entry_score += long_cfg.entry_score_ma_trend
                        entry_reasons.append(("MA100 above/equal MA200", long_cfg.entry_score_ma_trend))
                    # 4) ma_distance or last_candle_move is strong
                    if long_ma_distance > long_cfg.ma_distance_threshold or last_candle_move > long_cfg.candle_move_threshold:
                        entry_score += long_cfg.entry_score_ma_distance_or_candle
                        entry_reasons.append(("Momentum strength (MA distance or candle move)", long_cfg.entry_score_ma_distance_or_candle))
                    # 5) ===== ADX FILTER =====
                    if long_cfg.adx_filter == True :
                        if long_adx[i] != None and long_adx[i] >= long_cfg.entry_adx_threshold:
                            entry_score += long_cfg.entry_score_adx
                            entry_reasons.append(("ADX strength confirmation", long_cfg.entry_score_adx))
                    # 6) ===== VOLUME FILTER =====
                    if long_cfg.volume_filter:
                        vol_now = volume_prices[i]
                        vol_avg15 = long_vol_avg_15_list[i]
                        if vol_now >= long_cfg.volume_spike_multiplier * vol_avg15:
                            entry_score += long_cfg.entry_score_volume
                            entry_reasons.append(("Volume spike confirmation", long_cfg.entry_score_volume))
                    # ---- Negative Scores (late-entry guard)
                    # 1) only penalize when a sharp move already happened AND price is overextended AND momentum is cooling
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
                            cooling = (body_now <= 0) or (body_prev > 0 and body_now < body_prev * long_cfg.late_entry_body_ratio)

                            if overextended and cooling:
                                entry_score -= long_cfg.entry_late_penalty
                                entry_reasons.append(("Late-entry penalty: overextended + cooling", -long_cfg.entry_late_penalty))

                    if entry_score >= long_cfg.entry_score_threshold:
                        # ===== SKIP LOGIC =====
                        if skip_logic and skip_trades_left > 0:
                            skip_trades_left -= 1
                            long_state['last_trade_cross_index'] = long_state['last_cross_index']
                            TradeEngine.display(verbose, f"⏭️ SKIP LONG | skips left: {skip_trades_left}")
                            skip_remaining_candle = not independent_directions
                            continue
                        entry_reason_text = build_score_reason_text(
                            "LONG ENTRY SCORE REASONS",
                            entry_reasons,
                            entry_score,
                            long_cfg.entry_score_threshold,
                        )

                        # ---- open long ----
                        account = capture_account_state()
                        updates = trade_engine.open_long(
                            execution_i, open_prices, open_times, account,
                            trade_amount_percent=long_cfg.trade_amount_percent,
                            margin_balance=balance + sum(p.margin for p in open_positions),
                            margin_balance_no_fee=balance_without_fee + sum(p.margin_no_fee for p in open_positions),
                            leverage=_directional_leverage(long_cfg, balance + sum(p.margin for p in open_positions), tactical_balance),
                        )
                        apply_account_state(account, 'long')
                        if updates is not None:
                            trade_reason = 'ma_strategy'
                            position = Position.from_open_result(
                                updates,
                                trade_id=f"{trade_reason}_{next_trade_id:04d}",
                                side="long",
                                entry_index=execution_i,
                                high_price=open_prices[execution_i],
                                low_price=open_prices[execution_i],
                                reason=trade_reason,
                            )
                            open_positions.append(position)

                            # open point on chart
                            if long_open_points is not None:
                                long_open_points.append((execution_i, position.entry_price))
                                # open reason text
                                if long_open_reasons is not None:
                                    # default texts
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    long_open_reasons[execution_i] = entry_reason_text

                            next_trade_id += 1
                            # record which cross enabled this trade and init trailing state
                            long_state['last_trade_cross_index'] = long_state['last_cross_index']
                            updates = None

            # ===================== SCALE ENTRY LONG =====================
            if (
                long_cfg.scale_in_enabled
                and len(open_positions) < long_cfg.max_open_trades
                and open_positions
                and all(p.side == "long" for p in open_positions)
                and i >= cooldowns['long']
            ):
                first_long_position = min(
                    (p for p in open_positions
                     if p.side == "long" and p.entry_index <= i),
                    key=lambda x: x.entry_index,
                    default=None
                )
                if first_long_position is not None:
                    first_long_entry_price = first_long_position.entry_price
                    long_scale_entry_profit_trigger_price = first_long_entry_price * (1 + long_cfg.scale_entry_profit_trigger_pct)
                    long_scale_entry_loss_trigger_price = first_long_entry_price * (1 - long_cfg.scale_entry_loss_trigger_pct)
                    long_scale_entry_reason = None
                    if long_cfg.scale_entry_on_profit_enabled and close_prices[i] >= long_scale_entry_profit_trigger_price:
                        long_scale_entry_reason = "profit"
                    elif long_cfg.scale_entry_on_loss_enabled and close_prices[i] <= long_scale_entry_loss_trigger_price:
                        long_scale_entry_reason = "loss"

                    # count number of scales
                    if long_scale_entry_reason == "profit":
                        long_profit_scale_entry_attempts += 1
                    elif long_scale_entry_reason == "loss":
                        long_loss_scale_entry_attempts += 1

                    long_profit_scale_entry_score = 0
                    if long_scale_entry_reason == "profit" and long_cfg.profit_scale_entry_filter_enabled:
                        # validate profit scale entry quality before adding to a winning position.
                        if long_ema_16[i] > long_ma_50[i]:
                            long_profit_scale_entry_score += 1
                        if long_ma_100[i] > long_ma_200[i]:
                            long_profit_scale_entry_score += 1
                        if i > 0 and close_prices[i] > open_prices[i] and close_prices[i] > close_prices[i - 1]:
                            long_profit_scale_entry_score += 1
                        if long_atr[i] is not None and long_atr_ma[i] is not None and long_atr_ma[i] > 0:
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
                        account = capture_account_state()
                        updates = trade_engine.open_long(
                            execution_i, open_prices, open_times, account,
                            trade_amount_percent=long_cfg.scale_entry_amount_percent,
                            margin_balance=balance + sum(p.margin for p in open_positions),
                            margin_balance_no_fee=balance_without_fee + sum(p.margin_no_fee for p in open_positions),
                            leverage=_directional_leverage(long_cfg, balance + sum(p.margin for p in open_positions), tactical_balance),
                        )
                        apply_account_state(account, 'long')
                        if updates is not None:

                            # count profits, losses Scales
                            if long_scale_entry_reason == "profit":
                                long_profit_scale_entries += 1
                            elif long_scale_entry_reason == "loss":
                                long_loss_scale_entries += 1

                            trade_reason = 'scale_ma_strategy'
                            position = Position.from_open_result(
                                updates,
                                trade_id=f"{trade_reason}_{next_trade_id:04d}",
                                side="long",
                                entry_index=execution_i,
                                high_price=open_prices[execution_i],
                                low_price=open_prices[execution_i],
                                reason=trade_reason,
                            )
                            open_positions.append(position)
                            next_trade_id += 1
                            if long_open_points is not None:
                                long_open_points.append((execution_i, position.entry_price))
                                if long_open_reasons is not None:
                                    long_scale_entry_text = (
                                        f"LONG SCALE ENTRY\n"
                                        f"Order size: {long_cfg.scale_entry_amount_percent*100:.2f}%\n"
                                    )
                                    if long_scale_entry_reason == "profit":
                                        long_scale_entry_text += (
                                            f"Price moved +{long_cfg.scale_entry_profit_trigger_pct*100:.2f}% from first LONG entry."
                                        )

                                        if long_cfg.profit_scale_entry_filter_enabled:
                                            long_scale_entry_text += (
                                                f"\nProfit filter score: {long_profit_scale_entry_score}/{long_cfg.profit_scale_entry_min_score}"
                                            )

                                    elif long_scale_entry_reason == "loss":
                                        long_scale_entry_text += (
                                            f"Price moved -{long_cfg.scale_entry_loss_trigger_pct*100:.2f}% from first LONG entry."
                                        )

                                    long_scale_entry_text += "\n\n" + generate_entry_reason_text(
                                        trade_id=position.trade_id, updates=updates
                                    )

                                    long_open_reasons[execution_i] = long_scale_entry_text

                        updates = None


            # ===================== CLOSE LONG =====================
            close_all_longs = False
            long_exit_reason_text = None
            for p in open_positions[:]:
                if p.side != "long":
                    continue
                if p.entry_index is not None and p.entry_index > i:
                    continue
                exit_score = 0
                exit_reasons = []
                entry_price = p.entry_price

                if p.highest_since_entry is None:
                    p.highest_since_entry = entry_price
                if high_prices[i] > p.highest_since_entry:
                    p.highest_since_entry = high_prices[i]

                # ---- Positive Scores ----
                # 1) LOSS GUARD (based on dynamic loss-lock line)
                if p.target_close_price_loss is not None:
                    loss_pct = (p.target_close_price_loss - close_prices[i]) / p.target_close_price_loss
                    if loss_pct >= long_cfg.loss_exit_pct_2:
                        exit_score += long_cfg.exit_score_loss_guard_2
                        exit_reasons.append((f"Loss guard triggered ({long_cfg.loss_exit_pct_2*100:.0f}%+ loss)", long_cfg.exit_score_loss_guard_2))
                    if loss_pct >= long_cfg.loss_exit_pct_1:
                        exit_score += long_cfg.exit_score_loss_guard_1
                        exit_reasons.append((f"Loss guard triggered ({long_cfg.loss_exit_pct_1*100:.0f}%+ loss)", long_cfg.exit_score_loss_guard_1))

                # 2) PROFIT GUARD
                profit_pct = (close_prices[i] - entry_price) / entry_price
                if profit_pct >= long_cfg.profit_exit_pct_2:
                    exit_score += long_cfg.exit_score_profit_guard_2
                    exit_reasons.append((f"Profit guard triggered ({long_cfg.profit_exit_pct_2*100:.0f}%+ profit)", long_cfg.exit_score_profit_guard_2))
                if profit_pct >= long_cfg.profit_exit_pct_1:
                    exit_score += long_cfg.exit_score_profit_guard_1
                    exit_reasons.append((f"Profit guard triggered ({long_cfg.profit_exit_pct_1*100:.0f}%+ profit)", long_cfg.exit_score_profit_guard_1))

                # 3) EMA SLOPE WEAKNESS
                if i - long_cfg.slope_window >= 0 and long_ema_16[i] < long_ema_16[i - long_cfg.slope_window]:
                    exit_score += long_cfg.exit_score_ema_slope
                    exit_reasons.append(("EMA16 slope weakness", long_cfg.exit_score_ema_slope))
                # 4) EMA16 CROSSED BELOW MA50
                if long_ema_16[i] < long_ma_50[i]:
                    exit_score += long_cfg.exit_score_ema_cross
                    exit_reasons.append(("EMA16 crossed below MA50", long_cfg.exit_score_ema_cross))
                # 5) MA TREND WEAKNESS (MA100 < MA200)
                if long_ma_100[i] < long_ma_200[i]:
                    exit_score += long_cfg.exit_score_ma_trend
                    exit_reasons.append(("MA100 below MA200", long_cfg.exit_score_ma_trend))

                # 6) TRAILING RETRACE EXIT
                if p.entry_index is not None and i > p.entry_index:
                    if p.highest_since_entry >= entry_price * (1 + long_cfg.trail_activate_pct):
                        if close_prices[i] <= p.highest_since_entry * (1 - long_cfg.trail_retrace_pct):
                            exit_score += long_cfg.exit_score_trailing
                            exit_reasons.append(("Trailing retrace exit", long_cfg.exit_score_trailing))

                # 7) ADX WEAKENING EXIT
                if i - long_cfg.adx_exit_lookback >= 0:
                    adx_now = long_adx[i]
                    adx_prev = long_adx[i - long_cfg.adx_exit_lookback]
                    if adx_now is not None and adx_prev is not None:
                        if np.isfinite(adx_now) and np.isfinite(adx_prev):
                            if adx_now < long_cfg.adx_exit_threshold and adx_now < adx_prev:
                                exit_score += long_cfg.exit_score_adx
                                exit_reasons.append(("ADX weakening", long_cfg.exit_score_adx))

                # 8) STRONG OPPOSITE CANDLE
                if long_atr[i] is not None and long_atr[i] > 0:
                    if close_prices[i] < open_prices[i]:
                        body = open_prices[i] - close_prices[i]
                        if body >= long_atr[i] * long_cfg.opposite_atr_body_mult:
                            exit_score += long_cfg.exit_score_opposite_candle
                            exit_reasons.append(("Strong opposite bearish candle", long_cfg.exit_score_opposite_candle))

                # Negative Scores:
                # 1) POST-CROSS SHARP-MOVE PENALTY
                if long_state['last_cross_index'] is not None and i > long_state['last_cross_index'] and long_cfg.post_cross_penalty_candles > 0:
                    candles_since_cross = i - long_state['last_cross_index']
                    if (
                        long_state['last_cross_strongest_up_move_pct'] >= long_cfg.sharp_move_threshold_pct
                        and candles_since_cross < long_cfg.post_cross_penalty_candles
                        and long_ema_16[i] < long_ma_50[i]
                    ):
                        exit_score -= long_cfg.post_cross_penalty_score
                        penalty_reason_text = (
                            f"Post-cross sharp-move penalty ({candles_since_cross} candles since cross, "
                            f"up-move={long_state['last_cross_strongest_up_move_pct']:.2f}%)"
                        )
                        exit_reasons.append((penalty_reason_text, -long_cfg.post_cross_penalty_score))
                        if penalty_long_points is not None:
                            penalty_long_points.append((i, close_prices[i]))
                            if penalty_long_reasons is not None:
                                penalty_long_reasons[i] = (
                                    f"LONG penalty marker\n{penalty_reason_text}\nScore impact: -{long_cfg.post_cross_penalty_score}"
                                )

                if exit_score >= long_cfg.exit_score_threshold:
                    long_exit_reason_text = build_score_reason_text(
                        "LONG EXIT SCORE REASONS",
                        exit_reasons,
                        exit_score,
                        long_cfg.exit_score_threshold,
                    )
                    close_all_longs = True
                    break

            if close_all_longs:
                long_positions_to_close = [
                    p for p in open_positions[:]
                    if p.side == "long" and p.entry_index <= i
                ]
                for p in long_positions_to_close:
                    remaining_open_margin = sum(x.margin for x in open_positions if x is not p)
                    remaining_open_margin_no_fee = sum(x.margin_no_fee for x in open_positions if x is not p)
                    # remaining_open_equity = _open_positions_equity(close_prices[i], p)
                    close_price = open_prices[execution_i]
                    account = capture_account_state()
                    updates = trade_engine.close_long(
                        execution_i, open_prices, open_times, p, account,
                        fee_rate=fee_rate,
                        cooldown_after_big_pnl=long_cfg.cooldown_after_big_pnl,
                        remaining_open_margin=remaining_open_margin,
                        remaining_open_margin_no_fee=remaining_open_margin_no_fee,
                        balance_before_close_snapshot=balance_before_close_batch,
                        balance_before_close_no_fee_snapshot=balance_before_close_batch_no_fee,
                        balance_before_log_override=p.balance_before_trade,
                        balance_before_log_override_no_fee=p.balance_before_trade_no_fee,
                        remaining_open_equity=remaining_open_margin,
                    )
                    apply_account_state(account, 'long')

                    # count profit,loss scales positions
                    if p.get('reason') == 'scale_ma_strategy':
                        scale_ma_long_total += 1
                        scale_ma_long_total_profit += updates['profit']

                        if updates['profit'] > 0:
                            scale_ma_long_wins += 1
                        else:
                            scale_ma_long_losses += 1
                    # remove position
                    open_positions.remove(p)

                    # close point on chart
                    if long_close_points is not None:
                        long_close_points.append((execution_i, close_price))
                        # close reason text
                        if long_close_reasons is not None:
                            long_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            if len(long_positions_to_close) > 1:
                                long_close_reasons[execution_i] = f"\n{long_exit_reason_text}\nBatch close: all open LONG positions closed together."
                            else:
                                long_close_reasons[execution_i] = long_exit_reason_text

                    updates = None

                    if profits_lst[-1] < 0:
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

                    used_save_money_for_monthly_loss = False
                    monthly_stop_reason = None
                    monthly_stop_value = None
                    log_tactical_balance = tactical_balance

                    # stop trade if we got monthly target profit
                    # Apply monthly actions only after the last close in a batch.
                    if trade_power and remaining_open_margin <= 0 and monthly_profit_close_filter == True :
                        if profit_percent_per_month >= monthly_profit_percent_stop_trade:
                            monthly_stop_reason = "profit"
                            monthly_stop_value = profit_percent_per_month
                            if balance >= tactical_balance + (tactical_balance * monthly_compound / 100):
                                tactical_balance = tactical_balance + (tactical_balance * monthly_compound / 100)
                            else:
                                tactical_balance = balance
                            monthly_surplus = balance - tactical_balance
                            if monthly_surplus > 0:
                                save_money += monthly_surplus
                            balance = tactical_balance
                            cooldowns['long'] = i
                            trade_power = False    # off

                    # stop trade if we got monthly max loss
                    if trade_power and remaining_open_margin <= 0 and monthly_loss_close_filter == True:
                        if profit_percent_per_month <= -monthly_loss_percent_stop_trade:
                            monthly_stop_reason = "loss"
                            monthly_stop_value = profit_percent_per_month
                            needed_to_tactical = tactical_balance - balance
                            if needed_to_tactical > 0 and save_money >= needed_to_tactical:
                                balance += needed_to_tactical
                                save_money -= needed_to_tactical
                                used_save_money_for_monthly_loss = True

                        if profit_percent_per_month <= -monthly_loss_percent_stop_trade:
                            cooldowns['long'] = i
                            trade_power = False    # off

                    if monthly_profit_close_filter == False and monthly_loss_close_filter == False:
                        if balance >= tactical_balance * 1.08:
                            tactical_balance = balance

                    # ---- save money ----
                    # Recovery trigger must use active portfolio capital (free balance + other open margins),
                    # not only free balance; otherwise multi-position mode withdraws too early.
                    if trade_power and (not used_save_money_for_monthly_loss):
                        save_money_recover_amount_pct = 100 - save_money_recover_trigger_pct
                        active_capital = balance + remaining_open_margin
                        recover_trigger_capital = tactical_balance * save_money_recover_trigger_pct / 100
                        recover_amount = tactical_balance * save_money_recover_amount_pct / 100
                        if active_capital < recover_trigger_capital:
                            if save_money >= recover_amount:
                                balance += recover_amount
                                save_money -= recover_amount

                    pending_monthly_stop_reason = monthly_stop_reason
                    pending_monthly_stop_value = monthly_stop_value

        if not independent_directions:
            cooldown_until_index = cooldowns['long']
            cooldowns['short'] = cooldown_until_index
        if skip_remaining_candle:
            continue

        skip_remaining_candle = False
        for _short_pass in (None,):
            if not short_ready:
                break
            # ===================== OPEN SHORT =====================
            # Require that EMA/MA50 have crossed and the last cross was bearish,
            # and avoid opening multiple trades for the same cross.
            if cfg.short_enabled and not open_positions and i >= cooldowns['short']:
                if short_state['cross_seen'] and short_state['last_trade_cross_index'] != short_state['last_cross_index']:

                    entry_score = 0
                    entry_reasons = []

                    # ===== ATR ENTRY FILTER =====
                    if short_cfg.atr_filter == True:
                        if short_atr[i] is None or short_atr_ma[i] is None:
                            skip_remaining_candle = not independent_directions
                            continue

                        atr_ratio = short_atr[i] / short_atr_ma[i]

                        if atr_ratio < short_cfg.entry_atr_threshold:
                            skip_remaining_candle = not independent_directions
                            continue
                    # ---- Positive Scores
                    # 1) CONFIRMED BEAR CROSS
                    if short_state['last_cross_dir'] == 'bear' and short_state['last_cross_index'] is not None:
                        # wait at least 1 candle after cross
                        if i > short_state['last_cross_index']:
                            # price acceptance below EMA after cross
                            if close_prices[i] < short_ema_16[i]:
                                entry_score += short_cfg.entry_score_cross
                                entry_reasons.append(("Bear cross confirmed below EMA16", short_cfg.entry_score_cross))
                    # 2) EMA 14 < Ma 50
                    if short_ema_16[i] <= short_ma_50[i]:
                        entry_score += short_cfg.entry_score_ema_vs_ma50
                        entry_reasons.append(("EMA16 below/equal MA50", short_cfg.entry_score_ema_vs_ma50))
                    # 3) Ma 130 < Ma 200
                    if short_ma_100[i] < short_ma_200[i]:
                        entry_score += short_cfg.entry_score_ma_trend
                        entry_reasons.append(("MA100 below MA200", short_cfg.entry_score_ma_trend))
                    # 4) ma_distance or last_candle_move is strong
                    if short_ma_distance > short_cfg.ma_distance_threshold or last_candle_move > short_cfg.candle_move_threshold:
                        entry_score += short_cfg.entry_score_ma_distance_or_candle
                        entry_reasons.append(("Momentum strength (MA distance or candle move)", short_cfg.entry_score_ma_distance_or_candle))
                    # 5) ===== ADX FILTER =====
                    if short_cfg.adx_filter == True :
                        if short_adx[i] != None and short_adx[i] >= short_cfg.entry_adx_threshold:
                            entry_score += short_cfg.entry_score_adx
                            entry_reasons.append(("ADX strength confirmation", short_cfg.entry_score_adx))
                    # 6) ===== VOLUME FILTER =====
                    if short_cfg.volume_filter:
                        vol_now = volume_prices[i]
                        vol_avg15 = short_vol_avg_15_list[i]
                        if vol_now >= short_cfg.volume_spike_multiplier * vol_avg15:
                            entry_score += short_cfg.entry_score_volume
                            entry_reasons.append(("Volume spike confirmation", short_cfg.entry_score_volume))
                    # ---- Negative Scores (late-entry guard)
                    # 1) only penalize when a sharp move already happened AND price is overextended AND momentum is cooling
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
                            cooling = (body_now >= 0) or (body_prev < 0 and abs(body_now) < abs(body_prev) * short_cfg.late_entry_body_ratio)

                            if overextended and cooling:
                                entry_score -= short_cfg.entry_late_penalty
                                entry_reasons.append(("Late-entry penalty: overextended + cooling", -short_cfg.entry_late_penalty))


                    if entry_score >= short_cfg.entry_score_threshold:
                        # ===== SKIP LOGIC =====
                        if skip_logic and skip_trades_left > 0:
                            skip_trades_left -= 1
                            short_state['last_trade_cross_index'] = short_state['last_cross_index']
                            TradeEngine.display(verbose, f"⏭️ SKIP SHORT | skips left: {skip_trades_left}")
                            skip_remaining_candle = not independent_directions
                            continue
                        entry_reason_text = build_score_reason_text(
                            "SHORT ENTRY SCORE REASONS",
                            entry_reasons,
                            entry_score,
                            short_cfg.entry_score_threshold,
                        )

                        # ---- open short ----
                        account = capture_account_state()
                        updates = trade_engine.open_short(
                            execution_i, open_prices, open_times, account,
                            trade_amount_percent=short_cfg.trade_amount_percent,
                            margin_balance=balance + sum(p.margin for p in open_positions),
                            margin_balance_no_fee=balance_without_fee + sum(p.margin_no_fee for p in open_positions),
                            leverage=_directional_leverage(short_cfg, balance + sum(p.margin for p in open_positions), tactical_balance),
                        )
                        apply_account_state(account, 'short')
                        if updates is not None:
                            trade_reason = 'ma_strategy'
                            position = Position.from_open_result(
                                updates,
                                trade_id=f"{trade_reason}_{next_trade_id:04d}",
                                side="short",
                                entry_index=execution_i,
                                high_price=open_prices[execution_i],
                                low_price=open_prices[execution_i],
                                reason=trade_reason,
                            )
                            open_positions.append(position)

                            # open point on chart
                            if short_open_points is not None:
                                short_open_points.append((execution_i, position.entry_price))
                                # open reason text
                                if short_open_reasons is not None:
                                    # default texts
                                    entry_reason_text += generate_entry_reason_text(trade_id=position.trade_id, updates=updates)
                                    short_open_reasons[execution_i] = entry_reason_text

                            next_trade_id += 1
                            # record which cross enabled this trade and init trailing state
                            short_state['last_trade_cross_index'] = short_state['last_cross_index']
                            updates = None

            # ===================== SCALE ENTRY SHORT =====================
            if (
                short_cfg.scale_in_enabled
                and len(open_positions) < short_cfg.max_open_trades
                and open_positions
                and all(p.side == "short" for p in open_positions)
                and i >= cooldowns['short']
            ):
                first_short_position = min(
                    (p for p in open_positions
                     if p.side == "short" and p.entry_index <= i),
                    key=lambda x: x.entry_index,
                    default=None
                )
                if first_short_position is not None:
                    first_short_entry_price = first_short_position.entry_price
                    short_scale_entry_profit_trigger_price = first_short_entry_price * (1 - short_cfg.scale_entry_profit_trigger_pct)
                    short_scale_entry_loss_trigger_price = first_short_entry_price * (1 + short_cfg.scale_entry_loss_trigger_pct)
                    short_scale_entry_reason = None
                    if short_cfg.scale_entry_on_profit_enabled and close_prices[i] <= short_scale_entry_profit_trigger_price:
                        short_scale_entry_reason = "profit"
                    elif short_cfg.scale_entry_on_loss_enabled and close_prices[i] >= short_scale_entry_loss_trigger_price:
                        short_scale_entry_reason = "loss"

                    # count scales
                    if short_scale_entry_reason == "profit":
                        short_profit_scale_entry_attempts += 1
                    elif short_scale_entry_reason == "loss":
                        short_loss_scale_entry_attempts += 1

                    short_profit_scale_entry_score = 0
                    if short_scale_entry_reason == "profit" and short_cfg.profit_scale_entry_filter_enabled:
                        # validate profit scale entry quality before adding to a winning SHORT position.
                        if short_ema_16[i] < short_ma_50[i]:
                            short_profit_scale_entry_score += 1
                        if short_ma_100[i] < short_ma_200[i]:
                            short_profit_scale_entry_score += 1
                        if i > 0 and close_prices[i] < open_prices[i] and close_prices[i] < close_prices[i - 1]:
                            short_profit_scale_entry_score += 1
                        if short_atr[i] is not None and short_atr_ma[i] is not None and short_atr_ma[i] > 0:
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
                        account = capture_account_state()
                        updates = trade_engine.open_short(
                            execution_i, open_prices, open_times, account,
                            trade_amount_percent=short_cfg.scale_entry_amount_percent,
                            margin_balance=balance + sum(p.margin for p in open_positions),
                            margin_balance_no_fee=balance_without_fee + sum(p.margin_no_fee for p in open_positions),
                            leverage=_directional_leverage(short_cfg, balance + sum(p.margin for p in open_positions), tactical_balance),
                        )
                        apply_account_state(account, 'short')
                        if updates is not None:

                            # count profits, losses Scales
                            if short_scale_entry_reason == "profit":
                                short_profit_scale_entries += 1
                            elif short_scale_entry_reason == "loss":
                                short_loss_scale_entries += 1

                            trade_reason = 'scale_ma_strategy'
                            position = Position.from_open_result(
                                updates,
                                trade_id=f"{trade_reason}_{next_trade_id:04d}",
                                side="short",
                                entry_index=execution_i,
                                high_price=open_prices[execution_i],
                                low_price=open_prices[execution_i],
                                reason=trade_reason,
                            )
                            open_positions.append(position)
                            next_trade_id += 1
                            if short_open_points is not None:
                                short_open_points.append((execution_i, position.entry_price))
                                if short_open_reasons is not None:
                                    short_scale_entry_text = (
                                        f"SHORT SCALE ENTRY\n"
                                        f"Order size: {short_cfg.scale_entry_amount_percent*100:.2f}%\n"
                                    )
                                    if short_scale_entry_reason == "profit":
                                        short_scale_entry_text += (
                                            f"Price moved -{short_cfg.scale_entry_profit_trigger_pct*100:.2f}% from first SHORT entry."
                                        )

                                        if short_cfg.profit_scale_entry_filter_enabled:
                                            short_scale_entry_text += (
                                                f"\nProfit filter score: {short_profit_scale_entry_score}/{short_cfg.profit_scale_entry_min_score}"
                                            )

                                    elif short_scale_entry_reason == "loss":
                                        short_scale_entry_text += (
                                            f"Price moved +{short_cfg.scale_entry_loss_trigger_pct*100:.2f}% from first SHORT entry."
                                        )

                                    short_scale_entry_text += "\n\n" + generate_entry_reason_text(
                                        trade_id=position.trade_id, updates=updates
                                    )

                                    short_open_reasons[execution_i] = short_scale_entry_text

                        updates = None


            # ===================== CLOSE SHORT =====================
            close_all_shorts = False
            short_exit_reason_text = None
            for p in open_positions[:]:
                if p.side != "short":
                    continue
                if p.entry_index is not None and p.entry_index > i:
                    continue
                exit_score = 0
                exit_reasons = []
                entry_price = p.entry_price

                if p.lowest_since_entry is None:
                    p.lowest_since_entry = entry_price
                if low_prices[i] < p.lowest_since_entry:
                    p.lowest_since_entry = low_prices[i]

                # 1) LOSS GUARD (based on dynamic loss-lock line)
                if p.target_close_price_loss is not None:
                    loss_pct = (close_prices[i] - p.target_close_price_loss) / p.target_close_price_loss
                    if loss_pct >= short_cfg.loss_exit_pct_2:
                        exit_score += short_cfg.exit_score_loss_guard_2
                        exit_reasons.append((f"Loss guard triggered ({short_cfg.loss_exit_pct_2*100:.0f}%+ loss)", short_cfg.exit_score_loss_guard_2))
                    if loss_pct >= short_cfg.loss_exit_pct_1:
                        exit_score += short_cfg.exit_score_loss_guard_1
                        exit_reasons.append((f"Loss guard triggered ({short_cfg.loss_exit_pct_1*100:.0f}%+ loss)", short_cfg.exit_score_loss_guard_1))

                # 2) PROFIT GUARD
                profit_pct = (entry_price - close_prices[i]) / entry_price
                if profit_pct >= short_cfg.profit_exit_pct_2:
                    exit_score += short_cfg.exit_score_profit_guard_2
                    exit_reasons.append((f"Profit guard triggered ({short_cfg.profit_exit_pct_2*100:.0f}%+ profit)", short_cfg.exit_score_profit_guard_2))
                if profit_pct >= short_cfg.profit_exit_pct_1:
                    exit_score += short_cfg.exit_score_profit_guard_1
                    exit_reasons.append((f"Profit guard triggered ({short_cfg.profit_exit_pct_1*100:.0f}%+ profit)", short_cfg.exit_score_profit_guard_1))

                # 3) EMA SLOPE WEAKNESS (SHORT CONTEXT)
                if i - short_cfg.slope_window >= 0 and short_ema_16[i] > short_ema_16[i - short_cfg.slope_window]:
                    exit_score += short_cfg.exit_score_ema_slope
                    exit_reasons.append(("EMA16 slope weakness (short)", short_cfg.exit_score_ema_slope))
                # 4) EMA16 CROSSED ABOVE MA50
                if short_ema_16[i] > short_ma_50[i]:
                    exit_score += short_cfg.exit_score_ema_cross
                    exit_reasons.append(("EMA16 crossed above MA50", short_cfg.exit_score_ema_cross))
                # 5) MA TREND WEAKNESS (MA100 >= MA200 for short)
                if short_ma_100[i] >= short_ma_200[i]:
                    exit_score += short_cfg.exit_score_ma_trend
                    exit_reasons.append(("MA100 above/equal MA200", short_cfg.exit_score_ma_trend))

                # 6) TRAILING RETRACE EXIT
                if p.entry_index is not None and i > p.entry_index:
                    if p.lowest_since_entry <= entry_price * (1 - short_cfg.trail_activate_pct):
                        if close_prices[i] >= p.lowest_since_entry * (1 + short_cfg.trail_retrace_pct):
                            exit_score += short_cfg.exit_score_trailing
                            exit_reasons.append(("Trailing retrace exit", short_cfg.exit_score_trailing))

                # 7) ADX WEAKENING EXIT
                if i - short_cfg.adx_exit_lookback >= 0:
                    adx_now = short_adx[i]
                    adx_prev = short_adx[i - short_cfg.adx_exit_lookback]
                    if adx_now is not None and adx_prev is not None:
                        if np.isfinite(adx_now) and np.isfinite(adx_prev):
                            if adx_now < short_cfg.adx_exit_threshold and adx_now < adx_prev:
                                exit_score += short_cfg.exit_score_adx
                                exit_reasons.append(("ADX weakening", short_cfg.exit_score_adx))

                # 8) STRONG OPPOSITE CANDLE
                if short_atr[i] is not None and short_atr[i] > 0:
                    if close_prices[i] > open_prices[i]:
                        body = close_prices[i] - open_prices[i]
                        if body >= short_atr[i] * short_cfg.opposite_atr_body_mult:
                            exit_score += short_cfg.exit_score_opposite_candle
                            exit_reasons.append(("Strong opposite bullish candle", short_cfg.exit_score_opposite_candle))

                # Negative Scores:
                # 1) POST-CROSS SHARP-MOVE PENALTY
                if short_state['last_cross_index'] is not None and i > short_state['last_cross_index'] and short_cfg.post_cross_penalty_candles > 0:
                    candles_since_cross = i - short_state['last_cross_index']
                    if (
                        short_state['last_cross_strongest_down_move_pct'] >= short_cfg.sharp_move_threshold_pct
                        and candles_since_cross < short_cfg.post_cross_penalty_candles
                        and short_ema_16[i] > short_ma_50[i]
                    ):
                        exit_score -= short_cfg.post_cross_penalty_score
                        penalty_reason_text = (
                            f"Post-cross sharp-move penalty ({candles_since_cross} candles since cross, "
                            f"down-move={short_state['last_cross_strongest_down_move_pct']:.2f}%)"
                        )
                        exit_reasons.append((penalty_reason_text, -short_cfg.post_cross_penalty_score))
                        if penalty_short_points is not None:
                            penalty_short_points.append((i, close_prices[i]))
                            if penalty_short_reasons is not None:
                                penalty_short_reasons[i] = (
                                    f"SHORT penalty marker\n{penalty_reason_text}\nScore impact: -{short_cfg.post_cross_penalty_score}"
                                )

                if exit_score >= short_cfg.exit_score_threshold:
                    short_exit_reason_text = build_score_reason_text(
                        "SHORT EXIT SCORE REASONS",
                        exit_reasons,
                        exit_score,
                        short_cfg.exit_score_threshold,
                    )
                    close_all_shorts = True
                    break

            if close_all_shorts:
                short_positions_to_close = [
                    p for p in open_positions[:]
                    if p.side == "short" and p.entry_index <= i
                ]
                for p in short_positions_to_close:
                    remaining_open_margin = sum(x.margin for x in open_positions if x is not p)
                    remaining_open_margin_no_fee = sum(x.margin_no_fee for x in open_positions if x is not p)
                    # remaining_open_equity = _open_positions_equity(close_prices[i], p)
                    close_price = open_prices[execution_i]
                    account = capture_account_state()
                    updates = trade_engine.close_short(
                        execution_i, open_prices, open_times, p, account,
                        fee_rate=fee_rate,
                        cooldown_after_big_pnl=short_cfg.cooldown_after_big_pnl,
                        remaining_open_margin=remaining_open_margin,
                        remaining_open_margin_no_fee=remaining_open_margin_no_fee,
                        balance_before_close_snapshot=balance_before_close_batch,
                        balance_before_close_no_fee_snapshot=balance_before_close_batch_no_fee,
                        balance_before_log_override=p.balance_before_trade,
                        balance_before_log_override_no_fee=p.balance_before_trade_no_fee,
                        remaining_open_equity=remaining_open_margin,
                    )
                    apply_account_state(account, 'short')

                    # count profit,loss scales positions
                    if p.get('reason') == 'scale_ma_strategy':
                        scale_ma_short_total += 1
                        scale_ma_short_total_profit += updates['profit']

                        if updates['profit'] > 0:
                            scale_ma_short_wins += 1
                        else:
                            scale_ma_short_losses += 1
                    # remove position
                    open_positions.remove(p)

                    # close point on chart
                    if short_close_points is not None:
                        short_close_points.append((execution_i, close_price))
                        # close reason text
                        if short_close_reasons is not None:
                            short_exit_reason_text += generate_close_reason_text(trade_id=p.trade_id, updates=updates)
                            if len(short_positions_to_close) > 1:
                                short_close_reasons[execution_i] = f"\n{short_exit_reason_text}\nBatch close: all open SHORT positions closed together."
                            else:
                                short_close_reasons[execution_i] = short_exit_reason_text

                    updates = None

                    if profits_lst[-1] < 0:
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

                    used_save_money_for_monthly_loss = False
                    monthly_stop_reason = None
                    monthly_stop_value = None
                    log_tactical_balance = tactical_balance

                    # stop trade if we got monthly target profit
                    # Apply monthly actions only after the last close in a batch.
                    if trade_power and remaining_open_margin <= 0 and monthly_profit_close_filter == True :
                        if profit_percent_per_month >= monthly_profit_percent_stop_trade:
                            monthly_stop_reason = "profit"
                            monthly_stop_value = profit_percent_per_month
                            if balance >= tactical_balance + (tactical_balance * monthly_compound / 100):
                                tactical_balance = tactical_balance + (tactical_balance * monthly_compound / 100)
                            else:
                                tactical_balance = balance
                            monthly_surplus = balance - tactical_balance
                            if monthly_surplus > 0:
                                save_money += monthly_surplus
                            balance = tactical_balance
                            cooldowns['short'] = i
                            trade_power = False    # off

                    # stop trade if we got monthly max loss
                    if trade_power and remaining_open_margin <= 0 and monthly_loss_close_filter == True:
                        if profit_percent_per_month <= -monthly_loss_percent_stop_trade:
                            monthly_stop_reason = "loss"
                            monthly_stop_value = profit_percent_per_month
                            needed_to_tactical = tactical_balance - balance
                            if needed_to_tactical > 0 and save_money >= needed_to_tactical:
                                balance += needed_to_tactical
                                save_money -= needed_to_tactical
                                used_save_money_for_monthly_loss = True

                        if profit_percent_per_month <= -monthly_loss_percent_stop_trade:
                            cooldowns['short'] = i
                            trade_power = False    # off

                    if monthly_profit_close_filter == False and monthly_loss_close_filter == False:
                        if balance >= tactical_balance * 1.08:
                            tactical_balance = balance

                    # ---- save money ----
                    # Recovery trigger must use active portfolio capital (free balance + other open margins),
                    # not only free balance; otherwise multi-position mode withdraws too early.
                    if trade_power and (not used_save_money_for_monthly_loss):
                        save_money_recover_amount_pct = 100 - save_money_recover_trigger_pct
                        active_capital = balance + remaining_open_margin
                        recover_trigger_capital = tactical_balance * save_money_recover_trigger_pct / 100
                        recover_amount = tactical_balance * save_money_recover_amount_pct / 100
                        if active_capital < recover_trigger_capital:
                            if save_money >= recover_amount:
                                balance += recover_amount
                                save_money -= recover_amount

                    pending_monthly_stop_reason = monthly_stop_reason
                    pending_monthly_stop_value = monthly_stop_value

        if not independent_directions:
            cooldown_until_index = cooldowns['short']
        if skip_remaining_candle:
            continue

    record_month_equity(len(close_prices) - 1)
    research_monthly_returns = []
    previous_research_equity = first_balance
    for month_end_equity in research_month_end_equity.values():
        research_monthly_returns.append(
            month_end_equity / previous_research_equity - 1.0
            if previous_research_equity > 0
            else 0.0
        )
        previous_research_equity = month_end_equity

    chart_overlays = {}
    chart_empty = None
    if render_chart:
        chart_empty = np.full(len(close_prices), np.nan)
        for side, side_cfg, arrays in (('Long', long_cfg, long_arrays), ('Short', short_cfg, short_arrays)):
            if not getattr(cfg, side.lower() + '_enabled'):
                continue
            for key, label in (('ema_16', 'EMA'), ('ma_50', 'MA'), ('ma_100', 'MA'), ('ma_200', 'MA')):
                period = getattr(side_cfg, key + '_period')
                role = {'ema_16': 'EMA', 'ma_50': 'MA50', 'ma_100': 'MA100', 'ma_200': 'MA200'}[key]
                name = f'{side} {role} ({period})'
                chart_overlays[name] = arrays[key]

    return trade_engine.finalize_backtest(
        optimize=optimize,
        strategy_parameters=asdict(cfg),
        research=bool(research),
        show_chart=render_chart,
        ending_mark_price=close_prices[-1],
        balance=balance,
        balance_without_fee=balance_without_fee,
        save_money=save_money,
        open_positions=open_positions,
        first_balance=first_balance,
        first_open_time=first_open_time,
        last_close_time=last_close_time,
        total_money_static=total_money_static,
        total_money_dynamic=total_money_dynamic,
        total_profit_percent=total_profit_percent,
        deducting_fee_total=deducting_fee_total,
        profits_lst=profits_lst,
        count_closed_orders=count_closed_orders,
        total_wins=total_wins,
        total_wins_long=total_wins_long,
        total_wins_short=total_wins_short,
        total_losses=total_losses,
        total_long=total_long,
        total_short=total_short,
        max_drawdown=max_drawdown,
        total_liquids=total_liquids,
        long_profits=long_profits,
        short_profits=short_profits,
        long_fees=long_fees,
        short_fees=short_fees,
        long_durations_minutes=long_durations_minutes,
        short_durations_minutes=short_durations_minutes,
        long_liquidations=long_liquidations,
        short_liquidations=short_liquidations,
        lst_profit_percent_per_month=lst_profit_percent_per_month,
        monthly_stop_reasons=monthly_stop_reasons,
        monthly_profit_stop_months=(sum(reason == 'profit' for reason in monthly_stop_reasons)
                                    + int(pending_monthly_stop_reason == 'profit')),
        research_monthly_returns=research_monthly_returns,
        reporting_month_labels=list(research_month_end_equity),
        long_profit_scale_entry_attempts=long_profit_scale_entry_attempts,
        long_loss_scale_entry_attempts=long_loss_scale_entry_attempts,
        long_filtered_profit_scale_entries=long_filtered_profit_scale_entries,
        long_profit_scale_entries=long_profit_scale_entries,
        long_loss_scale_entries=long_loss_scale_entries,
        short_profit_scale_entry_attempts=short_profit_scale_entry_attempts,
        short_loss_scale_entry_attempts=short_loss_scale_entry_attempts,
        short_filtered_profit_scale_entries=short_filtered_profit_scale_entries,
        short_profit_scale_entries=short_profit_scale_entries,
        short_loss_scale_entries=short_loss_scale_entries,
        scale_ma_long_wins=scale_ma_long_wins,
        scale_ma_long_losses=scale_ma_long_losses,
        scale_ma_long_total_profit=scale_ma_long_total_profit,
        scale_ma_short_wins=scale_ma_short_wins,
        scale_ma_short_losses=scale_ma_short_losses,
        scale_ma_short_total_profit=scale_ma_short_total_profit,
        rsi_long_total=rsi_long_total,
        rsi_long_wins=rsi_long_wins,
        rsi_long_losses=rsi_long_losses,
        rsi_long_total_profit=rsi_long_total_profit,
        rsi_short_total=rsi_short_total,
        rsi_short_wins=rsi_short_wins,
        rsi_short_losses=rsi_short_losses,
        rsi_short_total_profit=rsi_short_total_profit,
        chart_payload={
            "chart_data": chart_data,
            "close_prices": close_prices,
            "close_times": close_times,
            "open_times": open_times,
            "open_prices": open_prices,
            "high_prices": high_prices,
            "low_prices": low_prices,
            "ema_16": chart_empty,
            "ma_50": chart_empty,
            "ma_100": chart_empty,
            "ma_200": chart_empty,
            "price_overlays": chart_overlays,
            "rsi_values": rsi_list,
            "long_open_points": long_open_points,
            "long_close_points": long_close_points,
            "short_open_points": short_open_points,
            "short_close_points": short_close_points,
            "penalty_long_points": penalty_long_points,
            "penalty_short_points": penalty_short_points,
            "long_open_reasons": long_open_reasons,
            "long_close_reasons": long_close_reasons,
            "short_open_reasons": short_open_reasons,
            "short_close_reasons": short_close_reasons,
            "penalty_long_reasons": penalty_long_reasons,
            "penalty_short_reasons": penalty_short_reasons,
            "plot_end_offset": plot_end_offset,
            "plot_max_candles": plot_max_candles,
            "plot_step_candles": plot_step_candles,
            "plot_min_zoom_candles": plot_min_zoom_candles,
            "plot_max_render_candles": plot_max_render_candles,
            "plot_zoom_in_factor": plot_zoom_in_factor,
            "plot_zoom_out_factor": plot_zoom_out_factor,
            "plot_window_width_scale": plot_window_width_scale,
            "plot_window_height_scale": plot_window_height_scale,
            "plot_drag_preview_factor": plot_drag_preview_factor,
            "plot_drag_update_interval_ms": plot_drag_update_interval_ms,
            "plot_yscale_drag_sensitivity": plot_yscale_drag_sensitivity,
            "chart_show": show_chart,
            "chart_save_path": chart_file,
        },
    )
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


def build_parser():
    parser = argparse.ArgumentParser(
        description="Run the MA backtest with optional chart and report outputs."
    )
    parser.add_argument("--start", default="2025-01-01",
                        help="inclusive YYYY-MM-DD date or candle index")
    parser.add_argument("--end", default="2026-02-23",
                        help="exclusive YYYY-MM-DD date or candle index")
    parser.add_argument(
        "--params-source", choices=("config", "best", "file"), default=None,
        help="config=ma_strategy_config.py, best=optimizer winner, file=custom JSON",
    )
    parser.add_argument(
        "--best-params", default=str(DEFAULT_BEST_PARAMS_PATH),
        help="best_params.json used by --params-source=best",
    )
    parser.add_argument("--params-file", help="load parameter JSON directly; no source flag needed")
    parser.add_argument(
        "--config", dest="legacy_config",
        help="legacy alias for --params-source=file --params-file=FILE",
    )
    parser.add_argument(
        "--set", dest="set_values", action="append", default=[], metavar="NAME=VALUE",
        help="override one strategy setting; may be repeated",
    )
    parser.add_argument("--list-params", action="store_true",
                        help="print effective config defaults as JSON and exit")
    add_chart_arguments(parser)
    parser.add_argument("--quiet", action="store_true",
                        help="suppress per-trade and summary console output")
    parser.add_argument("--no-trade-log", action="store_true",
                        help="do not write trade CSV/XLSX or monthly CSV")
    excel_group = parser.add_mutually_exclusive_group()
    excel_group.add_argument(
        "--excel", dest="excel", action="store_true", default=True,
        help="create the formatted multi-sheet XLSX report (default)",
    )
    excel_group.add_argument(
        "--no-excel", dest="excel", action="store_false",
        help="skip the XLSX report and write only CSV files",
    )
    parser.add_argument("--output-dir", default="outputs/ma/backtest",
                        help="root directory for trade and monthly reports")
    parser.add_argument("--result-json", metavar="FILE",
                        help="write the final result dictionary as JSON")
    parser.add_argument("--print-result", action="store_true",
                        help="print the final result dictionary as JSON")
    add_runtime_arguments(parser)
    return parser


@runtime_session
@output_session
def main(argv=None):
    try:
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        configure_runtime(args, argv)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if args.list_params:
        print(json.dumps(asdict(build_ma_strategy_config()), indent=2, sort_keys=True))
        return 0
    if args.legacy_config:
        if args.params_source not in (None, "config") or args.params_file:
            parser.error("--config cannot be combined with --params-source/--params-file")
        args.params_source = "file"
        args.params_file = args.legacy_config
    try:
        tune, source_description = resolve_parameter_source(
            args.params_source,
            params_file=args.params_file,
            best_params=args.best_params,
        )
        overrides = _parse_set_overrides(args.set_values)
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
    if overrides:
        tune = {**(tune or {}), **overrides}
    tune = {**(tune or {}), 'optimize': False}

    if not args.quiet:
        print(f"Parameter source: {source_description}")
        if overrides:
            print(f"CLI overrides: {', '.join(sorted(overrides))}")
    result = ma_strategy(
        tune=tune,
        start=_parse_bound(args.start),
        end=_parse_bound(args.end),
        **chart_options(args),
        verbose=not args.quiet,
        write_trades=not args.no_trade_log,
        write_excel=args.excel,
        output_dir=args.output_dir,
    )
    result_json = serialize_result(result)
    if args.result_json:
        result_path = Path(args.result_json)
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(result_json + "\n", encoding="utf-8")
    if args.print_result:
        print(result_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
