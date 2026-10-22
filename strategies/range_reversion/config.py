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


CANONICAL_PARAMETER_DOMAINS = {
    'leverage': [5.0],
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
    if (not (cfg.use_box_entry or cfg.use_oscillator_entry) and cfg.take_profit_r != 0) or cfg.trailing_atr_mult != 0:
        raise ValueError('Protective targets require box or oscillator entries; trailing is disabled')
    if (cfg.use_box_entry or cfg.use_oscillator_entry) and cfg.use_reward_filter and cfg.take_profit_r > cfg.min_reward_r:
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
    return cfg
