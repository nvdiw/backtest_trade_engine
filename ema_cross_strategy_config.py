"""Validated EMA/SMA tutorial parameters and execution assumptions."""
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path


@dataclass(frozen=True)
class EmaCrossConfig:
    fast_period: int = 14
    slow_period: int = 50
    allocation: float = 0.10
    leverage: float = 1.0
    balance: float = 1000.0
    fee_rate: float = 0.0005
    slippage_rate: float = 0.0
    funding_rate_per_8h: float = 0.0
    maintenance_margin_rate: float = 0.005
    liquidation_fee_rate: float = 0.002
    optimize: bool = False


CANONICAL_PARAMETER_DOMAINS = {'fast_period': list(range(2, 101)), 'slow_period': list(range(3, 301))}

# Search ranges live only in these JSON sources. Paths are independent of cwd.
OPTIMIZER_PROFILE_SOURCES = {
    'focused': Path(__file__).parent / 'param_grids/ema_cross_focused.json',
    'full': Path(__file__).parent / 'param_grids/ema_cross_focused.json',
}
STAGED_PHASES = (('signal', 'focused'),)


def build_strategy_config(tune=None):
    config = EmaCrossConfig(**dict(tune or {}))
    if type(config.fast_period) is not int or type(config.slow_period) is not int:
        raise ValueError('periods must be integers')
    if not (2 <= config.fast_period <= 100 and 3 <= config.slow_period <= 300
            and config.fast_period < config.slow_period):
        raise ValueError('require 2 <= fast <= 100, 3 <= slow <= 300 and fast < slow')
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
