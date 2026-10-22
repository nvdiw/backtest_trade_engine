"""Eight focused warm starts, one strategy change, eight continued searches.

All fills/accounting/reporting use the public strategy and optimizer. Historical
studies stay immutable; 2026 is previously seen comparison data, never fresh OOS.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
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

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import dump, sha
from tools.research.range_evaluate import evaluate

CAMPAIGN = ROOT/'outputs/range_reversion/focused_evolution_20261021'
VERIFY = ROOT/'outputs/verification/range_focused_evolution_20261021'
PREVIOUS = ROOT/'outputs/range_reversion/indicators_20261021'
DATA = ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'
SEEDS = (101, 113, 127, 139, 151, 163, 179, 191)
WINDOWS = dict(train=('2022-01-01', '2025-01-01'),
               validation=('2025-01-01', '2026-01-01'),
               secondary=('2026-01-01', '2026-10-01'))


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def identity(params):
    from strategies.range_reversion.config import build_strategy_config
    params = asdict(build_strategy_config(params))
    params['optimize'] = False
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16], params


def initialize():
    for directory in (CAMPAIGN, VERIFY, ROOT/'outputs/_tmp'):
        directory.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'), TMP=str(ROOT/'outputs/_tmp'), PYTHONUTF8='1')
    if not (CAMPAIGN/'protocol.json').exists():
        tracked = subprocess.check_output(['git', 'ls-files', '*.py'], cwd=ROOT, text=True).splitlines()
        paths = [p for p in tracked if not p.startswith(('tests/', 'tools/', 'outputs/'))]
        dump(CAMPAIGN/'architecture_before.json', {p: sha(ROOT/p) for p in paths})
        dump(CAMPAIGN/'user_files_before.json', {p: sha(ROOT/p) for p in (
            'backtest_workbook_layout.py', 'reporting_job.py', 'backtest_chart_dashboard.py',
            'tests/test_backtest_workbook_layout.py', 'tests/test_monthly_equity_dashboard.py',
            'tests/test_backtest_chart_dashboard.py')})
        shutil.copyfile(PREVIOUS/'final/research_params.json', CAMPAIGN/'starting_params.json')
        dump(CAMPAIGN/'protocol.json', dict(created_utc=datetime.now(timezone.utc).isoformat(),
            data_sha256=sha(DATA), starting_parameter_sha256=sha(CAMPAIGN/'starting_params.json'),
            prior_report=str((PREVIOUS/'REPORT_FA.md').relative_to(ROOT)),
            windows=WINDOWS, independent_new_holdout=False,
            stages=['A: eight focused runs, current rules', 'B: eight continued focused runs after one explicit strategy change'],
            seeds=SEEDS, tests_per_run=512, runs_per_stage=8, leverage=5,
            risk_per_trade=.005, max_gross_exposure=2,
            costs=dict(fee_per_fill=.0005, slippage_per_fill=.0001, funding_per_8h_proxy=.00005),
            initialization='Four prior active validation leaders plus four prior training leaders; explicit --base-params for each local focused grid. Actual baseline evaluation verified in optimizer CSV.',
            shortlist='Top twelve training-return rows per run with >=250 trades and DD<=25%, plus warm-start parent and native validation candidates.',
            selection='Activity first (train>=250 and validation>=100), then positive return on BOTH train and validation, then maximize min(annualized three-year train return, one-year validation return), then validation net return. 2026 excluded from selection.',
            continued_parents='Top eight unique stage-A candidates by the frozen joint training/validation rule; rerun their parameters under new code before continuing.',
            robustness='Doubled costs and one-axis neighbors of the selected candidate, reported after selection without reselection.',
            source_change='One strategy-level rule change chosen and frozen only after all eight stage-A runs; no engine/core change.',
            acceptance='Improvement in activity, net return, drawdown, range trades/PF, doubled-cost behavior across common periods; show all losing seeds and previous-result deltas. No new-OOS claim.'))
    assert sha(DATA) == read(CAMPAIGN/'protocol.json')['data_sha256']


def initial_parents():
    target = CAMPAIGN/'initial_parents.json'
    if target.exists():
        return read(target)
    validation = [row for stage in (2, 3) for row in read(PREVIOUS/f'stage_{stage:02d}/validation_comparison.json')
                  if row['activity_qualified']]
    validation.sort(key=lambda row: row['net_return'], reverse=True)
    parents, seen = [], set()
    for row in validation:
        key, params = identity(read(PREVIOUS/'candidates'/row['key']/'params.json'))
        if key in seen:
            continue
        parents.append(dict(key=key, params=params, origin=dict(kind='prior_validation', source=row)))
        seen.add(key)
        if len(parents) == 4:
            break
    training = []
    for path in PREVIOUS.glob('stage_0[23]/seed_*/optimization_results.csv'):
        frame = pd.read_csv(path, usecols=['test_index', 'parameters_json', 'error', 'total_profit_percent', 'closed_trades', 'maximum_drawdown'])
        frame = frame[frame.error.isna() & (frame.closed_trades >= 250) & (frame.maximum_drawdown >= -25)]
        for _, row in frame.nlargest(12, 'total_profit_percent').iterrows():
            training.append((float(row.total_profit_percent), path, row))
    for profit, path, row in sorted(training, key=lambda item: item[0], reverse=True):
        key, params = identity(json.loads(row.parameters_json))
        if key in seen:
            continue
        parents.append(dict(key=key, params=params, origin=dict(kind='prior_training',
            file=str(path.relative_to(ROOT)), test_index=int(row.test_index), training_return=profit)))
        seen.add(key)
        if len(parents) == 8:
            break
    assert len(parents) == 8
    dump(target, parents)
    return parents


def local_grid(params, stage):
    from strategies.range_reversion.config import CANONICAL_PARAMETER_DOMAINS as domains
    grid = {}
    for name in ('bb_period', 'stop_atr_mult', 'max_hold_bars', 'cooldown_bars', 'stoch_period',
                 'stoch_smooth', 'stoch_extreme', 'entry_band_fraction', 'min_reward_r',
                 'min_target_percent', 'chop_period', 'min_choppiness'):
        values = sorted(domains[name])
        index = values.index(params[name])
        grid[name] = values[max(0, index-1):min(len(values), index+2)]
    grid.update(leverage=[5.], use_oscillator_entry=[True], use_chop_filter=[True],
        use_box_entry=[False], use_box_stop=[False], use_range_filter=[False],
        use_daily_range_filter=[False], use_reward_filter=[True],
        bb_std_mult=[2.], atr_period=[14], take_profit_r=[0.])
    if stage == 'B':
        grid['take_profit_r'] = [.5, .75, 1., 1.5]
    return grid


def source_files():
    paths = [p for p in (ROOT/'strategies/range_reversion').rglob('*') if p.suffix in ('.py', '.json')]
    paths += [ROOT/'indicators.py', ROOT/'strategies/_shared/presentation.py']
    return paths


def freeze(stage, parents):
    directory = CAMPAIGN/f'stage_{stage}'
    target = directory/'frozen.json'
    hashes = {str(p.relative_to(ROOT)): sha(p) for p in source_files()}
    if target.exists():
        saved = read(target)
        assert saved['source_sha256'] == hashes, 'Frozen stage code changed'
        assert saved['parents'] == parents, 'Frozen stage parents changed'
        for item in saved['runs']:
            assert sha(directory/item['grid']) == item['grid_sha256']
            assert sha(directory/item['base']) == item['base_sha256']
        return directory
    for path in source_files():
        destination = directory/'source'/path.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    runs = []
    for index, (seed, parent) in enumerate(zip(SEEDS, parents), 1):
        out = directory/f'run_{index:02d}'
        dump(out/'base_params.json', parent['params'])
        dump(out/'focused_grid.json', local_grid(parent['params'], stage))
        runs.append(dict(run=index, seed=seed, parent_key=parent['key'],
            base=str((out/'base_params.json').relative_to(directory)), base_sha256=sha(out/'base_params.json'),
            grid=str((out/'focused_grid.json').relative_to(directory)), grid_sha256=sha(out/'focused_grid.json')))
    dump(target, dict(stage=stage, tests_per_run=512, source_sha256=hashes, parents=parents, runs=runs,
        windows=WINDOWS, research_driver_sha256=sha(Path(__file__))))
    return directory


def run_stage(stage, workers=6, concurrent=2):
    parents = initial_parents() if stage == 'A' else read(CAMPAIGN/'stage_A/continued_parents.json')
    directory = freeze(stage, parents)

    def run(item):
        index, seed = item['run'], item['seed']
        out = directory/f'run_{index:02d}'
        if (out/'completed.json').exists():
            return
        command = [sys.executable, '-B', 'optimize.py', '--strategy', 'range_reversion',
            '--mode', 'smart', '--profile', 'focused', '--tests', '512', '--seed', str(seed),
            '--workers', str(workers), '--batch-size', str(workers*2),
            '--base-source', 'file', '--base-params', str(out/'base_params.json'),
            '--param-grid', str(out/'focused_grid.json'), '--date-policy', 'fixed',
            '--start', WINDOWS['train'][0], '--end', WINDOWS['train'][1],
            '--validation-start', WINDOWS['validation'][0], '--validation-end', WINDOWS['validation'][1],
            '--validation-top', '5', '--min-trades', '250', '--max-drawdown', '25',
            '--data-file', str(DATA), '--timeframe', '15m', '--excel-top', '10', '--top-n', '10',
            '--log-every', '64', '--output-dir', str(out), '--runtime-events', str(out/'progress.jsonl')]
        dump(out/'command.json', command)
        started = time.perf_counter()
        print(f'START stage={stage} run={index}/8 seed={seed} parent={item["parent_key"]}', flush=True)
        with (VERIFY/f'stage_{stage}_run_{index:02d}.log').open('w', encoding='utf-8') as log:
            process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if process.returncode:
            raise RuntimeError(f'Optimizer failed: stage={stage} run={index}')
        frame = pd.read_csv(out/'optimization_results.csv', usecols=['parameters_json', 'error'])
        assert len(frame) == 512 and frame.error.isna().all()
        assert frame.parameters_json.map(lambda p: json.loads(p)['leverage'] == 5).all()
        parent_key, parent_params = identity(read(out/'base_params.json'))
        baseline_matches = frame.parameters_json.map(lambda p: identity(json.loads(p))[0] == parent_key).sum()
        inherited_without_target = {k:v for k,v in parent_params.items() if k != 'take_profit_r'}
        inherited_matches = frame.parameters_json.map(lambda p:
            {k:v for k,v in identity(json.loads(p))[1].items() if k != 'take_profit_r'} == inherited_without_target).sum()
        # Stage B deliberately enables the new target; its direct parent is
        # replayed separately at target=0, then canonicalized into the new grid.
        if stage == 'A':
            assert baseline_matches >= 1, 'Warm-start parent was not actually evaluated'
        else:
            assert inherited_matches >= 1, 'Continued parent with active target was not evaluated'
        dump(out/'completed.json', dict(returncode=0, seconds=time.perf_counter()-started,
            training_evaluations=len(frame), exact_parent_evaluations=int(baseline_matches),
            inherited_parent_except_target_evaluations=int(inherited_matches)))
        print(f'COMPLETE stage={stage} run={index}/8 seconds={time.perf_counter()-started:.1f}', flush=True)

    with ThreadPoolExecutor(max_workers=concurrent) as pool:
        list(pool.map(run, read(directory/'frozen.json')['runs']))


def labels():
    target = CAMPAIGN/'causal_daily_regimes.csv'
    if not target.exists():
        shutil.copyfile(PREVIOUS/'causal_daily_regimes.csv', target)
    return pd.read_csv(target, index_col=0).regime.to_dict()


def measure(params, window, path):
    return read(path) if Path(path).exists() else evaluate(params, *WINDOWS[window], labels(), Path(path))


def ranking(row):
    return (row.get('eligible_new_rule', True), row['active'], row['positive_both'],
            row['worst_annual_return'], row['validation_return'])


def review(stage, partial=False):
    directory = CAMPAIGN/f'stage_{stage}'
    candidates = {}
    for item in read(directory/'frozen.json')['runs']:
        out = directory/f'run_{item["run"]:02d}'
        if not (out/'completed.json').exists():
            if partial:
                continue
            raise ValueError('All eight runs must complete before final review')
        frame = pd.read_csv(out/'optimization_results.csv', usecols=[
            'test_index', 'parameters_json', 'result_json', 'total_profit_percent',
            'closed_trades', 'maximum_drawdown', 'error'])
        frame = frame[frame.error.isna() & (frame.closed_trades >= 250) & (frame.maximum_drawdown >= -25)]
        for _, row in frame.nlargest(12, 'total_profit_percent').iterrows():
            key, params = identity(json.loads(row.parameters_json))
            candidates.setdefault(key, dict(key=key, params=params, training=json.loads(row.result_json),
                origin=dict(stage=stage, run=item['run'], test_index=int(row.test_index), method='training_return_shortlist')))
        for record in read(out/'validation_results.json'):
            key, params = identity(record['params'])
            candidates.setdefault(key, dict(key=key, params=params,
                origin=dict(stage=stage, run=item['run'], test_index=record.get('index'), method='native_validation_candidate')))
        key, params = identity(read(out/'base_params.json'))
        candidates.setdefault(key, dict(key=key, params=params,
            origin=dict(stage=stage, run=item['run'], method='carried_parent_control')))
    prefix = 'partial_' if partial else ''
    shortlist = directory/f'{prefix}shortlist.json'
    if shortlist.exists() and not partial:
        assert read(shortlist) == list(candidates.values())
    else:
        dump(shortlist, list(candidates.values()))
    rows = []
    for candidate in candidates.values():
        params, key = candidate['params'], candidate['key']
        root = directory/'candidates'/key
        dump(root/'params.json', params)
        train_path = root/'train.json'
        if candidate.get('training') and not train_path.exists():
            result = candidate['training']
            dump(train_path, {k: result[k] for k in ('total_profit_percent', 'closed_trades', 'maximum_drawdown', 'profit_factor')})
        training = measure(params, 'train', train_path)
        validation = measure(params, 'validation', root/'validation.json')
        train_return, val_return = training['total_profit_percent'], validation['total_profit_percent']
        annual_train = ((1+train_return/100)**(1/3)-1)*100
        active = (training['closed_trades'] >= 250 and validation['closed_trades'] >= 100
                  and training['maximum_drawdown'] >= -25 and validation['maximum_drawdown'] >= -15)
        group = validation['regime_groups'].get('range', {})
        row = dict(key=key, origin=candidate['origin'], active=bool(active),
            eligible_new_rule=stage != 'B' or params['take_profit_r'] > 0,
            positive_both=bool(train_return > 0 and val_return > 0), train_return=train_return,
            train_annual_return=annual_train, training_trades=training['closed_trades'],
            validation_return=val_return, validation_trades=validation['closed_trades'],
            validation_dd=validation['maximum_drawdown'], validation_pf=validation['profit_factor'],
            worst_annual_return=min(annual_train, val_return),
            range_trades=group.get('trades', 0), range_net_pnl=group.get('net_pnl', 0), range_pf=group.get('profit_factor'))
        rows.append(row)
        print(json.dumps(row), flush=True)
    rows.sort(key=ranking, reverse=True)
    dump(directory/f'{prefix}comparison.json', rows)
    pd.DataFrame(rows).drop(columns=['origin']).to_csv(directory/f'{prefix}comparison.csv', index=False)
    if not partial:
        selection = directory/'selection_before_secondary.json'
        value = dict(selected=rows[0], params_sha256=sha(directory/'candidates'/rows[0]['key']/'params.json'),
                     rule=read(CAMPAIGN/'protocol.json')['selection'], independent_new_holdout=False)
        if selection.exists():
            assert read(selection) == value
        else:
            dump(selection, value)
        if stage == 'A':
            parents = [dict(key=row['key'], params=read(directory/'candidates'/row['key']/'params.json'),
                            origin=dict(kind='stage_A_joint_training_validation', metrics=row)) for row in rows[:8]]
            assert len(parents) == 8
            target = directory/'continued_parents.json'
            if target.exists():
                assert read(target) == parents
            else:
                dump(target, parents)
    return rows


def audit():
    before = read(CAMPAIGN/'architecture_before.json')
    changed = [p for p, expected in before.items() if sha(ROOT/p) != expected]
    user = read(CAMPAIGN/'user_files_before.json')
    user_changed = [p for p, expected in user.items() if sha(ROOT/p) != expected]
    result = dict(existing_core_files_checked=len(before), existing_core_files_changed=changed,
        financial_execution_reporting_core_unchanged=not changed, user_files_unchanged=not user_changed,
        input_data_unchanged=sha(DATA)==read(CAMPAIGN/'protocol.json')['data_sha256'])
    if (CAMPAIGN/'stage_B/frozen.json').exists():
        first, second = (read(CAMPAIGN/f'stage_{stage}/frozen.json')['source_sha256'] for stage in ('A', 'B'))
        strategy_changes = sorted(p.replace('\\', '/') for p in set(first) | set(second)
                                  if first.get(p) != second.get(p))
        result['strategy_source_changes_between_phases'] = strategy_changes
        result['one_strategy_config_change_only'] = strategy_changes == ['strategies/range_reversion/config.py']
        assert result['one_strategy_config_change_only']
    dump(CAMPAIGN/'architecture_after.json', result)
    assert not changed and not user_changed and result['input_data_unchanged']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=('A', 'B'))
    parser.add_argument('--review', choices=('A', 'B'))
    parser.add_argument('--partial', action='store_true')
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--concurrent', type=int, default=2)
    parser.add_argument('--audit', action='store_true')
    args = parser.parse_args()
    initialize()
    if args.stage:
        run_stage(args.stage, args.workers, args.concurrent)
    if args.review:
        review(args.review, args.partial)
    if args.audit:
        print(json.dumps(audit()), flush=True)
