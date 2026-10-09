from pathlib import Path
from dataclasses import dataclass
from strategies._shared.config import RiskConfig, RISK_DOMAINS, build_config
from strategies._shared.directional import (
    directional_config_class, directional_config, directional_domains, DirectionalSearch,
    OPTIMIZER_CAPABILITIES,
)
from strategy_search_space import side_parameter_parent as optimizer_inherited_parameter

@directional_config_class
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
CANONICAL_PARAMETER_DOMAINS = directional_domains(CANONICAL_PARAMETER_DOMAINS)
OPTIMIZER_PROFILE_SOURCES.update({
    'directional': OPTIMIZER_PROFILE_SOURCES['full'],
    **{side: Path(__file__).parent / f'profiles/trend_pullback_{side}.json'
       for side in ('long', 'short')},
})


def build_strategy_config(tune=None):
    return build_config(TrendPullbackConfig, tune)


_search = DirectionalSearch(build_strategy_config)
optimizer_candidate_defaults = _search.candidate_defaults
optimizer_scope_search = _search.scope_search
optimizer_materialize_search_space = _search.materialize_search_space
optimizer_directional_keys = _search.directional_keys
optimizer_auto_search_space = _search.auto_search_space
