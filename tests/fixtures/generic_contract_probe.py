"""Minimal native plugin: open at candle 5, close after `period` candles."""
from pathlib import Path

from backtest_execution import BacktestExecution
from backtest_runner import BacktestJob, BacktestRunner
from market_data import MarketDataSource
from runtime_settings import market_selection
from strategy_contract import HOLD, StrategyDecision
from strategy_workspace import claim_output, output_session
from tests.fixtures.generic_probe_config import (
    build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES,
    is_valid_candidate, canonicalize_candidate,
)

DATA_FILE = Path(__file__).parent / 'data_candle/btc_1m_data_2025_to_2026.csv'
TIMEFRAME = '1m'


class GenericContractProbe:
    def __init__(self, config):
        self.config = config

    def on_start(self, features):
        pass

    def on_candle(self, context):
        # Snapshots are read-only; decisions ask the engine to execute next open.
        if not context.positions and self.config.active and context.index == (5 if self.config.style == 'early' else 6):
            return StrategyDecision('open', side='long', allocation=.1,
                                    reason='probe_open_long')
        if context.positions and context.index == (5 if self.config.style == 'early' else 6) + self.config.period:
            return StrategyDecision('close', side='long',
                position_id=context.positions[0].trade_id, reason='probe_close_long')
        return HOLD

    def on_finish(self):
        return {'probe_annotation': 'unseen_metric'}


create_strategy = GenericContractProbe


def prepare_backtest(config, start=0, end='latest', *, data_file=None,
        timeframe=None, optimize=None, output_dir=None, trace=False,
        use_indicator_warmup=True, indicator_warmup_candles=None, research=False):
    data_file, timeframe = market_selection(data_file or DATA_FILE, timeframe or TIMEFRAME)
    if end == 'latest':
        end = MarketDataSource(data_file, timeframe).coverage()['end_exclusive']
    market = BacktestExecution.load_market_data(start=start, end=end,
        warmup_candles=0, data_file=data_file, timeframe=timeframe)
    optimizing = config.optimize if optimize is None else optimize
    identifier = f'{__name__}:run'
    output_dir = output_dir or Path('outputs') / __name__ / 'backtest'
    if not optimizing:
        claim_output(output_dir, identifier, 'backtest')
    engine = BacktestExecution(first_balance=1000, leverage=1, optimize=optimizing,
        verbose=False, write_trades=not optimizing, write_excel=False,
        output_dir=output_dir, market=market, strategy_name=__name__)
    engine.start_account(1000)
    return BacktestJob(BacktestRunner(engine, market, trace=trace))


@output_session
def run(tune=None, start=0, end='latest', **options):
    config = build_strategy_config(tune)
    return prepare_backtest(config, start=start, end=end, **options).run(create_strategy(config))
