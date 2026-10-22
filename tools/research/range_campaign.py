"""Reproducible strategy-only study; invoke with --stage N --tests N.

Outputs, frozen sources and logs live below outputs/range_reversion. This is a
research driver of the public optimizer, never a second execution/accounting
implementation. Stages must be frozen before changing strategy source.
"""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
CAMPAIGN = ROOT/'outputs/range_reversion/campaign_20261021'
VERIFY = ROOT/'outputs/verification/range_reversion_20261021'
STRATEGY = ROOT/'strategies/range_reversion'
SEEDS = (11, 23, 37, 53, 71)


def dump(path, value):
    from strategy_output import portable
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(portable(value), indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def initialize():
    CAMPAIGN.mkdir(parents=True, exist_ok=True)
    VERIFY.mkdir(parents=True, exist_ok=True)
    temporary = ROOT/'outputs/_tmp'
    temporary.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(temporary), TMP=str(temporary), PYTHONUTF8='1')
    audit = CAMPAIGN/'architecture_before.json'
    if not audit.exists():
        tracked = subprocess.check_output(['git', 'ls-files', '*.py', '*.json'], cwd=ROOT, text=True).splitlines()
        paths = [p for p in tracked if p.endswith('.py') and not p.startswith(('tests/', 'tools/', 'outputs/'))]
        dump(audit, {p: sha(ROOT/p) for p in paths if (ROOT/p).is_file()})
    protocol = CAMPAIGN/'protocol.json'
    if not protocol.exists():
        dump(protocol, {
            'created_utc': datetime.now(timezone.utc).isoformat(),
            'strategy': 'range_reversion', 'timeframe': '15m', 'symbol': 'BTC',
            'data_file': 'data_candle/btc_15m_data_2018_to_2026.csv',
            'data_sha256': sha(ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'),
            'leverage': 5, 'risk_per_trade': .005, 'max_gross_exposure': 2,
            'train': ['2020-01-01', '2024-01-01'],
            'inner_validation_used_for_selection': ['2024-01-01', '2025-01-01'],
            'development_diagnostics_not_independent_oos': ['2025-01-01', '2026-01-01'],
            'sealed_holdout_final_only': ['2026-01-01', '2026-10-01'],
            'seeds': SEEDS, 'runs_per_stage': 5,
            'costs': {'fee_per_fill': .0005, 'slippage_per_fill': .0001, 'funding_per_8h_proxy': .00005},
            'range_metric': 'Monthly regimes classified causally using previous completed daily bars; same labels for all strategies.',
            'selection': 'Shared optimizer score on inner validation; final comparison uses median validation score across seeds and cost/range diagnostics.',
            'acceptance': 'A positive backtest alone is insufficient; report losing seeds, trend periods, trade count, drawdown and final sealed holdout. No guaranteed profitability.',
        })
    else:
        pinned = json.loads(protocol.read_text(encoding='utf-8'))
        if sha(ROOT/pinned['data_file']) != pinned['data_sha256']:
            raise ValueError('Market input changed during a frozen campaign; use a new campaign')


def freeze(stage, tests, windows, grid_override=None, min_trades=100):
    directory = CAMPAIGN/f'stage_{stage:02d}'
    manifest = directory/'frozen.json'
    if not manifest.exists():
        from strategies.range_reversion.config import build_strategy_config
        for path in STRATEGY.rglob('*'):
            if path.is_file() and path.suffix in ('.py', '.json'):
                target = directory/'source'/path.relative_to(STRATEGY)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        if grid_override:
            target = directory/'source/active_grid.json'
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(grid_override, target)
        dump(manifest, {'stage': stage, 'tests_per_seed': tests, 'seeds': SEEDS,
                        'search_windows': windows,
                        'active_grid_sha256': sha(directory/'source/active_grid.json') if grid_override else None,
                        'minimum_training_trades': min_trades,
                        'defaults': asdict(build_strategy_config()),
                        'source_sha256': {str(p.relative_to(STRATEGY)): sha(p) for p in STRATEGY.rglob('*')
                                          if p.is_file() and p.suffix in ('.py', '.json')}})
    else:
        frozen = json.loads(manifest.read_text(encoding='utf-8'))
        if frozen['tests_per_seed'] != tests:
            raise ValueError('A frozen stage cannot change its budget')
        if frozen.get('minimum_training_trades', 100) != min_trades:
            raise ValueError('A frozen stage cannot change its sample gate')
        if frozen.get('search_windows', windows) != windows:
            raise ValueError('A frozen stage cannot change its date windows')
        grid_sha = frozen.get('active_grid_sha256')
        if bool(grid_override) != bool(grid_sha):
            raise ValueError('A frozen stage cannot change its grid source')
        if grid_sha and (sha(grid_override) != grid_sha or sha(directory/'source/active_grid.json') != grid_sha):
            raise ValueError('A frozen stage cannot change its active parameter grid')
        for path, expected in frozen['source_sha256'].items():
            if sha(STRATEGY/path) != expected:
                raise ValueError(f'Frozen strategy source changed: {path}; use a new stage')
    return directory


def run_stage(stage, tests, workers, windows, grid_override=None, min_trades=100):
    values = {name: datetime.fromisoformat(value) for name, value in windows.items()}
    if not (values['train_start'] < values['train_end'] <= values['validation_start']
            < values['validation_end'] <= datetime(2026, 1, 1)):
        raise ValueError('Training/selection must be chronological and must not enter the sealed 2026 holdout')
    directory = freeze(stage, tests, windows, grid_override, min_trades)
    for seed in SEEDS:
        out = directory/f'seed_{seed}'
        if (out/'completed.json').exists():
            continue
        command = [sys.executable, '-B', 'optimize.py', '--strategy', 'range_reversion',
            '--mode', 'smart', '--tests', str(tests), '--profile', 'focused',
            '--seed', str(seed), '--workers', str(workers), '--batch-size', str(max(workers * 2, 8)),
            '--date-policy', 'fixed', '--start', windows['train_start'], '--end', windows['train_end'],
            '--validation-start', windows['validation_start'], '--validation-end', windows['validation_end'],
            '--validation-top', '5', '--min-trades', str(min_trades), '--max-drawdown', '40',
            '--data-file', 'data_candle/btc_15m_data_2018_to_2026.csv', '--timeframe', '15m',
            '--excel-top', '10', '--top-n', '10', '--log-every', str(max(8, tests//8)),
            '--output-dir', str(out), '--runtime-events', str(out/'progress.jsonl')]
        if grid_override:
            command += ['--param-grid', str(directory/'source/active_grid.json')]
        out.mkdir(parents=True, exist_ok=True)
        dump(out/'command.json', command)
        log = VERIFY/f'stage_{stage:02d}_seed_{seed}.log'
        started = time.perf_counter()
        print(f'START stage={stage} seed={seed} tests={tests} log={log}', flush=True)
        with log.open('w', encoding='utf-8') as stream:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        if result.returncode:
            print(log.read_text(encoding='utf-8')[-5000:], flush=True)
            raise RuntimeError(f'Optimizer failed: {result.returncode}')
        dump(out/'completed.json', {'seconds': time.perf_counter()-started, 'returncode': 0})
        print(f'COMPLETE stage={stage} seed={seed} seconds={time.perf_counter()-started:.1f}', flush=True)


def audit_engine():
    before = json.loads((CAMPAIGN/'architecture_before.json').read_text(encoding='utf-8'))
    changes = [p for p, expected in before.items() if sha(ROOT/p) != expected]
    protocol = json.loads((CAMPAIGN/'protocol.json').read_text(encoding='utf-8'))
    data_unchanged = sha(ROOT/protocol['data_file']) == protocol['data_sha256']
    result = {'checked_existing_production_files': len(before), 'changed': changes,
              'market_input_unchanged': data_unchanged,
              'engine_unchanged': not changes,
              'existing_user_changes_preserved': subprocess.check_output(['git', 'status', '--short'], cwd=ROOT, text=True)}
    dump(CAMPAIGN/'architecture_after.json', result)
    if changes or not data_unchanged:
        raise RuntimeError(f'Existing production files changed: {changes}')
    print(f'Architecture audit: {len(before)} existing production files unchanged', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=int)
    parser.add_argument('--tests', type=int, default=48)
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--audit', action='store_true')
    parser.add_argument('--train-start', default='2020-01-01')
    parser.add_argument('--train-end', default='2024-01-01')
    parser.add_argument('--validation-start', default='2024-01-01')
    parser.add_argument('--validation-end', default='2025-01-01')
    parser.add_argument('--param-grid', type=Path)
    parser.add_argument('--min-trades', type=int, default=100)
    args = parser.parse_args()
    initialize()
    if args.stage:
        windows = {key: getattr(args, key) for key in
                   ('train_start', 'train_end', 'validation_start', 'validation_end')}
        run_stage(args.stage, args.tests, args.workers, windows, args.param_grid, args.min_trades)
    if args.audit:
        audit_engine()
