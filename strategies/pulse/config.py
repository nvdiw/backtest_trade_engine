"""Pulse defaults, validation and optimizer grids; independent of MA settings."""
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from strategy_workspace import assert_strategy_path

IDENTIFIER = 'pulse_strategy:pulse_strategy'
AUTO_DATE_DEFAULTS = {}  # Optimizer dates use shared defaults for every strategy.

@dataclass(frozen=True)
class PulseConfig:
    signal_timeframe_minutes: int = 0  # 0 preserves the original single-timeframe strategy.
    signal_ema_period: int = 50
    max_hold_minutes: int = 0  # Wall-clock limit; 0 uses the legacy candle limit.
    long_signal_ema_period: int | None = None
    short_signal_ema_period: int | None = None
    long_max_hold_minutes: int | None = None
    short_max_hold_minutes: int | None = None
    breakout_lookback_bars: int = 30
    stop_atr_mult: float = 2.0
    max_hold_bars: int = 30
    long_breakout_lookback_bars: int | None = None
    short_breakout_lookback_bars: int | None = None
    long_stop_atr_mult: float | None = None
    short_stop_atr_mult: float | None = None
    long_max_hold_bars: int | None = None
    short_max_hold_bars: int | None = None
    breakout_channel_wick_weight: float = 1.0
    long_breakout_channel_wick_weight: float | None = None
    short_breakout_channel_wick_weight: float | None = None
    breakout_buffer_atr: float = 0.0
    trend_ma_bars: int = 0
    min_efficiency_ratio: float = 0.0
    min_volume_ratio: float = 0.0
    min_atr_cost_ratio: float = 0.0
    max_signal_range_atr: float = 0.0
    trailing_stop_atr_mult: float = 0.0
    trailing_activation_r: float = 1.0
    cooldown_bars: int = 0
    max_entry_gap_atr: float = 0.0
    entry_score_min: float = 0.0
    failed_breakout_bars: int = 0
    breakeven_activation_r: float = 0.0
    max_atr_expansion: float = 0.0
    stagnation_exit_bars: int = 0
    stagnation_min_progress_r: float = 0.5
    long_max_atr_expansion: float | None = None
    short_max_atr_expansion: float | None = None
    long_stagnation_exit_bars: int | None = None
    short_stagnation_exit_bars: int | None = None
    long_stagnation_min_progress_r: float | None = None
    short_stagnation_min_progress_r: float | None = None
    long_entry_score_min: float | None = None
    short_entry_score_min: float | None = None
    long_failed_breakout_bars: int | None = None
    short_failed_breakout_bars: int | None = None
    long_breakeven_activation_r: float | None = None
    short_breakeven_activation_r: float | None = None
    long_breakout_buffer_atr: float | None = None
    long_trend_ma_bars: int | None = None
    long_min_efficiency_ratio: float | None = None
    long_min_volume_ratio: float | None = None
    long_min_atr_cost_ratio: float | None = None
    long_max_signal_range_atr: float | None = None
    long_trailing_stop_atr_mult: float | None = None
    long_trailing_activation_r: float | None = None
    long_cooldown_bars: int | None = None
    long_max_entry_gap_atr: float | None = None
    short_breakout_buffer_atr: float | None = None
    short_trend_ma_bars: int | None = None
    short_min_efficiency_ratio: float | None = None
    short_min_volume_ratio: float | None = None
    short_min_atr_cost_ratio: float | None = None
    short_max_signal_range_atr: float | None = None
    short_trailing_stop_atr_mult: float | None = None
    short_trailing_activation_r: float | None = None
    short_cooldown_bars: int | None = None
    short_max_entry_gap_atr: float | None = None
    min_close_location: float = 0.0
    long_min_close_location: float | None = None
    short_min_close_location: float | None = None
    min_body_ratio: float = 0.0
    long_min_body_ratio: float | None = None
    short_min_body_ratio: float | None = None
    max_breakout_distance_atr: float = 0.0
    long_max_breakout_distance_atr: float | None = None
    short_max_breakout_distance_atr: float | None = None
    take_profit_r: float = 0.0
    long_take_profit_r: float | None = None
    short_take_profit_r: float | None = None
    profit_protect_activation_r: float = 1.5
    long_profit_protect_activation_r: float | None = None
    short_profit_protect_activation_r: float | None = None
    profit_giveback_r: float = 0.0
    long_profit_giveback_r: float | None = None
    short_profit_giveback_r: float | None = None
    atr_period: int = 20
    entry_confirmation_bars: int = 1
    entry_retest_bars: int = 0
    long_entry_retest_bars: int | None = None
    short_entry_retest_bars: int | None = None
    retest_tolerance_atr: float = 0.25
    long_retest_tolerance_atr: float | None = None
    short_retest_tolerance_atr: float | None = None
    retest_failure_atr: float = 0.5
    long_retest_failure_atr: float | None = None
    short_retest_failure_atr: float | None = None
    long_entry_confirmation_bars: int | None = None
    short_entry_confirmation_bars: int | None = None
    trend_exit_confirm_bars: int = 0
    long_trend_exit_confirm_bars: int | None = None
    short_trend_exit_confirm_bars: int | None = None
    loss_cooldown_bars: int = 0
    long_loss_cooldown_bars: int | None = None
    short_loss_cooldown_bars: int | None = None
    min_reward_cost_ratio: float = 0.0
    long_min_reward_cost_ratio: float | None = None
    short_min_reward_cost_ratio: float | None = None
    daily_profit_target_percent: float = 1.0  # Measurement target, not promised return.
    stop_after_daily_target: bool = False
    daily_loss_limit_percent: float = 0.0
    max_entries_per_day: int = 0
    activity_min_entries_per_day: int = 3  # Reporting only; never forces entries.
    activity_max_entries_per_day: int = 10
    enable_long: bool = True
    enable_short: bool = True
    balance: float = 1000.0
    risk_per_trade: float = .0025
    max_gross_exposure: float = 1.0
    leverage: float = 1.0
    trade_amount_percent: float = 1.0
    long_risk_per_trade: float | None = None
    short_risk_per_trade: float | None = None
    long_max_gross_exposure: float | None = None
    short_max_gross_exposure: float | None = None
    long_leverage: float | None = None
    short_leverage: float | None = None
    long_trade_amount_percent: float | None = None
    short_trade_amount_percent: float | None = None
    maintenance_margin_rate: float = 0.005
    liquidation_fee_rate: float = 0.002
    quantity_step: float = 0.0
    min_quantity: float = 0.0
    min_notional: float = 0.0
    fee_rate: float = .0005
    slippage_rate: float = .0001
    funding_rate_per_8h: float = 0.0
    monthly_profit_target_percent: float = 8.0  # Reporting only; never pauses trading.
    optimize: bool = False
    frequency_min_trades_per_day: float = 0.5
    frequency_preferred_min: float = 1.0
    frequency_preferred_max: float = 8.0
    frequency_extreme_max: float = 32.0
    quality_max_drawdown: float = 25.0
    quality_high_leverage_max_drawdown: float = 20.0

    def __post_init__(self):
        if self.leverage >= 5 and self.trade_amount_percent != .20:
            raise ValueError('leverage >= 5 requires trade_amount_percent = 0.20 (margin cap)')
        for side in ('long', 'short'):
            leverage = getattr(self, side + '_leverage')
            allocation = getattr(self, side + '_trade_amount_percent')
            leverage = self.leverage if leverage is None else leverage
            allocation = self.trade_amount_percent if allocation is None else allocation
            if leverage >= 5 and allocation != .20:
                raise ValueError(f'{side}: leverage >= 5 requires trade_amount_percent = 0.20 (margin cap)')

SIGNAL_KEYS = ('breakout_lookback_bars', 'stop_atr_mult', 'max_hold_bars')
ENHANCEMENT_KEYS = ('breakout_buffer_atr', 'trend_ma_bars', 'min_efficiency_ratio', 'min_volume_ratio', 'min_atr_cost_ratio', 'max_signal_range_atr', 'trailing_stop_atr_mult', 'trailing_activation_r', 'cooldown_bars', 'max_entry_gap_atr', 'entry_score_min', 'failed_breakout_bars', 'breakeven_activation_r')
ENHANCEMENT_KEYS += ('breakout_channel_wick_weight', 'max_atr_expansion', 'stagnation_exit_bars', 'stagnation_min_progress_r')
ENHANCEMENT_KEYS += ('min_close_location', 'min_body_ratio', 'max_breakout_distance_atr', 'take_profit_r', 'profit_protect_activation_r', 'profit_giveback_r')
ENHANCEMENT_KEYS += ('entry_confirmation_bars', 'trend_exit_confirm_bars', 'loss_cooldown_bars', 'min_reward_cost_ratio')
ENHANCEMENT_KEYS += ('entry_retest_bars', 'retest_tolerance_atr', 'retest_failure_atr')
# Search only trading decisions. Capital, costs and exchange constraints live above.
_SHARED_PARAMETER_DOMAINS = {
    'entry_retest_bars': [0, 3, 6, 12],
    'retest_tolerance_atr': [0.1, 0.25, 0.5],
    'retest_failure_atr': [0.25, 0.5, 1.],
    'entry_confirmation_bars': [1, 2, 3],
    'trend_exit_confirm_bars': [0, 1, 2, 3],
    'loss_cooldown_bars': [0, 5, 15, 30],
    'min_reward_cost_ratio': [0., 1.5, 2., 3.],
    'min_close_location': [0.0, 0.5, 0.65, 0.8],
    'min_body_ratio': [0.0, 0.2, 0.4, 0.6],
    'max_breakout_distance_atr': [0.0, 0.5, 1.0, 2.0],
    'take_profit_r': [0.0, 0.75, 1.5, 2.0, 3.0, 5.0],
    'profit_protect_activation_r': [0.5, 1.0, 1.5, 2.0, 3.0],
    'profit_giveback_r': [0.0, 0.25, 0.5, 1.0, 1.5],
    'breakout_channel_wick_weight': [0.0, 0.5, 1.0],
    'breakout_lookback_bars': [3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120],
    'stop_atr_mult': [1.25, 1.5, 1.75, 2., 2.25, 2.5, 3.],
    'max_hold_bars': [10, 15, 20, 30, 45, 60, 90, 120],
    'breakout_buffer_atr': [0.0, 0.1, 0.25, 0.5],
    'trend_ma_bars': [0, 50, 100, 200],
    'min_efficiency_ratio': [0.0, 0.2, 0.35, 0.5],
    'min_volume_ratio': [0.0, 1.0, 1.5, 2.0],
    'min_atr_cost_ratio': [0.0, 1.0, 2.0, 3.0],
    'max_signal_range_atr': [0.0, 2.0, 3.0, 4.0],
    'trailing_stop_atr_mult': [0.0, 1.5, 2.0, 3.0],
    'trailing_activation_r': [1.0, 2.0, 3.0],
    'cooldown_bars': [0, 5, 15, 30],
    'max_entry_gap_atr': [0.0, 0.25, 0.5, 1.0],
    'entry_score_min': [0.0, 40.0, 55.0, 70.0],
    'failed_breakout_bars': [0, 3, 6, 12],
    'breakeven_activation_r': [0.0, 1.0, 1.5, 2.0],
    'max_atr_expansion': [0.0, 1.5, 2.0, 3.0],
    'stagnation_exit_bars': [0, 10, 30, 60],
    'stagnation_min_progress_r': [0.25, 0.5, 1.0],
    'risk_per_trade': [0.001, 0.0025, 0.005],
    'max_gross_exposure': [1.0, 2.0, 3.0, 5.0],
    'leverage': [1.0, 2.0, 3.0, 5.0, 8.0, 10.0],
    'trade_amount_percent': [0.20],
}
SIZING_KEYS = ('risk_per_trade', 'max_gross_exposure', 'leverage', 'trade_amount_percent')
# Canonical profile domains are independent of search presets. Explicitly permit
# the established entry/intraday/15m signal specializations without widening the
# default full search grid. JSON must never define or extend these domains.
_PROFILE_DOMAIN_EXTENSIONS = {
    'entry_retest_bars': [4, 8],
    'breakout_lookback_bars': [14, 240],
    'stop_atr_mult': [0.75, 1.0, 1.8, 4.0],
    'max_hold_bars': [3, 4, 5, 8, 16, 32],
    'trend_ma_bars': [10, 16, 20, 30, 32, 60, 64, 120, 240],
    'min_efficiency_ratio': [0.15, 0.3],
    'min_volume_ratio': [0.8, 1.2],
    'min_atr_cost_ratio': [0.5, 1.5],
    'min_reward_cost_ratio': [1.0, 4.0, 5.0],
    'min_close_location': [0.55, 0.7],
    'max_breakout_distance_atr': [0.75, 1.5],
    'max_signal_range_atr': [1.5],
    'trailing_activation_r': [1.2],
    'stagnation_exit_bars': [3, 5, 12],
    'stagnation_min_progress_r': [0.35],
    'cooldown_bars': [1, 2, 4, 8],
    'loss_cooldown_bars': [60],
    'risk_per_trade': [0.004, 0.01, 0.02],
    'trade_amount_percent': [0.05, 0.1, 0.25, 0.5, 1.0],
}
CANONICAL_PARAMETER_DOMAINS = {
    key: list(dict.fromkeys([*values, *_PROFILE_DOMAIN_EXTENSIONS.get(key, ())]))
    for key, values in _SHARED_PARAMETER_DOMAINS.items()
}
CANONICAL_PARAMETER_DOMAINS.update({
    f'{side}_{key}': list(values)
    for side in ('long', 'short')
    for key, values in list(CANONICAL_PARAMETER_DOMAINS.items())
})
CANONICAL_PARAMETER_DOMAINS.update(
    enable_long=[False, True], enable_short=[False, True],
    signal_ema_period=[30, 50, 80], max_hold_minutes=[60, 120, 180])
CANONICAL_PARAMETER_DOMAINS.update({
    f'{side}_{key}': list(CANONICAL_PARAMETER_DOMAINS[key])
    for side in ('long', 'short') for key in ('signal_ema_period', 'max_hold_minutes')})



# Search ranges live only in these JSON sources. Paths are independent of cwd.
OPTIMIZER_PROFILE_SOURCES = {
    'entries': Path(__file__).parent / 'profiles/pulse_entries.json',
    'mtf_breakout': Path(__file__).parent / 'profiles/pulse_mtf_breakout.json',
    'intraday': Path(__file__).parent / 'profiles/pulse_intraday.json',
    'quality': {'default': Path(__file__).parent / 'profiles/pulse_quality_1m.json', '1m': Path(__file__).parent / 'profiles/pulse_quality_1m.json', '15m': Path(__file__).parent / 'profiles/pulse_quality_15m.json'},
    'focused': Path(__file__).parent / 'profiles/pulse_focused.json',
    'full': Path(__file__).parent / 'profiles/pulse_full.json',
    'signal': Path(__file__).parent / 'profiles/pulse_focused.json',
    'filters': Path(__file__).parent / 'profiles/pulse_filters.json',
    'exits': Path(__file__).parent / 'profiles/pulse_exits.json',
    'sizing': Path(__file__).parent / 'profiles/pulse_sizing.json',
    'directional': Path(__file__).parent / 'profiles/pulse_full.json',
    'sizing_low': Path(__file__).parent / 'profiles/pulse_sizing_low.json',
}
from parameter_profiles import ProfileViews
PARAMETER_PROFILES = ProfileViews(OPTIMIZER_PROFILE_SOURCES)

# Compatibility only: each access returns a detached JSON view.
def __getattr__(name):
    aliases = {'FULL_PARAM_GRID': 'full', 'FOCUSED_PARAM_GRID': 'focused', 'param_grid': 'full'}
    if name in aliases:
        return PARAMETER_PROFILES[aliases[name]]
    if name == 'PHASE_A_GRID':
        return {key: values for key, values in ((k.removeprefix('long_'), v) for k, v in PARAMETER_PROFILES['signal'].items() if k.startswith('long_'))}
    raise AttributeError(name)

OPTIMIZER_DEFAULTS = {'profile': 'quality', 'auto_tests': 256, 'auto_validation_top': 64, 'auto_stress_top': 32, 'auto_walk_forward_top': 16, 'auto_walk_forward_folds': 3, 'auto_final_top': 16, 'auto_hall_size': 100, 'auto_advanced_min_candidates': 32, 'auto_cycles': 4, 'snapshot_cycles': 4, 'snapshot_top': 8, 'auto_halving_rungs': 0, 'auto_learning_target': 'profit-evidence', 'auto_trade_count_policy': 'duration', 'min_trades': 30, 'max_drawdown': 25}
STAGED_PHASES = (('signal', 'signal'), ('filters', 'filters'), ('exits', 'exits'), ('sizing', 'sizing'))
OPTIMIZER_PARAMETER_GROUPS = {'signal': ('long_breakout_lookback_bars', 'long_stop_atr_mult', 'long_max_hold_bars', 'short_breakout_lookback_bars', 'short_stop_atr_mult', 'short_max_hold_bars', 'long_entry_confirmation_bars', 'long_entry_retest_bars', 'long_retest_tolerance_atr', 'long_retest_failure_atr', 'short_entry_confirmation_bars', 'short_entry_retest_bars', 'short_retest_tolerance_atr', 'short_retest_failure_atr'), 'filters': ('long_breakout_buffer_atr', 'long_trend_ma_bars', 'long_min_efficiency_ratio', 'long_min_volume_ratio', 'long_min_atr_cost_ratio', 'long_max_signal_range_atr', 'long_max_entry_gap_atr', 'long_entry_score_min', 'long_max_atr_expansion', 'long_min_close_location', 'long_min_body_ratio', 'long_max_breakout_distance_atr', 'long_min_reward_cost_ratio', 'short_breakout_buffer_atr', 'short_trend_ma_bars', 'short_min_efficiency_ratio', 'short_min_volume_ratio', 'short_min_atr_cost_ratio', 'short_max_signal_range_atr', 'short_max_entry_gap_atr', 'short_entry_score_min', 'short_max_atr_expansion', 'short_min_close_location', 'short_min_body_ratio', 'short_max_breakout_distance_atr', 'short_min_reward_cost_ratio'), 'exits': ('long_max_hold_bars', 'long_trailing_stop_atr_mult', 'long_trailing_activation_r', 'long_cooldown_bars', 'long_failed_breakout_bars', 'long_breakeven_activation_r', 'long_stagnation_exit_bars', 'long_stagnation_min_progress_r', 'long_take_profit_r', 'long_profit_protect_activation_r', 'long_profit_giveback_r', 'long_trend_exit_confirm_bars', 'long_loss_cooldown_bars', 'short_max_hold_bars', 'short_trailing_stop_atr_mult', 'short_trailing_activation_r', 'short_cooldown_bars', 'short_failed_breakout_bars', 'short_breakeven_activation_r', 'short_stagnation_exit_bars', 'short_stagnation_min_progress_r', 'short_take_profit_r', 'short_profit_protect_activation_r', 'short_profit_giveback_r', 'short_trend_exit_confirm_bars', 'short_loss_cooldown_bars'), 'sizing': ('long_risk_per_trade', 'long_max_gross_exposure', 'long_leverage', 'long_trade_amount_percent', 'short_risk_per_trade', 'short_max_gross_exposure', 'short_leverage', 'short_trade_amount_percent')}
OPTIMIZER_MUTATION_BUNDLES = (('long_risk_per_trade', 'long_max_gross_exposure', 'long_leverage', 'long_trade_amount_percent'), ('short_risk_per_trade', 'short_max_gross_exposure', 'short_leverage', 'short_trade_amount_percent'))
EXECUTION_SCENARIOS = {'base': {}, 'adverse': {'fee_rate': 0.0007, 'slippage_rate': 0.0002}, 'severe': {'fee_rate': 0.001, 'slippage_rate': 0.0005}}

def side_value(cfg, side, key):
    value = getattr(cfg, f'{side}_{key}')
    return getattr(cfg, key) if value is None else value

def build_strategy_config(tune=None):
    values = dict(tune or {})
    defaults = asdict(PulseConfig())
    unknown = set(values) - set(defaults)
    if unknown:
        raise ValueError('Unknown Pulse parameters: ' + ', '.join(sorted(unknown)))
    for key,value in values.items():
        base = key.split('_',1)[1] if key.startswith(('long_','short_')) else key
        default = defaults[base]
        if value is None and key != base:
            continue
        if isinstance(default,bool):
            if value not in (True,False,'true','false'):
                raise ValueError(f'{key} must be boolean')
            values[key] = value in (True,'true')
        else:
            number = float(value)
            if not math.isfinite(number) or (isinstance(default,int) and number != int(number)):
                raise ValueError(f'{key} must be finite and use the declared type')
            values[key] = int(number) if isinstance(default,int) else number
    # An omitted allocation inherits the high-leverage contract. Explicit
    # incompatible allocations (including old best_params) fail visibly.
    if values.get('leverage', 1) >= 5 and 'trade_amount_percent' not in values:
        values['trade_amount_percent'] = .20
    for side in ('long', 'short'):
        leverage = values.get(side + '_leverage')
        leverage = values.get('leverage', 1) if leverage is None else leverage
        if leverage >= 5 and values.get(side + '_trade_amount_percent') is None:
            if 'trade_amount_percent' not in values:
                values[side + '_trade_amount_percent'] = .20
    cfg = PulseConfig(**values)
    if not (0 < cfg.frequency_min_trades_per_day <= cfg.frequency_preferred_min
            <= cfg.frequency_preferred_max < cfg.frequency_extreme_max):
        raise ValueError('Invalid duration-normalized frequency band')
    if not 0 < cfg.quality_high_leverage_max_drawdown <= cfg.quality_max_drawdown <= 100:
        raise ValueError('Invalid quality drawdown limits')
    if cfg.signal_timeframe_minutes < 0 or cfg.signal_ema_period < 2 or cfg.max_hold_minutes < 0:
        raise ValueError('Invalid signal timeframe, EMA period or holding minutes')
    if cfg.signal_timeframe_minutes:
        # Keep the experimental hypothesis small and explicit. These legacy
        # filters/exits are not silently applied on the wrong candle clock.
        disabled = ('breakout_buffer_atr','trend_ma_bars','min_efficiency_ratio','min_volume_ratio',
                    'min_atr_cost_ratio','max_signal_range_atr','trailing_stop_atr_mult','cooldown_bars',
                    'entry_score_min','failed_breakout_bars','breakeven_activation_r','max_atr_expansion',
                    'stagnation_exit_bars','min_close_location','min_body_ratio','max_breakout_distance_atr',
                    'profit_giveback_r','entry_retest_bars','trend_exit_confirm_bars','loss_cooldown_bars')
        for side in ('long','short'):
            if any(side_value(cfg,side,key) != 0 for key in disabled):
                raise ValueError('Multi-timeframe Pulse requires legacy optional filters/exits disabled; use pulse_mtf_breakout.json')
            if (side_value(cfg,side,'entry_confirmation_bars') != 1
                    or side_value(cfg,side,'breakout_channel_wick_weight') != 1
                    or side_value(cfg,side,'take_profit_r') <= 0
                    or side_value(cfg,side,'max_hold_minutes') <= 0):
                raise ValueError('Multi-timeframe Pulse requires one confirmation, wick channels, positive target R and max_hold_minutes')
    if (not 0 <= cfg.daily_loss_limit_percent < 100 or cfg.daily_profit_target_percent < 0
            or cfg.max_entries_per_day < 0 or cfg.activity_min_entries_per_day < 0
            or cfg.activity_max_entries_per_day < cfg.activity_min_entries_per_day):
        raise ValueError('Invalid daily risk, target or activity limits')
    if cfg.monthly_profit_target_percent < 0:
        raise ValueError('monthly_profit_target_percent must be nonnegative')
    if cfg.atr_period != 20:
        raise ValueError('Pulse fixes atr_period=20')
    for side in ('long','short'):
        if side_value(cfg, side, 'signal_ema_period') < 1 or side_value(cfg, side, 'max_hold_minutes') < 0:
            raise ValueError('Signal EMA must be positive and hold minutes nonnegative for each side')
        if any(side_value(cfg,side,key) <= 0 for key in SIGNAL_KEYS):
            raise ValueError('Lookback, hold bars and ATR multiplier must be positive')
    for side in ('long', 'short'):
        if side_value(cfg, side, 'entry_confirmation_bars') < 1:
            raise ValueError('entry_confirmation_bars must be at least 1')
        if any(side_value(cfg, side, key) < 0 for key in ENHANCEMENT_KEYS):
            raise ValueError('Pulse filters, trailing settings and cooldown must be nonnegative')
        if not 0 <= side_value(cfg, side, 'breakout_channel_wick_weight') <= 1:
            raise ValueError('breakout_channel_wick_weight must be in [0,1]')
        if any(side_value(cfg, side, key) > 1 for key in ('min_close_location', 'min_body_ratio')):
            raise ValueError('Candle location and body ratios must be in [0,1]')
        if side_value(cfg, side, 'min_efficiency_ratio') > 1:
            raise ValueError('min_efficiency_ratio must be in [0,1]')
        if side_value(cfg, side, 'entry_score_min') > 100:
            raise ValueError('entry_score_min must be in [0,100]')
        if side_value(cfg, side, 'trend_ma_bars') == 1:
            raise ValueError('trend_ma_bars must be zero (disabled) or at least 2')
    if cfg.balance <= 0 or not 0 < cfg.risk_per_trade <= 1 or cfg.max_gross_exposure <= 0:
        raise ValueError('Positive balance/exposure and risk in (0,1] required')
    if cfg.leverage < 1 or not 0 < cfg.trade_amount_percent <= 1:
        raise ValueError('Leverage >= 1 and trade_amount_percent in (0,1] required')
    if not 0 <= cfg.maintenance_margin_rate < 1 / cfg.leverage or not 0 <= cfg.liquidation_fee_rate < 1:
        raise ValueError('Invalid maintenance margin or liquidation fee')
    for side in ('long', 'short'):
        leverage = side_value(cfg, side, 'leverage')
        if (not 0 < side_value(cfg, side, 'risk_per_trade') <= 1
                or side_value(cfg, side, 'max_gross_exposure') <= 0
                or not 0 < side_value(cfg, side, 'trade_amount_percent') <= 1
                or leverage < 1 or cfg.maintenance_margin_rate >= 1 / leverage):
            raise ValueError(f'Invalid {side} risk, margin allocation or leverage')
    if not (cfg.enable_long or cfg.enable_short):
        raise ValueError('Enable at least one side')
    if min(cfg.quantity_step,cfg.min_quantity,cfg.min_notional,cfg.fee_rate,cfg.slippage_rate,cfg.funding_rate_per_8h) < 0 or max(cfg.fee_rate,cfg.slippage_rate) >= 1:
        raise ValueError('Invalid order constraints or costs')
    return cfg

def load_strategy_tune(path):
    assert_strategy_path(path, IDENTIFIER)
    return asdict(build_strategy_config(json.loads(Path(path).read_text(encoding='utf-8'))))

def is_valid_candidate(params):
    try:
        build_strategy_config(params)
        return True
    except (ValueError,TypeError):
        return False

def validate_parameter_grid(grid):
    allowed = {'enable_long', 'enable_short', 'signal_ema_period', 'max_hold_minutes'} | set(SIGNAL_KEYS) | set(ENHANCEMENT_KEYS) | set(SIZING_KEYS) | {f'{side}_{key}' for side in ('long','short') for key in (*SIGNAL_KEYS, *ENHANCEMENT_KEYS, *SIZING_KEYS)}
    defaults = asdict(PulseConfig())
    if set(grid) - set(defaults):
        raise ValueError('Unknown Pulse grid parameters: ' + ', '.join(sorted(set(grid) - set(defaults))))
    for key,values in grid.items():
        if key not in allowed:
            raise ValueError('Pulse grids tune signal and sizing parameters only; capital and execution costs are fixed policies')
        if not values or any(not is_valid_candidate({key:value}) for value in values):
            raise ValueError(f'Invalid Pulse grid: {key}')
    from strategy_adapter import validate_profile_domains
    validate_profile_domains(grid, CANONICAL_PARAMETER_DOMAINS, profile_name='Pulse')
    for side in ('long', 'short'):
        leverages = grid.get(side + '_leverage', grid.get('leverage', [1]))
        allocations = grid.get(side + '_trade_amount_percent', grid.get('trade_amount_percent', [.20]))
        if any(v >= 5 for v in leverages) and allocations != [.20]:
            raise ValueError(f'{side}: profiles containing leverage >= 5 require allocation domain [0.20]; use a separate low-leverage sizing profile')



def search_parameter_bounds(key):
    """Expansion limits for trading decisions; sizing stays within its input grid."""
    base = key.split('_', 1)[1] if key.startswith(('long_', 'short_')) else key
    limits = {
        'min_close_location': (0, 1), 'min_body_ratio': (0, 1),
        'max_breakout_distance_atr': (0, 6), 'take_profit_r': (0, 12),
        'profit_protect_activation_r': (0, 8), 'profit_giveback_r': (0, 6),
        'breakout_lookback_bars': (2, 720), 'max_hold_bars': (2, 720),
        'trend_ma_bars': (0, 1440), 'cooldown_bars': (0, 120),
        'stop_atr_mult': (.5, 8), 'breakout_buffer_atr': (0, 2),
        'breakout_channel_wick_weight': (0, 1), 'min_efficiency_ratio': (0, 1),
        'min_volume_ratio': (0, 5), 'min_atr_cost_ratio': (0, 6),
        'max_signal_range_atr': (0, 10), 'max_entry_gap_atr': (0, 3),
        'entry_score_min': (0, 100), 'trailing_stop_atr_mult': (0, 8),
        'trailing_activation_r': (0, 6), 'failed_breakout_bars': (0, 60),
        'breakeven_activation_r': (0, 6), 'max_atr_expansion': (0, 8),
        'stagnation_exit_bars': (0, 180), 'stagnation_min_progress_r': (0, 3),
    }
    return limits.get(base)


def optimizer_parameter_profiles(timeframe='1m'):
    """Compatibility accessor; the adapter uses the manifest directly."""
    return dict(ProfileViews(OPTIMIZER_PROFILE_SOURCES, timeframe))

# Compatibility domain view (not an optimizer search profile).
SHARED_PARAM_GRID = _SHARED_PARAMETER_DOMAINS


OPTIMIZER_CAPABILITIES = {
    'activity_defaults': {'1m': 10.0, '*': 0.0},
    'directional_sample_gate': True,
    'continuation_sample_gate': True,
    'directional_selection_migration': True,
}


from strategy_search_space import side_parameter_parent as optimizer_inherited_parameter


def optimizer_scope_search(grid, tune, trade_side=None, optimize_side=None):
    from strategy_search_space import scope_search, values
    return scope_search(grid, tune, lambda params: values(build_strategy_config(params)),
                        trade_side, optimize_side)


def optimizer_candidate_defaults(grid, tune=None):
    from strategy_search_space import candidate_defaults
    return candidate_defaults(grid, tune, build_strategy_config)


def optimizer_materialize_search_space(grid, tune):
    from strategy_search_space import materialize_search_space
    return materialize_search_space(grid, tune, build_strategy_config)
