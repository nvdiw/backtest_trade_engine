"""Close-confirmed daily channel signals with intrabar protection."""
from pathlib import Path

from strategies._shared.backtest import prepare_research_backtest
from strategies._shared.lifecycle import ResearchStrategy
from strategies.daily_channel.config import (
    CANONICAL_PARAMETER_DOMAINS, CANDLES_PER_DAY, OPTIMIZER_PROFILE_SOURCES,
    build_strategy_config,
)
from strategies.daily_channel.features import daily_features
from strategy_workspace import output_session

IDENTIFIER = 'strategies.daily_channel.strategy:run'
OUTPUT_SLUG = 'daily_channel'
DISPLAY_NAME = 'Daily Channel Breakout'
TIMEFRAME = '15m'
DATA_FILE = (Path(__file__).resolve().parents[2] / 'outputs' / 'market' /
             'bitcoin_data_audit_2026-11-12' / 'corrected' /
             'BTCUSDT-spot-reconciled-15m-2018-01-to-2026-09.csv')


class DailyChannelStrategy(ResearchStrategy):
    def signal_for_side(self, i, side):
        if not self.f['daily_close'][i]:
            return None
        atr = self.value('atr', i)
        level = self.value('range_upper', i)
        if atr > 0 and self.market['close_prices'][i] > level:
            return side, 'daily_channel_breakout', {'entry_days': self.cfg.entry_days, 'entry_level': level}

    def exit_reason(self, i, position):
        if self.f['daily_close'][i] and self.market['close_prices'][i] < self.value('range_lower', i):
            return 'daily_channel_exit'


create_strategy = DailyChannelStrategy


def required_indicator_warmup(config):
    return (max(config.entry_days, config.atr_period) + 1) * CANDLES_PER_DAY


def is_valid_candidate(params):
    try:
        build_strategy_config(params)
        return True
    except (TypeError, ValueError):
        return False


def prepare_backtest(config, start=0, end='latest', **options):
    return prepare_research_backtest(__name__, config, start, end, feature_builder=daily_features, **options)


@output_session
def run(tune=None, start=0, end='latest', *, output_dir=None, **options):
    config = build_strategy_config(tune)
    return prepare_backtest(config, start, end, output_dir=output_dir, **options).run(create_strategy(config))
