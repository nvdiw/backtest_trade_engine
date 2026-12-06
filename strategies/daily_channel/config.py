"""Defaults for the long-only, unleveraged daily channel strategy."""
from dataclasses import dataclass
from pathlib import Path

from strategies._shared.config import RiskConfig, build_config

CANDLES_PER_DAY = 96


@dataclass(frozen=True)
class DailyChannelConfig(RiskConfig):
    entry_days: int = 20
    exit_days: int = 10
    risk_per_trade: float = .01
    fee_rate: float = .001
    slippage_rate: float = .0002
    funding_rate_per_8h: float = 0.
    take_profit_r: float = 0.
    max_hold_bars: int = 365 * CANDLES_PER_DAY
    cooldown_bars: int = 0
    enable_short: bool = False


CANONICAL_PARAMETER_DOMAINS = {
    'entry_days': [15, 20, 30],
    'exit_days': [5, 10, 15],
    'stop_atr_mult': [1.5, 2., 3.],
}
_PROFILE = Path(__file__).parent / 'profiles' / 'daily_channel_focused.json'
OPTIMIZER_PROFILE_SOURCES = {'focused': _PROFILE, 'full': _PROFILE}


def build_strategy_config(tune=None):
    config = build_config(DailyChannelConfig, tune)
    if config.exit_days >= config.entry_days:
        raise ValueError('exit_days must be shorter than entry_days')
    if (config.enable_short or config.leverage != 1 or config.max_gross_exposure > 1
            or config.funding_rate_per_8h != 0):
        raise ValueError('Daily Channel requires long-only spot sizing (1x, no funding)')
    return config
