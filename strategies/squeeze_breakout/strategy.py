"""15m BB/Keltner squeeze release through a strictly prior-bar range."""
from pathlib import Path
import math
from strategies._shared.lifecycle import ResearchStrategy
from strategies._shared.backtest import prepare_research_backtest, indicator_warmup
from strategy_workspace import output_session
from strategies.squeeze_breakout.config import build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES
from strategies.squeeze_breakout.config import (
    OPTIMIZER_CAPABILITIES, optimizer_inherited_parameter, optimizer_candidate_defaults,
    optimizer_scope_search, optimizer_materialize_search_space, optimizer_directional_keys,
    optimizer_auto_search_space,
)

IDENTIFIER = "squeeze_breakout_strategy:run"
OUTPUT_SLUG = "squeeze_breakout"
DISPLAY_NAME = 'Squeeze Breakout'
DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_15m_data_2018_to_2026.csv'
TIMEFRAME = '15m'


class SqueezeBreakoutStrategy(ResearchStrategy):
    def signal_for_side(self, i, side):
        cfg = self.side_configs[side]
        if not self.ready(i, ('atr', 'squeeze', 'squeeze_bars', 'range_upper', 'range_lower'), side):
            return None
        value = lambda key, bar: self.value(key, bar, side)
        if value('squeeze', i) or value('squeeze_bars', i - 1) < cfg.squeeze_min_bars:
            return None
        volume = value('volume_ratio', i)
        if cfg.min_volume_ratio and (not math.isfinite(volume) or volume < cfg.min_volume_ratio):
            return None
        close, buffer = self.market['close_prices'][i], cfg.breakout_buffer_atr * value('atr', i)
        confirmed = (close > value('range_upper', i) + buffer if side == 'long'
                     else close < value('range_lower', i) - buffer)
        if confirmed:
            return (side, 'squeeze_release', dict(squeeze_released=True,
                prior_squeeze_bars=value('squeeze_bars', i - 1), prior_range_broken=True,
                breakout_buffer_atr=cfg.breakout_buffer_atr, volume_ratio=volume,
                min_volume_ratio=cfg.min_volume_ratio))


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
def run(tune=None, start=0, end='latest', *, output_dir=None, **options):
    cfg = build_strategy_config(tune)
    return prepare_backtest(cfg, start, end, output_dir=output_dir, **options).run(create_strategy(cfg))


if __name__ == '__main__':
    from strategies._shared.cli import main
    main('strategies.squeeze_breakout.strategy')
