"""One public backtest CLI for built-in and user-authored strategies."""
import argparse
import json
from pathlib import Path
import sys

from runtime_settings import (
    add_runtime_arguments, add_chart_arguments, chart_options,
    configure_runtime, runtime_session,
)
from strategy_adapter import resolve_strategy, _callable_accepts
from strategy_output import portable
from strategy_console import BacktestConsole, console_session, report_phase


def _json(value):
    return json.dumps(portable(value), ensure_ascii=False, indent=2, allow_nan=False)


def _adapter(specification):
    if specification == '__main__':
        specification = Path(sys.argv[0]).stem
    if ':' not in specification:
        from strategies.registry import resolve_registered
        registered, _ = resolve_registered(specification)
        if registered == specification:
            specification += ':run'
    return resolve_strategy(specification)


def build_parser(specification):
    adapter = _adapter(specification)
    plugin = adapter.module
    from strategy_workspace import output_path
    output = output_path(adapter.identifier, 'backtest').parent
    parser = argparse.ArgumentParser(description='Run a strategy with shared logs, charts and reports.')
    parser.add_argument('--start', help='inclusive date or signed candle index')
    parser.add_argument('--end', help='exclusive date, candle index or latest')
    parser.add_argument('--params-source', choices=('config', 'best', 'file'))
    parser.add_argument('--params-file', help='parameter JSON; automatically selects file source')
    parser.add_argument('--best-params', default=str(output / 'optimize' / 'best_params.json'))
    parser.add_argument('--config', dest='legacy_config', help='alias for --params-file')
    parser.add_argument('--set', dest='set_values', action='append', default=[], metavar='NAME=VALUE')
    parser.add_argument('--list-params', action='store_true', help='print config defaults and exit')
    parser.add_argument('--output-dir', default=str(output / 'backtest'))
    verbosity = parser.add_mutually_exclusive_group()
    verbosity.add_argument('--quiet', action='store_true', help='suppress console logs; keep output files')
    verbosity.add_argument('--verbose', action='store_true', help='also display detailed trade logs')
    excel = parser.add_mutually_exclusive_group()
    excel.add_argument('--excel', dest='excel', action='store_true', default=True)
    excel.add_argument('--no-excel', dest='excel', action='store_false')
    parser.add_argument('--no-trade-log', action='store_true', help='disable trade and result reports')
    parser.add_argument('--result-json', metavar='FILE', help='also save the complete result as JSON')
    parser.add_argument('--print-result', action='store_true', help='also print the complete result as JSON')
    parser.add_argument('--plot-max-candles', type=int, default=500)
    parser.add_argument('--trace', action='store_true')
    parser.add_argument('--runtime-events', metavar='FILE', help='optional structured JSONL execution log')
    parser.add_argument('--color', choices=('auto', 'always', 'never'), default='auto')
    add_runtime_arguments(parser)
    add_chart_arguments(parser)
    hook = getattr(plugin, 'add_cli_arguments', None)
    if hook:
        hook(parser)
    return parser


def _bound(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _parameters(args, adapter):
    if args.legacy_config:
        if args.params_file or args.params_source not in (None, 'config'):
            raise ValueError('--config cannot be combined with --params-source/--params-file')
        args.params_file, args.params_source = args.legacy_config, 'file'
    if args.params_source == 'best':
        if args.params_file:
            raise ValueError('use --params-file FILE alone, or --params-source best')
        args.params_file = args.best_params
    elif args.params_source == 'file' and not args.params_file:
        raise ValueError('--params-source file requires --params-file FILE')
    elif args.params_source == 'config' and args.params_file:
        raise ValueError('use --params-file FILE alone, or --params-source config alone')
    return adapter.load_tune(args.params_file) if args.params_file else {}


def _overrides(items):
    overrides = {}
    for item in items:
        name, separator, raw = item.partition('=')
        if not separator or not name.strip():
            raise ValueError(f'--set expects NAME=VALUE, got: {item}')
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        overrides[name.strip()] = value
    return overrides


@runtime_session
def main(specification, argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    adapter = _adapter(specification)
    plugin = adapter.module
    parser = build_parser(specification)
    args = parser.parse_args(argv)
    console = BacktestConsole(enabled=not args.quiet, color=args.color, events_path=args.runtime_events)
    try:
        if args.list_params:
            print(_json(adapter.default_values()))
            return {}
        tune = _parameters(args, adapter)
        prepare = getattr(plugin, 'prepare_cli', None)
        state = prepare(args, tune) if prepare else {}
        state = state or {}
        tune = {**state.get('tune', tune), **_overrides(args.set_values), 'optimize': False}
        adapter.build_config(tune)
        defaults = getattr(plugin, 'CLI_DEFAULTS', {})
        if args.start is None:
            args.start = defaults.get('start', '2025-01-01')
        if args.end is None:
            args.end = defaults.get('end', '2025-04-01')
        configure_runtime(args, argv)
        from strategy_workspace import assert_strategy_path
        assert_strategy_path(args.output_dir, adapter.identifier)
        options = dict(output_dir=args.output_dir, data_file=args.data_file, timeframe=args.timeframe,
                       write_excel=args.excel, write_trades=not args.no_trade_log,
                       write_chart=not args.no_chart, verbose=args.verbose,
                       trace=args.trace, plot_max_candles=args.plot_max_candles,
                       **chart_options(args), **state.get('options', {}))
        for name, requested in (('trace', args.trace), ('write_trades', args.no_trade_log)):
            if requested and not _callable_accepts(adapter.function, name):
                raise ValueError(f'{adapter.identifier} does not support {name}')
        options = {key: value for key, value in options.items() if _callable_accepts(adapter.function, key)}
        console.start(getattr(plugin, 'DISPLAY_NAME', adapter.identifier), args,
                      state.get('source') or args.params_file or 'config defaults', args.set_values)
        from reporting_job import ReportJob, track_result_publications
        with console_session(console), track_result_publications() as publications:
            result = adapter.function(tune, _bound(args.start), _bound(args.end), **options)
            if not args.no_trade_log and Path(args.output_dir).resolve() not in publications:
                # Plugins returning a result mapping can use the same reports as
                # native engine jobs without implementing their own exporter.
                report_phase(args.output_dir)
                ReportJob(args.output_dir).publish_result(result, adapter.default_values(tune), excel=args.excel)
            finish = getattr(plugin, 'finish_cli', None)
            if finish:
                finish(args, result, state, console)
        if args.result_json:
            from reporting_job import write_json
            write_json(Path(args.result_json), result)
        console.finish(result, args.output_dir, reports=not args.no_trade_log)
        if args.print_result:
            print(_json(result))
        return result
    except (ValueError, TypeError, OSError) as exc:
        console.fail(exc)
        parser.error(str(exc))


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit('Usage: python -m strategies._shared.cli STRATEGY [OPTIONS]')
    main(sys.argv[1], sys.argv[2:])
