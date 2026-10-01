"""Deterministic synthetic Auto funnel; measures actual output and export writes.

Run before/after against the same working tree and compare semantic.json.
Only the strategy computation and worker initialization are stubbed. Search,
ranking, learning, stage persistence, reporting, and resume run normally.
"""
import argparse
import contextlib
import csv
import io
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import optimize
import strategy_output
from tools.audit_optimizer_storage import inventory


def semantic(root):
    results = {}
    for path in sorted((root / 'cycles').glob('cycle_*/*_results.csv*')):
        with optimize._open_csv_text(path) as handle:
            results[str(path.relative_to(root)).removesuffix('.gz')] = [
                {k: v for k, v in row.items() if k not in ('duration_s',
                    'evaluation_timestamp', 'evaluation_started_at', 'evaluation_finished_at')}
                for row in csv.DictReader(handle)]
    def stable(value):
        if isinstance(value, dict):
            return {k: stable(v) for k, v in value.items() if k not in
                    ('duration', 'duration_s', 'updated_at', 'created_at', 'wall_time')}
        if isinstance(value, list):
            return [stable(v) for v in value]
        return value
    state = optimize._load_json(root / 'auto_state.json')
    return stable(dict(results=results,
        hall=optimize._load_json(root / 'hall_of_fame.json'),
        best=optimize._load_json(root / 'best_params.json'),
        learning=optimize._load_discovery_history(root, ('x', 'y')),
        temporal=state.get('temporal_audits'),
        sample=state.get('sample_policy'),
        total_evaluations=state['total_evaluations']))


def run(root, cycles=8, interrupt=False):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    trace, checkpoints = [], []
    metrics = dict(export_write_bytes=0, export_write_calls=0, export_seconds=0.,
                   json_write_bytes=0, json_seconds=0., report_seconds=0.,
                   atomic_published_bytes=0, atomic_publications=0)
    original_csv = strategy_output.atomic_csv
    original_reports = optimize._write_auto_reports
    original_json = optimize._write_json
    original_replace = os.replace
    stopped = False

    def write_csv(path, fields, rows):
        started = time.perf_counter()
        original_csv(path, fields, rows)
        metrics['export_seconds'] += time.perf_counter() - started
        metrics['export_write_bytes'] += Path(path).stat().st_size
        metrics['export_write_calls'] += 1

    def reports(*args, **kwargs):
        started = time.perf_counter()
        original_reports(*args, **kwargs)
        metrics['report_seconds'] += time.perf_counter() - started
        checkpoints.append(dict(cycles=args[3]['cycles_completed'], **inventory(root)))

    def replace(source, destination):
        size = Path(source).stat().st_size
        original_replace(source, destination)
        metrics['atomic_published_bytes'] += size
        metrics['atomic_publications'] += 1

    def write_json(path, payload):
        nonlocal stopped
        started = time.perf_counter()
        original_json(path, payload)
        metrics['json_seconds'] += time.perf_counter() - started
        metrics['json_write_bytes'] += Path(path).stat().st_size
        # A real interruption after the cycle boundary is durably checkpointed,
        # before reports/archival. Resume must reconstruct exactly the same run.
        if (interrupt and not stopped and Path(path).name == 'auto_state.json'
                and payload.get('cycles_completed') == 3 and payload.get('status') == 'running'):
            stopped = True
            raise KeyboardInterrupt

    def strategy(tune, start, end):
        trace.append([tune['x'], tune['y'], start, end])
        score = 100 - abs(tune['x'] - 10) * 4 - abs(tune['y'] - 3)
        return dict(score=score, total_profit=score, total_profit_percent=score / 10,
                    closed_trades=10, maximum_drawdown=-2,
                    research_detail=[{'bar': i, 'value': i % 13} for i in range(200)])

    args = optimize.build_parser().parse_args([
        '--auto', '--auto-tests', '16', '--auto-validation-top', '8',
        '--auto-stress-top', '4', '--auto-walk-forward-top', '3',
        '--auto-final-top', '2', '--auto-cycles', str(cycles),
        '--auto-stress-start', '0', '--auto-validation-start', '60',
        '--auto-discovery-start', '90', '--auto-end', '120',
        '--auto-surrogate-min-samples', '4', '--workers', '1', '--seed', '42',
        '--auto-advanced-min-candidates', '4',
        '--log-every', '0', '--excel-top', '0', '--snapshot-cycles', '50'])
    args.output_dir = str(root)
    started = time.perf_counter()
    with contextlib.redirect_stdout(io.StringIO()), \
            patch('ma_strategy.validate_parameter_grid', lambda grid: None), \
            patch('optimize._init_worker'), \
            patch('optimize.ma_strategy', side_effect=strategy), \
            patch('strategy_output.atomic_csv', side_effect=write_csv), \
            patch('optimize._write_auto_reports', side_effect=reports), \
            patch('os.replace', side_effect=replace), \
            patch('optimize._write_json', side_effect=write_json):
        optimize.run_auto_optimization(args, grid={'x': list(range(16)), 'y': list(range(16))})
        if interrupt:
            assert stopped, 'Interruption checkpoint not reached'
            assert optimize._load_json(root / 'auto_state.json')['status'] == 'interrupted'
            args.resume = True
            optimize.run_auto_optimization(args, grid={'x': list(range(16)), 'y': list(range(16))})
    metrics['wall_seconds'] = time.perf_counter() - started
    content = semantic(root)
    content['trace'] = trace
    metrics.update(inventory(root))
    metrics['evaluations'] = content['total_evaluations']
    metrics['bytes_per_1000_evaluations'] = metrics['bytes'] * 1000 / metrics['evaluations']
    metrics['cycles'] = [{k: entry[k] for k in ('cycles', 'bytes', 'files')} for entry in checkpoints]
    return metrics, content


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output')
    parser.add_argument('--cycles', type=int, default=8)
    parser.add_argument('--interrupt', action='store_true')
    args = parser.parse_args()
    root = Path(args.output)
    if root.exists():
        parser.error('Use a new output directory')
    metrics, content = run(root, args.cycles, args.interrupt)
    root.with_suffix('.metrics.json').write_text(json.dumps(metrics, indent=2), encoding='utf-8')
    root.with_suffix('.semantic.json').write_text(json.dumps(content, sort_keys=True), encoding='utf-8')
    print(json.dumps({k: metrics[k] for k in ('bytes', 'files', 'evaluations', 'export_write_bytes',
        'export_write_calls', 'export_seconds', 'wall_seconds', 'bytes_per_1000_evaluations', 'cycles')}, indent=2))
