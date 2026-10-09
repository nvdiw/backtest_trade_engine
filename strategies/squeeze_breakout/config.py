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


CANONICAL_PARAMETER_DOMAINS = {
    **RISK_DOMAINS,
    'bb_period': [10, 15, 20, 25, 30, 40, 50, 75, 100],
    'bb_std_mult': [1., 1.25, 1.5, 1.75, 2., 2.25, 2.5, 3., 3.5],
    'kc_period': [10, 15, 20, 25, 30, 40, 50, 75, 100],
    'kc_atr_mult': [1., 1.25, 1.5, 1.75, 2., 2.25, 2.5, 3., 3.5],
    'squeeze_min_bars': [1, 2, 3, 4, 6, 8, 12, 16, 24],
    'breakout_lookback': [5, 10, 15, 20, 30, 40, 50, 75, 100],
    'breakout_buffer_atr': [0., .05, .1, .15, .25, .35, .5, .75, 1.],
    'volume_period': [5, 10, 15, 20, 30, 40, 50, 75, 100],
    'min_volume_ratio': [0., .5, .75, 1., 1.25, 1.5, 2., 2.5, 3.],
}
OPTIMIZER_PROFILE_SOURCES = {name: Path(__file__).parent / f'profiles/squeeze_breakout_{name}.json'
                             for name in ('focused', 'full')}
CANONICAL_PARAMETER_DOMAINS = directional_domains(CANONICAL_PARAMETER_DOMAINS)
OPTIMIZER_PROFILE_SOURCES.update({
    'directional': OPTIMIZER_PROFILE_SOURCES['full'],
    **{side: Path(__file__).parent / f'profiles/squeeze_breakout_{side}.json'
       for side in ('long', 'short')},
})


def build_strategy_config(tune=None):
    return build_config(SqueezeBreakoutConfig, tune)


_search = DirectionalSearch(build_strategy_config)
optimizer_candidate_defaults = _search.candidate_defaults
optimizer_scope_search = _search.scope_search
optimizer_materialize_search_space = _search.materialize_search_space
optimizer_directional_keys = _search.directional_keys
optimizer_auto_search_space = _search.auto_search_space
