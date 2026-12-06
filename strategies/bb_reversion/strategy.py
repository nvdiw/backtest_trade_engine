"""15m Bollinger re-entry, prior RSI extreme and low-ADX regime filter."""
from pathlib import Path
from strategies._shared.lifecycle import ResearchStrategy
from strategies._shared.backtest import prepare_research_backtest, indicator_warmup
from strategy_workspace import output_session
from strategies.bb_reversion.config import build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES
from strategies.bb_reversion.config import (
    OPTIMIZER_CAPABILITIES, optimizer_inherited_parameter, optimizer_candidate_defaults,
    optimizer_scope_search, optimizer_materialize_search_space, optimizer_directional_keys,
    optimizer_auto_search_space,
)

IDENTIFIER = "bb_reversion_strategy:run"
OUTPUT_SLUG = "bb_reversion"
DISPLAY_NAME = 'Bollinger Reversion'
DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_15m_data_2018_to_2026.csv'
TIMEFRAME = '15m'


class BBReversionStrategy(ResearchStrategy):
    def signal_for_side(self, i, side):
        cfg = self.side_configs[side]
        if not self.ready(i, ('atr', 'bb_lower', 'bb_upper', 'rsi', 'adx'), side):
            return None
        value = lambda key, bar: self.value(key, bar, side)
        close = self.market['close_prices']
        if value('adx', i) > cfg.max_adx:
            return None
        inside = value('bb_lower', i) <= close[i] <= value('bb_upper', i)
        confirmed = ((inside and close[i - 1] < value('bb_lower', i - 1)
                      and value('rsi', i - 1) <= cfg.rsi_extreme) if side == 'long' else
                     (inside and close[i - 1] > value('bb_upper', i - 1)
                      and value('rsi', i - 1) >= 100 - cfg.rsi_extreme))
        if confirmed:
            return (side, 'bb_reentry', dict(prior_close_outside_band=True,
                close_returned_inside=True, prior_rsi_extreme=True, low_adx=True,
                prior_rsi=value('rsi', i - 1), rsi_extreme=cfg.rsi_extreme, max_adx=cfg.max_adx))

    def exit_reason(self, i, position):
        cfg = self.side_configs[position.side]
        close, middle = self.market['close_prices'][i], self.value('bb_middle', i, position.side)
        if (position.side == 'long' and close >= middle) or (position.side == 'short' and close <= middle):
            return 'middle_band_exit'
        if self.value('adx', i, position.side) > cfg.max_adx:
            return 'range_regime_exit'


create_strategy = BBReversionStrategy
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
    main('strategies.bb_reversion.strategy')
