"""15m Bollinger re-entry, prior RSI extreme and low-ADX regime filter."""
from pathlib import Path
from strategies._shared.lifecycle import ResearchStrategy
from strategies._shared.backtest import prepare_research_backtest, indicator_warmup
from strategy_workspace import output_session
from strategies.bb_reversion.config import build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES

IDENTIFIER = "bb_reversion_strategy:run"
OUTPUT_SLUG = "bb_reversion"
DISPLAY_NAME = 'Bollinger Reversion'
DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_15m_data_2018_to_2026.csv'
TIMEFRAME = '15m'


class BBReversionStrategy(ResearchStrategy):
    def signal(self, i):
        if not self.ready(i, ('atr', 'bb_lower', 'bb_upper', 'rsi', 'adx')):
            return None
        close = self.market['close_prices']
        if self.value('adx', i) > self.cfg.max_adx:
            return None
        inside = self.value('bb_lower', i) <= close[i] <= self.value('bb_upper', i)
        long = (inside and close[i - 1] < self.value('bb_lower', i - 1)
                and self.value('rsi', i - 1) <= self.cfg.rsi_extreme)
        short = (inside and close[i - 1] > self.value('bb_upper', i - 1)
                 and self.value('rsi', i - 1) >= 100 - self.cfg.rsi_extreme)
        if long or short:
            return ('long' if long else 'short', 'bb_reentry', dict(prior_close_outside_band=True,
                close_returned_inside=True, prior_rsi_extreme=True, low_adx=True,
                prior_rsi=self.value('rsi', i - 1), rsi_extreme=self.cfg.rsi_extreme, max_adx=self.cfg.max_adx))

    def exit_reason(self, i, position):
        close, middle = self.market['close_prices'][i], self.value('bb_middle', i)
        if (position.side == 'long' and close >= middle) or (position.side == 'short' and close <= middle):
            return 'middle_band_exit'
        if self.value('adx', i) > self.cfg.max_adx:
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
def run(tune=None, start=0, end='latest', **options):
    cfg = build_strategy_config(tune)
    return prepare_backtest(cfg, start, end, **options).run(create_strategy(cfg))


if __name__ == '__main__':
    from strategies._shared.cli import main
    main('strategies.bb_reversion.strategy')
