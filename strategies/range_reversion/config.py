"""Strategy-owned defaults and search domains. Leverage is fixed at five."""
from dataclasses import dataclass
from pathlib import Path

from strategies._shared.config import RiskConfig, build_config


@dataclass(frozen=True)
class RangeReversionConfig(RiskConfig):
    leverage: float = 5.0
    max_gross_exposure: float = 2.0
    bb_period: int = 20
    bb_std_mult: float = 2.0
    stop_atr_mult: float = 2.5
    take_profit_r: float = 0.0
    max_hold_bars: int = 48
    use_range_filter: bool = False
    adx_period: int = 14
    max_adx: float = 25.0
    slope_lookback: int = 8
    max_mean_drift_atr: float = 0.5
    use_reward_filter: bool = False
    min_reward_r: float = 1.0
    use_box_entry: bool = False
    box_period: int = 192
    box_edge_fraction: float = 0.2
    max_box_efficiency: float = 0.35
    min_box_width_atr: float = 8.0
    min_target_percent: float = 0.5
    max_box_overshoot_atr: float = 0.5
    use_daily_range_filter: bool = False
    daily_adx_period: int = 14
    daily_efficiency_period: int = 20
    daily_max_adx: float = 25.0
    daily_max_efficiency: float = 0.25
    use_box_stop: bool = False
    box_stop_buffer_atr: float = 0.5
    use_oscillator_entry: bool = False
    stoch_period: int = 14
    stoch_smooth: int = 3
    stoch_signal_period: int = 3
    stoch_extreme: float = 30.0
    entry_band_fraction: float = 0.5
    use_chop_filter: bool = False
    chop_period: int = 96
    min_choppiness: float = 45.0
    use_rejection_entry: bool = False
    rejection_efficiency_period: int = 48
    rejection_max_efficiency: float = 0.35
    rejection_rsi_period: int = 14
    rejection_rsi_limit: float = 45.0
    rejection_close_fraction: float = 0.6
    rejection_cost_multiple: float = 3.0
    rejection_escape_efficiency: float = 0.7
    rejection_stall_bars: int = 12
    use_rejection_structure: bool = False
    rejection_structure_lookback: int = 2
    rejection_stop_buffer_atr: float = 0.25
    rejection_width_growth_limit: float = 1.5
    rejection_require_followthrough: bool = False
    rejection_reward_floor_atr: float = 0.0
    rejection_followthrough_fraction: float = 1.0
    rejection_followthrough_atr: float = 0.0
    rejection_profit_lock: bool = False
    rejection_profit_activation: float = 0.75
    rejection_profit_giveback: float = 0.5
    rejection_exit_extension: float = 1.0
    use_trade_pause: bool = False
    loss_pause_bars: int = 8
    win_pause_bars: int = 1
    loss_streak_limit: int = 3
    loss_streak_pause_bars: int = 32
    use_entry_score: bool = False
    entry_score_threshold: float = 75.0
    entry_rsi_weight: float = 2.0
    entry_close_weight: float = 2.0
    entry_confirmation_weight: float = 2.0
    entry_reward_weight: float = 1.0
    entry_calm_weight: float = 1.0
    use_exit_score: bool = False
    exit_score_threshold: float = 60.0
    exit_drift_weight: float = 3.0
    exit_efficiency_weight: float = 2.0
    exit_stall_weight: float = 2.0
    exit_opposite_weight: float = 1.0
    exit_giveback_weight: float = 2.0
    use_regime_policy: bool = False
    regime_adx_weight: float = 1.0
    regime_efficiency_weight: float = 2.0
    regime_drift_weight: float = 2.0
    regime_width_weight: float = 1.0
    regime_enter_threshold: float = 60.0
    regime_exit_threshold: float = 35.0
    regime_confirm_bars: int = 4
    regime_quarantine_bars: int = 8
    regime_width_break: float = 1.5
    regime_entry_buffer: float = 0.0
    allow_aligned_trend: bool = False
    regime_exit_on_break: bool = True
    use_entry_guard: bool = False
    entry_guard_max_confirmation_atr: float = 1.5
    entry_guard_max_adverse_drift_atr: float = .5
    entry_guard_min_confidence: float = 65.
    use_exit_guard: bool = False
    exit_guard_activation: float = .5
    exit_guard_giveback: float = .5
    exit_guard_stall_bars: int = 12
    exit_guard_min_progress: float = .25
    exit_guard_adverse_drift_atr: float = .25
    use_adaptive_rejection_location: bool = False
    adaptive_location_min_band_fraction: float = .5
    adaptive_location_max_band_fraction: float = 1.0
    adaptive_location_confidence: float = 85.0


CANONICAL_PARAMETER_DOMAINS = {
    'leverage': [5.0],
    'risk_per_trade': [.001, .0025, .005, .01, .02, .05],
    'max_gross_exposure': [.5, 1., 1.5, 2.],
    'trade_amount_percent': [.25, .5, 1.],
    'bb_period': [15, 20, 30, 40, 60, 80, 100, 120, 160, 180, 200, 220, 240, 280, 320, 400],
    'bb_std_mult': [1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0],
    'atr_period': [10, 14, 20, 28],
    'stop_atr_mult': [1.5, 2.0, 2.5, 3.0, 4.0, 5.0],
    'max_hold_bars': [16, 24, 32, 48, 64, 96, 144, 192],
    'cooldown_bars': [0, 2, 4, 8, 12, 24],
    'use_range_filter': [False, True],
    'adx_period': [10, 14, 20, 28],
    'max_adx': [15.0, 20.0, 25.0, 30.0, 35.0, 40.0],
    'slope_lookback': [4, 8, 16],
    'max_mean_drift_atr': [0.25, 0.5, 1.0, 2.0, 4.0],
    'use_reward_filter': [False, True],
    'min_reward_r': [0.5, 0.75, 1.0, 1.25, 1.5, 2.0],
    'use_box_entry': [False, True],
    'box_period': [48, 96, 192, 384, 768],
    'box_edge_fraction': [0.1, 0.15, 0.2, 0.25, 0.3],
    'max_box_efficiency': [0.1, 0.15, 0.2, 0.25, 0.35, 0.5],
    'min_box_width_atr': [4.0, 6.0, 8.0, 12.0, 16.0],
    'min_target_percent': [0.15, 0.25, 0.5, 0.75, 1.0, 1.5],
    'max_box_overshoot_atr': [0.0, 0.25, 0.5, 1.0],
    'take_profit_r': [0.0, 0.5, 0.75, 1.0, 1.5, 2.0],
    'use_daily_range_filter': [False, True],
    'daily_adx_period': [10, 14, 20],
    'daily_efficiency_period': [10, 20, 30],
    'daily_max_adx': [20.0, 25.0, 30.0],
    'daily_max_efficiency': [0.15, 0.2, 0.25, 0.35],
    'use_box_stop': [False, True],
    'box_stop_buffer_atr': [0.25, 0.5, 0.75, 1.0, 1.5, 2.0],
    'use_oscillator_entry': [False, True],
    'stoch_period': [7, 14, 21, 28, 42],
    'stoch_smooth': [1, 3, 5],
    'stoch_signal_period': [3, 5],
    'stoch_extreme': [20.0, 30.0, 40.0],
    'entry_band_fraction': [0.25, 0.5, 0.75, 1.0],
    'use_chop_filter': [False, True],
    'chop_period': [48, 96, 192, 384],
    'min_choppiness': [40.0, 45.0, 50.0, 55.0, 60.0],
    'use_rejection_entry': [False, True],
    'rejection_efficiency_period': [24, 48, 96, 192],
    'rejection_max_efficiency': [0.2, 0.35, 0.5, 0.65],
    'rejection_rsi_period': [2, 3, 5, 7, 14, 21],
    'rejection_rsi_limit': [20.0, 30.0, 35.0, 40.0, 45.0, 49.0],
    'rejection_close_fraction': [0.5, 0.6, 0.75],
    'rejection_cost_multiple': [2.0, 3.0, 4.0],
    'rejection_escape_efficiency': [0.55, 0.7, 0.85, 1.0],
    'rejection_stall_bars': [4, 8, 12, 24, 48],
    'use_rejection_structure': [False, True],
    'rejection_structure_lookback': [1, 2, 3, 5],
    'rejection_stop_buffer_atr': [0.1, 0.25, 0.5, 0.75],
    'rejection_width_growth_limit': [1.0, 1.25, 1.5, 2.0, 4.0, 99.0],
    'rejection_require_followthrough': [False, True],
    'rejection_reward_floor_atr': [0.0, 1.0, 1.5, 2.0, 3.0],
    'rejection_followthrough_fraction': [0.25, 0.5, 0.75, 1.0],
    'rejection_followthrough_atr': [0.0, 0.05, 0.1, 0.2],
    'rejection_profit_lock': [False, True],
    'rejection_profit_activation': [0.5, 0.75, 1.0],
    'rejection_profit_giveback': [0.25, 0.5, 0.75],
    'rejection_exit_extension': [1.0, 1.25, 1.5, 2.0],
    'use_trade_pause': [False, True],
    'loss_pause_bars': [1, 4, 8, 16, 32, 64],
    'win_pause_bars': [1, 2, 4, 8, 16],
    'loss_streak_limit': [2, 3, 4],
    'loss_streak_pause_bars': [16, 32, 64, 96],
    'use_entry_score': [False, True],
    'entry_score_threshold': [50., 62.5, 75., 87.5],
    'entry_rsi_weight': [.5, 1., 2., 3.],
    'entry_close_weight': [.5, 1., 2., 3.],
    'entry_confirmation_weight': [.5, 1., 2., 3.],
    'entry_reward_weight': [.5, 1., 2., 3.],
    'entry_calm_weight': [.5, 1., 2., 3.],
    'use_exit_score': [False, True],
    'exit_score_threshold': [40., 50., 60., 70., 80.],
    'exit_drift_weight': [.5, 1., 2., 3.],
    'exit_efficiency_weight': [.5, 1., 2., 3.],
    'exit_stall_weight': [.5, 1., 2., 3.],
    'exit_opposite_weight': [.5, 1., 2., 3.],
    'exit_giveback_weight': [.5, 1., 2., 3.],
    'use_regime_policy': [False, True],
    'regime_adx_weight': [.5, 1., 2., 3.],
    'regime_efficiency_weight': [.5, 1., 2., 3.],
    'regime_drift_weight': [.5, 1., 2., 3.],
    'regime_width_weight': [.5, 1., 2., 3.],
    'regime_enter_threshold': [45., 60., 75.],
    'regime_exit_threshold': [25., 35., 40.],
    'regime_confirm_bars': [2, 4, 8],
    'regime_quarantine_bars': [4, 8, 16, 32],
    'regime_width_break': [1.25, 1.5, 2.],
    'regime_entry_buffer': [0., 5., 10., 15., 20.],
    'allow_aligned_trend': [False, True],
    'regime_exit_on_break': [False, True],
    'use_entry_guard': [False, True],
    'entry_guard_max_confirmation_atr': [.5, 1., 1.5, 2., 3., 4.],
    'entry_guard_max_adverse_drift_atr': [0., .25, .5, 1., 2.],
    'entry_guard_min_confidence': [0., 50., 65., 75., 85., 90.],
    'use_exit_guard': [False, True],
    'exit_guard_activation': [.25, .5, .75, 1.],
    'exit_guard_giveback': [.25, .5, .75],
    'exit_guard_stall_bars': [4, 8, 12, 24, 48],
    'exit_guard_min_progress': [.1, .25, .5],
    'exit_guard_adverse_drift_atr': [0., .25, .5, 1.],
    'use_adaptive_rejection_location': [False, True],
    'adaptive_location_min_band_fraction': [.25, .5, .75],
    'adaptive_location_max_band_fraction': [.75, 1., 1.25],
    'adaptive_location_confidence': [60., 70., 80., 85., 90.],
}
OPTIMIZER_PROFILE_SOURCES = {
    name: Path(__file__).parent / f'profiles/range_{name}.json'
    for name in ('focused', 'full')
}


def build_strategy_config(tune=None):
    cfg = build_config(RangeReversionConfig, tune)
    if cfg.leverage != 5.0:
        raise ValueError('Range Reversion requires leverage=5')
    if cfg.bb_period < 2:
        raise ValueError('bb_period must be at least two')
    if (not (cfg.use_box_entry or cfg.use_oscillator_entry or cfg.use_rejection_entry) and cfg.take_profit_r != 0) or cfg.trailing_atr_mult != 0:
        raise ValueError('Protective targets require a supported range entry mode; trailing is disabled')
    if (cfg.use_box_entry or cfg.use_oscillator_entry or cfg.use_rejection_entry) and cfg.use_reward_filter and cfg.take_profit_r > cfg.min_reward_r:
        raise ValueError('The initial reward must cover the protective target')
    if not 0 < cfg.max_adx <= 100 or cfg.max_mean_drift_atr <= 0 or cfg.min_reward_r <= 0:
        raise ValueError('ADX, mean drift and reward thresholds must be positive')
    if cfg.use_range_filter and cfg.slope_lookback >= cfg.bb_period:
        raise ValueError('slope_lookback must be smaller than bb_period')
    if not 0 < cfg.box_edge_fraction < .5 or not 0 < cfg.max_box_efficiency <= 1:
        raise ValueError('Invalid box edge or efficiency threshold')
    if cfg.min_box_width_atr <= 0 or cfg.min_target_percent <= 0 or cfg.max_box_overshoot_atr < 0:
        raise ValueError('Box width/target must be positive and overshoot nonnegative')
    if cfg.box_period < 2:
        raise ValueError('box_period must be at least two')
    if cfg.use_box_entry and cfg.use_range_filter:
        raise ValueError('Box entries use their own efficiency regime; disable the Bollinger range filter')
    if not 0 < cfg.daily_max_adx <= 100 or not 0 < cfg.daily_max_efficiency <= 1:
        raise ValueError('Invalid daily range threshold')
    if cfg.box_stop_buffer_atr <= 0 or (cfg.use_box_stop and not cfg.use_box_entry):
        raise ValueError('A box stop needs box entries and a positive ATR buffer')
    if cfg.use_oscillator_entry and (cfg.use_box_entry or cfg.use_range_filter):
        raise ValueError('Oscillator entries use their own location and choppiness filters')
    if cfg.use_chop_filter and not cfg.use_oscillator_entry:
        raise ValueError('Choppiness filter needs oscillator entries')
    if not 0 < cfg.stoch_extreme < 50 or not 0 < cfg.entry_band_fraction <= 2:
        raise ValueError('Invalid stochastic extreme or band location')
    if cfg.chop_period < 2 or not 0 < cfg.min_choppiness <= 100:
        raise ValueError('Invalid choppiness period or floor')
    if cfg.use_rejection_entry:
        if cfg.use_box_entry or cfg.use_oscillator_entry or cfg.use_range_filter or cfg.use_chop_filter:
            raise ValueError('Rejection entries have their own regime and confirmation rules')
        if cfg.slope_lookback >= cfg.bb_period:
            raise ValueError('Rejection mean-drift lookback must be smaller than the band period')
        if cfg.rejection_stall_bars > cfg.max_hold_bars:
            raise ValueError('Rejection loss timeout must not exceed maximum holding time')
    if cfg.rejection_efficiency_period < 2 or cfg.rejection_rsi_period < 2:
        raise ValueError('Rejection indicator periods must be at least two')
    if not 0 < cfg.rejection_max_efficiency <= cfg.rejection_escape_efficiency <= 1:
        raise ValueError('Rejection entry efficiency must not exceed its escape threshold')
    if not 0 < cfg.rejection_rsi_limit < 50 or not 0.5 <= cfg.rejection_close_fraction < 1:
        raise ValueError('Invalid rejection RSI or candle-close confirmation')
    if cfg.rejection_cost_multiple < 1:
        raise ValueError('Projected reversion must cover at least modeled round-trip costs')
    if cfg.use_rejection_structure and not cfg.use_rejection_entry:
        raise ValueError('Structural invalidation requires rejection entries')
    if cfg.rejection_stop_buffer_atr <= 0 or cfg.rejection_width_growth_limit < 1:
        raise ValueError('Structural stop buffer must be positive and width-growth limit at least one')
    if cfg.rejection_require_followthrough and not cfg.use_rejection_entry:
        raise ValueError('Follow-through requires rejection entries')
    if cfg.rejection_reward_floor_atr < 0:
        raise ValueError('Conservative reward-distance floor must be nonnegative')
    if not 0 < cfg.rejection_followthrough_fraction <= 1 or cfg.rejection_followthrough_atr < 0:
        raise ValueError('Invalid closed-candle confirmation level')
    if not 0 < cfg.rejection_profit_activation <= 1 or not 0 < cfg.rejection_profit_giveback < 1:
        raise ValueError('Invalid reversion profit protection fractions')
    if cfg.rejection_profit_lock and not cfg.use_rejection_entry:
        raise ValueError('Reversion profit protection requires rejection entries')
    if not 1 <= cfg.rejection_exit_extension <= 2:
        raise ValueError('Exit extension must be between one and two')
    if cfg.rejection_exit_extension != 1 and not cfg.use_rejection_entry:
        raise ValueError('Extended reversion targets require rejection entries')
    if (cfg.use_entry_score or cfg.use_exit_score or cfg.use_regime_policy) and not cfg.use_rejection_entry:
        raise ValueError('Weighted policies require rejection entries')
    if cfg.use_regime_policy and not cfg.use_rejection_structure:
        raise ValueError('Regime policy requires the existing structural width features')
    for prefix,names in (('entry_',('rsi','close','confirmation','reward','calm')),
                         ('exit_',('drift','efficiency','stall','opposite','giveback')),
                         ('regime_',('adx','efficiency','drift','width'))):
        weights=[getattr(cfg,prefix+name+'_weight') for name in names]
        if min(weights)<0 or sum(weights)<=0:
            raise ValueError('Vote weights must be nonnegative and have positive total')
    if not 0<cfg.entry_score_threshold<=100 or not 0<cfg.exit_score_threshold<=100:
        raise ValueError('Score thresholds must be in (0,100]')
    if not 0<=cfg.regime_exit_threshold<cfg.regime_enter_threshold<=100 or cfg.regime_width_break<=1:
        raise ValueError('Regime hysteresis requires exit < enter and width break > one')
    if not 0 <= cfg.regime_entry_buffer <= 40:
        raise ValueError('Regime entry buffer must be between zero and forty confidence points')
    if cfg.regime_entry_buffer and not cfg.use_regime_policy:
        raise ValueError('Regime entry buffer requires the existing regime policy')
    if cfg.entry_guard_max_confirmation_atr<=0 or cfg.entry_guard_max_adverse_drift_atr<0 or not 0<=cfg.entry_guard_min_confidence<=100:
        raise ValueError('Invalid entry guard travel, drift or confidence threshold')
    if cfg.use_entry_guard and not (cfg.use_rejection_entry and cfg.rejection_require_followthrough):
        raise ValueError('Entry guard requires closed-candle rejection follow-through')
    if cfg.use_entry_guard and cfg.entry_guard_min_confidence>0 and not cfg.use_regime_policy:
        raise ValueError('Entry confidence guard requires the existing regime policy')
    if not (0 < cfg.adaptive_location_min_band_fraction <= cfg.adaptive_location_max_band_fraction <= 1.5
            and 0 < cfg.adaptive_location_confidence <= 100):
        raise ValueError('Invalid adaptive rejection location band or confidence threshold')
    if cfg.use_adaptive_rejection_location and not (cfg.use_rejection_entry and cfg.use_entry_score
                                                     and cfg.use_regime_policy):
        raise ValueError('Adaptive rejection location requires weighted rejection entries and existing range confidence')
    if not 0<cfg.exit_guard_activation<=1 or not 0<cfg.exit_guard_giveback<1 or not 0<cfg.exit_guard_min_progress<1 or cfg.exit_guard_adverse_drift_atr<0:
        raise ValueError('Invalid exit guard activation, giveback or progress threshold')
    if cfg.use_exit_guard and (not cfg.use_rejection_entry or cfg.exit_guard_stall_bars>cfg.max_hold_bars):
        raise ValueError('Exit guard requires rejection entries and timeout within maximum hold')
    return cfg
