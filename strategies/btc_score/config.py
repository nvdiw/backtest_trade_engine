"""BTC Score defaults and the dimensions Smart is allowed to vary."""
from dataclasses import dataclass
from pathlib import Path

from optimizer_monthly_selection import STABILITY_POLICY
from strategies._shared.config import RiskConfig, build_config


@dataclass(frozen=True)
class BtcScoreConfig(RiskConfig):
    breakout_lookback: int = 192
    breakout_buffer_atr: float = 0.0
    fast_ema_period: int = 48
    slow_ema_period: int = 1344
    entry_score_threshold: int = 3
    exit_score_threshold: int = 2
    leverage: float = 5.0
    atr_period: int = 20
    max_hold_bars: int = 192
    take_profit_r: float = 0.
    cooldown_bars: int = 0
    enable_short: bool = False


CANONICAL_PARAMETER_DOMAINS = {
    'breakout_lookback': [24, 32, 48, 64, 80, 96, 128, 160, 192, 256, 288],
    'breakout_buffer_atr': [0., .10, .15, .25, .35, .50, .75],
    'fast_ema_period': [24, 32, 48, 64, 72, 96, 120, 144],
    'slow_ema_period': [192, 288, 384, 576, 672, 960, 1344, 1920],
    'entry_score_threshold': [3, 4],
    'exit_score_threshold': [1, 2, 3],
    'stop_atr_mult': [1.5, 1.75, 2., 2.25, 2.5, 2.75, 3., 3.5, 4.],
    'atr_period': [10, 14, 20, 28, 40],
    'max_hold_bars': [64, 96, 144, 192, 288, 384],
}
_PROFILE = Path(__file__).parent / 'profiles' / 'btc_score_focused.json'
OPTIMIZER_PROFILE_SOURCES = {'focused': _PROFILE, 'full': _PROFILE}
OPTIMIZER_CAPABILITIES = {'walk_forward_selection_policy': STABILITY_POLICY}


def build_strategy_config(tune=None):
    config = build_config(BtcScoreConfig, tune)
    if config.entry_score_threshold > 4 or config.exit_score_threshold > 3:
        raise ValueError('Entry and exit scores have a maximum of four and three points, respectively')
    return config
