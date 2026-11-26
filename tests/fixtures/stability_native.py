"""Repeating native trades used only to verify Auto sensitivity/cost execution."""
from dataclasses import dataclass
from pathlib import Path
from backtest_execution import BacktestExecution
from backtest_runner import BacktestJob, BacktestRunner
from market_data import MarketDataSource
from runtime_settings import market_selection
from strategy_contract import HOLD, StrategyDecision
from strategy_workspace import output_session

TIMEFRAME = '1d'
OUTPUT_SLUG = 'stability_fixture'
DATA_FILE = Path(__file__).parent / 'unused.csv'
CANONICAL_PARAMETER_DOMAINS = {'period': [1, 2, 3, 4], 'fee_rate': [.0005], 'slippage_rate': [.0001]}
OPTIMIZER_PROFILE_SOURCES = {k: Path(__file__).with_suffix('.json') for k in ('full', 'focused')}
EXECUTION_SCENARIOS = {'base': {}, 'adverse': {'fee_rate': .0007, 'slippage_rate': .0002},
                       'severe': {'fee_rate': .001, 'slippage_rate': .0005}}


@dataclass(frozen=True)
class Config:
    period: int = 2
    fee_rate: float = .0005
    slippage_rate: float = .0001
    optimize: bool = False


def build_strategy_config(tune=None):
    config = Config(**dict(tune or {}))
    if config.period not in CANONICAL_PARAMETER_DOMAINS['period']:
        raise ValueError('Invalid fixture period')
    if not 0 <= config.fee_rate < 1 or not 0 <= config.slippage_rate < 1:
        raise ValueError('Invalid execution costs')
    return config


class Strategy:
    def __init__(self, config):
        self.config = config

    def on_start(self, features):
        self.open_signal = -1

    def on_candle(self, context):
        if not context.positions:
            self.open_signal = context.index
            return StrategyDecision('open', side='long', allocation=.8, reason='fixture_open')
        if context.index >= self.open_signal + self.config.period:
            return StrategyDecision('close', side='long', position_id=context.positions[0].trade_id, reason='fixture_close')
        return HOLD

    def on_finish(self):
        return {}


create_strategy = Strategy


def prepare_backtest(config, start=0, end='latest', *, data_file=None, timeframe=None,
        optimize=None, output_dir=None, use_indicator_warmup=True, indicator_warmup_candles=None,
        research=False, trace=False):
    data_file, timeframe = market_selection(data_file or DATA_FILE, timeframe or TIMEFRAME)
    if end == 'latest':
        end = MarketDataSource(data_file, timeframe).coverage()['end_exclusive']
    market = BacktestExecution.load_market_data(start=start, end=end, warmup_candles=0,
                                               data_file=data_file, timeframe=timeframe)
    engine = BacktestExecution(first_balance=1000, leverage=1, fee_rate=config.fee_rate,
        slippage_rate=config.slippage_rate, optimize=True, verbose=False, write_trades=False,
        write_excel=False, output_dir=output_dir or 'outputs/stability_fixture/backtest',
        market=market, strategy_name='Stability verification fixture')
    engine.start_account(1000)
    return BacktestJob(BacktestRunner(engine, market, trace=trace))


@output_session
def run(tune=None, start=0, end='latest', **options):
    config = build_strategy_config(tune)
    return prepare_backtest(config, start, end, **options).run(create_strategy(config))
