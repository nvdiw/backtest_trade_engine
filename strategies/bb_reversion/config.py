from pathlib import Path
from dataclasses import dataclass
from strategies._shared.config import RiskConfig, RISK_DOMAINS, build_config

@dataclass(frozen=True)
class BBReversionConfig(RiskConfig):
    bb_period: int = 20
    bb_std_mult: float = 2.0
    rsi_period: int = 14
    rsi_extreme: float = 35.0
    adx_period: int = 14
    max_adx: float = 25.0
    max_hold_bars: int = 32
    take_profit_r: float = 0.0  # The moving middle band is the normal profit exit.


CANONICAL_PARAMETER_DOMAINS = {**RISK_DOMAINS, 'bb_period': [15, 20, 30],
    'bb_std_mult': [1.5, 2., 2.5], 'rsi_period': [7, 14, 21],
    'rsi_extreme': [25., 30., 35., 40.], 'adx_period': [10, 14, 20], 'max_adx': [20., 25., 30.]}
OPTIMIZER_PROFILE_SOURCES = {name: Path(__file__).parent / f'profiles/bb_reversion_{name}.json'
                             for name in ('focused', 'full')}


def build_strategy_config(tune=None):
    return build_config(BBReversionConfig, tune)
