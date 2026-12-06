"""15m EMA pullback continuation with RSI confirmation and ATR protection."""
from pathlib import Path
from strategies._shared.lifecycle import ResearchStrategy
from strategies._shared.backtest import prepare_research_backtest, indicator_warmup
from strategy_workspace import output_session
from strategies.trend_pullback.config import build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES
from strategies.trend_pullback.config import (
    OPTIMIZER_CAPABILITIES, optimizer_inherited_parameter, optimizer_candidate_defaults,
    optimizer_scope_search, optimizer_materialize_search_space, optimizer_directional_keys,
    optimizer_auto_search_space,
)

IDENTIFIER = "trend_pullback_strategy:run"
OUTPUT_SLUG = "trend_pullback"
DISPLAY_NAME = 'Trend Pullback'
DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_15m_data_2018_to_2026.csv'
TIMEFRAME = '15m'


class TrendPullbackStrategy(ResearchStrategy):
    def signal_for_side(self, i, side):
        cfg = self.side_configs[side]
        if not self.ready(i, ('atr', 'fast_ema', 'slow_ema', 'rsi'), side):
            return None
        value = lambda key, bar: self.value(key, bar, side)
        close, low, high = (self.market[key] for key in ('close_prices', 'low_prices', 'high_prices'))
        fast, slow, rsi = (value(key, i) for key in ('fast_ema', 'slow_ema', 'rsi'))
        prev_fast, prev_slow = value('fast_ema', i - 1), value('slow_ema', i - 1)
        tolerance = cfg.pullback_tolerance_atr * value('atr', i - 1)
        confirmed = ((fast > slow and slow > prev_slow and close[i] > slow and close[i - 1] <= prev_fast
                      and low[i - 1] >= prev_fast - tolerance and close[i] > fast and rsi >= cfg.rsi_confirmation)
                     if side == 'long' else
                     (fast < slow and slow < prev_slow and close[i] < slow and close[i - 1] >= prev_fast
                      and high[i - 1] <= prev_fast + tolerance and close[i] < fast and rsi <= 100 - cfg.rsi_confirmation))
        if confirmed:
            return (side, 'trend_pullback',
                    dict(trend_alignment=True, slow_ema_slope=True, prior_pullback=True,
                         reclaimed_fast_ema=True, rsi_confirmation=True, tolerance_atr=cfg.pullback_tolerance_atr))

    def exit_reason(self, i, position):
        close, slow = self.market['close_prices'][i], self.value('slow_ema', i, position.side)
        if (position.side == 'long' and close < slow) or (position.side == 'short' and close > slow):
            return 'trend_reversal_exit'


create_strategy = TrendPullbackStrategy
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
    main('strategies.trend_pullback.strategy')
