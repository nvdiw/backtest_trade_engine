"""Readable Pulse chart details built from frozen signal and execution data."""
from generate_reason_text import generate_entry_reason_text, generate_close_reason_text
from strategies.pulse.config import side_value


def number(value):
    try:
        import math
        return f'{float(value):,.4f}' if math.isfinite(float(value)) else 'N/A'
    except (TypeError, ValueError):
        return 'N/A'


def entry_reason(cfg, position, signal, *, balance, fill_open):
    side = position.side
    setting = lambda key: side_value(cfg, side, key)
    direction = 1 if side == 'long' else -1
    atr = signal['atr']
    boundary = signal['boundary']
    stop = position.entry_price - direction * signal['distance']
    def floor(label, value, minimum):
        return f'{label}: {number(value)} >= {number(minimum)} (passed)' if minimum else f'{label}: {number(value)} (filter disabled)'
    lines = [f'PULSE {side.upper()} ENTRY - channel breakout',
             f"Entry mode: {signal.get('entry_mode', 'breakout')}; retest wait limit: {setting('entry_retest_bars')} bars",
             f"Signal candle: {signal['signal_time']} | bar {signal['signal_bar']}",
             f"Confirmed at: {signal['confirmed_at']} (candle close boundary)",
             'Signal confirmed at candle close; filled at the next candle open.',
             'Entry revalidated at open: channel boundary, extension and enabled cost limits passed.',
             f"Executable fill distance / ATR: {number(direction * (position.entry_price-boundary)/atr)}",
             f"Required consecutive qualifying breakout closes: {setting('entry_confirmation_bars')}",
             f"Channel wick weight: {number(setting('breakout_channel_wick_weight'))} (0=close, 1=extreme)",
             f"Channel lookback: {setting('breakout_lookback_bars')} bars",
             f"Signal close: {number(signal['signal_close'])} | boundary: {number(boundary)}",
             f"Breakout distance / ATR: {number(direction * (signal['signal_close']-boundary)/atr)} "
             f"> {number(setting('breakout_buffer_atr'))}",
             f'ATR20 SMA: {number(atr)}', '', 'ENTRY FILTERS',
             f"Minimum close location: {number(setting('min_close_location'))}; minimum directional body ratio: {number(setting('min_body_ratio'))} (0 disables)",
             f"Maximum breakout distance: {number(setting('max_breakout_distance_atr'))} ATR (0 disables)",
             floor('Efficiency', signal['efficiency'], setting('min_efficiency_ratio')),
             floor('Relative volume', signal['relative_volume'], setting('min_volume_ratio')),
             floor('Entry score / 100', signal['entry_score'], setting('entry_score_min')),
             floor('ATR / estimated round-trip cost', signal['atr_cost_ratio'], setting('min_atr_cost_ratio'))]
    if cfg.signal_timeframe_minutes:
        lines += [f"Signal timeframe: {cfg.signal_timeframe_minutes}m closed candles; EMA {setting('signal_ema_period')}: {number(signal['trend'])}; previous: {number(signal['trend_previous'])}",
                  f"Wall-clock hold limit: {setting('max_hold_minutes')} minutes; fixed intrabar target {setting('take_profit_r')} R, stop checked first"]
    elif setting('trend_ma_bars'):
        lines += [f"Trend MA ({setting('trend_ma_bars')} bars): {number(signal['trend'])}; "
                  f"previous: {number(signal['trend_previous'])}; price and slope aligned with {side} (passed)"]
    else:
        lines += ['Trend MA: disabled']
    for label, value, limit in (
        ('Signal range / ATR', signal['range_atr'], setting('max_signal_range_atr')),
        ('ATR expansion', signal['atr_expansion'], setting('max_atr_expansion')),
        ('Adverse fill gap / ATR (including slippage)', direction*(position.entry_price-signal['signal_close'])/atr,
         setting('max_entry_gap_atr'))):
        lines += [f'{label}: {number(value)} <= {number(limit)} (passed)' if limit else f'{label}: {number(value)} (filter disabled)']
    lines += ['', 'RISK AND EXIT PLAN',
              f"Initial stop: {number(stop)} | stop distance: {number(signal['distance'])} "
              f"({number(setting('stop_atr_mult'))} ATR)",
              f"Risk budget: {number(setting('risk_per_trade')*100)}% | "
              f"filled stop risk: {number(position.position_size*signal['distance'])} (before costs/gaps)",
              f"Exposure cap: {number(setting('max_gross_exposure'))}x | margin allocation cap: "
              f"{number(setting('trade_amount_percent')*100)}%",
              (f"Maximum hold: {setting('max_hold_minutes')} minutes" if setting('max_hold_minutes') else f"Maximum hold: {setting('max_hold_bars')} bars"),
              (f"Fixed intrabar profit target: {number(setting('take_profit_r'))} R; stop-first collision handling" if cfg.signal_timeframe_minutes
               else f"Close-confirmed profit target: {number(setting('take_profit_r'))} R (0 disables)"),
              f"Profit protection: activate at {number(setting('profit_protect_activation_r'))} R; exit after {number(setting('profit_giveback_r'))} R giveback (0 giveback disables)",
              f"Trailing: {number(setting('trailing_stop_atr_mult'))} ATR; activate at {number(setting('trailing_activation_r'))} R (0 ATR disables)",
              f"Breakeven activation: {number(setting('breakeven_activation_r'))} R (0 disables)",
              f"Failed breakout window: {setting('failed_breakout_bars')} bars (0 disables)",
              f"Stagnation: {setting('stagnation_exit_bars')} bars; minimum progress {number(setting('stagnation_min_progress_r'))} R (0 bars disables)", '']
    execution = position.to_dict()
    execution.update(position_value=position.position_size*position.entry_price, balance=balance)
    return '\n'.join(lines) + generate_entry_reason_text(position.trade_id, execution)


EXIT_DESCRIPTIONS = {
    'fixed_target_exit': 'Fixed target touched on an execution candle; stop wins if both barriers touch. Favorable gaps capped at target; modeled costs apply.',
    'trend_reversal_exit': 'Consecutive closes lost the configured trend MA; exit at next open.',
    'daily_loss_exit': 'Daily marked-to-market loss budget crossed; exit at next open and pause entries until next UTC day.',
    'daily_target_exit': 'Daily target touched at a close; optional target lock exits at next open and pauses entries. Final return can differ.',
    'take_profit_exit': 'Profit target confirmed at the prior close; exit at next open, subject to gaps and costs.',
    'profit_giveback_exit': 'Close-price profit retraced after protection activation; exit at next open.',
    'stop_exit': 'Initial protective stop reached; gaps can fill beyond the stop.',
    'trailing_stop_exit': 'ATR trailing stop reached; the stop was set using an earlier closed candle.',
    'breakeven_stop_exit': 'Cost-adjusted breakeven stop reached; gaps and funding can still cause a loss.',
    'time_exit': 'Maximum holding period reached at the prior close; exit at next open.',
    'failed_breakout_exit': 'Price returned inside the entry channel within the failure window; exit at next open.',
    'stagnation_exit': 'Holding threshold reached without the required favorable close-price progress; exit at next open.',
    'data_gap_exit': 'Missing candles detected; close using the conservative gap reference.',
    'liquidation_exit': 'Liquidation threshold reached; liquidation takes precedence over other exits.',
}


def exit_reason(position, result, reason, *, stop, initial_risk, reference=None, context=None):
    context = context or {}
    lines = [f'PULSE {position.side.upper()} EXIT - {reason}', EXIT_DESCRIPTIONS.get(reason, reason),
             f'Entry price: {number(position.entry_price)} | entry time: {position.open_time_value}',
             f'Active stop: {number(stop)} | execution reference: {number(reference)}',
             f'Initial risk per unit (1R): {number(initial_risk)}']
    direction = 1 if position.side == 'long' else -1
    if initial_risk > 0:
        lines += [f"Realized price move: {number(direction*(result['close_price']-position.entry_price)/initial_risk)} R (before costs)"]
    if context:
        lines += ['', 'DECISION AT PRIOR CLOSE']
        lines += [f'{key.replace("_", " ").title()}: {value}' for key, value in context.items()]
    execution = {**position.to_dict(), **result}
    return '\n'.join(lines) + '\n\n' + generate_close_reason_text(position.trade_id, execution)
