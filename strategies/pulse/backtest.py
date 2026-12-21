"""Pulse dataset wiring and report adapter; all settlement lives in shared execution."""
from dataclasses import asdict
from pathlib import Path
import numpy as np
import pandas as pd
from market_data import MarketDataSource, timeframe_label
from runtime_settings import market_selection
from strategy_workspace import claim_output
from trade_engine import TradeEngine
from backtest_execution import BacktestExecution
from backtest_runner import BacktestRunner, BacktestJob, ExecutionPolicy
from strategies.pulse.config import IDENTIFIER
from strategies.pulse.diagnostics import activity_metrics, research_policy
from .presentation import chart_spec
MINUTE_NS = 60_000_000_000

def prepare_pulse_backtest(cfg,start='2025-01-01',end='latest',*,use_indicator_warmup=True,
                   indicator_warmup_candles=None,research=False,output_dir='outputs/pulse/backtest',
                   data_file=None,timeframe=None,write_excel=True,trace=False,now=None,
                   show_chart=None,chart_file=None,write_chart=True,plot_max_candles=500,verbose=None,optimize=None,
                   write_trades=True):
    import strategies.pulse.strategy as plugin
    DATA_FILE, TIMEFRAME, SYMBOL, DISPLAY_NAME = plugin.DATA_FILE, plugin.TIMEFRAME, plugin.SYMBOL, plugin.DISPLAY_NAME
    required_indicator_warmup, _prepare = plugin.required_indicator_warmup, plugin._prepare
    verbose = (True if verbose is None else bool(verbose)) and not cfg.optimize
    if show_chart is None:
        show_chart = not cfg.optimize
    selected,selected_timeframe = market_selection(data_file or DATA_FILE,timeframe or TIMEFRAME)
    source = MarketDataSource(selected,selected_timeframe)
    interval = source.interval()
    interval_ns = interval.value
    label = timeframe_label(interval)
    if cfg.signal_timeframe_minutes:
        signal_ns = cfg.signal_timeframe_minutes * MINUTE_NS
        if interval_ns < MINUTE_NS or signal_ns <= interval_ns or signal_ns % interval_ns:
            raise ValueError('Signal timeframe must be a whole multiple of execution timeframe and strictly larger (execution >= 1 minute)')
    if end == 'latest':
        end = source.coverage()['end_exclusive']
    # A recursively seeded EMA must see the same prefix for optimizer and
    # replay, regardless of candidate period or a larger optimizer warmup.
    warmup = (source.resolve_index(start) if cfg.signal_timeframe_minutes else
              max(required_indicator_warmup(cfg),int(indicator_warmup_candles or 0))) if use_indicator_warmup else 0
    market = TradeEngine.load_market_data(start,end,
        warmup_candles=warmup,
        data_file=selected,timeframe=label)
    now = pd.Timestamp.now(tz='UTC') if now is None else pd.Timestamp(now)
    now = now.tz_localize('UTC') if now.tzinfo is None else now.tz_convert('UTC')
    prices,ns,features,offset = _prepare(market,cfg,now,interval_ns)
    opens,high,low,close = [x[offset:] for x in prices]
    upper,lower,atr,ready = [x[offset:] for x in features[:4]]
    quality = {key: value[offset:] for key,value in features[4].items()}
    ns = ns[offset:]
    times = market['open_times'][:len(ns)]
    closes_at = market['close_times'][:len(ns)]
    if not cfg.optimize:
        claim_output(output_dir,IDENTIFIER,'backtest')
    engine = BacktestExecution(first_balance=cfg.balance,tactical_balance=cfg.balance,
        market=market, strategy_name=DISPLAY_NAME, symbol=SYMBOL,
        optimize=cfg.optimize,verbose=verbose,write_trades=write_trades and not cfg.optimize,write_excel=write_excel,
        output_dir=output_dir,fee_rate=cfg.fee_rate,slippage_rate=cfg.slippage_rate,
        monthly_profit_close_filter=False, monthly_loss_close_filter=False,
        funding_rate_per_8h=cfg.funding_rate_per_8h,
        maintenance_margin_rate=cfg.maintenance_margin_rate,
        liquidation_fee_rate=cfg.liquidation_fee_rate)
    engine.start_account(cfg.balance)
    account = engine.account
    render_chart = not cfg.optimize and (write_chart or show_chart or chart_file is not None)
    chart_state = engine.create_chart_state(optimize=cfg.optimize, enabled=render_chart)
    stop_line = np.full(len(ns), np.nan) if render_chart else None

    execution_market = dict(market, open_prices=opens, high_prices=high, low_prices=low,
        close_prices=close, open_times=times, close_times=closes_at, open_time_ns=ns)
    runner = BacktestRunner(engine, execution_market, policy=ExecutionPolicy(
        phased_execution=True, exit_on_data_gap=True, interval_ns=interval_ns), trace=trace)
    features = dict(opens=opens, high=high, low=low, close=close, upper=upper, lower=lower,
        atr=atr, ready=ready, quality=quality, ns=ns, times=times, closes_at=closes_at,
        market={'start': market['start']}, interval_ns=interval_ns, label=label, trace=trace,
        render_chart=render_chart, chart_state=chart_state, stop_line=stop_line,
        raw_breakouts=plugin.raw_breakouts)

    def finalize(runner, metadata):
        nonlocal chart_file
        strategy = runner.strategy
        elapsed_days = (int(ns[-1]) + interval_ns - int(ns[0])) / 86_400_000_000_000
        metadata = {**metadata, **activity_metrics(account, strategy.entry_timestamps,
            elapsed_days, metadata['diagnostics']), 'strategy_contract_version': 'pulse_generic_v1'}
        if label == '1m' and not cfg.signal_timeframe_minutes:
            metadata['research_quality_policy'] = research_policy(cfg)
        result = engine.finalize_account(account,first_balance=cfg.balance,
            open_positions=engine.positions,ending_mark_price=close[-1],
            start_time=times[0],end_time=closes_at[-1],monthly_returns=runner.monthly_returns,accrue_open_costs=True,
            monthly_profit_target_percent=cfg.monthly_profit_target_percent,
            monthly_return_months=runner.monthly_return_months,
            report_metadata={'Name':DISPLAY_NAME, **{k:v for k,v in asdict(cfg).items() if v is not None}},
            extra_metrics={'strategy_name':DISPLAY_NAME,'timeframe':label,
                'entry_execution_model':'next_open_revalidated_v2',
                'signal_timeframe':f'{cfg.signal_timeframe_minutes}m' if cfg.signal_timeframe_minutes else label,
                'signal_model':'closed_htf_breakout_ema' if cfg.signal_timeframe_minutes else 'legacy_breakout',
                'target_execution':'resting_limit_open_first_intrabar_stop_first' if cfg.signal_timeframe_minutes else 'close_confirmed_next_open',
                'data_gap_execution':'first_observed_open_with_slippage',
                'terminal_accounting':'mark_to_market_no_synthetic_exit',
                'funding_model':'fixed_charge_proxy_not_historical' if cfg.funding_rate_per_8h else 'excluded_no_historical_funding',
                **metadata})
        if trace:
            result['events'] = strategy.events
        if 'research_quality_policy' in result:
            from research_quality import frequency_quality
            result['research_quality'] = frequency_quality(result, result['research_quality_policy'])
        if engine.write_trades:
            engine.save_run_metadata(result, {k: v for k, v in asdict(cfg).items() if v is not None})
        if not cfg.optimize:
            output = Path(output_dir)
            output.mkdir(parents=True, exist_ok=True)
            if engine.write_trades:
                pd.DataFrame(result['daily_results']).to_csv(output / 'daily_report.csv', index=False)
            if render_chart:
                chart_file = Path(chart_file) if chart_file else output / 'chart.png'
                result['chart_file'] = str(chart_file)
            if render_chart:
                engine.render_strategy_chart(
                    market=dict(open_prices=opens, high_prices=high, low_prices=low, close_prices=close,
                                open_times=times, close_times=closes_at,
                                volume_prices=market['volume_prices'][:len(ns)]),
                    chart_state=chart_state, account=account, result=result,
                    price_overlays={'Upper channel': np.where(ready, upper, np.nan),
                                    'Lower channel': np.where(ready, lower, np.nan), 'Active stop': stop_line},
                    oscillator_values=np.where(ready, atr, np.nan),
                    oscillator_label=f'ATR20 SMA ({cfg.signal_timeframe_minutes}m signal)' if cfg.signal_timeframe_minutes else 'ATR20 SMA',
                    title=DISPLAY_NAME, show=show_chart, save_path=chart_file, max_candles=plot_max_candles,
                    parameters=asdict(cfg), chart_spec=chart_spec(cfg, ready, upper, lower, atr, stop_line,
                                                              quality, market['volume_prices'][:len(ns)]))
        return result

    return BacktestJob(runner, features, finalize)
