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
class BBReversionConfig(RiskConfig):
    bb_period: int = 20
    bb_std_mult: float = 2.0
    rsi_period: int = 14
    rsi_extreme: float = 35.0
    adx_period: int = 14
    max_adx: float = 25.0
    max_hold_bars: int = 32
    take_profit_r: float = 0.0  # The moving middle band is the normal profit exit.


CANONICAL_PARAMETER_DOMAINS = {
    **RISK_DOMAINS,
    'bb_period': [10, 15, 20, 25, 30, 40, 50, 75, 100],
    'bb_std_mult': [1., 1.25, 1.5, 1.75, 2., 2.25, 2.5, 3., 3.5],
    'rsi_period': [5, 7, 10, 14, 18, 21, 28, 35],
    'rsi_extreme': [15., 20., 25., 27.5, 30., 32.5, 35., 40., 45.],
    'adx_period': [5, 7, 10, 14, 20, 28, 40, 56],
    'max_adx': [10., 15., 17.5, 20., 22.5, 25., 30., 35., 40.],
}
OPTIMIZER_PROFILE_SOURCES = {name: Path(__file__).parent / f'profiles/bb_reversion_{name}.json'
                             for name in ('focused', 'full')}
CANONICAL_PARAMETER_DOMAINS = directional_domains(CANONICAL_PARAMETER_DOMAINS)
OPTIMIZER_PROFILE_SOURCES.update({
    'directional': OPTIMIZER_PROFILE_SOURCES['full'],
    **{side: Path(__file__).parent / f'profiles/bb_reversion_{side}.json'
       for side in ('long', 'short')},
})


def build_strategy_config(tune=None):
    return build_config(BBReversionConfig, tune)


_search = DirectionalSearch(build_strategy_config)
optimizer_candidate_defaults = _search.candidate_defaults
optimizer_scope_search = _search.scope_search
optimizer_materialize_search_space = _search.materialize_search_space
optimizer_directional_keys = _search.directional_keys
optimizer_auto_search_space = _search.auto_search_space
