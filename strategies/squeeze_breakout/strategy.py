"""15m BB/Keltner squeeze release through a strictly prior-bar range."""
from pathlib import Path
import math
from strategies._shared.lifecycle import ResearchStrategy
from strategies._shared.backtest import prepare_research_backtest, indicator_warmup
from strategy_workspace import output_session
from strategies.squeeze_breakout.config import build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES

IDENTIFIER = "squeeze_breakout_strategy:run"
OUTPUT_SLUG = "squeeze_breakout"
DISPLAY_NAME = 'Squeeze Breakout'
DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_15m_data_2018_to_2026.csv'
TIMEFRAME = '15m'


class SqueezeBreakoutStrategy(ResearchStrategy):
    def signal(self, i):
        if not self.ready(i, ('atr', 'squeeze', 'squeeze_bars', 'range_upper', 'range_lower')):
            return None
        if self.value('squeeze', i) or self.value('squeeze_bars', i - 1) < self.cfg.squeeze_min_bars:
            return None
        volume = self.value('volume_ratio', i)
        if self.cfg.min_volume_ratio and (not math.isfinite(volume) or volume < self.cfg.min_volume_ratio):
            return None
        close, buffer = self.market['close_prices'][i], self.cfg.breakout_buffer_atr * self.value('atr', i)
        long = close > self.value('range_upper', i) + buffer
        short = close < self.value('range_lower', i) - buffer
        if long or short:
            return ('long' if long else 'short', 'squeeze_release', dict(squeeze_released=True,
                prior_squeeze_bars=self.value('squeeze_bars', i - 1), prior_range_broken=True,
                breakout_buffer_atr=self.cfg.breakout_buffer_atr, volume_ratio=volume,
                min_volume_ratio=self.cfg.min_volume_ratio))


create_strategy = SqueezeBreakoutStrategy
required_indicator_warmup = indicator_warmup


def is_valid_candidate(params):
    try:
        build_strategy_config(params)
        return True
    except (ValueError, TypeError):
        return False


def prepare_backtest(config, start=0, end='latest', **options):
    return prepare_research_backtest(__name__, config, start, end, **options)


@output_session
def run(tune=None, start=0, end='latest', **options):
    cfg = build_strategy_config(tune)
    return prepare_backtest(cfg, start, end, **options).run(create_strategy(cfg))


if __name__ == '__main__':
    from strategies._shared.cli import main
    main('strategies.squeeze_breakout.strategy')
