"""MA backtest compatibility boundary: feature preparation and report options."""
from pathlib import Path
from dataclasses import asdict
import numpy as np
from strategies.ma.strategy import (required_indicator_warmup, _get_cached_indicator,
    _side_indicators, _side_cross_events, _new_cross_state, DISPLAY_NAME, SYMBOL, TIMEFRAME, DATA_FILE, INDICATOR_MODEL_VERSION)
from strategies.ma.config import build_validated_ma_strategy_config, directional_config, ma_phase_config, MA_PERIOD_FIELDS
from strategy_workspace import claim_output
from trade_engine import TradeEngine
from backtest_execution import BacktestExecution
from backtest_runner import BacktestRunner, BacktestJob, ExecutionPolicy
from .presentation import chart_spec

def prepare_ma_backtest(
    cfg,
    start="2025-01-01",
    end="2026-02-23",
    *,
    optimize=False,
    show_chart=None,
    chart_file=None,
    verbose=None,
    write_trades=None,
    write_excel=True,
    output_dir="outputs/ma/backtest",
    use_indicator_warmup=True,
    indicator_warmup_candles=None,
    research=False,
    data_file=None,
    timeframe=None,
    trace=False,
    plot_max_candles=None,
):
    """Run the MA strategy over ``start`` (inclusive) to ``end`` (exclusive).

    ``start`` and ``end`` may be date strings (``YYYY-MM-DD``) or candle indices.
    """

    # detect optimization mode early so we can disable I/O and heavy bookkeeping
    if verbose is None:
        verbose = not optimize
    if show_chart is None:
        show_chart = not optimize
    if write_trades is None:
        write_trades = not optimize
    show_chart = bool(show_chart) and not optimize
    write_trades = bool(write_trades) and not optimize
    if show_chart and not chart_file:
        chart_file = str(Path(output_dir) / 'chart.png')
    render_chart = (show_chart or bool(chart_file)) and not optimize
    if not optimize:
        claim_output(output_dir, 'ma_strategy:ma_strategy', 'backtest')

    long_cfg = directional_config(cfg, 'long')
    short_cfg = directional_config(cfg, 'short')
    # Equal parameter values never imply shared mutable execution state.
    independent_directions = True
    cooldowns = {'long': -1, 'short': -1}
    # Load preceding candles only to seed rolling/Wilder indicators. They are
    # excluded from trading, reporting, charts, and performance statistics.
    required_warmup = required_indicator_warmup(cfg)
    indicator_warmup = (
        max(required_warmup, int(indicator_warmup_candles or 0))
        if use_indicator_warmup else 0
    )
    market = TradeEngine.load_market_data(
        start=start,
        end=end,
        warmup_candles=indicator_warmup,
        data_file=data_file or DATA_FILE,
        timeframe=timeframe or TIMEFRAME,
    )
    start = market["start"]
    end = market["end"]
    lst_month_starts = market["month_starts"]
    open_prices = market["open_prices"]
    close_prices = market["close_prices"]
    open_times = market["open_times"]
    close_times = market["close_times"]
    low_prices = market["low_prices"]
    high_prices = market["high_prices"]
    volume_prices = market["volume_prices"]
    warmup_offset = market["warmup_offset"]

    market_file = Path(market.get('data_file', data_file or DATA_FILE))
    data_stat = market_file.stat()
    # Use the revision attached to the loaded arrays, rather than assigning a
    # newly observed file timestamp to data that may have been loaded earlier.
    data_revision = market.get('data_revision', (data_stat.st_mtime_ns, data_stat.st_size))
    range_key = (str(market_file.resolve()), *data_revision, market['data_start'], market['end'], warmup_offset)

    def _cached_indicator(kind, key, builder):
        return _get_cached_indicator(kind, range_key, key, builder)

    # ---- settings ----
    balance = cfg.balance
    leverage = cfg.leverage
    safe_leverage_low = cfg.safe_leverage_low
    safe_leverage_med = cfg.safe_leverage_med
    safe_leverage_high = cfg.safe_leverage_high
    safe_leverage_balance_pct_low = cfg.safe_leverage_balance_pct_low
    safe_leverage_balance_pct_med = cfg.safe_leverage_balance_pct_med
    safe_leverage_balance_pct_high = cfg.safe_leverage_balance_pct_high
    save_money_recover_trigger_pct = cfg.save_money_recover_trigger_pct
    monthly_profit_percent_stop_trade = cfg.monthly_profit_percent_stop_trade
    monthly_loss_percent_stop_trade = cfg.monthly_loss_percent_stop_trade
    monthly_compound = cfg.monthly_compound
    monthly_profit_close_filter = cfg.monthly_profit_close_filter
    monthly_loss_close_filter = cfg.monthly_loss_close_filter
    consecutive_losses_month_stop_filter = cfg.consecutive_losses_month_stop_filter
    skip_logic = cfg.skip_logic
    max_open_trades = cfg.max_open_trades
    cooldown_until_index = -1
    consecutive_losses_stop_until_month = cfg.consecutive_losses_stop_until_month
    plot_max_candles = cfg.plot_max_candles if plot_max_candles is None else plot_max_candles
    plot_end_offset = cfg.plot_end_offset
    plot_step_candles = cfg.plot_step_candles
    plot_min_zoom_candles = cfg.plot_min_zoom_candles
    plot_max_render_candles = cfg.plot_max_render_candles
    plot_zoom_in_factor = cfg.plot_zoom_in_factor
    plot_zoom_out_factor = cfg.plot_zoom_out_factor
    plot_window_width_scale = cfg.plot_window_width_scale
    plot_window_height_scale = cfg.plot_window_height_scale
    plot_drag_preview_factor = cfg.plot_drag_preview_factor
    plot_drag_update_interval_ms = cfg.plot_drag_update_interval_ms
    plot_yscale_drag_sensitivity = cfg.plot_yscale_drag_sensitivity
    plot_post_cross_penalty_markers = cfg.plot_post_cross_penalty_markers
    fee_rate = cfg.fee_rate
    slippage_rate = cfg.slippage_rate
    funding_rate_per_8h = cfg.funding_rate_per_8h
    maintenance_margin_rate = cfg.maintenance_margin_rate
    liquidation_fee_rate = cfg.liquidation_fee_rate
    rsi_long_open_monthly_profit = cfg.rsi_long_open_monthly_profit
    rsi_long_close_monthly_profit = cfg.rsi_long_close_monthly_profit
    rsi_short_open_monthly_profit = cfg.rsi_short_open_monthly_profit
    rsi_short_close_monthly_profit = cfg.rsi_short_close_monthly_profit
    rsi_long_tp_pct = cfg.rsi_long_tp_pct
    rsi_long_sl_pct = cfg.rsi_long_sl_pct
    rsi_short_tp_pct = cfg.rsi_short_tp_pct
    rsi_short_sl_pct = cfg.rsi_short_sl_pct


    # ---- setting end ----
    multi_position_enabled = max_open_trades > 1
    TradeEngine.display(
        multi_position_enabled and verbose,
        f"ℹ️ Multi-position mode enabled (max_open_trades={max_open_trades}).",
    )


    consecutive_losses = 0
    loss_streak_until_month_stop = 0
    stop_trading_until_new_month_by_losses = False
    skip_trades_left = 0

    # ===================== SCALE VARIABLES =====================
    # SCALE ENTRY STATISTICS - LONG
    # ==========================================================

    # Triggered opportunities
    long_profit_scale_entry_attempts = 0
    long_loss_scale_entry_attempts = 0

    # Rejected by filters
    long_filtered_profit_scale_entries = 0

    # Executed entries
    long_profit_scale_entries = 0
    long_loss_scale_entries = 0


    # ==========================================================
    # SCALE ENTRY STATISTICS - SHORT
    # ==========================================================

    # Triggered opportunities
    short_profit_scale_entry_attempts = 0
    short_loss_scale_entry_attempts = 0

    # Rejected by filters
    short_filtered_profit_scale_entries = 0

    # Executed entries
    short_profit_scale_entries = 0
    short_loss_scale_entries = 0


    # ==========================================================
    # SCALE PERFORMANCE - LONG
    # ==========================================================

    scale_ma_long_total = 0
    scale_ma_long_wins = 0
    scale_ma_long_losses = 0
    scale_ma_long_total_profit = 0.0


    # ==========================================================
    # SCALE PERFORMANCE - SHORT
    # ==========================================================

    scale_ma_short_total = 0
    scale_ma_short_wins = 0
    scale_ma_short_losses = 0
    scale_ma_short_total_profit = 0.0



    # ========== RSI LONG STATS INIT ==========
    rsi_long_total = 0
    rsi_long_wins = 0
    rsi_long_losses = 0
    rsi_long_total_profit = 0.0

    # ========== RSI SHORT STATS INIT ==========
    rsi_short_total = 0
    rsi_short_wins = 0
    rsi_short_losses = 0
    rsi_short_total_profit = 0.0

    # rsi_profit_calculator


    chart_state = TradeEngine.create_chart_state(
        optimize=optimize,
        plot_penalties=plot_post_cross_penalty_markers,
        enabled=render_chart,
    )
    entry_scores = {side: np.full(len(close_prices), np.nan) for side in ('long', 'short')
                    if render_chart and getattr(cfg, side + '_enabled')}
    exit_scores = {side: np.full_like(scores, np.nan) for side, scores in entry_scores.items()}
    chart_data = chart_state["chart_data"]
    long_open_points = chart_state["long_open_points"]
    long_close_points = chart_state["long_close_points"]
    short_open_points = chart_state["short_open_points"]
    short_close_points = chart_state["short_close_points"]
    long_open_reasons = chart_state["long_open_reasons"]
    long_close_reasons = chart_state["long_close_reasons"]
    short_open_reasons = chart_state["short_open_reasons"]
    short_close_reasons = chart_state["short_close_reasons"]
    penalty_long_points = chart_state["penalty_long_points"]
    penalty_short_points = chart_state["penalty_short_points"]
    penalty_long_reasons = chart_state["penalty_long_reasons"]
    penalty_short_reasons = chart_state["penalty_short_reasons"]

    atr_ratio = None

    # ---- Cross & Exit state and parameters ----

    # variables of rsi on monthly filter
    rsi_cooldowns = {'long': dict(rsi_in_cooldown=False, rsi_last_index_stop_loss_bar=0)}
    rsi_cooldowns['short'] = dict(rsi_cooldowns['long'])

    first_balance = balance
    tactical_balance = first_balance

    first_open_time = open_times[0]
    last_close_time = close_times[-1]

    long_arrays = _side_indicators(ma_phase_config(long_cfg, 'entry'), market, _cached_indicator, indicator_warmup_candles)
    short_arrays = _side_indicators(ma_phase_config(short_cfg, 'entry'), market, _cached_indicator, indicator_warmup_candles)
    exit_arrays = {}
    exit_cross_events = {}
    for side, side_cfg, entry_arrays in (('long', long_cfg, long_arrays), ('short', short_cfg, short_arrays)):
        exit_cfg = ma_phase_config(side_cfg, 'exit')
        exit_arrays[side] = (entry_arrays if all(getattr(exit_cfg, name) == getattr(side_cfg, name)
                                               for name in MA_PERIOD_FIELDS) else
                             _side_indicators(exit_cfg, market, _cached_indicator, indicator_warmup_candles))
        exit_cross_events[side] = _cached_indicator('sharp_moves',
            (cfg.indicator_precision, exit_cfg.ema_16_period, exit_cfg.ma_50_period, exit_cfg.sharp_move_lookback_candles,
             required_indicator_warmup(exit_cfg), int(indicator_warmup_candles or 0)),
            lambda a=exit_arrays[side], c=exit_cfg: _side_cross_events(a, close_prices, c.sharp_move_lookback_candles))
    long_ema_16 = long_arrays['ema_16']
    long_ma_50 = long_arrays['ma_50']
    long_ma_100 = long_arrays['ma_100']
    long_ma_200 = long_arrays['ma_200']
    long_adx = long_arrays['adx']
    long_atr = long_arrays['atr']
    long_atr_ma = long_arrays['atr_ma']
    long_vol_avg_15_list = long_arrays['vol_avg_15_list']
    long_rsi_list = long_arrays['rsi_list']
    short_ema_16 = short_arrays['ema_16']
    short_ma_50 = short_arrays['ma_50']
    short_ma_100 = short_arrays['ma_100']
    short_ma_200 = short_arrays['ma_200']
    short_adx = short_arrays['adx']
    short_atr = short_arrays['atr']
    short_atr_ma = short_arrays['atr_ma']
    short_vol_avg_15_list = short_arrays['vol_avg_15_list']
    short_rsi_list = short_arrays['rsi_list']
    long_state = _new_cross_state()
    short_state = _new_cross_state()

    rsi_list = long_rsi_list
    long_cross_events = _cached_indicator(
        'sharp_moves',
        (cfg.indicator_precision, long_cfg.ema_16_period, long_cfg.ma_50_period, long_cfg.sharp_move_lookback_candles, required_indicator_warmup(ma_phase_config(long_cfg, 'entry')), int(indicator_warmup_candles or 0)),
        lambda: _side_cross_events(long_arrays, close_prices, long_cfg.sharp_move_lookback_candles),
    )
    short_cross_events = _cached_indicator(
        'sharp_moves',
        (cfg.indicator_precision, short_cfg.ema_16_period, short_cfg.ma_50_period, short_cfg.sharp_move_lookback_candles, required_indicator_warmup(ma_phase_config(short_cfg, 'entry')), int(indicator_warmup_candles or 0)),
        lambda: _side_cross_events(short_arrays, close_prices, short_cfg.sharp_move_lookback_candles),
    )

    # ---- MANAGE TRADES ----
    trade_engine = BacktestExecution(
        market=market, strategy_name=DISPLAY_NAME, symbol=SYMBOL,
        first_balance=first_balance,
        monthly_profit_percent_stop_trade=monthly_profit_percent_stop_trade,
        monthly_loss_percent_stop_trade=monthly_loss_percent_stop_trade,
        tactical_balance=tactical_balance,
        monthly_profit_close_filter=monthly_profit_close_filter,
        monthly_loss_close_filter=monthly_loss_close_filter,
        tactical_balance_auto_growth_filter=cfg.tactical_balance_auto_growth_filter,
        monthly_compound=monthly_compound,
        leverage=leverage,
        safe_leverage_low=safe_leverage_low,
        safe_leverage_med=safe_leverage_med,
        safe_leverage_high=safe_leverage_high,
        safe_leverage_balance_pct_low=safe_leverage_balance_pct_low,
        safe_leverage_balance_pct_med=safe_leverage_balance_pct_med,
        safe_leverage_balance_pct_high=safe_leverage_balance_pct_high,
        save_money_recover_trigger_pct=save_money_recover_trigger_pct,
        verbose=verbose,
        optimize=optimize,
        write_trades=write_trades,
        write_excel=write_excel,
        output_dir=output_dir,
        track_equity_curve=render_chart,
        fee_rate=fee_rate,
        slippage_rate=slippage_rate,
        funding_rate_per_8h=funding_rate_per_8h,
        maintenance_margin_rate=maintenance_margin_rate,
        liquidation_fee_rate=liquidation_fee_rate,
    )

    trade_engine.start_account(first_balance, cfg.save_money)
    runner = BacktestRunner(trade_engine, market, policy=ExecutionPolicy(legacy_liquidation=True), trace=trace)
    runner.chart_data = chart_data
    def finalize(runner, metadata):
        long_filtered_profit_scale_entries = metadata['long_filtered_profit_scale_entries']
        long_loss_scale_entries = metadata['long_loss_scale_entries']
        long_loss_scale_entry_attempts = metadata['long_loss_scale_entry_attempts']
        long_profit_scale_entries = metadata['long_profit_scale_entries']
        long_profit_scale_entry_attempts = metadata['long_profit_scale_entry_attempts']
        rsi_long_losses = trade_engine.group_metrics.get(('rsi', 'long'), {}).get('losses', 0)
        rsi_long_total = trade_engine.group_metrics.get(('rsi', 'long'), {}).get('total', 0)
        rsi_long_total_profit = trade_engine.group_metrics.get(('rsi', 'long'), {}).get('total_profit', 0)
        rsi_long_wins = trade_engine.group_metrics.get(('rsi', 'long'), {}).get('wins', 0)
        rsi_short_losses = trade_engine.group_metrics.get(('rsi', 'short'), {}).get('losses', 0)
        rsi_short_total = trade_engine.group_metrics.get(('rsi', 'short'), {}).get('total', 0)
        rsi_short_total_profit = trade_engine.group_metrics.get(('rsi', 'short'), {}).get('total_profit', 0)
        rsi_short_wins = trade_engine.group_metrics.get(('rsi', 'short'), {}).get('wins', 0)
        scale_ma_long_losses = trade_engine.group_metrics.get(('scale', 'long'), {}).get('losses', 0)
        scale_ma_long_total_profit = trade_engine.group_metrics.get(('scale', 'long'), {}).get('total_profit', 0)
        scale_ma_long_wins = trade_engine.group_metrics.get(('scale', 'long'), {}).get('wins', 0)
        scale_ma_short_losses = trade_engine.group_metrics.get(('scale', 'short'), {}).get('losses', 0)
        scale_ma_short_total_profit = trade_engine.group_metrics.get(('scale', 'short'), {}).get('total_profit', 0)
        scale_ma_short_wins = trade_engine.group_metrics.get(('scale', 'short'), {}).get('wins', 0)
        short_filtered_profit_scale_entries = metadata['short_filtered_profit_scale_entries']
        short_loss_scale_entries = metadata['short_loss_scale_entries']
        short_loss_scale_entry_attempts = metadata['short_loss_scale_entry_attempts']
        short_profit_scale_entries = metadata['short_profit_scale_entries']
        short_profit_scale_entry_attempts = metadata['short_profit_scale_entry_attempts']
        research_monthly_returns = []
        previous_research_equity = trade_engine.initial_equity
        for month_end_equity in runner.month_end_equity.values():
            research_monthly_returns.append(
                month_end_equity / previous_research_equity - 1.0 if previous_research_equity > 0 else 0.0,
            )
            previous_research_equity = month_end_equity
        chart_overlays = {}
        chart_empty = None
        if render_chart:
            chart_empty = np.full(len(close_prices), np.nan)
            for side, side_cfg, arrays in (('Long', long_cfg, long_arrays), ('Short', short_cfg, short_arrays)):
                if not getattr(cfg, side.lower() + '_enabled'):
                    continue
                for key, label in (('ema_16', 'EMA'), ('ma_50', 'MA'), ('ma_100', 'MA'), ('ma_200', 'MA')):
                    period = getattr(side_cfg, key + '_period')
                    role = {'ema_16': 'EMA', 'ma_50': 'MA50', 'ma_100': 'MA100', 'ma_200': 'MA200'}[key]
                    name = f'{side} {role} ({period})'
                    chart_overlays[name] = arrays[key]
                if any(getattr(ma_phase_config(side_cfg, 'exit'), name) != getattr(side_cfg, name) for name in MA_PERIOD_FIELDS):
                    for key in ('ema_16', 'ma_50', 'ma_100', 'ma_200'):
                        period = getattr(ma_phase_config(side_cfg, 'exit'), key + '_period')
                        chart_overlays[f'{side} Exit {key.upper()} ({period})'] = exit_arrays[side.lower()][key]

        result = trade_engine.finalize_backtest(
            optimize=optimize,
            strategy_parameters=asdict(cfg),
            research=bool(research),
            show_chart=render_chart,
            ending_mark_price=close_prices[-1],
            balance=trade_engine.account.balance,
            balance_without_fee=trade_engine.account.balance_without_fee,
            save_money=trade_engine.account.save_money,
            open_positions=trade_engine.positions,
            first_balance=trade_engine.initial_equity,
            first_open_time=first_open_time,
            last_close_time=last_close_time,
            total_money_static=runner.last_static,
            total_money_dynamic=runner.last_dynamic,
            total_profit_percent=trade_engine.account.total_profit_percent,
            deducting_fee_total=trade_engine.account.deducting_fee_total,
            profits_lst=trade_engine.account.profits_lst,
            count_closed_orders=trade_engine.account.count_closed_orders,
            total_wins=trade_engine.account.total_wins,
            total_wins_long=trade_engine.account.total_wins_long,
            total_wins_short=trade_engine.account.total_wins_short,
            total_losses=trade_engine.account.total_losses,
            total_long=trade_engine.account.total_long,
            total_short=trade_engine.account.total_short,
            max_drawdown=trade_engine.account.max_drawdown,
            total_liquids=trade_engine.account.total_liquids,
            long_profits=trade_engine.account.long_profits,
            short_profits=trade_engine.account.short_profits,
            long_fees=trade_engine.account.long_fees,
            short_fees=trade_engine.account.short_fees,
            long_durations_minutes=trade_engine.account.long_durations_minutes,
            short_durations_minutes=trade_engine.account.short_durations_minutes,
            long_liquidations=trade_engine.account.long_liquidations,
            short_liquidations=trade_engine.account.short_liquidations,
            lst_profit_percent_per_month=trade_engine.monthly_stop_values,
            monthly_stop_reasons=trade_engine.monthly_stop_reasons,
            monthly_profit_stop_months=sum((reason == 'profit' for reason in trade_engine.monthly_stop_reasons)) + int(trade_engine.pending_monthly_stop_reason == 'profit'),
            research_monthly_returns=research_monthly_returns,
            reporting_month_labels=list(runner.month_end_equity),
            long_profit_scale_entry_attempts=long_profit_scale_entry_attempts,
            long_loss_scale_entry_attempts=long_loss_scale_entry_attempts,
            long_filtered_profit_scale_entries=long_filtered_profit_scale_entries,
            long_profit_scale_entries=long_profit_scale_entries,
            long_loss_scale_entries=long_loss_scale_entries,
            short_profit_scale_entry_attempts=short_profit_scale_entry_attempts,
            short_loss_scale_entry_attempts=short_loss_scale_entry_attempts,
            short_filtered_profit_scale_entries=short_filtered_profit_scale_entries,
            short_profit_scale_entries=short_profit_scale_entries,
            short_loss_scale_entries=short_loss_scale_entries,
            scale_ma_long_wins=scale_ma_long_wins,
            scale_ma_long_losses=scale_ma_long_losses,
            scale_ma_long_total_profit=scale_ma_long_total_profit,
            scale_ma_short_wins=scale_ma_short_wins,
            scale_ma_short_losses=scale_ma_short_losses,
            scale_ma_short_total_profit=scale_ma_short_total_profit,
            rsi_long_total=rsi_long_total,
            rsi_long_wins=rsi_long_wins,
            rsi_long_losses=rsi_long_losses,
            rsi_long_total_profit=rsi_long_total_profit,
            rsi_short_total=rsi_short_total,
            rsi_short_wins=rsi_short_wins,
            rsi_short_losses=rsi_short_losses,
            rsi_short_total_profit=rsi_short_total_profit,
            chart_payload={
                'events': runner.strategy.events if render_chart else None,
                'chart_spec': chart_spec(cfg, (('Long', long_cfg, long_arrays), ('Short', short_cfg, short_arrays)),
                                         chart_overlays, volume_prices, entry_scores=entry_scores,
                                         exit_scores=exit_scores) if render_chart else None,
                'volume_prices': volume_prices,
                'chart_data': chart_data,
                'close_prices': close_prices,
                'close_times': close_times,
                'open_times': open_times,
                'open_prices': open_prices,
                'high_prices': high_prices,
                'low_prices': low_prices,
                'ema_16': chart_empty,
                'ma_50': chart_empty,
                'ma_100': chart_empty,
                'ma_200': chart_empty,
                'price_overlays': chart_overlays,
                'rsi_values': rsi_list,
                'long_open_points': long_open_points,
                'long_close_points': long_close_points,
                'short_open_points': short_open_points,
                'short_close_points': short_close_points,
                'penalty_long_points': penalty_long_points,
                'penalty_short_points': penalty_short_points,
                'long_open_reasons': long_open_reasons,
                'long_close_reasons': long_close_reasons,
                'short_open_reasons': short_open_reasons,
                'short_close_reasons': short_close_reasons,
                'penalty_long_reasons': penalty_long_reasons,
                'penalty_short_reasons': penalty_short_reasons,
                'plot_end_offset': plot_end_offset,
                'plot_max_candles': plot_max_candles,
                'plot_step_candles': plot_step_candles,
                'plot_min_zoom_candles': plot_min_zoom_candles,
                'plot_max_render_candles': plot_max_render_candles,
                'plot_zoom_in_factor': plot_zoom_in_factor,
                'plot_zoom_out_factor': plot_zoom_out_factor,
                'plot_window_width_scale': plot_window_width_scale,
                'plot_window_height_scale': plot_window_height_scale,
                'plot_drag_preview_factor': plot_drag_preview_factor,
                'plot_drag_update_interval_ms': plot_drag_update_interval_ms,
                'plot_yscale_drag_sensitivity': plot_yscale_drag_sensitivity,
                'chart_show': show_chart,
                'chart_save_path': chart_file,
            },
        )
        result['indicator_precision'] = cfg.indicator_precision
        result['indicator_model_version'] = (INDICATOR_MODEL_VERSION if cfg.indicator_precision == 'full'
                                             else 'ma-rounded-archive-v1')
        return result
    features = {
        'chart_data': chart_data,
        'atr_ratio': atr_ratio,
        'cfg': cfg,
        'exit_arrays': exit_arrays,
        'exit_cross_events': exit_cross_events,
        'close_prices': close_prices,
        'consecutive_losses': consecutive_losses,
        'consecutive_losses_month_stop_filter': consecutive_losses_month_stop_filter,
        'consecutive_losses_stop_until_month': consecutive_losses_stop_until_month,
        'cooldown_until_index': cooldown_until_index,
        'cooldowns': cooldowns,
        'entry_scores': entry_scores,
        'exit_scores': exit_scores,
        'high_prices': high_prices,
        'independent_directions': independent_directions,
        'long_adx': long_adx,
        'long_atr': long_atr,
        'long_atr_ma': long_atr_ma,
        'long_cfg': long_cfg,
        'long_close_points': long_close_points,
        'long_close_reasons': long_close_reasons,
        'long_cross_events': long_cross_events,
        'long_ema_16': long_ema_16,
        'long_filtered_profit_scale_entries': long_filtered_profit_scale_entries,
        'long_loss_scale_entries': long_loss_scale_entries,
        'long_loss_scale_entry_attempts': long_loss_scale_entry_attempts,
        'long_ma_100': long_ma_100,
        'long_ma_200': long_ma_200,
        'long_ma_50': long_ma_50,
        'long_open_points': long_open_points,
        'long_open_reasons': long_open_reasons,
        'long_profit_scale_entries': long_profit_scale_entries,
        'long_profit_scale_entry_attempts': long_profit_scale_entry_attempts,
        'long_rsi_list': long_rsi_list,
        'long_state': long_state,
        'long_vol_avg_15_list': long_vol_avg_15_list,
        'loss_streak_until_month_stop': loss_streak_until_month_stop,
        'low_prices': low_prices,
        'lst_month_starts': lst_month_starts,
        'monthly_loss_close_filter': monthly_loss_close_filter,
        'monthly_profit_close_filter': monthly_profit_close_filter,
        'open_prices': open_prices,
        'penalty_long_points': penalty_long_points,
        'penalty_long_reasons': penalty_long_reasons,
        'penalty_short_points': penalty_short_points,
        'penalty_short_reasons': penalty_short_reasons,
        'rsi_cooldowns': rsi_cooldowns,
        'rsi_long_close_monthly_profit': rsi_long_close_monthly_profit,
        'rsi_long_losses': rsi_long_losses,
        'rsi_long_open_monthly_profit': rsi_long_open_monthly_profit,
        'rsi_long_sl_pct': rsi_long_sl_pct,
        'rsi_long_total': rsi_long_total,
        'rsi_long_total_profit': rsi_long_total_profit,
        'rsi_long_tp_pct': rsi_long_tp_pct,
        'rsi_long_wins': rsi_long_wins,
        'rsi_short_close_monthly_profit': rsi_short_close_monthly_profit,
        'rsi_short_losses': rsi_short_losses,
        'rsi_short_open_monthly_profit': rsi_short_open_monthly_profit,
        'rsi_short_sl_pct': rsi_short_sl_pct,
        'rsi_short_total': rsi_short_total,
        'rsi_short_total_profit': rsi_short_total_profit,
        'rsi_short_tp_pct': rsi_short_tp_pct,
        'rsi_short_wins': rsi_short_wins,
        'scale_ma_long_losses': scale_ma_long_losses,
        'scale_ma_long_total': scale_ma_long_total,
        'scale_ma_long_total_profit': scale_ma_long_total_profit,
        'scale_ma_long_wins': scale_ma_long_wins,
        'scale_ma_short_losses': scale_ma_short_losses,
        'scale_ma_short_total': scale_ma_short_total,
        'scale_ma_short_total_profit': scale_ma_short_total_profit,
        'scale_ma_short_wins': scale_ma_short_wins,
        'short_adx': short_adx,
        'short_atr': short_atr,
        'short_atr_ma': short_atr_ma,
        'short_cfg': short_cfg,
        'short_close_points': short_close_points,
        'short_close_reasons': short_close_reasons,
        'short_cross_events': short_cross_events,
        'short_ema_16': short_ema_16,
        'short_filtered_profit_scale_entries': short_filtered_profit_scale_entries,
        'short_loss_scale_entries': short_loss_scale_entries,
        'short_loss_scale_entry_attempts': short_loss_scale_entry_attempts,
        'short_ma_100': short_ma_100,
        'short_ma_200': short_ma_200,
        'short_ma_50': short_ma_50,
        'short_open_points': short_open_points,
        'short_open_reasons': short_open_reasons,
        'short_profit_scale_entries': short_profit_scale_entries,
        'short_profit_scale_entry_attempts': short_profit_scale_entry_attempts,
        'short_rsi_list': short_rsi_list,
        'short_state': short_state,
        'short_vol_avg_15_list': short_vol_avg_15_list,
        'skip_logic': skip_logic,
        'skip_trades_left': skip_trades_left,
        'start': start,
        'stop_trading_until_new_month_by_losses': stop_trading_until_new_month_by_losses,
        'verbose': verbose,
        'volume_prices': volume_prices,
    }
    return BacktestJob(runner, features, finalize)


def run_ma_backtest(tune=None, start="2025-01-01", end="2026-02-23", **options):
    from strategies.ma.strategy import MAStrategy
    config = build_validated_ma_strategy_config(tune)
    options['optimize'] = bool((tune or {}).get('optimize'))
    return prepare_ma_backtest(config, start, end, **options).run(MAStrategy(config))
