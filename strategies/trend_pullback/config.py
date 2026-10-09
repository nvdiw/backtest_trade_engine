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


CANONICAL_PARAMETER_DOMAINS = {
    **RISK_DOMAINS,
    'fast_ema_period': [5, 8, 10, 15, 20, 30, 40, 50, 75],
    'slow_ema_period': [30, 50, 75, 100, 150, 200, 250, 300, 400],
    'rsi_period': [5, 7, 10, 14, 18, 21, 28, 35],
    'rsi_confirmation': [50., 52.5, 55., 57.5, 60., 62.5, 65., 70.],
    'pullback_tolerance_atr': [0., .1, .2, .25, .35, .5, .75, 1., 1.5],
}
OPTIMIZER_PROFILE_SOURCES = {name: Path(__file__).parent / f'profiles/trend_pullback_{name}.json'
                             for name in ('focused', 'full')}


def build_strategy_config(tune=None):
    return build_config(TrendPullbackConfig, tune)
