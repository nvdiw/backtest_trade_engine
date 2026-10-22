"""Chart requests for the optional ATR strategy helpers."""
from chart_contract import ChartPanel, ChartSpec


def research_chart_spec(indicators, overlays, strategy, market):
    panels = []
    oscillators = {key: values for key, values in indicators.items()
                   if key.removeprefix('long_').removeprefix('short_') in ('rsi', 'adx')}
    if oscillators:
        panels.append(ChartPanel(' / '.join(key.upper() for key in oscillators), oscillators, (0, 100)))
    panels.extend((ChartPanel('ATR', {key: values for key, values in indicators.items()
                                    if key.removeprefix('long_').removeprefix('short_') == 'atr'}),
                   ChartPanel('Volume', {'volume': market['volume_prices']})))
    for key, label, limits in (('squeeze', 'Squeeze', (0, 1)),
                               ('squeeze_bars', 'Squeeze duration', None),
                               ('volume_ratio', 'Relative volume', None)):
        if key in indicators:
            panels.append(ChartPanel(label, {name: values for name, values in indicators.items()
                if name.removeprefix('long_').removeprefix('short_') == key}, limits))
    spec = ChartSpec(overlays, tuple(panels),
        {'long': strategy.signal_long, 'short': strategy.signal_short},
        'Closed-candle signals; next-open fills. Intrabar stops/targets use stop-first '
        'collision handling; adverse gaps and costs apply. Trailing updates apply to the next candle. '
        'Open terminal positions are marked to market. All times are UTC.')
    # Presentation-only extension: the plugin owns indicator names and panels.
    # No strategy identifiers or financial decisions belong in this helper.
    customize = getattr(strategy, 'customize_chart_spec', None)
    return customize(spec) if callable(customize) else spec
