"""Strategy-neutral backtest presentation; no trading or accounting decisions."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from live_progress import LiveProgress
from reporting_contract import metric_rows

_active_console = ContextVar('backtest_console', default=None)


@contextmanager
def console_session(console):
    token = _active_console.set(console)
    try:
        yield console
    finally:
        _active_console.reset(token)


def report_phase(directory):
    console = _active_console.get()
    if console:
        console.live.emit('PHASE_STARTED', f'REPORTS | {directory}')


class BacktestConsole:
    def __init__(self, **options):
        self.live = LiveProgress(**options)

    def start(self, name, args, source, overrides):
        self.live.emit('RUN_STARTED', f'BACKTEST START | {name} | {args.start} -> {args.end} (exclusive)',
                       strategy_name=name, start=args.start, end=args.end)
        self.live.emit('PARAMETERS', f'PARAMETERS | {source}' +
                       (' | overrides: '+', '.join(item.split('=', 1)[0] for item in overrides) if overrides else ''))
        self.live.emit('PHASE_STARTED', 'BACKTEST RUNNING | loading data, indicators and executing candles')

    def finish(self, result, directory, *, reports=True):
        self.live.emit('RUN_COMPLETED', f'BACKTEST COMPLETE | {result.get("strategy_name", "Strategy")} | '
                       f'{result.get("symbol", "UNAVAILABLE")} | {result.get("timeframe", "UNAVAILABLE")}',
                       strategy_name=result.get('strategy_name'))
        rows = {row['metric']: row for row in metric_rows(result)}
        metrics = []
        for key, label in (('closed_trades', 'Trades'), ('total_profit_percent', 'Profit'),
                           ('maximum_drawdown', 'Max DD'), ('win_rate', 'Win rate'),
                           ('score', 'Score')):
            row = rows[key]
            value = row['status'] if row['status'] != 'AVAILABLE' else (
                f'{row["value"]:,.0f}' if row['unit'] == 'count' else
                f'{row["value"]:+.2f}%' if row['unit'] == 'percent' else f'{row["value"]:.2f}')
            metrics.append(f'{label}: {value}')
        self.live.emit('SUMMARY', ' | '.join(metrics))
        if reports:
            self.live.emit('OUTPUTS', f'OUTPUTS | {Path(directory)} | report_index.html | result.json | run_summary.csv')
        for key in ('chart_file', 'chart_html_file'):
            if result.get(key):
                self.live.emit('OUTPUTS', f'CHART | {result[key]}')

    def fail(self, error):
        self.live.emit('ERROR', f'BACKTEST FAILED | {error}', error=str(error))
