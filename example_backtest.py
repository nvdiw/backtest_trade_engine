"""Dataset and execution wiring, separate from the example's signal rules."""
from backtest_execution import BacktestExecution
from backtest_runner import BacktestJob, BacktestRunner
from market_data import MarketDataSource
from runtime_settings import market_selection
from strategy_workspace import claim_output


def prepare_example_backtest(config, start=0, end='latest', *, data_file=None,
        timeframe=None, optimize=None, output_dir='outputs/example/backtest',
        trace=False, use_indicator_warmup=True, indicator_warmup_candles=None,
        research=False):
    import example_strategy as plugin
    data_file, timeframe = market_selection(data_file or plugin.DATA_FILE,
                                            timeframe or plugin.TIMEFRAME)
    if end == 'latest':
        end = MarketDataSource(data_file, timeframe).coverage()['end_exclusive']
    market = BacktestExecution.load_market_data(start=start, end=end,
        warmup_candles=0, data_file=data_file, timeframe=timeframe)
    optimizing = config.optimize if optimize is None else optimize
    if not optimizing:
        claim_output(output_dir, 'example_strategy:example_strategy', 'backtest')
    engine = BacktestExecution(first_balance=config.balance,
        leverage=config.leverage, fee_rate=config.fee_rate,
        slippage_rate=config.slippage_rate, funding_rate_per_8h=config.funding_rate_per_8h,
        maintenance_margin_rate=config.maintenance_margin_rate,
        liquidation_fee_rate=config.liquidation_fee_rate,
        optimize=optimizing, verbose=False, write_trades=not optimizing,
        write_excel=False, output_dir=output_dir, market=market,
        strategy_name='example_strategy')
    engine.start_account(config.balance)
    return BacktestJob(BacktestRunner(engine, market, trace=trace))
