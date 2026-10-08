"""Real-data replay and shared chart smoke checks for every registered strategy."""
import json
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from strategy_adapter import resolve_strategy
    from strategies.registry import discover_strategies
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'outputs/verification/strategies')
    args = parser.parse_args()
    results = {}
    for name in discover_strategies():
        adapter = resolve_strategy(name)
        start, end = ('2025-01-01', '2025-02-01') if adapter.timeframe == '15m' else ('2025-01-02', '2025-01-05')
        output = args.output_dir / name
        expected = adapter.evaluate(tune={}, start=start, end=end)
        actual = adapter.function(tune={'optimize': False}, start=start, end=end,
            show_chart=False, chart_file=output/'chart.png', output_dir=output,
            write_excel=False, verbose=False)
        keys = ('closed_trades', 'total_profit_percent', 'maximum_drawdown', 'final_balance')
        for key in keys:
            if actual[key] != expected[key]:
                raise AssertionError(f'{name} chart replay changed {key}')
        data = json.loads(Path(actual['chart_data_file']).read_text(encoding='utf-8'))
        count = len(data['times'])
        if len(data['equity']) != count or not data['parameters'] or not data['events']:
            raise AssertionError(f'{name} chart evidence missing')
        if any(len(values) != count for panel in data['panels'] for values in panel['series'].values()):
            raise AssertionError(f'{name} misaligned chart series')
        if any({'equity_curve', 'profits_lst'} & set(event.get('result', {})) for event in data['events']):
            raise AssertionError(f'{name} chart duplicates cumulative account history per fill')
        document = Path(actual['chart_html_file']).read_text(encoding='utf-8')
        if 'startChartWorkspace' not in document or 'chart-loading' not in document or '__LOADER__' in document:
            raise AssertionError(f'{name} chart startup code missing')
        results[name] = dict(metrics={key: actual[key] for key in keys}, candles=count,
            events=len(data['events']), panels=[p['title'] for p in data['panels']],
            html=actual['chart_html_file'], png=actual['chart_file'], exact_replay=True,
            html_bytes=Path(actual['chart_html_file']).stat().st_size,
            data_bytes=Path(actual['chart_data_file']).stat().st_size)
        print(name, count, results[name]['panels'], flush=True)
    target = args.output_dir.parent / 'verification.json'
    target.write_text(json.dumps(results, indent=2), encoding='utf-8')
    print('Verified every registered plugin and complete chart bundle', flush=True)


if __name__ == '__main__':
    main()
