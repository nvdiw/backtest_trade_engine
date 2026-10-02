"""Defaults, legal values and one JSON search profile for the teaching plugin."""
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ExampleStrategyConfig:
    period: int = 3
    optimize: bool = False


CANONICAL_PARAMETER_DOMAINS = {'period': [2, 3, 4, 5]}
OPTIMIZER_PROFILE_SOURCES = {
    'focused': Path(__file__).parent / 'param_grids/example_focused.json',
    # The generic evolve command defaults to full; both names use one file.
    'full': Path(__file__).parent / 'param_grids/example_focused.json',
}


def build_strategy_config(tune=None):
    config = ExampleStrategyConfig(**dict(tune or {}))
    if type(config.period) is not int or config.period not in CANONICAL_PARAMETER_DOMAINS['period']:
        raise ValueError('period must be an integer in the canonical domain')
    return config
