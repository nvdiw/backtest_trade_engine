import json
from dataclasses import dataclass, fields, make_dataclass
from pathlib import Path


def _coerce_like(current_value, new_value):
    if isinstance(current_value, bool):
        if isinstance(new_value, str):
            return new_value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(new_value)
    if isinstance(current_value, int) and not isinstance(current_value, bool):
        return int(new_value)
    if isinstance(current_value, float):
        return float(new_value)
    return new_value


def _apply_common_tune(config, tune):
    if not tune:
        return config

    field_names = {field.name for field in fields(config)}
    for key, value in tune.items():
        if key in field_names:
            current = getattr(config, key)
            if key.startswith(('long_', 'short_')) and key.split('_', 1)[1] in DIRECTIONAL_FIELDS:
                current = getattr(config, key.split('_', 1)[1])
                value = None if value is None else _coerce_like(current, value)
                setattr(config, key, value)
            else:
                setattr(config, key, _coerce_like(current, value))

    # Backward-compatible tune aliases used by optimize.py and older runs.
    if 'trade_amount_percent_neworder' in tune:
        config.scale_entry_amount_percent = float(tune['trade_amount_percent_neworder'])

    if 'scale_entry_trigger_pct' in tune:
        trigger_pct = float(tune['scale_entry_trigger_pct'])
        config.scale_entry_profit_trigger_pct = trigger_pct
        config.scale_entry_loss_trigger_pct = trigger_pct
    elif 'scale_in_trigger_move_pct' in tune:
        trigger_pct = float(tune['scale_in_trigger_move_pct'])
        config.scale_entry_profit_trigger_pct = trigger_pct
        config.scale_entry_loss_trigger_pct = trigger_pct

    if 'loss_scale_entry_long_atr_ratio_min' in tune:
        config.profit_scale_entry_atr_ratio_min = float(tune['loss_scale_entry_long_atr_ratio_min'])
    if 'loss_scale_entry_short_atr_ratio_min' in tune:
        config.profit_scale_entry_atr_ratio_min = float(tune['loss_scale_entry_short_atr_ratio_min'])

    if 'ema_16' in tune:
        config.ema_16_period = int(tune['ema_16'])
    if 'ma_50' in tune:
        config.ma_50_period = int(tune['ma_50'])
    if 'ma_100' in tune:
        config.ma_100_period = int(tune['ma_100'])
    if 'ma_200' in tune:
        config.ma_200_period = int(tune['ma_200'])

    config.max_open_trades = max(1, int(config.max_open_trades))

    return config


@dataclass
class CapitalConfig:
    # Initial account balance used by the backtest.
    balance: float = 1000
    # Default leverage before safe-leverage tiers override it.
    leverage: float = 10
    # Main order size as a fraction of tactical balance.
    trade_amount_percent: float = 0.5
    # Reserved capital kept outside active balance.
    save_money: float = 0
    # fee rate.
    fee_rate: float = 0.0005
    # Adverse market-order price movement applied on every entry and exit.
    slippage_rate: float = 0.0001
    # Conservative funding cost charged per eight-hour interval on open notional.
    funding_rate_per_8h: float = 0.00005
    # Maintenance-margin fraction used by the simplified liquidation model.
    maintenance_margin_rate: float = 0.005
    # Extra notional fee charged when a position is liquidated.
    liquidation_fee_rate: float = 0.002


@dataclass
class SafeLeverageConfig:
    # Leverage used when account capital drops into the lowest safety tier.
    safe_leverage_low: float = 2
    # Leverage used for the middle safety tier.
    safe_leverage_med: float = 3
    # Leverage used for the high safety tier before default leverage resumes.
    safe_leverage_high: float = 4
    # Capital percent threshold for the low leverage tier.
    safe_leverage_balance_pct_low: float = 80
    # Capital percent threshold for the medium leverage tier.
    safe_leverage_balance_pct_med: float = 80
    # Capital percent threshold for the high leverage tier.
    safe_leverage_balance_pct_high: float = 90
    # Refill active balance from saved money below this tactical-balance percent.
    save_money_recover_trigger_pct: float = 75


@dataclass
class MonthlyControlConfig:
    # Monthly profit percent that pauses trading when profit filter is enabled.
    monthly_profit_percent_stop_trade: int = 9
    # Monthly loss percent that pauses trading when loss filter is enabled.
    monthly_loss_percent_stop_trade: int = 19
    # Tactical balance increase after a profitable stopped month.
    monthly_compound: float = 3
    # Enable monthly profit stop behavior.
    monthly_profit_close_filter: bool = True
    # Enable monthly loss stop behavior.
    monthly_loss_close_filter: bool = False


@dataclass
class ScaleEntryConfig:
    # Extra scale-in order size as a fraction of tactical balance.
    scale_entry_amount_percent: float = 0.2
    # Price move needed to add another entry in the winning direction.
    scale_entry_profit_trigger_pct: float = 0.039
    # Price move needed to add another entry in the losing direction.
    scale_entry_loss_trigger_pct: float = 0.03
    # Allow scale-in entries after price moves in favor of the first entry.
    scale_entry_on_profit_enabled: bool = True
    # Allow scale-in entries after price moves against the first entry.
    scale_entry_on_loss_enabled: bool = False
    # Master switch for all scale-in behavior.
    scale_in_enabled: bool = True
    # Require extra quality checks before loss-side scale-in entries.
    profit_scale_entry_filter_enabled: bool = True
    # Minimum entry score required for loss-side scale-in entries.
    profit_scale_entry_min_score: int = 4
    # Minimum ATR/ATR_MA ratio for loss-side scale-in entries.
    profit_scale_entry_atr_ratio_min: float = 1.1


@dataclass
class TradeFilterConfig:
    # Enable ADX filters for entries/exits.
    adx_filter: bool = True
    # Enable volume spike filters.
    volume_filter: bool = True
    # Enable ATR quality filters.
    atr_filter: bool = True
    # Stop trading until next month after too many consecutive losses.
    consecutive_losses_month_stop_filter: bool = False
    # Skip trades after loss streak logic requests it.
    skip_logic: bool = False
    # Maximum simultaneously open positions.
    max_open_trades: int = 2
    # Candles to wait after a large unlevered PnL event.
    cooldown_after_big_pnl: int = 4 * 3


@dataclass
class EntryContextConfig:
    # Minimum EMA/MA distance used by score logic.
    ma_distance_threshold: float = 0.00159
    # Minimum candle body move used by score logic.
    candle_move_threshold: float = 0.008
    # Strong move threshold around cross events, in percent.
    impulse_move_threshold_pct: float = 1.5
    # Number of candles used to inspect impulse moves.
    impulse_lookback: int = 5
    # ATR multiplier used to penalize late entries.
    late_entry_atr_mult: float = 0.8
    # Candle body ratio used to detect late entries.
    late_entry_body_ratio: float = 0.8
    # EMA distance percent used to detect late entries.
    late_entry_ema_pct: float = 0.005


@dataclass
class ExitRuleConfig:
    # Minimum score needed to open a trade.
    entry_score_threshold: int = 9
    # Minimum score needed to close a trade.
    exit_score_threshold: int = 6
    # Window used for EMA slope calculations.
    slope_window: int = 5
    # Profit percent where trailing exit logic becomes active.
    trail_activate_pct: float = 0.007
    # Pullback percent from high/low that triggers trailing exit.
    trail_retrace_pct: float = 0.003
    # First loss guard threshold.
    loss_exit_pct_1: float = 0.05
    # Second loss guard threshold.
    loss_exit_pct_2: float = 0.04
    # First profit guard threshold.
    profit_exit_pct_1: float = 0.15
    # Second profit guard threshold.
    profit_exit_pct_2: float = 0.10
    # Legacy single loss guard key kept for old optimize grids.
    loss_exit_pct: float = 0.0
    # Legacy single profit guard key kept for old optimize grids.
    profit_exit_pct: float = 0.0
    # Step size for moving locked loss/profit targets.
    loss_lock_step_pct: float = 0.01
    # ADX value below/above which exit logic can score a close.
    adx_exit_threshold: float = 15.0
    # Lookback window for ADX exit checks.
    adx_exit_lookback: int = 1
    # ADX value required by entry scoring.
    entry_adx_threshold: float = 20.5
    # ATR/ATR_MA ratio required by entry scoring.
    entry_atr_threshold: float = 1.2
    # Opposite candle body size multiplier for exit scoring.
    opposite_atr_body_mult: float = 0.6
    # Sharp move threshold after a cross, in percent.
    sharp_move_threshold_pct: float = 12.0
    # Candles used to search for sharp post-cross moves.
    sharp_move_lookback_candles: int = 600
    # Candles where post-cross sharp-move penalty is active.
    post_cross_penalty_candles: int = 15
    # Loss streak count that can stop trading until next month.
    consecutive_losses_stop_until_month: int = 5


@dataclass
class IndicatorPeriodConfig:
    # ADX period.
    period_adx: int = 14
    # ATR period.
    period_atr: int = 14
    # Moving average period applied to ATR.
    period_atr_ma: int = 21
    # Volume moving average period.
    period_vol_avg: int = 12
    # RSI period.
    period_rsi: int = 14
    # Multiplier used to detect volume spikes.
    volume_spike_multiplier: float = 1.24
    # EMA period used as the fast MA line.
    ema_16_period: int = 16
    # Medium MA period.
    ma_50_period: int = 50
    # Long MA period.
    ma_100_period: int = 102
    # Slow MA period.
    ma_200_period: int = 198


@dataclass
class ChartConfig:
    # Candle limit for normal chart rendering.
    plot_max_candles: int = 1200
    # Skip latest N candles when inspecting older chart windows.
    plot_end_offset: int = 0
    # Candle step for chart navigation.
    plot_step_candles: int = 300
    # Minimum visible candles while zooming.
    plot_min_zoom_candles: int = 80
    # Max rendered candles after aggregation.
    plot_max_render_candles: int = 900
    # Mouse-wheel zoom-in multiplier.
    plot_zoom_in_factor: float = 0.8
    # Mouse-wheel zoom-out multiplier.
    plot_zoom_out_factor: float = 1.6
    # Chart window width relative to screen.
    plot_window_width_scale: float = 0.94
    # Chart window height relative to screen.
    plot_window_height_scale: float = 0.90
    # Render less data during drag for smoother chart movement.
    plot_drag_preview_factor: float = 0.20
    # Drag redraw throttle in milliseconds.
    plot_drag_update_interval_ms: int = 75
    # Vertical zoom sensitivity for right-drag.
    plot_yscale_drag_sensitivity: float = 0.0030
    # Show penalty markers on the chart.
    plot_post_cross_penalty_markers: bool = True


@dataclass
class ScoreWeightConfig:
    # Entry score: EMA/MA cross condition.
    entry_score_cross: int = 1
    # Entry score: EMA position versus MA50.
    entry_score_ema_vs_ma50: int = 3
    # Entry score: MA trend alignment.
    entry_score_ma_trend: int = 1
    # Entry score: MA distance or candle strength.
    entry_score_ma_distance_or_candle: int = 1
    # Entry score: ADX strength.
    entry_score_adx: int = 1
    # Entry score: volume confirmation.
    entry_score_volume: int = 2
    # Entry score penalty for late entries.
    entry_late_penalty: int = 1
    # Exit score: first loss guard.
    exit_score_loss_guard_1: int = 3
    # Exit score: second loss guard.
    exit_score_loss_guard_2: int = 1
    # Exit score: first profit guard.
    exit_score_profit_guard_1: int = 3
    # Exit score: second profit guard.
    exit_score_profit_guard_2: int = 3
    # Legacy single loss guard score kept for old optimize grids.
    exit_score_loss_guard: int = 0
    # Legacy single profit guard score kept for old optimize grids.
    exit_score_profit_guard: int = 0
    # Exit score: EMA slope.
    exit_score_ema_slope: int = 1
    # Exit score: EMA/MA cross.
    exit_score_ema_cross: int = 3
    # Exit score: MA trend.
    exit_score_ma_trend: int = 1
    # Exit score: trailing exit condition.
    exit_score_trailing: int = 1
    # Exit score: ADX condition.
    exit_score_adx: int = 1
    # Exit score: strong opposite candle.
    exit_score_opposite_candle: int = 1
    # Exit score penalty after sharp post-cross moves.
    post_cross_penalty_score: int = 3

@dataclass
class PositionsMonthlyFilter:

    # --- master switch
    rsi_trade_monthly_filter_on: bool = True

    # --- RSI thresholds
    rsi_long_open_monthly_profit: int = 20
    rsi_long_close_monthly_profit: int = 79
    rsi_short_open_monthly_profit: int = 70
    rsi_short_close_monthly_profit: int = 20

    # --- risk / trade management
    rsi_long_tp_pct: float = 0.06
    rsi_long_sl_pct: float = 0.06
    rsi_short_tp_pct: float = 0.04
    rsi_short_sl_pct: float = 0.03

    rsi_max_open_trades: int = 1
    rsi_trade_amount_percent: float = 0.4
    rsi_leverage: int = 4

    # --- cooldown
    rsi_cooldown_filter: bool = True
    rsi_cooldown_bars: int = 10

    # --- RSI extreme detection
    lowest_rsi_last_n_value: int = 1
    highest_rsi_last_n_value: int = 1

    # --- NEW (IMPORTANT IMPROVEMENTS)
    rsi_entry_buffer: int = 8
    rsi_distance_threshold: int = 10

@dataclass
class BaseStrategyConfig(
    CapitalConfig,
    SafeLeverageConfig,
    MonthlyControlConfig,
    ScaleEntryConfig,
    TradeFilterConfig,
    EntryContextConfig,
    ExitRuleConfig,
    IndicatorPeriodConfig,
    ChartConfig,
    ScoreWeightConfig,
    PositionsMonthlyFilter,
):
    """Shared settings used by MA and RSI strategies."""


# Portfolio capital, monthly stops, costs and loss-streak controls remain shared.
# None explicitly means inherit the legacy common value, including in saved JSON.
DIRECTIONAL_FIELDS = tuple(dict.fromkeys([
    *(f.name for group in (ScaleEntryConfig, EntryContextConfig, ExitRuleConfig,
                           IndicatorPeriodConfig, ScoreWeightConfig)
      for f in fields(group) if f.name != 'consecutive_losses_stop_until_month'),
    'adx_filter', 'volume_filter', 'atr_filter', 'max_open_trades',
    'cooldown_after_big_pnl', 'trade_amount_percent', 'leverage',
    *(f.name for f in fields(SafeLeverageConfig) if f.name != 'save_money_recover_trigger_pct'),
    *(f.name for f in fields(PositionsMonthlyFilter)
      if not f.name.startswith(('rsi_long_', 'rsi_short_'))),
]))
# Optional defaults for the main strategy. Add any name from DIRECTIONAL_FIELDS.
# Example: {'ema_16_period': 20, 'ma_50_period': 60}. Empty means legacy inheritance.
MA_LONG_DEFAULTS = {}
MA_SHORT_DEFAULTS = {}

@dataclass
class MAFeatureConfig:
    # Master switches for both directions; False overrides side-specific settings.
    scale_enabled: bool = True
    rsi_enabled: bool = True


MAStrategyConfig = make_dataclass(
    'MAStrategyConfig',
    [(f'{side}_{name}', object, defaults.get(name))
     for side, defaults in (('long', MA_LONG_DEFAULTS), ('short', MA_SHORT_DEFAULTS))
     for name in DIRECTIONAL_FIELDS]
    + [('long_enabled', bool, True), ('short_enabled', bool, True)],
    bases=(BaseStrategyConfig, MAFeatureConfig), namespace={'__module__': __name__},
)


def directional_config(config, side):
    """Resolve a side once, outside the candle loop; never mutate shared config."""
    if side not in ('long', 'short'):
        raise ValueError('side must be long or short')
    values = {f.name: getattr(config, f.name) for f in fields(BaseStrategyConfig)}
    for name in DIRECTIONAL_FIELDS:
        value = getattr(config, f'{side}_{name}', None)
        if value is not None:
            values[name] = value
    # Legacy and per-side controls cannot bypass a disabled master switch.
    if not getattr(config, 'scale_enabled', True):
        values['scale_in_enabled'] = False
    if not getattr(config, 'rsi_enabled', True):
        values['rsi_trade_monthly_filter_on'] = False
    return BaseStrategyConfig(**values)


@dataclass
class RSIStrategyConfig(BaseStrategyConfig):
    leverage: float = 1
    trade_amount_percent: float = 0.10
    monthly_profit_close_filter: bool = False
    monthly_loss_close_filter: bool = False
    adx_filter: bool = False
    volume_filter: bool = False
    atr_filter: bool = False
    max_open_trades: int = 5
    safe_leverage_low: float = 1
    safe_leverage_med: float = 1
    safe_leverage_high: float = 1
    period_rsi: int = 10

    # RSI strategy controls
    symbol_change_pct: float = 0.0
    more_symbol_change_pct: float = 0.05
    rsi_symbol_change_pct: float = 0.02
    max_trade_change_pct: float = 0.0
    static_dynamic_money_pct: float = 0.90
    rsi_open_value: int = 35
    rsi_close_value: float = 90
    add_remove_maxtrades_power: bool = True


def build_ma_strategy_config(tune=None):
    return _apply_common_tune(MAStrategyConfig(), tune)


def build_validated_ma_strategy_config(tune=None):
    """Strict runtime/plugin boundary; retain legacy partial-config helpers."""
    if tune:
        unknown = set(tune) - MAStrategyConfig.__dataclass_fields__.keys() - _TUNE_ALIASES - {'optimize'}
        if unknown:
            raise ValueError('unknown strategy parameter(s): ' + ', '.join(sorted(unknown)))
    return build_ma_strategy_config(tune)


def build_rsi_strategy_config(tune=None):
    return _apply_common_tune(RSIStrategyConfig(), tune)


_TUNE_ALIASES = {
    "trade_amount_percent_neworder", "scale_entry_trigger_pct",
    "scale_in_trigger_move_pct", "loss_scale_entry_long_atr_ratio_min",
    "loss_scale_entry_short_atr_ratio_min", "ema_16", "ma_50",
    "ma_100", "ma_200",
}


def normalize_ma_strategy_tune(tune, source="parameter overrides"):
    """Validate and type-coerce an MA strategy override mapping."""
    if not isinstance(tune, dict):
        raise ValueError(f"{source} must contain a JSON object")

    valid_keys = {field.name for field in fields(MAStrategyConfig)} | _TUNE_ALIASES
    unknown = sorted(set(tune) - valid_keys)
    if unknown:
        raise ValueError(
            f"{source} contains unknown strategy parameter(s): {', '.join(unknown)}"
        )
    # Build once to validate/coerce every supplied value before a long run starts.
    config = build_ma_strategy_config(tune)
    return {
        key: getattr(config, key) if hasattr(config, key) else value
        for key, value in tune.items()
    }


def load_ma_strategy_tune(path):
    """Load and validate a JSON parameter override for ``ma_strategy``."""
    path = Path(path)
    with path.open(encoding="utf-8") as config_file:
        tune = json.load(config_file)
    return normalize_ma_strategy_tune(tune, source=str(path))


# Every key is an existing MAStrategyConfig setting.  Defaults in
# ma_strategy_config.py remain unchanged; the optimizer only passes candidates via
# ``tune`` and writes the winning values to JSON.
FULL_PARAM_GRID = {
    # Capital baseline (singletons prevent meaningless score scaling)
    "balance": [1000],
    "save_money": [0],
    "fee_rate": [0.0005],
    # Execution assumptions are fixed during signal search and stressed later.
    "slippage_rate": [0.0001],
    "funding_rate_per_8h": [0.00005],
    "maintenance_margin_rate": [0.005],
    "liquidation_fee_rate": [0.002],
    # Entry context and thresholds
    "entry_score_threshold": [6, 7, 8, 9, 10, 11, 12],
    "exit_score_threshold": [4, 5, 6, 7, 8, 9, 10],
    "ma_distance_threshold": [0.0008, 0.0010, 0.00125, 0.0015, 0.00159, 0.0020, 0.0025, 0.0030, 0.0040],
    "candle_move_threshold": [0.002, 0.004, 0.006, 0.008, 0.010, 0.012, 0.015],
    "impulse_move_threshold_pct": [0.75, 1.0, 1.5, 2.0, 2.5, 3.0],
    "impulse_lookback": [3, 4, 5, 6, 8, 10],
    "late_entry_atr_mult": [0.5, 0.8, 1.0, 1.2, 1.5, 2.0],
    "late_entry_body_ratio": [0.4, 0.6, 0.8, 1.0, 1.2],
    "late_entry_ema_pct": [0.002, 0.003, 0.004, 0.005, 0.007, 0.010],
    # Exit behavior
    "slope_window": [2, 3, 5, 8, 13],
    "trail_activate_pct": [0.003, 0.005, 0.007, 0.010, 0.015, 0.020],
    "trail_retrace_pct": [0.0015, 0.002, 0.003, 0.004, 0.005, 0.008],
    "loss_exit_pct_1": [0.015, 0.02, 0.025, 0.03, 0.04, 0.05],
    "loss_exit_pct_2": [0.03, 0.04, 0.05, 0.06, 0.08],
    "profit_exit_pct_1": [0.02, 0.03, 0.04, 0.05, 0.075, 0.10, 0.15],
    "profit_exit_pct_2": [0.06, 0.08, 0.10, 0.12, 0.15, 0.20],
    "loss_lock_step_pct": [0.005, 0.01, 0.015, 0.02, 0.03],
    "adx_exit_threshold": [12, 15, 18, 21, 24, 27],
    "adx_exit_lookback": [1, 2, 3, 5, 8],
    "opposite_atr_body_mult": [0.4, 0.6, 0.8, 1.0, 1.25, 1.5],
    "sharp_move_threshold_pct": [6, 8, 10, 12, 15, 18, 20],
    "sharp_move_lookback_candles": [100, 200, 300, 450, 600, 800, 1000],
    "post_cross_penalty_candles": [5, 10, 15, 20, 30],
    # Indicator periods and filters
    "ema_16_period": [10, 12, 14, 16, 18, 20, 24],
    "ma_50_period": [35, 40, 45, 50, 55, 60, 70],
    "ma_100_period": [80, 90, 100, 102, 110, 125, 140],
    "ma_200_period": [160, 180, 198, 200, 220, 240, 260],
    "period_adx": [8, 10, 12, 14, 16, 18, 21],
    "period_atr": [8, 10, 12, 14, 16, 18, 21],
    "period_atr_ma": [7, 10, 14, 18, 21, 28, 35],
    "period_vol_avg": [6, 8, 10, 12, 15, 18, 21, 30],
    "period_rsi": [7, 9, 11, 14, 18, 21],
    "entry_adx_threshold": [12, 15, 18, 20, 20.5, 22, 25, 28, 32],
    "entry_atr_threshold": [0.7, 0.85, 1.0, 1.1, 1.2, 1.35, 1.5],
    "volume_spike_multiplier": [0.9, 1.0, 1.1, 1.2, 1.24, 1.3, 1.45, 1.6, 1.8],
    "adx_filter": [False, True],
    "atr_filter": [False, True],
    "volume_filter": [False, True],
    # Score weights
    "entry_score_cross": [1, 2, 3, 4],
    "entry_score_ema_vs_ma50": [1, 2, 3, 4],
    "entry_score_ma_trend": [1, 2, 3],
    "entry_score_ma_distance_or_candle": [1, 2, 3],
    "entry_score_adx": [1, 2, 3],
    "entry_score_volume": [1, 2, 3],
    "entry_late_penalty": [0, 1, 2, 3, 4],
    "exit_score_loss_guard_1": [1, 2, 3, 4],
    "exit_score_loss_guard_2": [1, 2, 3, 4],
    "exit_score_profit_guard_1": [1, 2, 3, 4],
    "exit_score_profit_guard_2": [1, 2, 3, 4],
    "exit_score_ema_slope": [1, 2, 3, 4],
    "exit_score_ema_cross": [1, 2, 3, 4],
    "exit_score_ma_trend": [1, 2, 3],
    "exit_score_trailing": [1, 2, 3, 4],
    "exit_score_adx": [1, 2, 3],
    "exit_score_opposite_candle": [1, 2, 3],
    "post_cross_penalty_score": [0, 1, 2, 3, 4, 5],
    # Position sizing, safety, monthly controls, and scale-ins
    "trade_amount_percent": [0.2, 0.3, 0.4, 0.5, 0.6],
    "leverage": [1, 2, 3, 4, 5, 7, 10],
    "safe_leverage_low": [1, 2, 3, 4],
    "safe_leverage_med": [2, 3, 4, 5, 6],
    "safe_leverage_high": [3, 4, 5, 6, 8],
    "safe_leverage_balance_pct_low": [60, 70, 75, 80],
    "safe_leverage_balance_pct_med": [70, 75, 80, 85],
    "safe_leverage_balance_pct_high": [80, 85, 90, 95],
    "save_money_recover_trigger_pct": [60, 65, 70, 75, 80],
    "max_open_trades": [1, 2, 3, 4],
    "cooldown_after_big_pnl": [0, 4, 8, 12, 24, 48, 96],
    "monthly_profit_percent_stop_trade": [5, 7, 9, 12, 15, 20],
    "monthly_loss_percent_stop_trade": [8, 12, 16, 19, 20, 25, 30],
    "monthly_compound": [3],
    "monthly_profit_close_filter": [False, True],
    "monthly_loss_close_filter": [False, True],
    "consecutive_losses_month_stop_filter": [False, True],
    "consecutive_losses_stop_until_month": [3, 4, 5, 6, 8, 10],
    "skip_logic": [False, True],
    "scale_in_enabled": [False, True],
    "scale_entry_amount_percent": [0.05, 0.1, 0.15, 0.2, 0.3],
    "scale_entry_profit_trigger_pct": [0.005, 0.01, 0.02, 0.03, 0.039, 0.04, 0.06],
    "scale_entry_loss_trigger_pct": [0.005, 0.01, 0.02, 0.03, 0.04, 0.06],
    "scale_entry_on_profit_enabled": [False, True],
    "scale_entry_on_loss_enabled": [False, True],
    "profit_scale_entry_filter_enabled": [False, True],
    "profit_scale_entry_min_score": [2, 3, 4, 5, 6],
    "profit_scale_entry_atr_ratio_min": [0.8, 0.9, 1.0, 1.1, 1.25, 1.5],
    # RSI monthly sub-strategy used inside ma_strategy
    "rsi_trade_monthly_filter_on": [False, True],
    "rsi_long_open_monthly_profit": [10, 15, 20, 25, 30, 35],
    "rsi_long_close_monthly_profit": [60, 70, 79, 80, 85, 90],
    "rsi_short_open_monthly_profit": [55, 60, 65, 70, 75, 80],
    "rsi_short_close_monthly_profit": [10, 15, 20, 25, 30, 35],
    "rsi_long_tp_pct": [0.02, 0.03, 0.04, 0.05, 0.06, 0.08, 0.10],
    "rsi_long_sl_pct": [0.02, 0.03, 0.04, 0.05, 0.06, 0.08],
    "rsi_short_tp_pct": [0.02, 0.03, 0.04, 0.05, 0.06, 0.08, 0.10],
    "rsi_short_sl_pct": [0.01, 0.02, 0.03, 0.04, 0.05, 0.06],
    "rsi_max_open_trades": [1, 2, 3, 4],
    "rsi_trade_amount_percent": [0.1, 0.2, 0.3, 0.4, 0.5],
    "rsi_leverage": [1, 2, 3, 4, 5, 6, 8],
    "rsi_cooldown_filter": [False, True],
    "rsi_cooldown_bars": [0, 4, 8, 10, 12, 16, 24, 48],
    "lowest_rsi_last_n_value": [1, 2, 3, 5, 8, 13],
    "highest_rsi_last_n_value": [1, 2, 3, 5, 8, 13],
    "rsi_entry_buffer": [2, 4, 6, 8, 10, 12],
    "rsi_distance_threshold": [4, 6, 8, 10, 12, 15, 20],
    # Chart-only settings remain fixed because charts are disabled in optimize mode.
    "plot_max_candles": [1200],
    "plot_end_offset": [0],
    "plot_step_candles": [300],
    "plot_min_zoom_candles": [80],
    "plot_max_render_candles": [900],
    "plot_zoom_in_factor": [0.8],
    "plot_zoom_out_factor": [1.6],
    "plot_window_width_scale": [0.94],
    "plot_window_height_scale": [0.90],
    "plot_drag_preview_factor": [0.20],
    "plot_drag_update_interval_ms": [75],
    "plot_yscale_drag_sensitivity": [0.0030],
    "plot_post_cross_penalty_markers": [True],
}

LEGACY_FOCUSED_PARAM_GRID = {
    "entry_score_threshold": [6, 7, 8, 9, 10, 11, 12],
    "exit_score_threshold": [4, 5, 6, 7, 8, 9, 10],
    # Score weights
    "entry_score_cross": [1, 2, 3, 4],
    "entry_score_ema_vs_ma50": [1, 2, 3, 4],
    "entry_score_ma_trend": [1, 2, 3],
    "entry_score_ma_distance_or_candle": [1, 2, 3],
    "entry_score_adx": [1, 2, 3],
    "entry_score_volume": [1, 2, 3],
    "entry_late_penalty": [0, 1, 2, 3, 4],
    "exit_score_loss_guard_1": [1, 2, 3, 4],
    "exit_score_loss_guard_2": [1, 2, 3, 4],
    "exit_score_profit_guard_1": [1, 2, 3, 4],
    "exit_score_profit_guard_2": [1, 2, 3, 4],
    "exit_score_ema_slope": [1, 2, 3, 4],
    "exit_score_ema_cross": [1, 2, 3, 4],
    "exit_score_ma_trend": [1, 2, 3],
    "exit_score_trailing": [1, 2, 3, 4],
    "exit_score_adx": [1, 2, 3],
    "exit_score_opposite_candle": [1, 2, 3],
    "post_cross_penalty_score": [0, 1, 2, 3, 4, 5],
    # Tune the indicators that create the signals as well as their scores.
    "ema_16_period": [10, 12, 14, 16, 18, 20, 24],
    "ma_50_period": [35, 40, 45, 50, 55, 60, 70],
    "ma_100_period": [80, 90, 100, 102, 110, 125, 140],
    "ma_200_period": [160, 180, 198, 200, 220, 240, 260],
    "period_adx": [8, 10, 12, 14, 16, 18, 21],
    "period_atr": [8, 10, 12, 14, 16, 18, 21],
    "period_atr_ma": [7, 10, 14, 18, 21, 28, 35],
    "period_vol_avg": [6, 8, 10, 12, 15, 18, 21, 30],
    "period_rsi": [7, 9, 11, 14, 18, 21],
    "entry_adx_threshold": [12, 15, 18, 20, 20.5, 22, 25, 28, 32],
    "entry_atr_threshold": [0.7, 0.85, 1.0, 1.1, 1.2, 1.35, 1.5],
    "volume_spike_multiplier": [0.9, 1.0, 1.1, 1.2, 1.24, 1.3, 1.45, 1.6, 1.8],
    "rsi_entry_buffer": [2, 4, 6, 8, 10, 12],
    "rsi_distance_threshold": [4, 6, 8, 10, 12, 15, 20],
}


# Editable directional MA/entry search; shared weights remain at the seed values.
FOCUSED_PARAM_GRID = json.loads(
    (Path(__file__).parent / 'param_grids' / 'ma_focused.json').read_text(encoding='utf-8')
)

FULL_PARAM_GRID.update(long_enabled=[True], short_enabled=[True])


def _grid_subset(*prefixes, extra=()):
    keys = set(extra)
    for key in FULL_PARAM_GRID:
        if key.startswith(prefixes):
            keys.add(key)
    return {key: values for key, values in FULL_PARAM_GRID.items() if key in keys}


PARAMETER_PROFILES = {
    # Directional focus starts from the supplied winner; legacy grid remains available.
    "focused": FOCUSED_PARAM_GRID,
    "focused_legacy": LEGACY_FOCUSED_PARAM_GRID,
    "signal": _grid_subset(
        "entry_", "ma_distance", "candle_move", "impulse_", "late_entry_",
        "period_", "volume_spike", "adx_filter", "atr_filter", "volume_filter",
        extra=("ema_16_period", "ma_50_period", "ma_100_period", "ma_200_period"),
    ),
    "exit": _grid_subset(
        "exit_", "trail_", "loss_exit", "profit_exit", "loss_lock",
        "adx_exit", "opposite_", "sharp_move", "post_cross_", "slope_window",
    ),
    "risk": _grid_subset(
        "safe_leverage", "monthly_", "scale_", "profit_scale_", "consecutive_",
        extra=(
            "trade_amount_percent", "leverage", "save_money_recover_trigger_pct",
            "max_open_trades", "cooldown_after_big_pnl", "skip_logic",
        ),
    ),
    "risk_core": _grid_subset(
        "safe_leverage", "monthly_", "consecutive_",
        extra=(
            "trade_amount_percent", "leverage", "save_money_recover_trigger_pct",
            "max_open_trades", "cooldown_after_big_pnl", "skip_logic",
        ),
    ),
    "rsi": _grid_subset("rsi_", "lowest_rsi_", "highest_rsi_"),
    "scale": _grid_subset("scale_", "profit_scale_"),
    "full": FULL_PARAM_GRID,
}

STAGED_AUTO_PHASES = (
    ("signal", "signal"),
    ("exit", "exit"),
    ("risk", "risk_core"),
    ("rsi", "rsi"),
    ("scale", "scale"),
)

# Side profiles deliberately omit shared aliases for directional keys: mutating
# both the inherited key and its override would waste trials on inactive values.
for _side in ('long', 'short'):
    for _name, _grid in list(PARAMETER_PROFILES.items()):
        if _name in ('focused', 'signal', 'exit', 'risk_core', 'rsi', 'scale', 'full'):
            PARAMETER_PROFILES[f'{_side}_{_name}'] = {
                (key if key.startswith((f'rsi_{_side}_', f'{_side}_')) else f'{_side}_{key}'): values
                for key, values in _grid.items()
                if key in DIRECTIONAL_FIELDS or key.startswith((f'rsi_{_side}_', f'{_side}_'))
            }
    PARAMETER_PROFILES[_side] = PARAMETER_PROFILES[f'{_side}_full']
PARAMETER_PROFILES['portfolio'] = {
    key: values for key, values in FULL_PARAM_GRID.items()
    if key not in DIRECTIONAL_FIELDS and not key.startswith(('rsi_long_', 'rsi_short_'))
}
PARAMETER_PROFILES['directional'] = {
    **PARAMETER_PROFILES['portfolio'], **PARAMETER_PROFILES['long'], **PARAMETER_PROFILES['short']
}


param_grid = FULL_PARAM_GRID
