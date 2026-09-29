"""Dataset and execution wiring, separate from the example's signal rules."""
from backtest_execution import BacktestExecution
from backtest_runner import BacktestJob, BacktestRunner
from market_data import MarketDataSource
from runtime_settings import market_selection
from strategy_workspace import claim_output


def prepare_ema_cross_backtest(config, start=0, end='latest', *, data_file=None,
        timeframe=None, optimize=None, output_dir='outputs/ema_cross/backtest',
        trace=False, use_indicator_warmup=True, indicator_warmup_candles=None,
        research=False, write_excel=True):
    import ema_cross_strategy as plugin
    data_file, timeframe = market_selection(data_file or plugin.DATA_FILE,
                                            timeframe or plugin.TIMEFRAME)
    if end == 'latest':
        end = MarketDataSource(data_file, timeframe).coverage()['end_exclusive']
    market = BacktestExecution.load_market_data(start=start, end=end,
        warmup_candles=(max(plugin.required_indicator_warmup(config), indicator_warmup_candles or 0)
                        if use_indicator_warmup else 0), data_file=data_file, timeframe=timeframe)
    optimizing = config.optimize if optimize is None else optimize
    if not optimizing:
        claim_output(output_dir, 'ema_cross_strategy:ema_cross_strategy', 'backtest')
    engine = BacktestExecution(first_balance=config.balance,
        leverage=config.leverage, fee_rate=config.fee_rate,
        slippage_rate=config.slippage_rate, funding_rate_per_8h=config.funding_rate_per_8h,
        maintenance_margin_rate=config.maintenance_margin_rate,
        liquidation_fee_rate=config.liquidation_fee_rate,
        optimize=optimizing, verbose=False, write_trades=not optimizing,
        write_excel=write_excel, output_dir=output_dir, market=market,
        strategy_name='ema_cross_strategy')
    engine.start_account(config.balance)
    import pandas as pd
    close = pd.Series(market['history_close_prices'])
    offset = market['warmup_offset']
    fast = close.ewm(span=config.fast_period, adjust=False,
                     min_periods=config.fast_period).mean().to_numpy()[offset:]
    slow = close.rolling(config.slow_period).mean().to_numpy()[offset:]
    fast.setflags(write=False)
    slow.setflags(write=False)
    return BacktestJob(BacktestRunner(engine, market, trace=trace),
                       features={'fast': fast, 'slow': slow})
