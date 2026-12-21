"""Shared market, execution and report wiring for 15-minute plugins."""
from dataclasses import asdict, replace
import importlib
from pathlib import Path
import pandas as pd
from backtest_execution import BacktestExecution
from backtest_runner import BacktestJob, BacktestRunner, ExecutionPolicy
from market_data import MarketDataSource
from runtime_settings import market_selection
from strategy_workspace import claim_output
from strategies._shared.features import prepare_features
from strategies._shared.directional import directional_config, SIDES


def indicator_warmup(config):
    effective = [directional_config(config, side) for side in SIDES]
    periods = [getattr(cfg, name) for cfg in effective for name in cfg.__dataclass_fields__
               if name.endswith('_period')]
    return 5 * max(periods + [getattr(cfg, 'breakout_lookback', 0) for cfg in effective]) + 1


def prepare_research_backtest(module_name, cfg, start=0, end='latest', *, data_file=None,
        timeframe=None, optimize=None, output_dir=None, trace=False, write_excel=True,
        write_chart=True, show_chart=False, chart_file=None, plot_max_candles=500,
        use_indicator_warmup=True, indicator_warmup_candles=None, research=False, verbose=False,
        write_trades=True, feature_builder=prepare_features, review_volume=False, chart_publisher=None):
    plugin = importlib.import_module(module_name)
    if optimize is not None:
        cfg = replace(cfg, optimize=bool(optimize))
    selected, selected_timeframe = market_selection(data_file or plugin.DATA_FILE, timeframe or plugin.TIMEFRAME)
    source = MarketDataSource(selected, selected_timeframe)
    if source.interval() != pd.Timedelta(minutes=15):
        raise ValueError('These strategies require 15m candles; supply a 15m CSV (no implicit resampling)')
    if end == 'latest':
        end = source.coverage()['end_exclusive']
    # Recursive EMA/Wilder seeds always see the same prefix. A larger optimizer
    # warmup cannot silently change replay signals for the same date window.
    warmup = source.resolve_index(start) if use_indicator_warmup else 0
    if review_volume:
        market = source.load(start, end, warmup_candles=warmup, review_volume=True)
    else:
        market = BacktestExecution.load_market_data(start, end, warmup_candles=warmup,
            data_file=selected, timeframe='15m')
    if not len(market['close_prices']):
        raise ValueError('No candles in the selected range')
    if market['open_time_ns'][-1] + source.interval().value > pd.Timestamp.now(tz='UTC').value:
        raise ValueError('The selected range includes an incomplete/future candle')
    indicators = feature_builder(market, cfg, source.interval().value)
    output_dir = Path(output_dir or Path('outputs') / plugin.OUTPUT_SLUG / 'backtest')
    if not cfg.optimize:
        claim_output(output_dir, plugin.IDENTIFIER, 'backtest')
    engine = BacktestExecution(first_balance=cfg.balance, tactical_balance=cfg.balance,
        leverage=cfg.leverage, market=market, strategy_name=plugin.DISPLAY_NAME,
        symbol=market.get('market_identity', {}).get('market_symbol'),
        optimize=cfg.optimize, verbose=verbose and not cfg.optimize,
        write_trades=write_trades and not cfg.optimize, write_excel=write_excel and not cfg.optimize,
        output_dir=output_dir, fee_rate=cfg.fee_rate, slippage_rate=cfg.slippage_rate,
        funding_rate_per_8h=cfg.funding_rate_per_8h,
        monthly_profit_close_filter=False, monthly_loss_close_filter=False)
    engine.start_account(cfg.balance)
    render = not cfg.optimize and (write_chart or show_chart or chart_file is not None)
    chart_state = engine.create_chart_state(optimize=cfg.optimize, enabled=render)
    runner = BacktestRunner(engine, market, policy=ExecutionPolicy(phased_execution=True,
        exit_on_data_gap=True, interval_ns=source.interval().value), trace=trace)
    features = dict(indicators=indicators, market=market, chart_state=chart_state, record=render, trace=trace)

    def finalize(runner, metadata):
        result = engine.finalize_account(engine.account, first_balance=cfg.balance,
            open_positions=engine.positions, ending_mark_price=market['close_prices'][-1],
            start_time=market['open_times'][0], end_time=market['close_times'][-1],
            monthly_returns=runner.monthly_returns, monthly_return_months=runner.monthly_return_months,
            accrue_open_costs=True, report_metadata={'Name': plugin.DISPLAY_NAME, **asdict(cfg)},
            extra_metrics={'strategy_name': plugin.DISPLAY_NAME, 'timeframe': '15m',
                'entry_execution_model': 'closed_signal_next_open',
                'target_execution': 'resting_limit_open_first_intrabar_stop_first',
                'data_gap_execution': 'first_observed_open_with_slippage',
                'terminal_accounting': 'mark_to_market_no_synthetic_exit', **metadata})
        if engine.write_trades:
            engine.save_run_metadata(result, asdict(cfg))
        if render:
            from chart_renderer import render_chart
            from strategies._shared.presentation import research_chart_spec
            overlays = {key: values for key, values in indicators.items()
                        if key.removeprefix('long_').removeprefix('short_') in ('fast_ema', 'slow_ema', 'bb_middle', 'bb_upper', 'bb_lower',
                                   'kc', 'kc_upper', 'kc_lower', 'range_upper', 'range_lower')}
            overlays.update(active_stop=runner.strategy.stop_line, profit_target=runner.strategy.target_line)
            path = Path(chart_file) if chart_file else output_dir / 'chart.png'
            spec = research_chart_spec(indicators, overlays, runner.strategy, market)
            paths = (chart_publisher or render_chart)(market, spec, chart_state, runner.strategy.events,
                result, asdict(cfg), path, plot_max_candles, show_chart)
            result.update(paths)
        return result

    return BacktestJob(runner, features, finalize)
