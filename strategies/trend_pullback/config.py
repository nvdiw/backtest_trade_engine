from pathlib import Path
from dataclasses import dataclass
from strategies._shared.config import RiskConfig, RISK_DOMAINS, build_config

@dataclass(frozen=True)
class TrendPullbackConfig(RiskConfig):
    fast_ema_period: int = 20
    slow_ema_period: int = 100
    rsi_period: int = 14
    rsi_confirmation: float = 50.0
    pullback_tolerance_atr: float = .25
    trailing_atr_mult: float = 2.0


CANONICAL_PARAMETER_DOMAINS = {**RISK_DOMAINS, 'fast_ema_period': [10, 20, 30, 50],
    'slow_ema_period': [50, 100, 200], 'rsi_period': [7, 14, 21],
    'rsi_confirmation': [50., 55., 60.], 'pullback_tolerance_atr': [0., .25, .5]}
OPTIMIZER_PROFILE_SOURCES = {name: Path(__file__).parent / f'profiles/trend_pullback_{name}.json'
                             for name in ('focused', 'full')}


def build_strategy_config(tune=None):
    return build_config(TrendPullbackConfig, tune)
