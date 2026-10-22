"""Second range study: active oscillator entries, common engine, frozen evidence."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import dump, sha, SEEDS

CAMPAIGN = ROOT/'outputs/range_reversion/indicators_20261021'
VERIFY = ROOT/'outputs/verification/range_indicators_20261021'
DATA = ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'


def initialize():
    for directory in (CAMPAIGN, VERIFY, ROOT/'outputs/_tmp'):
        directory.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'), TMP=str(ROOT/'outputs/_tmp'), PYTHONUTF8='1')
    if not (CAMPAIGN/'architecture_before.json').exists():
        tracked = subprocess.check_output(['git', 'ls-files', '*.py'], cwd=ROOT, text=True).splitlines()
        paths = [p for p in tracked if not p.startswith(('tests/', 'tools/', 'outputs/'))]
        dump(CAMPAIGN/'architecture_before.json', {p: sha(ROOT/p) for p in paths})
        dump(CAMPAIGN/'user_files_before.json', {p: sha(ROOT/p) for p in (
            'backtest_workbook_layout.py', 'reporting_job.py', 'backtest_chart_dashboard.py',
            'tests/test_backtest_workbook_layout.py', 'tests/test_monthly_equity_dashboard.py',
            'tests/test_backtest_chart_dashboard.py')})
    if not (CAMPAIGN/'protocol.json').exists():
        dump(CAMPAIGN/'protocol.json', {
            'created_utc': datetime.now(timezone.utc).isoformat(), 'data_sha256': sha(DATA),
            'leverage': 5, 'risk_per_trade': .005, 'max_gross_exposure': 2,
            'train': ['2022-01-01', '2025-01-01'],
            'adaptive_validation': ['2025-01-01', '2026-01-01'],
            'secondary_check_already_seen_in_prior_campaign': ['2026-01-01', '2026-10-01'],
            'independent_new_holdout': None, 'seeds': SEEDS,
            'training_minimum_trades': 250, 'validation_activity_target': 100,
            'selection': 'Freeze top 12 unique training-return candidates per seed, training trades >=250 and drawdown <=25%; compare validation net return subject to >=100 validation trades. Include optimizer validation winners. No changes to engine scores.',
            'strong_target': {'validation_net_return_percent': 8, 'validation_trades': 100,
                'secondary_trades': 75, 'secondary_net_return_positive': True,
                'maximum_drawdown_percent': 15, 'range_profit_factor': 1.2,
                'double_cost_net_return_positive': True},
            'costs': {'fee_per_fill': .0005, 'slippage_per_fill': .0001, 'funding_per_8h_proxy': .00005},
            'indicator_references': [
                'https://www.tradingview.com/support/solutions/43000592285-stochastic-slow-strategy/',
                'https://www.tradingview.com/support/solutions/43000501980-choppiness-index-chop/'],
            'allowed_shared_changes': ['indicators.py', 'strategies/_shared/presentation.py'],
        })


def stage_grid(stage):
    grid = dict(leverage=[5.], use_oscillator_entry=[True],
        use_box_entry=[False], use_box_stop=[False], use_daily_range_filter=[False],
        use_range_filter=[False], use_reward_filter=[True],
        bb_period=[60, 100, 160, 240], bb_std_mult=[2.], atr_period=[14],
        stop_atr_mult=[2., 3., 4., 5.], take_profit_r=[0.],
        max_hold_bars=[48, 96, 192], cooldown_bars=[2, 8, 12],
        stoch_period=[7, 14, 28, 42], stoch_smooth=[1, 3], stoch_signal_period=[3],
        stoch_extreme=[20., 30., 40.], entry_band_fraction=[.25, .5, .75, 1.],
        min_reward_r=[.5, .75, 1.], min_target_percent=[.15, .25, .5],
        use_chop_filter=[False], chop_period=[96], min_choppiness=[45.])
    if stage >= 2:
        grid.update(use_chop_filter=[True], chop_period=[48, 96, 192, 384],
                    min_choppiness=[40., 45., 50., 55., 60.])
    if stage == 3:
        # Frozen from stage 2 seed 11's TRAINING result, before full validation.
        # Same entry/exit code: only a denser, longer local parameter search.
        grid.update(bb_period=[80, 100, 120, 160, 180], stop_atr_mult=[4., 5.],
            max_hold_bars=[64, 96, 144], cooldown_bars=[4, 8, 12],
            stoch_period=[14, 21, 28, 42], stoch_smooth=[3, 5],
            entry_band_fraction=[.25, .5, .75], min_reward_r=[.5, .75, 1.],
            chop_period=[48, 96], min_choppiness=[40., 45., 50.])
    return grid


def run_stage(stage, tests, workers):
    from strategies.range_reversion.config import build_strategy_config
    directory = CAMPAIGN/f'stage_{stage:02d}'
    frozen = directory/'frozen.json'
    files = [ROOT/'indicators.py', ROOT/'strategies/_shared/presentation.py']
    files += [p for p in (ROOT/'strategies/range_reversion').rglob('*')
              if p.suffix in ('.py', '.json')]
    hashes = {str(p.relative_to(ROOT)): sha(p) for p in files}
    if not frozen.exists():
        for path in files:
            target = directory/'source'/path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        dump(directory/'grid.json', stage_grid(stage))
        dump(frozen, {'stage': stage, 'tests_per_seed': tests, 'seeds': SEEDS,
            'source_sha256': hashes, 'grid_sha256': sha(directory/'grid.json'),
            'defaults': asdict(build_strategy_config())})
    else:
        pinned = json.loads(frozen.read_text(encoding='utf-8'))
        if pinned['source_sha256'] != hashes or pinned['tests_per_seed'] != tests:
            raise ValueError('Frozen stage source/budget changed; use a new stage')
        if pinned['grid_sha256'] != sha(directory/'grid.json'):
            raise ValueError('Frozen grid changed')
    for seed in SEEDS:
        out = directory/f'seed_{seed}'
        if (out/'completed.json').exists():
            continue
        out.mkdir(parents=True, exist_ok=True)
        command = [sys.executable, '-B', 'optimize.py', '--strategy', 'range_reversion',
            '--mode', 'smart', '--tests', str(tests), '--profile', 'focused',
            '--param-grid', str(directory/'grid.json'), '--seed', str(seed),
            '--workers', str(workers), '--batch-size', str(workers*2),
            '--date-policy', 'fixed', '--start', '2022-01-01', '--end', '2025-01-01',
            '--validation-start', '2025-01-01', '--validation-end', '2026-01-01',
            '--validation-top', '5', '--min-trades', '250', '--max-drawdown', '25',
            '--data-file', str(DATA), '--timeframe', '15m', '--excel-top', '10',
            '--top-n', '10', '--log-every', str(max(8, tests//8)),
            '--output-dir', str(out), '--runtime-events', str(out/'progress.jsonl')]
        dump(out/'command.json', command)
        started = time.perf_counter()
        print(f'START stage={stage} seed={seed} tests={tests}', flush=True)
        with (VERIFY/f'stage_{stage:02d}_seed_{seed}.log').open('w', encoding='utf-8') as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f'Optimizer failed: stage {stage}, seed {seed}; see verification log')
        dump(out/'completed.json', {'seconds': time.perf_counter()-started, 'returncode': 0})
        print(f'COMPLETE stage={stage} seed={seed} seconds={time.perf_counter()-started:.1f}', flush=True)


def audit():
    before = json.loads((CAMPAIGN/'architecture_before.json').read_text(encoding='utf-8'))
    changed = [p for p, expected in before.items() if sha(ROOT/p) != expected]
    allowed = ['indicators.py', 'strategies/_shared/presentation.py']
    user = json.loads((CAMPAIGN/'user_files_before.json').read_text(encoding='utf-8'))
    user_changed = [p for p, expected in user.items() if sha(ROOT/p) != expected]
    protocol = json.loads((CAMPAIGN/'protocol.json').read_text(encoding='utf-8'))
    result = dict(checked_production_files=len(before), changed=changed,
        financial_execution_reporting_core_unchanged=not set(changed)-set(allowed),
        user_files_unchanged=not user_changed, data_unchanged=sha(DATA)==protocol['data_sha256'])
    dump(CAMPAIGN/'architecture_after.json', result)
    assert result['financial_execution_reporting_core_unchanged'] and not user_changed and result['data_unchanged']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=int, choices=(1, 2, 3))
    parser.add_argument('--tests', type=int, default=192)
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--audit', action='store_true')
    args = parser.parse_args()
    initialize()
    if args.stage:
        run_stage(args.stage, args.tests, args.workers)
    if args.audit:
        print(json.dumps(audit()), flush=True)
