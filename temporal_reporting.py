"""Publish an offline temporal atlas from a native job or existing CSV evidence."""
import argparse
import csv
import gzip
import base64
import hashlib
import json
import os
from pathlib import Path

from analytics_export import atomic_export_path
from strategy_output import atomic_csv, portable
from temporal_analysis import TemporalConfig, TemporalDataUnavailable, analyze_temporal


UI = Path(__file__).resolve().parent / 'temporal_ui'
ARTIFACTS = ('temporal_report.html', 'temporal/analysis.json', 'temporal/groups.csv',
             'temporal/daily.csv', 'temporal/monthly_halves.csv', 'temporal/weekly.csv',
             'temporal/monthly_profiles.csv', 'temporal/sharp_thresholds.csv',
             'temporal/extreme_candles.csv', 'temporal/trade_events.csv', 'temporal/trade_conditions.csv')


def default_config():
    return TemporalConfig(timezone=os.environ.get('BTE_REPORT_TIMEZONE', 'UTC'))


def _write_json(path, value):
    with atomic_export_path(path) as temporary:
        temporary.write_text(json.dumps(portable(value), ensure_ascii=False, allow_nan=False,
                                       separators=(',', ':')) + '\n', encoding='utf-8')


def _flatten(dimension, row):
    flat = dict(dimension=dimension, group=row['key'], label=row['label'], **row['values'], **row['market'])
    for basis, sides in row['trades'].items():
        for side, values in sides.items():
            flat.update({f'{basis}_{side}_{key}': value for key, value in values.items()})
    flat.update({key: row[key] for key in ('complete', 'coverage_pct', 'expected_candles') if key in row})
    return flat


def _csv(path, rows):
    columns = list(dict.fromkeys(key for row in rows for key in row))
    atomic_csv(path, columns or ['dimension', 'group', 'label'], rows)


def dashboard_html(payload):
    """Embed data once; arbitrary source labels never enter executable script."""
    data = json.dumps(portable(payload), ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
    data = data.replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    encoding = 'json'
    if len(data) > 300_000:
        data = base64.b64encode(gzip.compress(data.encode('utf-8'), compresslevel=6, mtime=0)).decode('ascii')
        encoding = 'gzip-base64'
    font = Path(__file__).resolve().parent / 'chart_ui/fonts/Vazirmatn-VF.woff2'
    font_css = "@font-face{font-family:Vazirmatn;src:url(data:font/woff2;base64," + base64.b64encode(font.read_bytes()).decode() + ") format('woff2');font-weight:100 900;font-display:swap}"
    font_css += '\n/*\n' + (font.parent / 'OFL.txt').read_text(encoding='utf-8').replace('*/', '* /') + '\n*/\n'
    # Replace template tokens in one pass so token-like source labels stay data.
    replacements = {'__STYLE__': font_css + (UI / 'dashboard.css').read_text(encoding='utf-8'),
                    '__DATA__': data, '__ENCODING__': encoding,
                    '__RESEARCH_SCRIPT__': (UI / 'research.js').read_text(encoding='utf-8'),
                    '__SCRIPT__': (UI / 'dashboard.js').read_text(encoding='utf-8')}
    import re
    return re.sub('|'.join(map(re.escape, replacements)), lambda match: replacements[match.group()],
                  (UI / 'report.html').read_text(encoding='utf-8'))


def publish_temporal(directory, market, trade_rows=None, *, result=None, config=None, start=None, end=None):
    directory = Path(directory)
    (directory / 'temporal').mkdir(parents=True, exist_ok=True)
    trade_rows = list(trade_rows) if trade_rows is not None else None
    payload = analyze_temporal(market, trade_rows, result=result, config=config or default_config(),
                               start=start, end=end)
    canonical = lambda value: json.dumps(portable(value), ensure_ascii=False, sort_keys=True,
                                         allow_nan=False, separators=(',', ':')).encode('utf-8')
    payload['evidence'] = dict(result_sha256=hashlib.sha256(canonical(result or {})).hexdigest(),
        journal_rows_sha256=hashlib.sha256(canonical(trade_rows)).hexdigest() if trade_rows is not None else None,
        backtest_source=(result or {}).get('temporal_backtest_source'))
    source = market.get('data_file')
    if source and Path(source).is_file():
        with Path(source).open('rb') as stream:
            checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
        stat = Path(source).stat()
        payload['source'] = dict(path=str(Path(source).resolve()), sha256=checksum,
                                 bytes=stat.st_size, mtime_ns=stat.st_mtime_ns)
    else:
        payload['source'] = dict(path=None, sha256=None, note='In-memory market window')
    # Completion navigation is published by the parent only after all artifacts.
    for name in ('artifact_manifest.json', 'report_index.html'):
        (directory / name).unlink(missing_ok=True)
    _write_json(directory / 'temporal/analysis.json', payload)
    rows = [_flatten(key, row) for key, dimension in payload['dimensions'].items() for row in dimension['rows']]
    _csv(directory / 'temporal/groups.csv', rows)
    _csv(directory / 'temporal/daily.csv', [_flatten('date', row) for row in payload['daily']])
    _csv(directory / 'temporal/monthly_halves.csv', [_flatten('month_half', row)
        for row in payload['dimensions']['month_half']['rows']])
    _csv(directory / 'temporal/weekly.csv', [_flatten('week', row) for row in payload['dimensions']['week']['rows']])
    research = payload['research']
    _csv(directory / 'temporal/extreme_candles.csv', research['extremes'])
    _csv(directory / 'temporal/trade_events.csv', [dict(
        **{key: value for key, value in row.items() if not isinstance(value, dict)},
        **{f'{basis}_{key}': value for basis in ('entry_calendar', 'exit_calendar')
           for key, value in row.get(basis, {}).items()}) for row in research['trade_events']])
    thresholds = []
    for row in research['thresholds']:
        flat = {key: value for key, value in row.items() if not isinstance(value, dict)}
        flat.update({f'{key}_{name}': value for key, values in row.items() if isinstance(values, dict)
                     for name, value in values.items()})
        thresholds.append(flat)
    _csv(directory / 'temporal/sharp_thresholds.csv', thresholds)
    conditions = []
    for factor in research['trade_conditions']:
        for row in factor['rows']:
            conditions.append(dict(factor=factor['key'], group=row['key'], label=row['label'],
                **{f'{side}_{key}': value for side, metrics in row['trades'].items()
                   for key, value in metrics.items()}))
    _csv(directory / 'temporal/trade_conditions.csv', conditions)
    profiles = research['period_profiles']
    atomic_csv(directory / 'temporal/monthly_profiles.csv', ['dimension', 'group', *profiles['columns']],
        (dict(dimension=dimension, group=key, **dict(zip(profiles['columns'], values)))
         for dimension, groups in profiles['dimensions'].items() for key, rows in groups.items() for values in rows))
    with atomic_export_path(directory / 'temporal_report.html') as temporary:
        temporary.write_text(dashboard_html(payload), encoding='utf-8')
    _write_json(directory / 'temporal/status.json', dict(status='generated', schema_version=2,
        report='temporal_report.html', analysis='temporal/analysis.json'))
    return payload


def publish_for_result(directory, result, trade_rows=None, *, market=None, config=None):
    """Native reports pass their actual market; offline reports load the exact window."""
    start, end = result.get('backtest_start'), result.get('backtest_end_exclusive')
    reason = None
    if market is None:
        source = result.get('data_file')
        if not source or not Path(source).is_file():
            reason = 'Market data is unavailable; no calendar statistics were inferred.'
        elif start is None or end is None:
            reason = 'Exact backtest bounds are required for offline calendar analysis.'
        else:
            from market_data import MarketDataSource
            market = MarketDataSource(source, result.get('timeframe') or 'auto').load(start, end)
    if reason is None and not len(market.get('open_times', ())):
        reason = 'No market candles were supplied.'
    if reason is None and any(key not in market for key in ('open_prices', 'high_prices', 'low_prices', 'close_prices')):
        reason = 'Complete OHLC arrays are required for market movement analysis.'
    if reason is None:
        try:
            return publish_temporal(directory, market, trade_rows, result=result, config=config,
                                    start=start, end=end)
        except TemporalDataUnavailable as error:
            reason = str(error)
    if reason is not None:
        directory = Path(directory)
        (directory / 'temporal').mkdir(parents=True, exist_ok=True)
        for name in ARTIFACTS:
            (directory / name).unlink(missing_ok=True)
        for name in ('artifact_manifest.json', 'report_index.html'):
            (directory / name).unlink(missing_ok=True)
        _write_json(directory / 'temporal/status.json', dict(status='unavailable', reason=reason))
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--backtest-dir', type=Path, help='Existing result.json and trades/data_orders.csv')
    source.add_argument('--data-file', type=Path, help='Standalone OHLCV study; no strategy replay')
    parser.add_argument('--trade-file', type=Path)
    parser.add_argument('--start')
    parser.add_argument('--end')
    parser.add_argument('--timeframe', default='auto')
    parser.add_argument('--timezone', default=os.environ.get('BTE_REPORT_TIMEZONE', 'UTC'))
    parser.add_argument('--interval-minutes', type=int, default=15)
    parser.add_argument('--sharp-percentile', type=float, default=90.)
    parser.add_argument('--relative-multiple', type=float, default=1.5)
    parser.add_argument('--atr-period', type=int, default=20)
    parser.add_argument('--min-candles', type=int, default=30)
    parser.add_argument('--min-days', type=int, default=5)
    parser.add_argument('--min-months', type=int, default=3)
    parser.add_argument('--min-trades', type=int, default=10)
    parser.add_argument('--output-dir', type=Path)
    args = parser.parse_args(argv)
    config = TemporalConfig(timezone=args.timezone, interval_minutes=args.interval_minutes,
        sharp_percentile=args.sharp_percentile, relative_multiple=args.relative_multiple,
        atr_period=args.atr_period, minimum_candles=args.min_candles, minimum_days=args.min_days,
        minimum_months=args.min_months, minimum_trades=args.min_trades)
    result = {}
    trade_file = args.trade_file
    if args.backtest_dir:
        result = json.loads((args.backtest_dir / 'result.json').read_text(encoding='utf-8'))
        result['temporal_backtest_source'] = str(args.backtest_dir.resolve())
        trade_file = trade_file or args.backtest_dir / 'trades/data_orders.csv'
    rows = None
    if trade_file and trade_file.is_file():
        with trade_file.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
    directory = args.output_dir or (args.backtest_dir / 'temporal_review' if args.backtest_dir
                                    else Path('outputs/market/temporal'))
    if args.data_file:
        from market_data import MarketDataSource
        source = MarketDataSource(args.data_file, args.timeframe)
        coverage = source.coverage()
        start, end = args.start or coverage['first_candle'], args.end or coverage['end_exclusive']
        market = source.load(start, end)
        result = dict(data_file=str(args.data_file.resolve()), timeframe=coverage['timeframe'],
            symbol=args.data_file.stem.split('_')[0].upper(), backtest_start=start,
            backtest_end_exclusive=end)
        payload = publish_temporal(directory, market, rows, result=result, config=config, start=start, end=end)
    else:
        if args.start or args.end:
            parser.error('Use --data-file for a custom window; backtest reports use their recorded bounds')
        payload = publish_for_result(directory, result, rows, config=config)
    if payload is None:
        parser.error('Market evidence unavailable; see temporal/status.json')
    from reporting_job import ReportJob
    ReportJob(directory).publish_index('temporal' if args.data_file else 'backtest')
    print(f"Temporal report: {(directory / 'temporal_report.html').resolve()}")
    print(f"Candles: {payload['market_metadata']['analysis_candles']:,} | "
          f"Timezone: {config.timezone} | Journal: {payload['journal']['status']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
