"""Publish two linked views of the standard chart from identical backtest inputs."""
from dataclasses import replace
import os
from pathlib import Path
from urllib.parse import quote

import numpy as np

from chart_renderer import render_chart
from strategy_output import atomic_csv
from strategies.pressure.features import taker_volume_features
from strategies.pressure.strategy import COUNTERTREND_FIELDS, OUTPUT_SLUG, create_strategy, prepare_backtest

SIGNAL_COLUMNS = (
    'bar', 'range_start', 'range_end', 'candle_time', 'signal_time', 'side', 'close', 'range_high', 'range_low',
    'prior_normalized_atr', 'compression_threshold', 'compression_streak', 'compression_confirm_bars',
    'taker_buy_share', 'volume_limit', 'status', 'filter_reason',
    'score', 'required_score', 'compression_points', 'breakout_points', 'volume_points',
    'previous_atr', 'box_width_atr', 'max_box_width_atr', 'box_efficiency', 'max_box_efficiency',
    'breakout_atr', 'min_breakout_atr', 'breakout_close_location', 'min_breakout_close_location', 'breakout_level',
    'trend_ema_bars', 'trend_ema',
    'regime_bars', 'regime_efficiency', 'regime_failure_rate', 'regime_min_efficiency', 'regime_max_failure_rate',
    'retest_lower', 'retest_upper', 'min_retest_reclaim_atr', 'retest_deadline_bar', 'retest_bar', 'retest_time', 'retest_price',
    'retest_retention_ratio', 'retest_retention_min', 'retest_retention_time', 'retest_retention_bar',
    *COUNTERTREND_FIELDS,
    'weighted_entry_score', 'weighted_entry_threshold', 'weighted_entry_score_time', 'weighted_entry_score_bar',
    'breakout_relative_volume', 'weighted_entry_points',
    'follow_through_deadline_bar', 'follow_through_level', 'follow_through_bar', 'follow_through_time', 'follow_through_close',
    'refinement_max_atr_percent', 'refinement_eligible',
    'resistance_check_bar', 'resistance_check_time', 'resistance_entry_price', 'resistance_level',
    'resistance_pivot_time', 'resistance_room_r', 'resistance_min_room_r', 'resistance_action',
    'resistance_outcome', 'resistance_wait_deadline_bar', 'resistance_resolution_bar',
    'resistance_confirmation_bar', 'resistance_confirmation_time', 'resistance_confirmation_price',
    'resistance_followup_level', 'resistance_followup_room_r',
    'retest_extreme', 'planned_stop', 'measured_target', 'initial_target', 'initial_risk', 'target_r',
    'execution_reason', 'trade_id', 'fill_time', 'fill_bar', 'fill_price',
)


def chart_paths(path):
    return dict(chart_file=str(path), chart_data_file=str(path.with_suffix('.data.json')),
                chart_html_file=str(path.with_suffix('.html')))


def trial_metrics(result):
    count = result['closed_trades']
    return dict(closed_trades=count, net_profit=result['total_profit'],
                maximum_drawdown=result['maximum_drawdown'],
                average_trade=result['realized_profit'] / count if count else None)


def include_box_context(market, spec, chart, events):
    # A run can signal immediately using the warmup history. Expose only the
    # warmup candles needed to show the full first box, without adding equity.
    prefix = -min((0, *(signal['range_start'] for signal in spec.signal_reviews)))
    if not prefix:
        return market, spec, chart, events
    start = market['warmup_offset'] - prefix
    warmup = slice(start, market['warmup_offset'])
    share, _ = taker_volume_features(market['history_raw_base_volume'][warmup],
                                     market['history_taker_buy_base_volume'][warmup])
    market = {**market, **{name: market['history_' + name][start:] for name in (
        'open_times', 'close_times', 'open_prices', 'high_prices', 'low_prices', 'close_prices', 'volume_prices')}}

    def pad(series):
        return {key: np.r_[np.full(prefix, np.nan), values] for key, values in series.items()}

    def pad_panel(panel):
        series = pad(panel.series)
        if 'taker_buy_share_pct' in series:
            for name, values in panel.series.items():
                series[name][:prefix] = share * 100 if name == 'taker_buy_share_pct' else values[0]
        return replace(panel, series=series)

    def reindex(items, keys):
        return [{**item, **{key: item[key] + prefix for key in keys if item.get(key) is not None}}
                for item in items]

    panels = tuple(pad_panel(panel) for panel in spec.panels)
    spec = replace(spec, overlays=pad(spec.overlays), panels=panels, signals=pad(spec.signals),
                   signal_reviews=tuple(reindex(spec.signal_reviews, (
                       'bar', 'range_start', 'range_end', 'fill_bar', 'retest_bar', 'retest_deadline_bar',
                       'retest_retention_bar', 'countertrend_retest_bar',
                       'weighted_entry_score_bar',
                       'follow_through_bar', 'follow_through_deadline_bar', 'resistance_check_bar',
                       'resistance_wait_deadline_bar', 'resistance_resolution_bar', 'resistance_confirmation_bar'))))
    equity = [[i, None, None] for i in range(prefix)] + [
        [i + prefix, capital, mark] for i, capital, mark in chart['chart_data']]
    # The position snapshot must use the same chart coordinates as its execution markers.
    chart_events = reindex(events, ('bar', 'signal_bar', 'retest_bar', 'follow_through_bar',
                                   'countertrend_retest_bar', 'weighted_entry_score_bar'))
    for event in chart_events:
        position = event.get('position')
        if position is not None and position.get('entry_index') is not None:
            event['position'] = {**position, 'entry_index': position['entry_index'] + prefix}
        checks = event.get('checks')
        if checks and 'exit_signal_bar' in checks:
            event['checks'] = {**checks, 'exit_signal_bar': checks['exit_signal_bar'] + prefix}
    return market, spec, {**chart, 'chart_data': equity}, chart_events


def publish_single_html(market, spec, chart, events, result, parameters, path, window, show):
    """Keep the original project chart, without a second A/B run or duplicate data exports."""
    from chart_renderer import chart_payload, write_html
    market, spec, chart, events = include_box_context(market, spec, chart, events)
    payload = chart_payload(market, spec, chart, events, result, parameters)
    target = Path(path).with_suffix('.html')
    target.parent.mkdir(parents=True, exist_ok=True)
    count = len(payload['times'])
    write_html(payload, target, min(window, count) if window > 0 else count)
    if show:
        import webbrowser
        webbrowser.open(target.resolve().as_uri())
    return dict(chart_html_file=str(target))


def compare_modes(config, start, end, output_dir, options):
    root = Path(output_dir or Path('outputs') / OUTPUT_SLUG / 'backtest')
    primary = 'B' if config.volume_filter else 'A'
    other = 'A' if primary == 'B' else 'B'
    directories = {primary: root, other: root / ('without_volume' if other == 'A' else 'with_volume')}
    paths = {primary: Path(options.get('chart_file') or root / 'chart.png'),
             other: directories[other] / 'chart.png'}
    if paths[primary].resolve() == paths[other].resolve():
        raise ValueError('The comparison modes need distinct chart paths')
    bundles = {}

    def capture(market, spec, chart, events, result, parameters, path, window, show):
        bundles['B' if parameters['volume_filter'] else 'A'] = (market, spec, chart, events, parameters, window)
        return chart_paths(path)

    results, jobs = {}, {}
    for mode in (other, primary):
        trial = replace(config, volume_filter=mode == 'B')
        job = prepare_backtest(trial, start, end, **{**options, 'output_dir': directories[mode],
            'chart_file': paths[mode], 'show_chart': False, 'chart_publisher': capture})
        strategy = create_strategy(trial)
        jobs[mode] = job, strategy
        results[mode] = job.run(strategy, publish_report=False)

    market_a, market_b = bundles['A'][0], bundles['B'][0]
    if any(market_a[key] != market_b[key] for key in ('data_file', 'data_revision', 'start', 'end')):
        raise ValueError('Market data changed between the two backtests; rerun the comparison')
    metrics = {mode: trial_metrics(results[mode]) for mode in ('A', 'B')}
    comparison_charts = {mode: chart_paths(paths[mode])['chart_html_file'] for mode in ('A', 'B')}
    # Use one common axis origin, including when the first signal uses warmup.
    # Both modes share the same breakout candidates and can retarget by bar.
    for mode in (other, primary):
        market, spec, chart, events, parameters, window = bundles[mode]
        links = {name: quote(Path(os.path.relpath(path.with_suffix('.html').resolve(),
                     paths[mode].resolve().parent)).as_posix()) for name, path in paths.items()}
        spec = replace(spec, comparison=dict(mode=mode, metrics=metrics, links=links))
        market, spec, chart, events = include_box_context(market, spec, chart, events)
        render_chart(market, spec, chart, events, results[mode], parameters, paths[mode], window)
        atomic_csv(directories[mode] / 'pressure_signals.csv', SIGNAL_COLUMNS, spec.signal_reviews)
        results[mode].update(comparison=metrics, comparison_mode=mode, comparison_charts=comparison_charts)
    for mode in (other, primary):
        job, strategy = jobs[mode]
        job.publish_report(strategy, results[mode])
    if options.get('show_chart', False):
        import webbrowser
        webbrowser.open(Path(comparison_charts[primary]).resolve().as_uri())
    return results[primary]
