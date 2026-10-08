from pathlib import Path
from dataclasses import dataclass
from strategies._shared.config import RiskConfig, RISK_DOMAINS, build_config

@dataclass(frozen=True)
class SqueezeBreakoutConfig(RiskConfig):
    bb_period: int = 20
    bb_std_mult: float = 2.0
    kc_period: int = 20
    kc_atr_mult: float = 1.5
    squeeze_min_bars: int = 4
    breakout_lookback: int = 20
    breakout_buffer_atr: float = .1
    volume_period: int = 20
    min_volume_ratio: float = 1.0
    trailing_atr_mult: float = 2.0
    take_profit_r: float = 3.0


CANONICAL_PARAMETER_DOMAINS = {**RISK_DOMAINS, 'bb_period': [15, 20, 30],
    'bb_std_mult': [1.5, 2., 2.5], 'kc_period': [15, 20, 30], 'kc_atr_mult': [1.5, 2., 2.5],
    'squeeze_min_bars': [2, 4, 8], 'breakout_lookback': [10, 20, 30],
    'breakout_buffer_atr': [0., .1, .25], 'volume_period': [10, 20, 30], 'min_volume_ratio': [0., 1., 1.5]}
OPTIMIZER_PROFILE_SOURCES = {name: Path(__file__).parent / f'profiles/squeeze_breakout_{name}.json'
                             for name in ('focused', 'full')}


def build_strategy_config(tune=None):
    return build_config(SqueezeBreakoutConfig, tune)
