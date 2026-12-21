"""Offline chart bundle: PNG overview, complete JSON, interactive HTML.

No CDN, browser service, or optional dependency is required. The interactive
view keeps every candle, indicator and execution event, including multiple
fills on one candle; drawing windows never discard the underlying evidence.
"""
from chart_contract import ChartSpec, ChartPanel, chart_events
import pandas as pd
import matplotlib.pyplot as plt
import html
import base64
import gzip
import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg


def price_overlay_style(name, index):
    """Keep direction recognizable even when periods or enabled lines change."""
    label = str(name).lower()
    if label.startswith('long '):
        palette, style = ('#35d3ae', '#50b8f5', '#a1e786', '#b9a6ff'), '-'
    elif label.startswith('short '):
        palette, style = ('#ffac55', '#ff6e88', '#e1b858', '#f59fe2'), '--'
    else:
        palette, style = ('#50b8f5', '#ffac55', '#35d3ae', '#b9a6ff'), '-'
    # The MA slot, rather than its value or list position, owns the color.
    slot = (next((i for i, role in enumerate(('EMA', 'MA50', 'MA100', 'MA200'))
                  if role in str(name).split()), index)
            if label.startswith(('long ', 'short ')) else index)
    return {'color': palette[slot % len(palette)], 'linestyle': style, 'width': 1.0}


def nearest_marker_in_pixels(transform, hover_points, mouse_x, mouse_y, max_distance=18.0):
    """Return the closest marker inside a screen-space hover radius."""
    nearest_point = None
    nearest_dist2 = None
    max_dist2 = float(max_distance) ** 2
    for point in hover_points:
        marker_x, marker_y = transform((point["x"], point["y"]))
        dx = float(mouse_x) - float(marker_x)
        dy = float(mouse_y) - float(marker_y)
        dist2 = dx * dx + dy * dy
        if dist2 <= max_dist2 and (nearest_dist2 is None or dist2 < nearest_dist2):
            nearest_point = point
            nearest_dist2 = dist2
    return nearest_point


def plain(value):
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [plain(v) for v in value]
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def chart_payload(market, spec, chart, events, result, parameters):
    count = len(market['close_prices'])
    equity = chart.get('chart_data')
    if equity is None or len(equity) != count:
        raise ValueError('Chart equity must contain every candle')
    panels = [ChartPanel('Price', spec.overlays), ChartPanel('Capital / equity', {
        'capital': [r[1] for r in equity], 'equity': [r[2] for r in equity]})]
    panels.extend(spec.panels)
    indicators = {}
    for panel in spec.panels:
        indicators.update(panel.series)
    panel_payloads = []
    for panel in panels:
        for name, values in panel.series.items():
            if len(values) != count:
                raise ValueError(f'Chart series {name!r} must match candle count')
        if panel.limits is not None and panel.limits[0] >= panel.limits[1]:
            raise ValueError(f'Invalid chart limits for {panel.title}')
        panel_payload = {'title': panel.title, 'series': panel.series, 'limits': panel.limits}
        if panel.series_styles:
            for name, style in panel.series_styles.items():
                if name not in panel.series or style not in ('points', 'dashed'):
                    raise ValueError(f'Invalid chart style for {name!r} in {panel.title}')
            panel_payload['series_styles'] = panel.series_styles
        if panel.description:
            panel_payload['description'] = panel.description
        if panel.trade_scores:
            panel_payload['trade_scores'] = True
        panel_payloads.append(panel_payload)
    signals = {'long': np.zeros(count), 'short': np.zeros(count), **spec.signals}
    for event in events:
        if event.get('kind') == 'open' and event['side'] not in spec.signals:
            signal_bar = event.get('signal_bar', event['bar'] - 1)
            if signal_bar is not None and 0 <= signal_bar < count:
                signals[event['side']][signal_bar] = 1
    if any(len(values) != count for values in signals.values()):
        raise ValueError('Chart signals must match candle count')
    if any(not 0 <= event['bar'] < count for event in events):
        raise ValueError('Chart event is outside the candle window')
    payload = dict(title=result.get('strategy_name', 'Strategy'), timeframe=result.get('timeframe', ''),
        symbol=result.get('symbol', ''), times=market['open_times'], close_times=market['close_times'],
        candles={key: market[key + '_prices'] for key in ('open', 'high', 'low', 'close', 'volume') if key + '_prices' in market},
        indicators=indicators, overlays=spec.overlays, equity=equity, events=chart_events(events),
        signals=signals, parameters=parameters, summary=result,
        panels=panel_payloads,
        execution_notes=spec.notes or 'Closed-candle signals; next-open fills. All times are UTC.')
    if getattr(spec, 'decision_report', False):
        payload['decision_report'] = True
    if spec.signal_reviews or spec.comparison:
        payload.update(signal_reviews=spec.signal_reviews, comparison=spec.comparison)
    return plain(payload)


def render_chart(market, spec, chart, events, result, parameters, path,
                 max_candles=500, show=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = chart_payload(market, spec, chart, events, result, parameters)
    count = len(payload['times'])
    window = min(count, max(1, int(max_candles))) if max_candles > 0 else count
    write_png(payload, path, window)
    data_path, html_path = path.with_suffix('.data.json'), path.with_suffix('.html')
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    data_path.write_text(raw, encoding='utf-8')
    write_html(payload, html_path, window)
    if show:
        import webbrowser
        webbrowser.open(html_path.resolve().as_uri())
    return dict(chart_file=str(path), chart_html_file=str(html_path), chart_data_file=str(data_path))


def write_html(payload, path, window=500):
    """Publish an offline view of existing evidence, without recalculating trades."""
    if 'panels' not in payload and 'equity' in payload:
        # Older research bundles predate ChartSpec. Upgrade only their view.
        panels = [dict(title='Price', series=payload.get('overlays', {}), limits=None),
                  dict(title='Capital / equity', series={
                      'capital': [row[1] for row in payload['equity']],
                      'equity': [row[2] for row in payload['equity']]}, limits=None)]
        for name, values in payload.get('indicators', {}).items():
            if name not in payload.get('overlays', {}):
                panels.append(dict(title=name.replace('_', ' ').upper(), series={name: values},
                                   limits=[0, 100] if name in ('rsi', 'adx') else None))
        if 'volume' in payload.get('candles', {}) and 'volume' not in payload.get('indicators', {}):
            panels.append(dict(title='Volume', series={'volume': payload['candles']['volume']}, limits=None))
        payload = dict(payload, panels=panels)
    if 'events' in payload:
        payload = dict(payload, events=chart_events(payload['events']))
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    encoding = 'json'
    if len(raw) > 1_000_000:
        packed = compact_view(payload)
        raw = base64.b64encode(gzip.compress(json.dumps(packed, ensure_ascii=False,
            allow_nan=False, separators=(',', ':')).encode('utf-8'), compresslevel=6, mtime=0)).decode('ascii')
        encoding = 'gzip-base64'
    tokens = {
        '__DATA__': raw.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026'),
        '__TITLE__': html.escape(payload['title']),
        '__WINDOW__': str(min(max(1, int(window)), 4000)),
        '__ENCODING__': encoding,
        '__DECISION_STYLE__': '',
        '__DECISION_SCRIPT__': '',
        '__MAGNAL_MARK__': '',
    }
    if payload.get('decision_report'):
        tokens.update(
            __DECISION_STYLE__=(UI_DIRECTORY / 'trade_review.css').read_text(encoding='utf-8'),
            __DECISION_SCRIPT__=(UI_DIRECTORY / 'trade_review.js').read_text(encoding='utf-8'),
            __MAGNAL_MARK__=base64.b64encode(
                (UI_DIRECTORY.parent / 'candle_ui/brand/magnal-mark.webp').read_bytes()).decode('ascii'),
        )
    # Replace template tokens once; tokens in user-provided labels remain data.
    document = re.sub('|'.join(tokens), lambda match: tokens[match.group()], HTML)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding='utf-8')


def compact_view(payload):
    """Share equal long series inside the HTML; preserve the full JSON contract.

    The browser restores aliases to the same arrays before the workspace starts.
    Values are never rounded, sampled or removed.
    """
    arrays, links = {}, []
    source, table = payload, None
    def same_scalar(a, b):
        return type(a) is type(b) and a == b and (not isinstance(a, float) or a != 0
                                                 or math.copysign(1, a) == math.copysign(1, b))
    rows = payload.get('equity') or []
    panels = payload.get('panels', [])
    financial = panels[1].get('series', {}) if len(panels) > 1 else {}
    capital, equity = financial.get('capital', []), financial.get('equity', [])
    if len(rows) >= 128 and len(rows) == len(capital) == len(equity) and all(
            len(row) == 3 and type(row[0]) is int and row[0] == i
            and same_scalar(row[1], capital[i]) and same_scalar(row[2], equity[i])
            for i, row in enumerate(rows)):
        source = dict(payload, equity=None)
        table = dict(count=len(rows), capital=['panels', 1, 'series', 'capital'],
                     equity=['panels', 1, 'series', 'equity'])
    def visit(value, path):
        if isinstance(value, dict):
            return {key: visit(item, path + [key]) for key, item in value.items()}
        if isinstance(value, list):
            if len(value) >= 128 and all(item is None or isinstance(item, (str, int, float, bool)) for item in value):
                signature = (len(value), hash(tuple(value)))
                for original, source in arrays.get(signature, []):
                    if value == original and all(same_scalar(a, b) for a, b in zip(value, original)):
                        links.append([path, source]); return None
                arrays.setdefault(signature, []).append((value, path))
                return value
            return [visit(item, path + [i]) for i, item in enumerate(value)]
        return value
    packed = dict(format='chart-workspace-v1', data=visit(source, []), links=links)
    if table is not None:
        packed['equity_table'] = table
    return packed


def marker_events(market, chart):
    events = []
    for side in ('long', 'short'):
        for action in ('open', 'close'):
            prefix = side + '_' + action
            for bar, price in chart.get(prefix + '_points') or ():
                events.append(dict(kind=action, side=side, bar=int(bar), price=float(price),
                    execution_time=str(market['open_times'][bar]),
                    reason=action, result={}, tooltip=(chart.get(prefix + '_reasons') or {}).get(bar, '')))
    for side in ('long', 'short'):
        prefix = 'penalty_' + side
        for bar, price in chart.get(prefix + '_points') or ():
            events.append(dict(kind='penalty', side=side, bar=int(bar), price=float(price),
                execution_time=str(market['close_times'][bar]), reason='penalty', result={},
                tooltip=(chart.get(prefix + '_reasons') or {}).get(bar, '')))
    return sorted(events, key=lambda event: (event['bar'], event['kind'] != 'open'))


def journal_events(market, rows, fallback=()):
    """Use settled journal fills rather than guessing times from candle opens.

    Compatibility markers keep strategy tooltips and still-open entries. Closed
    fills gain trade IDs, actual timestamps/prices, fees and realized P/L. More
    than one trade on a candle remains more than one event.
    """
    if not rows:
        return list(fallback)
    indices = {str(time): i for i, time in enumerate(market['open_times'])}
    for i, time in enumerate(market['close_times']):
        indices.setdefault(str(time), i)
    normalized = None

    def bar_for(time):
        nonlocal normalized
        if str(time) in indices:
            return indices[str(time)]
        # Only external/mixed-format journals need UTC normalization. Native
        # fills use the exact clock labels, without parsing the whole history.
        if normalized is None:
            normalized = {}
            for key in ('open_times', 'close_times'):
                stamps = pd.to_datetime(market[key], format='mixed', utc=True, errors='coerce')
                for i, stamp in enumerate(stamps):
                    if not pd.isna(stamp):
                        normalized.setdefault(stamp.value, i)
        try:
            stamp = pd.Timestamp(time)
            stamp = stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')
            return normalized.get(stamp.value)
        except (TypeError, ValueError):
            return None

    tips = {(e['kind'], e['side'], e['bar']): e.get('tooltip', '') for e in fallback}
    covered, events = set(), []
    for row in rows:
        side = str(row.get('side') or row.get('type', '')).lower().split('_')[0]
        if side not in ('long', 'short'):
            continue
        for kind, time_key, price_key in [('open', 'open_time', 'entry_price'), ('close', 'close_time', 'close_price')]:
            bar = bar_for(row.get(time_key))
            price = row.get(price_key)
            if bar is None or price is None:
                continue
            key = kind, side, bar
            details = ({k: row.get(k) for k in ('trade_id', 'amount', 'leverage', 'trade_amount_percent', 'entry_price')}
                       if kind == 'open' else dict(row))
            if kind == 'close':
                details.update(total_fee=row.get('fee_paid'), close_time_value=row.get('close_time'))
            events.append(dict(kind=kind, side=side, bar=bar, price=float(price),
                trade_id=row.get('trade_id'), execution_time=str(row[time_key]),
                reason='entry' if kind=='open' else row.get('reason') or 'close',
                result=details, tooltip=tips.get(key, '')))
            covered.add(key)
    events.extend(e for e in fallback if (e['kind'], e['side'], e['bar']) not in covered)
    return sorted(events, key=lambda event: (event['bar'], event['kind'] != 'open'))


def render_backtest_chart(**options):
    """Compatibility adapter for existing engine and third-party chart callers."""
    market = {key: options[key] for key in ('open_prices', 'high_prices', 'low_prices',
                                          'close_prices', 'open_times', 'close_times')}
    if 'volume_prices' in options:
        market['volume_prices'] = options['volume_prices']
    spec = options.get('chart_spec')
    if spec is None:
        overlays = dict(options.get('price_overlays') or {})
        for name in ('ema_16', 'ma_50', 'ma_100', 'ma_200'):
            values = options.get(name)
            if values is not None and np.isfinite(np.asarray(values, dtype=float)).any():
                overlays[name] = values
        panels = []
        values = options.get('rsi_values')
        if values is not None and np.isfinite(np.asarray(values, dtype=float)).any():
            label = options.get('oscillator_label', 'RSI')
            panels.append(ChartPanel(label, {label: values}, (0, 100) if label == 'RSI' else None))
        spec = ChartSpec(overlays, tuple(panels))
    summary = dict(options.get('result') or {})
    defaults = dict(strategy_name=options.get('chart_title') or 'Strategy',
        closed_trades=options.get('count_closed_orders', 0), total_profit_percent=options.get('t_profit_percent', 0),
        maximum_drawdown=options.get('max_drawdown', 0), final_balance=options.get('balance', 0))
    for key, value in defaults.items():
        summary.setdefault(key, value)
    state = {key: value for key, value in options.items() if key.endswith(('_points', '_reasons')) or key == 'chart_data'}
    path = options.get('chart_save_path') or 'chart.png'
    events = options.get('events')
    if events is None:
        events = journal_events(market, options.get('trade_rows'), marker_events(market, state))
    return render_chart(market, spec, state, events,
                        summary, options.get('parameters') or {}, path,
                        options.get('plot_max_candles', 500), options.get('chart_show', False))


def write_png(data, path, window):
    figure = Figure(figsize=(19, 13), facecolor='#0b1220')
    FigureCanvasAgg(figure)
    groups = [(p['title'], p['series']) for p in data['panels']]
    heights = [4, 1.3] + [1.65 if panel.get('trade_scores') else 1 for panel in data['panels'][2:]]
    axes = figure.subplots(len(groups), 1, sharex=True, gridspec_kw={'height_ratios': heights})
    start, end = max(0, len(data['times']) - window), len(data['times'])
    x = np.arange(start, end)
    colors = ['#59c9ff', '#ffb958', '#b6a5ff', '#58d4a1', '#ff7591', '#d0d870', '#e99aff']
    score_colors = {'long_entry_score': '#58d4a1', 'short_entry_score': '#ff7591',
                    'long_exit_score': '#59c9ff', 'short_exit_score': '#ffb958',
                    'entry_score': '#a2b3c9', 'exit_score': '#b6a5ff'}
    fills = [event for event in data['events'] if start <= event['bar'] < end]
    for panel, (label, series), definition in zip(axes, groups, data['panels']):
        panel.set_facecolor('#111c2e')
        panel.tick_params(colors='#bccbdd', labelsize=8)
        panel.set_ylabel(label, color='#bccbdd', fontsize=9)
        panel.grid(alpha=.15)
        for index, (name, values) in enumerate(series.items()):
            y = np.array([np.nan if v is None else v for v in values[start:end]])
            series_label, color = name.replace('_', ' '), colors[index % len(colors)]
            if definition.get('trade_scores'):
                color = score_colors.get(name.removesuffix('_threshold'), color)
            style = definition.get('series_styles', {}).get(name)
            if style == 'points':
                panel.scatter(x, y, label=series_label, color=color, s=9, linewidths=0, zorder=3)
            else:
                panel.plot(x, y, label=series_label, color=color, lw=.85, linestyle='--' if style == 'dashed' else '-')
        if definition.get('trade_scores'):
            for kind, marker in (('open', '^'), ('close', 'x')):
                for side, color in (('long', '#58d4a1'), ('short', '#ff7591')):
                    points = [(event['bar'], event['decision']['score'])
                              for event in fills if event['kind'] == kind and event['side'] == side
                              and (event.get('decision') or {}).get('score') is not None]
                    if points:
                        bars, scores = zip(*points)
                        panel.scatter(bars, scores, marker=marker, color=color, s=36, zorder=5)
        if definition['limits'] is not None:
            panel.set_ylim(*definition['limits'])
        if series:
            panel.legend(loc='upper left', fontsize=7, ncol=4, facecolor='#111c2e', labelcolor='#e3eaf4')
    price = axes[0]
    for i in x:
        o, h, l, c = (data['candles'][key][i] for key in ('open', 'high', 'low', 'close'))
        color = '#58d4a1' if c >= o else '#ff7591'
        price.vlines(i, l, h, color=color, lw=.65)
        price.vlines(i, o, c, color=color, lw=2.3 if window < 300 else .8)
    for event in fills:
        color = '#58d4a1' if event['side'] == 'long' else '#ff7591'
        price.scatter(event['bar'], event['price'], marker='^' if event['kind'] == 'open' else 'x',
                      color=color, s=42, zorder=10)
    ticks = np.linspace(start, max(start, end - 1), min(7, window)).astype(int)
    labels = pd.to_datetime([data['times'][i] for i in ticks], utc=True).strftime('%Y-%m-%d %H:%M')
    axes[-1].set_xticks(ticks, labels, rotation=12, fontsize=8)
    axes[-1].set_xlabel('Candle open time (UTC)', color='#bccbdd')
    result = data['summary']
    figure.suptitle(f"{data['title']} | {data['symbol']} | {data['timeframe']}\n"
        f"Trades: {result['closed_trades']} | Net: {result['total_profit_percent']:.2f}% | "
        f"Max drawdown: {result['maximum_drawdown']:.2f}%", color='#e3eaf4', fontsize=14)
    settings = list(data['parameters'].items())
    config = '\n'.join(f'{key}: {value}' for key, value in settings[:32])
    if len(settings) > 32:
        config += f'\n\n{len(settings) - 32} more settings in HTML / JSON'
    figure.text(.805, .90, 'RUN PARAMETERS\n\n' + config + '\n\nOpen: triangle; close: cross\n'
        'HTML: full candle / trade details\nJSON: complete chart evidence\nUTC; next-open execution',
        color='#bccbdd', fontsize=8.5, va='top', family='monospace')
    figure.subplots_adjust(left=.065, right=.78, top=.90, bottom=.07, hspace=.08)
    figure.savefig(path, dpi=120, facecolor=figure.get_facecolor())
    figure.clear()


UI_DIRECTORY = Path(__file__).with_name("chart_ui")
HTML = (UI_DIRECTORY / "view.html").read_text(encoding="utf-8")
for placeholder, filename in (("__STYLE__", "view.css"), ("__DESIGN__", "design.css"), ("__MODEL__", "model.js"), ("__SCRIPT__", "view.js"), ("__CODEC__", "codec.js"), ("__LOADER__", "loader.js")):
    HTML = HTML.replace(placeholder, (UI_DIRECTORY / filename).read_text(encoding="utf-8"))
HTML = HTML.replace("__FONT_BASE64__", base64.b64encode((UI_DIRECTORY / "fonts/Vazirmatn-VF.woff2").read_bytes()).decode("ascii"))
HTML = HTML.replace("__FONT_LICENSE__", html.escape((UI_DIRECTORY / "fonts/OFL.txt").read_text(encoding="utf-8")))
