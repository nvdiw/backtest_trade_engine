"""Replay a fixed parameter file through optimize.py with strategy-owned reports."""
import argparse
import inspect
import json
from pathlib import Path

from optimizer_audit import resolve_audit_input
from runtime_settings import add_runtime_arguments, configure_runtime, runtime_session
from strategy_adapter import resolve_strategy, _callable_accepts
from strategy_workspace import output_session


@runtime_session
@output_session
def main(argv=None):
    parser = argparse.ArgumentParser(description='Run ONE fixed configuration and save its backtest reports.',
        epilog='Examples: python optimize.py backtest outputs/pulse/run1 --no-chart\n'
               'python optimize.py backtest winner.json --strategy ma --data-file candles.csv --timeframe auto --start 2025-01-01 --end 2025-02-01',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('params', help='campaign directory or parameter JSON')
    parser.add_argument('--strategy')
    parser.add_argument('--start', help='inclusive date or candle index; defaults to saved final range')
    parser.add_argument('--end', help='exclusive date/index or latest')
    parser.add_argument('--output-dir', help='separate destination; defaults to SOURCE_backtest')
    parser.add_argument('--set', action='append', default=[], metavar='KEY=JSON')
    parser.add_argument('--no-chart', action='store_true', help='skip PNG; retain CSV, Excel and JSON')
    parser.add_argument('--no-excel', action='store_true')
    parser.add_argument('--html-only', action='store_true',
                        help='Pressure: publish a single offline chart of the selected configuration')
    parser.add_argument('--dry-run', action='store_true')
    add_runtime_arguments(parser)
    parser.set_defaults(timeframe=None)
    args = parser.parse_args(argv)
    try:
        resolve_audit_input(args, workflow='backtest')
        configure_runtime(args, argv)
        adapter = resolve_strategy(args.strategy)
        if args.html_only and (args.no_chart or 'html_only' not in inspect.signature(adapter.function).parameters):
            raise ValueError('--html-only requires a supporting strategy and cannot be combined with --no-chart')
        # A generic **kwargs alone does not prove that a plug-in saves reports.
        if 'output_dir' not in inspect.signature(adapter.function).parameters:
            raise ValueError('Strategy must explicitly accept output_dir for backtest reporting; optimization/audit metrics remain supported')
        source = adapter.market_data_source()
        coverage = source.coverage()
        start = args.start if args.start is not None else coverage['first_candle']
        end = coverage['end_exclusive'] if args.end == 'latest' else args.end
        start = int(start) if str(start).isdigit() else start
        end = int(end) if str(end).isdigit() else end
        first, stop = source.resolve_index(start), source.resolve_index(end)
        if not 0 <= first < stop <= len(source.open_times()):
            raise ValueError('Requested range must contain candles within the selected dataset')
        tune = adapter.load_tune(args.params)
        for override in args.set:
            key, value = override.split('=', 1)
            tune[key] = json.loads(value)
        tune['optimize'] = False
        adapter.default_values(tune)  # Validate before writing any output.
        print(f'{adapter.identifier} | {coverage["timeframe"]} | {source.format_bound(first)} -> {source.format_bound(stop)}')
        print(f'Reports: {Path(args.output_dir).resolve()}')
        if args.dry_run:
            return
        settings = dict(output_dir=args.output_dir, show_chart=False, verbose=False,
                        data_file=str(source.data_file), timeframe=coverage['timeframe'],
                        write_excel=not args.no_excel, write_chart=not args.no_chart,
                        chart_file=None if args.no_chart else str(Path(args.output_dir)/'chart.png'),
                        use_indicator_warmup=args._source_config.get('indicator_warmup', True))
        settings = {k:v for k,v in settings.items() if _callable_accepts(adapter.function, k)}
        if args.html_only:
            settings.update(html_only=True, write_excel=False, write_trades=False)
        result = adapter.function(tune, first, stop, **settings)
        print(f'Closed trades: {result.get("closed_trades")} | return: {result.get("total_profit_percent")}%')
        return 0
    except (ValueError, OSError, TypeError) as error:
        parser.error(str(error))
