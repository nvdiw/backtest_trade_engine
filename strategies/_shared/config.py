"""Optional risk defaults and validation shared by the three ATR plugins."""
from dataclasses import dataclass, fields
import math


@dataclass(frozen=True)
class RiskConfig:
    balance: float = 1000.0
    risk_per_trade: float = .005
    max_gross_exposure: float = 1.0
    leverage: float = 1.0
    trade_amount_percent: float = 1.0  # Maximum equity fraction allocated as margin.
    fee_rate: float = .0005
    slippage_rate: float = .0001
    funding_rate_per_8h: float = .00005
    atr_period: int = 14
    stop_atr_mult: float = 2.0
    take_profit_r: float = 2.0
    trailing_atr_mult: float = 0.0
    trailing_activation_r: float = 1.0
    max_hold_bars: int = 48
    cooldown_bars: int = 4
    enable_long: bool = True
    enable_short: bool = True
    optimize: bool = False








RISK_DOMAINS = dict(
    atr_period=[5, 7, 10, 14, 20, 28, 40, 56],
    stop_atr_mult=[.75, 1., 1.25, 1.5, 1.75, 2., 2.5, 3., 4., 5.],
    take_profit_r=[0., .75, 1., 1.5, 2., 2.5, 3., 4., 5., 6.],
    trailing_atr_mult=[0., .75, 1., 1.5, 2., 2.5, 3., 4., 5.],
    trailing_activation_r=[0., .25, .5, .75, 1., 1.5, 2., 3.],
    max_hold_bars=[8, 16, 24, 32, 48, 64, 96, 144, 192, 288],
    cooldown_bars=[0, 1, 2, 4, 8, 12, 16, 24, 32],
    risk_per_trade=[.001, .0025, .005, .0075, .01, .015, .02, .03],
    max_gross_exposure=[.25, .5, .75, 1., 1.5, 2., 3., 5.],
    leverage=[1., 2., 3., 5., 8., 10., 20., 30., 50., 75., 100.],
    trade_amount_percent=[.01, .025, .05, .1, .15, .2, .25, .5, .75, 1.],
    enable_long=[False, True], enable_short=[False, True])


def build_config(cls, tune=None):
    config = cls(**dict(tune or {}))
    # Resolve each direction through the same legacy validator, including cross-field rules.
    if hasattr(config, 'DIRECTIONAL_FIELDS'):
        from strategies._shared.directional import directional_config, SIDES
        shared = config.__shared_config_type__
        build_config(shared, {field.name: getattr(config, field.name) for field in fields(shared)})
        for side in SIDES:
            effective = directional_config(config, side)
            build_config(shared, {field.name: getattr(effective, field.name) for field in fields(shared)})
        return config
    for field in fields(config):
        value = getattr(config, field.name)
        if field.type is bool:
            if type(value) is not bool:
                raise ValueError(f'{field.name} must be boolean')
        elif field.type is int:
            if type(value) is not int or value < (0 if field.name == 'cooldown_bars' else 1):
                raise ValueError(f'{field.name} must be a valid integer')
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f'{field.name} must be finite numeric')
    for name in ('balance', 'risk_per_trade', 'max_gross_exposure', 'leverage', 'stop_atr_mult'):
        if getattr(config, name) <= 0:
            raise ValueError(f'{name} must be positive')
    if config.risk_per_trade > 1 or config.leverage < 1:
        raise ValueError('risk_per_trade must be <= 1 and leverage >= 1')
    if not 0 < config.trade_amount_percent <= 1:
        raise ValueError('trade_amount_percent must be in (0, 1]')
    for name in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h'):
        if not 0 <= getattr(config, name) < 1:
            raise ValueError(f'{name} must be in [0, 1)')
    for name in ('take_profit_r', 'trailing_atr_mult', 'trailing_activation_r',
                 'pullback_tolerance_atr', 'breakout_buffer_atr', 'min_volume_ratio'):
        if hasattr(config, name) and getattr(config, name) < 0:
            raise ValueError(f'{name} must be nonnegative')
    if hasattr(config, 'fast_ema_period') and hasattr(config, 'slow_ema_period'):
        if config.fast_ema_period >= config.slow_ema_period:
            raise ValueError('fast EMA must be below slow EMA')
    if hasattr(config, 'rsi_confirmation') and not 50 <= config.rsi_confirmation < 100:
        raise ValueError('RSI confirmation must be in [50, 100)')
    if hasattr(config, 'rsi_extreme'):
        if not 0 < config.rsi_extreme < 50 or not 0 < config.max_adx <= 100:
            raise ValueError('invalid RSI extreme or ADX ceiling')
    for name in ('bb_std_mult', 'kc_atr_mult'):
        if hasattr(config, name) and getattr(config, name) <= 0:
            raise ValueError(f'{name} must be positive')
    return config
