import json
import math
from dataclasses import dataclass, fields, make_dataclass, replace
from pathlib import Path


def _coerce_like(current_value, new_value, *, integer=False):
    if isinstance(current_value, bool):
        if isinstance(new_value, str):
            value = new_value.strip().lower()
            if value in {'1', 'true', 'yes', 'on'}:
                return True
            if value in {'0', 'false', 'no', 'off'}:
                return False
            raise ValueError(f'invalid boolean value: {new_value!r}')
        if new_value not in (True, False, 0, 1):
            raise ValueError(f'invalid boolean value: {new_value!r}')
        return bool(new_value)
    if isinstance(current_value, int) and not isinstance(current_value, bool):
        value = float(new_value)
        if not math.isfinite(value):
            raise ValueError('numeric configuration values must be finite')
        if integer and (isinstance(new_value, bool) or not value.is_integer()):
            raise ValueError(f'expected an integer, got {new_value!r}')
        # Integer defaults do not make scores, percentages, capital or leverage
        # integer quantities. Preserve valid fractional controls instead of
        # silently truncating e.g. a 0.1% monthly limit to zero.
        return int(value) if value.is_integer() else value
    if isinstance(current_value, float):
        value = float(new_value)
        if not math.isfinite(value):
            raise ValueError('numeric configuration values must be finite')
        return value
    return new_value


def _integer_parameter(name):
    if name.startswith(('long_', 'short_')):
        name = name.split('_', 1)[1]
    return (name.endswith('_period') or name.startswith('period_') or name in {
        'max_open_trades', 'rsi_max_open_trades', 'cooldown_after_big_pnl',
        'rsi_cooldown_bars', 'lowest_rsi_last_n_value', 'highest_rsi_last_n_value',
        'slope_window', 'adx_exit_lookback', 'sharp_move_lookback_candles',
        'post_cross_penalty_candles', 'impulse_lookback', 'consecutive_losses_stop_until_month',
        'plot_max_candles', 'plot_end_offset', 'plot_step_candles',
        'plot_min_zoom_candles', 'plot_max_render_candles', 'plot_drag_update_interval_ms'})


def _apply_common_tune(config, tune):
    if not tune:
        return config

    field_names = {field.name for field in fields(config)}
    for key, value in tune.items():
        if key in field_names:
            current = getattr(config, key)
            if key in EXIT_MA_FIELDS or (key.startswith(('long_', 'short_')) and key.split('_', 1)[1] in DIRECTIONAL_FIELDS):
                name = key.split('_', 1)[1] if key.startswith(('long_', 'short_')) else key
                current = getattr(config, name.removeprefix('exit_')) if name in EXIT_MA_FIELDS else getattr(config, name)
                value = None if value is None else _coerce_like(current, value, integer=_integer_parameter(name))
                setattr(config, key, value)
            else:
                setattr(config, key, _coerce_like(current, value, integer=_integer_parameter(key)))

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
        config.ema_16_period = _coerce_like(0, tune['ema_16'], integer=True)
    if 'ma_50' in tune:
        config.ma_50_period = _coerce_like(0, tune['ma_50'], integer=True)
    if 'ma_100' in tune:
        config.ma_100_period = _coerce_like(0, tune['ma_100'], integer=True)
    if 'ma_200' in tune:
        config.ma_200_period = _coerce_like(0, tune['ma_200'], integer=True)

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
    monthly_profit_close_filter: bool = False
    # Enable monthly loss stop behavior.
    monthly_loss_close_filter: bool = False
    # Raise tactical balance to cash balance after 8% growth when both monthly stops are off.
    tactical_balance_auto_growth_filter: bool = False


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
    # None inherits this direction's entry period, preserving saved strategies.
    exit_ema_16_period: int | None = None
    exit_ma_50_period: int | None = None
    exit_ma_100_period: int | None = None
    exit_ma_200_period: int | None = None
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
    """Settings shared by MA's signal features and directional configuration."""
    # Full precision is the runtime default, including for older parameter files.
    # Explicit legacy mode exists to replay archived rounded-calculation studies.
    indicator_precision: str = 'full'


MA_PERIOD_FIELDS = ('ema_16_period', 'ma_50_period', 'ma_100_period', 'ma_200_period')
EXIT_MA_FIELDS = tuple('exit_' + name for name in MA_PERIOD_FIELDS)


def ma_phase_config(config, phase):
    """Resolve MA periods without allowing exit warmup to alter entry EMA seeds."""
    if phase not in ('entry', 'exit'):
        raise ValueError('phase must be entry or exit')
    periods = {name: (getattr(config, 'exit_' + name) if phase == 'exit' and
                     getattr(config, 'exit_' + name) is not None else getattr(config, name))
               for name in MA_PERIOD_FIELDS}
    return replace(config, **periods, **dict.fromkeys(EXIT_MA_FIELDS))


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
    scale_enabled: bool = False
    rsi_enabled: bool = False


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


def build_ma_strategy_config(tune=None):
    config = _apply_common_tune(MAStrategyConfig(), tune)
    if config.indicator_precision not in ('full', 'legacy_rounded'):
        raise ValueError('indicator_precision must be full or legacy_rounded')
    return config


def build_validated_ma_strategy_config(tune=None):
    """Strict runtime/plugin boundary; retain legacy partial-config helpers."""
    if tune:
        unknown = set(tune) - MAStrategyConfig.__dataclass_fields__.keys() - _TUNE_ALIASES - {'optimize'}
        if unknown:
            raise ValueError('unknown strategy parameter(s): ' + ', '.join(sorted(unknown)))
    config = build_ma_strategy_config(tune)
    for side in ('long', 'short'):
        resolved = directional_config(config, side)
        for name in ('period_adx', 'period_atr', 'period_atr_ma', 'period_vol_avg', 'period_rsi'):
            if getattr(resolved, name) < 1:
                raise ValueError(f'{side} {name} must be positive')
        for phase in ('entry', 'exit'):
            periods = [getattr(ma_phase_config(resolved, phase), name) for name in MA_PERIOD_FIELDS]
            if any(value < 1 for value in periods) or periods != sorted(periods):
                raise ValueError(f'{side} {phase} MA periods must be positive and ordered')
    return config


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
CANONICAL_PARAMETER_DOMAINS = {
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
    "entry_score_threshold": [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18],
    "exit_score_threshold": [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    "ma_distance_threshold": [0.0002, 0.0004, 0.0006, 0.0008, 0.0009, 0.001, 0.0011, 0.0012, 0.00125, 0.0014, 0.0015, 0.00159, 0.0016, 0.0018, 0.002, 0.00225, 0.0025, 0.00275, 0.003, 0.0035, 0.004, 0.0045, 0.005, 0.006, 0.008],
    "candle_move_threshold": [0.0005, 0.001, 0.002, 0.003, 0.004, 0.005, 0.006, 0.007, 0.008, 0.009, 0.01, 0.011, 0.012, 0.014, 0.015, 0.018, 0.02, 0.025],
    "impulse_move_threshold_pct": [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0, 3.5, 4, 5],
    "impulse_lookback": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 20],
    "late_entry_atr_mult": [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 2.0, 2.25, 2.5, 3],
    "late_entry_body_ratio": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6],
    "late_entry_ema_pct": [0.0005, 0.001, 0.0015, 0.002, 0.0025, 0.003, 0.0035, 0.004, 0.0045, 0.005, 0.006, 0.007, 0.008, 0.009, 0.01, 0.012, 0.015, 0.02],
    # Exit behavior
    "slope_window": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 20, 25],
    "trail_activate_pct": [0.001, 0.002, 0.003, 0.004, 0.005, 0.006, 0.007, 0.008, 0.009, 0.01, 0.012, 0.015, 0.018, 0.02, 0.025, 0.03, 0.04],
    "trail_retrace_pct": [0.0005, 0.001, 0.0015, 0.002, 0.0025, 0.003, 0.0035, 0.004, 0.0045, 0.005, 0.006, 0.007, 0.008, 0.01, 0.012, 0.015],
    "loss_exit_pct_1": [0.005, 0.01, 0.0125, 0.015, 0.0175, 0.02, 0.0225, 0.025, 0.0275, 0.03, 0.035, 0.04, 0.045, 0.05, 0.06, 0.075],
    "loss_exit_pct_2": [0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.07, 0.08, 0.09, 0.1, 0.12],
    "profit_exit_pct_1": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.045, 0.05, 0.06, 0.075, 0.08, 0.1, 0.12, 0.15, 0.175, 0.2, 0.25],
    "profit_exit_pct_2": [0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.1, 0.11, 0.12, 0.14, 0.15, 0.175, 0.2, 0.225, 0.25, 0.3],
    "loss_lock_step_pct": [0.001, 0.0025, 0.005, 0.0075, 0.01, 0.0125, 0.015, 0.0175, 0.02, 0.025, 0.03, 0.035, 0.04, 0.05],
    "adx_exit_threshold": [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36],
    "adx_exit_lookback": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15],
    "opposite_atr_body_mult": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.25, 1.4, 1.5, 1.6, 1.8, 2],
    "sharp_move_threshold_pct": [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 30],
    "sharp_move_lookback_candles": [50, 100, 150, 200, 250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 800, 850, 900, 950, 1000, 1050, 1100, 1150, 1200, 1250, 1300, 1350, 1400, 1450, 1500, 1750, 2000],
    "post_cross_penalty_candles": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 45, 50, 60],
    # Indicator periods and filters
    "ema_16_period": [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 32, 35, 40, 45, 50],
    "ma_50_period": [20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120, 130, 140, 150],
    "ma_100_period": [50, 60, 70, 80, 90, 100, 102, 110, 120, 125, 130, 140, 150, 160, 170, 175, 180, 190, 200, 210, 220, 230, 240, 250, 275, 300],
    "ma_200_period": [100, 120, 140, 160, 180, 198, 200, 220, 240, 250, 260, 280, 300, 320, 325, 340, 350, 360, 375, 380, 400, 450, 500, 600],
    "period_adx": [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 35, 40],
    "period_atr": [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 35, 40],
    "period_atr_ma": [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 35, 40, 45, 50],
    "period_vol_avg": [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 35, 40, 45, 50, 60],
    "period_rsi": [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 28, 30, 35],
    "entry_adx_threshold": [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 20.5, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40],
    "entry_atr_threshold": [0.3, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.35, 1.4, 1.5, 1.6, 1.75, 2, 2.25],
    "volume_spike_multiplier": [0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15, 1.2, 1.24, 1.25, 1.3, 1.35, 1.4, 1.45, 1.5, 1.6, 1.7, 1.8, 2, 2.25, 2.5, 3],
    "adx_filter": [False, True],
    "atr_filter": [False, True],
    "volume_filter": [False, True],
    # Score weights
    "entry_score_cross": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "entry_score_ema_vs_ma50": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "entry_score_ma_trend": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "entry_score_ma_distance_or_candle": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "entry_score_adx": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "entry_score_volume": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "entry_late_penalty": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_loss_guard_1": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_loss_guard_2": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_profit_guard_1": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_profit_guard_2": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_ema_slope": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_ema_cross": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_ma_trend": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_trailing": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_adx": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "exit_score_opposite_candle": [0, 1, 2, 3, 4, 5, 6, 7, 8],
    "post_cross_penalty_score": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
    # Position sizing, safety, monthly controls, and scale-ins
    "trade_amount_percent": [0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8],
    "leverage": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15],
    "safe_leverage_low": [1, 2, 3, 4, 5, 6],
    "safe_leverage_med": [1, 2, 3, 4, 5, 6, 7, 8, 9],
    "safe_leverage_high": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12],
    "safe_leverage_balance_pct_low": [40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90],
    "safe_leverage_balance_pct_med": [50, 55, 60, 65, 70, 75, 80, 85, 90, 95],
    "safe_leverage_balance_pct_high": [60, 65, 70, 75, 80, 85, 90, 95, 100],
    "save_money_recover_trigger_pct": [60, 65, 70, 75, 80],
    "max_open_trades": [1, 2, 3, 4, 5, 6, 8],
    "cooldown_after_big_pnl": [0, 1, 2, 3, 4, 6, 8, 10, 12, 16, 20, 24, 32, 36, 48, 60, 72, 96, 120, 144, 192],
    "monthly_profit_percent_stop_trade": [5, 7, 9, 12, 15, 20],
    "monthly_loss_percent_stop_trade": [8, 12, 16, 19, 20, 25, 30],
    "monthly_compound": [3],
    "monthly_profit_close_filter": [False, True],
    "monthly_loss_close_filter": [False, True],
    "tactical_balance_auto_growth_filter": [False, True],
    "consecutive_losses_month_stop_filter": [False, True],
    "consecutive_losses_stop_until_month": [3, 4, 5, 6, 8, 10],
    "skip_logic": [False, True],
    "scale_in_enabled": [False, True],
    "scale_entry_amount_percent": [0.01, 0.025, 0.05, 0.075, 0.1, 0.125, 0.15, 0.175, 0.2, 0.225, 0.25, 0.3, 0.35, 0.4, 0.5],
    "scale_entry_profit_trigger_pct": [0.001, 0.0025, 0.005, 0.0075, 0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.039, 0.04, 0.045, 0.05, 0.06, 0.075, 0.08, 0.1],
    "scale_entry_loss_trigger_pct": [0.001, 0.0025, 0.005, 0.0075, 0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.045, 0.05, 0.06, 0.075, 0.08, 0.1],
    "scale_entry_on_profit_enabled": [False, True],
    "scale_entry_on_loss_enabled": [False, True],
    "profit_scale_entry_filter_enabled": [False, True],
    "profit_scale_entry_min_score": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
    "profit_scale_entry_atr_ratio_min": [0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.4, 1.5, 1.6, 1.75, 2],
    # RSI monthly sub-strategy used inside ma_strategy
    "rsi_trade_monthly_filter_on": [False, True],
    "rsi_long_open_monthly_profit": [5, 10, 15, 20, 25, 30, 35, 40, 45],
    "rsi_long_close_monthly_profit": [50, 55, 60, 65, 70, 75, 79, 80, 85, 90, 95],
    "rsi_short_open_monthly_profit": [45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95],
    "rsi_short_close_monthly_profit": [5, 10, 15, 20, 25, 30, 35, 40, 45],
    "rsi_long_tp_pct": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.07, 0.08, 0.09, 0.1, 0.12, 0.15],
    "rsi_long_sl_pct": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.07, 0.08, 0.09, 0.12, 0.15],
    "rsi_short_tp_pct": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.07, 0.08, 0.09, 0.1, 0.12, 0.15],
    "rsi_short_sl_pct": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.07, 0.09, 0.12, 0.15],
    "rsi_max_open_trades": [1, 2, 3, 4, 5, 6, 8],
    "rsi_trade_amount_percent": [0.025, 0.05, 0.075, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.7],
    "rsi_leverage": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12],
    "rsi_cooldown_filter": [False, True],
    "rsi_cooldown_bars": [0, 1, 2, 3, 4, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 36, 40, 48, 60, 72, 96],
    "lowest_rsi_last_n_value": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 25, 30],
    "highest_rsi_last_n_value": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 25, 30],
    "rsi_entry_buffer": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 20],
    "rsi_distance_threshold": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 30],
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


CANONICAL_PARAMETER_DOMAINS.update(long_enabled=[False, True], short_enabled=[False, True])
CANONICAL_PARAMETER_DOMAINS.update({side + "_" + key: list(values) for side in ("long", "short") for key, values in list(CANONICAL_PARAMETER_DOMAINS.items()) if key in DIRECTIONAL_FIELDS})

# Search ranges live only in these JSON sources. Paths are independent of cwd.
OPTIMIZER_PROFILE_SOURCES = {
    'focused': Path(__file__).parent / 'profiles/ma_focused.json',
    'focused_legacy': Path(__file__).parent / 'profiles/ma_focused_legacy.json',
    'signal': Path(__file__).parent / 'profiles/ma_signal.json',
    'exit': Path(__file__).parent / 'profiles/ma_exit.json',
    'risk': Path(__file__).parent / 'profiles/ma_risk.json',
    'risk_core': Path(__file__).parent / 'profiles/ma_risk_core.json',
    'rsi': Path(__file__).parent / 'profiles/ma_rsi.json',
    'scale': Path(__file__).parent / 'profiles/ma_scale.json',
    'full': Path(__file__).parent / 'profiles/ma_full.json',
    'long_focused': Path(__file__).parent / 'profiles/ma_long_focused.json',
    'long_signal': Path(__file__).parent / 'profiles/ma_long_signal.json',
    'long_exit': Path(__file__).parent / 'profiles/ma_long_exit.json',
    'long_risk_core': Path(__file__).parent / 'profiles/ma_long_risk_core.json',
    'long_rsi': Path(__file__).parent / 'profiles/ma_long_rsi.json',
    'long_scale': Path(__file__).parent / 'profiles/ma_long_scale.json',
    'long_full': Path(__file__).parent / 'profiles/ma_long_full.json',
    'long': Path(__file__).parent / 'profiles/ma_long_full.json',
    'short_focused': Path(__file__).parent / 'profiles/ma_short_focused.json',
    'short_signal': Path(__file__).parent / 'profiles/ma_short_signal.json',
    'short_exit': Path(__file__).parent / 'profiles/ma_short_exit.json',
    'short_risk_core': Path(__file__).parent / 'profiles/ma_short_risk_core.json',
    'short_rsi': Path(__file__).parent / 'profiles/ma_short_rsi.json',
    'short_scale': Path(__file__).parent / 'profiles/ma_short_scale.json',
    'short_full': Path(__file__).parent / 'profiles/ma_short_full.json',
    'short': Path(__file__).parent / 'profiles/ma_short_full.json',
    'portfolio': Path(__file__).parent / 'profiles/ma_portfolio.json',
    'directional': Path(__file__).parent / 'profiles/ma_directional.json',
}
from parameter_profiles import ProfileViews
PARAMETER_PROFILES = ProfileViews(OPTIMIZER_PROFILE_SOURCES)

# Compatibility only: each access returns a detached JSON view.
def __getattr__(name):
    aliases = {'FULL_PARAM_GRID': 'full', 'FOCUSED_PARAM_GRID': 'focused', 'param_grid': 'full', 'LEGACY_FOCUSED_PARAM_GRID': 'focused_legacy'}
    if name in aliases:
        return PARAMETER_PROFILES[aliases[name]]
    raise AttributeError(name)

STAGED_AUTO_PHASES = (('signal', 'signal'), ('exit', 'exit'), ('risk', 'risk_core'), ('rsi', 'rsi'), ('scale', 'scale'))
OPTIMIZER_PARAMETER_GROUPS = {'moving_averages': ('ma_distance_threshold', 'ema_16_period', 'ma_50_period', 'ma_100_period', 'ma_200_period'), 'atr_adx': ('late_entry_atr_mult', 'adx_exit_threshold', 'adx_exit_lookback', 'opposite_atr_body_mult', 'period_adx', 'period_atr', 'period_atr_ma', 'entry_adx_threshold', 'entry_atr_threshold', 'adx_filter', 'atr_filter', 'entry_score_adx', 'exit_score_adx', 'profit_scale_entry_atr_ratio_min'), 'signal': ('entry_score_threshold', 'ma_distance_threshold', 'candle_move_threshold', 'impulse_move_threshold_pct', 'impulse_lookback', 'late_entry_atr_mult', 'late_entry_body_ratio', 'late_entry_ema_pct', 'ema_16_period', 'ma_50_period', 'ma_100_period', 'ma_200_period', 'period_adx', 'period_atr', 'period_atr_ma', 'period_vol_avg', 'period_rsi', 'entry_adx_threshold', 'entry_atr_threshold', 'volume_spike_multiplier', 'adx_filter', 'atr_filter', 'volume_filter', 'entry_score_cross', 'entry_score_ema_vs_ma50', 'entry_score_ma_trend', 'entry_score_ma_distance_or_candle', 'entry_score_adx', 'entry_score_volume', 'entry_late_penalty'), 'exit': ('exit_score_threshold', 'slope_window', 'trail_activate_pct', 'trail_retrace_pct', 'loss_exit_pct_1', 'loss_exit_pct_2', 'profit_exit_pct_1', 'profit_exit_pct_2', 'loss_lock_step_pct', 'adx_exit_threshold', 'adx_exit_lookback', 'opposite_atr_body_mult', 'sharp_move_threshold_pct', 'sharp_move_lookback_candles', 'post_cross_penalty_candles', 'exit_score_loss_guard_1', 'exit_score_loss_guard_2', 'exit_score_profit_guard_1', 'exit_score_profit_guard_2', 'exit_score_ema_slope', 'exit_score_ema_cross', 'exit_score_ma_trend', 'exit_score_trailing', 'exit_score_adx', 'exit_score_opposite_candle', 'post_cross_penalty_score'), 'risk': ('trade_amount_percent', 'leverage', 'safe_leverage_low', 'safe_leverage_med', 'safe_leverage_high', 'safe_leverage_balance_pct_low', 'safe_leverage_balance_pct_med', 'safe_leverage_balance_pct_high', 'save_money_recover_trigger_pct', 'max_open_trades', 'cooldown_after_big_pnl', 'monthly_profit_percent_stop_trade', 'monthly_loss_percent_stop_trade', 'monthly_compound', 'monthly_profit_close_filter', 'monthly_loss_close_filter', 'tactical_balance_auto_growth_filter', 'consecutive_losses_month_stop_filter', 'consecutive_losses_stop_until_month', 'skip_logic'), 'rsi': ('rsi_trade_monthly_filter_on', 'rsi_long_open_monthly_profit', 'rsi_long_close_monthly_profit', 'rsi_short_open_monthly_profit', 'rsi_short_close_monthly_profit', 'rsi_long_tp_pct', 'rsi_long_sl_pct', 'rsi_short_tp_pct', 'rsi_short_sl_pct', 'rsi_max_open_trades', 'rsi_trade_amount_percent', 'rsi_leverage', 'rsi_cooldown_filter', 'rsi_cooldown_bars', 'lowest_rsi_last_n_value', 'highest_rsi_last_n_value', 'rsi_entry_buffer', 'rsi_distance_threshold'), 'scale': ('scale_in_enabled', 'scale_entry_amount_percent', 'scale_entry_profit_trigger_pct', 'scale_entry_loss_trigger_pct', 'scale_entry_on_profit_enabled', 'scale_entry_on_loss_enabled', 'profit_scale_entry_filter_enabled', 'profit_scale_entry_min_score', 'profit_scale_entry_atr_ratio_min')}

def validate_parameter_grid(grid):
    from strategy_adapter import validate_profile_domains
    validate_profile_domains(grid, CANONICAL_PARAMETER_DOMAINS, profile_name='MA')

# Additional legal directional indicator values; independent of JSON search choices.
_DIRECTIONAL_INDICATOR_DOMAINS = {'ema_16_period': [5,
                   6,
                   7,
                   8,
                   9,
                   10,
                   11,
                   12,
                   13,
                   14,
                   15,
                   16,
                   17,
                   18,
                   19,
                   20,
                   22,
                   24,
                   25,
                   26,
                   28,
                   30,
                   32,
                   35,
                   40],
 'ma_50_period': [20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 100, 110, 120],
 'ma_100_period': [50, 60, 70, 80, 90, 100, 102, 110, 120, 125, 130, 140, 150, 160, 175, 190, 200, 220],
 'ma_200_period': [100, 120, 140, 160, 180, 198, 200, 220, 240, 260, 280, 300, 325, 350, 375, 400]}
CANONICAL_PARAMETER_DOMAINS.update({side + "_" + key: sorted(set(CANONICAL_PARAMETER_DOMAINS[key] + values))
    for side in ("long", "short") for key, values in _DIRECTIONAL_INDICATOR_DOMAINS.items()})
for _name in MA_PERIOD_FIELDS:
    CANONICAL_PARAMETER_DOMAINS['exit_' + _name] = list(CANONICAL_PARAMETER_DOMAINS['long_' + _name])
    for _side in ('long', 'short'):
        CANONICAL_PARAMETER_DOMAINS[_side + '_exit_' + _name] = list(CANONICAL_PARAMETER_DOMAINS['exit_' + _name])
OPTIMIZER_PARAMETER_GROUPS['exit'] += EXIT_MA_FIELDS
OPTIMIZER_PARAMETER_GROUPS['moving_averages'] += EXIT_MA_FIELDS


def is_valid_shared_candidate(candidate):
    ma_periods = [
        candidate.get("ema_16_period"), candidate.get("ma_50_period"),
        candidate.get("ma_100_period"), candidate.get("ma_200_period"),
    ]
    if all(value is not None for value in ma_periods) and ma_periods != sorted(ma_periods):
        return False
    leverage_tiers = [
        candidate.get("safe_leverage_low"), candidate.get("safe_leverage_med"),
        candidate.get("safe_leverage_high"), candidate.get("leverage"),
    ]
    if all(value is not None for value in leverage_tiers) and leverage_tiers != sorted(leverage_tiers):
        return False
    balance_tiers = [
        candidate.get("safe_leverage_balance_pct_low"),
        candidate.get("safe_leverage_balance_pct_med"),
        candidate.get("safe_leverage_balance_pct_high"),
    ]
    if all(value is not None for value in balance_tiers) and balance_tiers != sorted(balance_tiers):
        return False
    return True


def canonicalize_shared_candidate(params, baseline):
    candidate = dict(params)
    if candidate.get("scale_in_enabled") is False:
        for key in candidate:
            if key.startswith(("scale_entry_", "profit_scale_entry_")):
                candidate[key] = baseline[key]
    else:
        if candidate.get("scale_entry_on_profit_enabled") is False:
            for key in ("scale_entry_profit_trigger_pct",):
                if key in candidate:
                    candidate[key] = baseline[key]
        if candidate.get("scale_entry_on_loss_enabled") is False:
            for key in ("scale_entry_loss_trigger_pct",):
                if key in candidate:
                    candidate[key] = baseline[key]
        if candidate.get("profit_scale_entry_filter_enabled") is False:
            for key in (
                "profit_scale_entry_min_score",
                "profit_scale_entry_atr_ratio_min",
            ):
                if key in candidate:
                    candidate[key] = baseline[key]
    if candidate.get("rsi_trade_monthly_filter_on") is False:
        for key in candidate:
            if (
                key.startswith(("rsi_", "lowest_rsi_", "highest_rsi_"))
                and key != "rsi_trade_monthly_filter_on"
            ):
                candidate[key] = baseline[key]
    elif candidate.get("rsi_cooldown_filter") is False:
        if "rsi_cooldown_bars" in candidate:
            candidate["rsi_cooldown_bars"] = baseline["rsi_cooldown_bars"]
    inactive_filter_settings = (
        ("adx_filter", ("entry_adx_threshold", "entry_score_adx")),
        ("atr_filter", ("entry_atr_threshold",)),
        ("volume_filter", ("volume_spike_multiplier", "entry_score_volume")),
        (
            "consecutive_losses_month_stop_filter",
            ("consecutive_losses_stop_until_month",),
        ),
    )
    for switch, dependent_keys in inactive_filter_settings:
        if candidate.get(switch) is False:
            for key in dependent_keys:
                if key in candidate:
                    candidate[key] = baseline[key]
    return candidate


def optimizer_materialize_search_space(grid, tune):
    """Turn inherited MA values into explicit, equivalent independent directions."""
    from dataclasses import asdict
    base = asdict(build_ma_strategy_config(tune))
    for side in ('long', 'short'):
        for name in DIRECTIONAL_FIELDS:
            key = side + '_' + name
            if base[key] is None:
                base[key] = base[name]
    expanded = {}
    for key, values in grid.items():
        targets = [side + '_' + key for side in ('long', 'short')] if key in DIRECTIONAL_FIELDS else [key]
        for target in targets:
            # An explicit direction-specific search range takes precedence.
            options = list(grid.get(target, values))
            expanded[target] = options
    return expanded, base


def optimizer_directional_keys(grid, base=None):
    base = base or {}
    keys = {side: tuple(key for key, values in grid.items() if len(values) > 1 and
                       (key in {side + '_' + name for name in DIRECTIONAL_FIELDS}
                        or key.startswith('rsi_' + side + '_')))
            for side in ('long', 'short')}
    for side in keys:
        keys[side] = tuple(key for key in keys[side]
            if not (base.get('scale_enabled') is False and
                    key.removeprefix(side + '_').startswith(('scale_', 'profit_scale_')))
            and not (base.get('rsi_enabled') is False and
                     (key.startswith('rsi_' + side + '_') or
                      key.removeprefix(side + '_').startswith(('rsi_', 'lowest_rsi_', 'highest_rsi_')))))
    return keys


def optimizer_candidate_defaults(grid, tune=None):
    from dataclasses import asdict
    defaults = asdict(build_ma_strategy_config(tune))
    for key in grid:
        if key.startswith(('long_', 'short_')) and defaults.get(key) is None:
            defaults[key] = defaults.get(key.split('_', 1)[1], grid[key][0])
    return defaults


def optimizer_auto_search_space(grid, tune):
    known = set(DIRECTIONAL_FIELDS)
    if not any(key in known or key.startswith(('long_', 'short_', 'rsi_long_', 'rsi_short_')) for key in grid):
        return grid, tune, False
    expanded, base = optimizer_materialize_search_space(grid, tune)
    return (expanded, base, True) if all(optimizer_directional_keys(expanded).values()) else (grid, tune, False)


OPTIMIZER_CAPABILITIES = {
    'walk_forward_selection_policy': 'ma-training-monthly-stability-v2',
    'directional_profile': 'directional',
    'directional_phases': tuple((f'{side}_{name}', f'{side}_{profile}')
        for name, profile in STAGED_AUTO_PHASES for side in ('long', 'short')) + (('portfolio', 'portfolio'),),
    'legacy_auto_bootstrap': True,
    'legacy_callable_alias': 'ma_strategy',
}


from strategy_search_space import side_parameter_parent as optimizer_inherited_parameter


def optimizer_scope_search(grid, tune, trade_side=None, optimize_side=None):
    from strategy_search_space import scope_search, values
    return scope_search(grid, tune, lambda params: values(build_ma_strategy_config(params)),
                        trade_side, optimize_side, side_prefixes={side: (side + '_', 'rsi_' + side + '_') for side in ('long', 'short')})
