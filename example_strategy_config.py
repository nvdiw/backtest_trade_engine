"""Six signal parameters plus fixed execution assumptions for the reference."""
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path


@dataclass(frozen=True)
class ExampleStrategyConfig:
    open_long_candle: int = 5
    close_long_candle: int = 8
    open_short_candle: int = 12
    close_short_candle: int = 15
    allocation: float = 0.10
    leverage: float = 1.0
    balance: float = 1000.0
    fee_rate: float = 0.0005
    slippage_rate: float = 0.0
    funding_rate_per_8h: float = 0.0
    maintenance_margin_rate: float = 0.005
    liquidation_fee_rate: float = 0.002
    optimize: bool = False


CANONICAL_PARAMETER_DOMAINS = {'allocation': [0.1, 0.2], 'leverage': [1.0, 2.0]}

# Search ranges live only in these JSON sources. Paths are independent of cwd.
OPTIMIZER_PROFILE_SOURCES = {
    'focused': Path(__file__).parent / 'param_grids/example_focused.json',
    'full': Path(__file__).parent / 'param_grids/example_focused.json',
    'risk': Path(__file__).parent / 'param_grids/example_focused.json',
}
from parameter_profiles import ProfileViews
PARAMETER_PROFILES = ProfileViews(OPTIMIZER_PROFILE_SOURCES)

# Compatibility only: each access returns a detached JSON view.
def __getattr__(name):
    aliases = {'FULL_PARAM_GRID': 'full', 'FOCUSED_PARAM_GRID': 'focused', 'param_grid': 'full'}
    if name in aliases:
        return PARAMETER_PROFILES[aliases[name]]
    raise AttributeError(name)

STAGED_PHASES = (('risk', 'risk'),)


def build_strategy_config(tune=None):
    # Reject obsolete crossover settings and invalid types instead of ignoring them.
    config = ExampleStrategyConfig(**dict(tune or {}))
    indexes = [config.open_long_candle, config.close_long_candle,
               config.open_short_candle, config.close_short_candle]
    if any(type(i) is not int or i < 0 for i in indexes) or any(
            left >= right for left, right in zip(indexes, indexes[1:])):
        raise ValueError('candle indexes must be nonnegative integers in strictly increasing order')
    for name in ('allocation', 'leverage', 'balance', 'fee_rate', 'slippage_rate',
                 'funding_rate_per_8h', 'maintenance_margin_rate', 'liquidation_fee_rate'):
        value = getattr(config, name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f'{name} must be a finite number')
    if not 0 < config.allocation <= 1 or config.leverage < 1 or config.balance <= 0:
        raise ValueError('allocation must be in (0, 1], leverage >= 1 and balance > 0')
    for name in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h', 'liquidation_fee_rate'):
        if not 0 <= getattr(config, name) < 1:
            raise ValueError(f'{name} must be in [0, 1)')
    if not 0 <= config.maintenance_margin_rate < 1 / config.leverage:
        raise ValueError('maintenance margin must be below initial margin')
    if type(config.optimize) is not bool:
        raise ValueError('optimize must be a boolean')
    return config


def is_valid_candidate(params):
    try:
        build_strategy_config(params)
    except (TypeError, ValueError):
        return False
    return True


def load_strategy_tune(path):
    payload = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(payload, dict):
        raise ValueError('strategy parameter JSON must contain an object')
    return asdict(build_strategy_config(payload))


from strategy_search_space import side_parameter_parent as optimizer_inherited_parameter


def optimizer_scope_search(grid, tune, trade_side=None, optimize_side=None):
    from strategy_search_space import scope_search, values
    return scope_search(grid, tune, lambda params: values(build_strategy_config(params)),
                        trade_side, optimize_side)
