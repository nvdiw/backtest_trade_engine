"""MA supplies side-specific series; rendering has no MA-specific branches."""
from chart_contract import ChartSpec, ChartPanel, execution_details


def chart_spec(config, directions, overlays, volume):
    series = {key: {} for key in ('RSI', 'ADX', 'ATR', 'Volume average')}
    for side, cfg, arrays in directions:
        if not getattr(config, side.lower() + '_enabled'):
            continue
        for panel, key, period in (('RSI', 'rsi_list', cfg.period_rsi),
                                   ('ADX', 'adx', cfg.period_adx),
                                   ('ATR', 'atr', cfg.period_atr),
                                   ('ATR', 'atr_ma', cfg.period_atr_ma),
                                   ('Volume average', 'vol_avg_15_list', cfg.period_vol_avg)):
            series[panel][f'{side} {key} ({period})'] = arrays[key]
    panels = [ChartPanel(name, values, (0, 100) if name in ('RSI', 'ADX') else None)
              for name, values in series.items() if values]
    panels.append(ChartPanel('Volume', {'volume': volume}))
    return ChartSpec(overlays, tuple(panels), notes='MA closed-candle decisions; next-open fills. '
        'Historical MA rounding and liquidation policy are preserved. All times are UTC.')


def observe_executions(on_candle, protective_exit, prepared, events):
    """Observe immutable fill receipts; preserve the signal generator unchanged."""
    def capture(action, receipt, bar, reason):
        if receipt.result is None or receipt.position is None:
            return None
        position, result = receipt.position, execution_details(receipt.result)
        opened = action in ('open', 'scale')
        event = dict(kind='open' if opened else 'close', side=position.side, bar=bar,
            price=position.entry_price if opened else result['close_price'], reason=reason,
            execution_time=position.open_time_value if opened else result['close_time_value'],
            trade_id=position.trade_id, position=position.to_dict(), result=result,
            signal_bar=bar - 1 if opened else None, tooltip='')
        events.append(event)
        return event

    def describe(event):
        if event is not None:
            prefix = event['side'] + '_' + event['kind']
            event['tooltip'] = (prepared.get(prefix + '_reasons') or {}).get(event['bar'], '')

    def observed(context):
        stream = on_candle(context)
        receipt, event = None, None
        while True:
            try:
                decision = stream.send(receipt)
            except StopIteration:
                describe(event)
                return
            describe(event)
            receipt = yield decision
            event = capture(decision.action, receipt, context.index + 1, decision.reason) if decision.action in ('open', 'scale', 'close') else None

    def protected(context, receipt):
        protective_exit(context, receipt)
        event = capture('close', receipt, context.index, 'liquidation_exit')
        describe(event)

    return observed, protected
