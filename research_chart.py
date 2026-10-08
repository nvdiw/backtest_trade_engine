"""Compatibility adapter; chart implementation is shared in chart_renderer."""
from chart_renderer import plain, chart_payload, render_chart, write_png

def write_research_chart(market, indicators, overlays, chart, strategy, result, parameters,
                         path, max_candles=500, show=False):
    from strategies._shared.presentation import research_chart_spec
    spec = research_chart_spec(indicators, overlays, strategy, market)
    return render_chart(market, spec, chart, strategy.events, result, parameters, path, max_candles, show)
