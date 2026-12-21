"""Strategy rebuild, one serial 5000-candidate public smart optimization.

No duplicate trading ledger: fills, sizing, costs and delivery use the engine.
Earlier campaigns and their frozen research drivers are never rewritten.
"""
from dataclasses import asdict
from datetime import datetime, timezone
import argparse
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
from strategies.range_reversion.config import build_strategy_config

CAMPAIGN = ROOT/'outputs/range_reversion/rejection_rebuild_fast_5000_20261022'
VERIFY = ROOT/'outputs/verification/range_rejection_fast_5000_20261022'
DATA = ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'
WINDOWS = dict(train=('2018-01-01', '2025-01-01'), validation=('2025-01-01', '2026-01-01'),
               secondary=('2026-01-01', '2026-10-01'), full=('2018-01-01', '2026-10-01'))
KEYS = ('total_profit_percent', 'closed_trades', 'maximum_drawdown', 'profit_factor', 'final_balance')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def identity(params):
    params = asdict(build_strategy_config(params))
    params['optimize'] = False
    key = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16]
    return key, params


def source_files():
    return [path for path in (ROOT/'strategies/range_reversion').rglob('*') if path.suffix in ('.py', '.json')]


def initialize():
    for path in (CAMPAIGN, VERIFY, ROOT/'outputs/_tmp'):
        path.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'), TMP=str(ROOT/'outputs/_tmp'), PYTHONUTF8='1',
                      OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    assert sha(DATA) == read(CAMPAIGN/'before/manifest.json')['data_sha256']


def labels():
    return pd.read_csv(CAMPAIGN/'causal_daily_regimes.csv', index_col=0).regime.to_dict()


def scenario(params, bounds, target):
    return read(target) if target.exists() else evaluate(params, *bounds, labels(), target)


def base_params():
    old = read(CAMPAIGN/'starting_params.json')
    return identity({**old, 'use_oscillator_entry': False, 'use_chop_filter': False,
        'use_box_entry': False, 'use_box_stop': False, 'use_range_filter': False,
        'use_daily_range_filter': False, 'use_rejection_entry': True,
        'bb_period': 60, 'bb_std_mult': 2., 'atr_period': 14, 'stop_atr_mult': 2.5,
        'take_profit_r': 0., 'max_hold_bars': 48, 'cooldown_bars': 4,
        'use_reward_filter': True, 'min_reward_r': 1., 'min_target_percent': .25,
        'max_mean_drift_atr': 1., 'slope_lookback': 8,
        'rejection_efficiency_period': 48, 'rejection_max_efficiency': .35,
        'rejection_rsi_period': 3, 'rejection_rsi_limit': 30.,
        'rejection_close_fraction': .6, 'rejection_cost_multiple': 3.,
        'rejection_escape_efficiency': .7, 'rejection_stall_bars': 12})[1]


def grid():
    return dict(leverage=[5.], use_rejection_entry=[True], use_oscillator_entry=[False],
        use_chop_filter=[False], use_box_entry=[False], use_box_stop=[False],
        use_range_filter=[False], use_daily_range_filter=[False], use_reward_filter=[True],
        bb_period=[20, 30, 40, 60, 80, 100, 120, 160, 220],
        bb_std_mult=[1.25, 1.5, 1.75, 2., 2.25], atr_period=[10, 14, 20, 28],
        stop_atr_mult=[1.5, 2., 2.5, 3.], take_profit_r=[0., .75, 1., 1.5],
        max_hold_bars=[16, 24, 32, 48, 64, 96], cooldown_bars=[0, 2, 4, 8],
        min_reward_r=[.5, .75, 1., 1.25, 1.5], min_target_percent=[.15, .25, .5],
        max_mean_drift_atr=[.5, 1., 2., 4.], slope_lookback=[4, 8, 16], max_adx=[15., 20., 25., 30., 35., 40.],
        rejection_efficiency_period=[24, 48, 96, 192], rejection_max_efficiency=[.2, .35, .5, .65],
        rejection_rsi_period=[2, 3, 5, 7, 14, 21], rejection_rsi_limit=[20., 30., 35., 40., 45., 49.],
        rejection_close_fraction=[.5, .6, .75], rejection_cost_multiple=[2., 3., 4.],
        rejection_escape_efficiency=[.55, .7, .85, 1.], rejection_stall_bars=[4, 8, 12, 24])


def prepare():
    target = CAMPAIGN/'protocol.json'
    if target.exists():
        saved = read(target)
        assert saved['source_sha256'] == {str(path.relative_to(ROOT)): sha(path) for path in source_files()}
        assert saved['base_sha256'] == sha(CAMPAIGN/'run_01/base_params.json')
        assert saved['grid_sha256'] == sha(CAMPAIGN/'run_01/focused_grid.json')
        return
    assert read(CAMPAIGN/'performance_parity.json')['all_financial_metrics_equal']
    params = base_params()
    dump(CAMPAIGN/'run_01/base_params.json', params)
    dump(CAMPAIGN/'run_01/focused_grid.json', grid())
    for path in source_files():
        destination = CAMPAIGN/'source'/path.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    shutil.copyfile(Path(__file__), CAMPAIGN/'research_driver.py')
    dump(target, dict(created_utc=datetime.now(timezone.utc).isoformat(), tests_per_run=5000,
        runs=1, mode='smart', profile='focused', seed=401, workers=6, concurrent_runs=1,
        leverage=5, risk_per_trade=.005, max_gross_exposure=2,
        costs=dict(fee_per_fill=.0005, slippage_per_fill=.0001, funding_per_8h_proxy=.00005),
        windows=WINDOWS, data_sha256=sha(DATA), independent_new_holdout=False,
        base_sha256=sha(CAMPAIGN/'run_01/base_params.json'),
        grid_sha256=sha(CAMPAIGN/'run_01/focused_grid.json'),
        source_sha256={str(path.relative_to(ROOT)): sha(path) for path in source_files()},
        research_driver_sha256=sha(Path(__file__)),
        performance_parity_sha256=sha(CAMPAIGN/'performance_parity.json'),
        model='Prior-candle Bollinger edges, confirmed directional rejection and recovery from previous fast-RSI extreme; ADX plus previous-candle efficiency and normalized mean-drift gate; remaining mean distance must cover ATR reward and modeled cost hurdle; mean target frozen at entry; losing-trade timeout and adverse regime escape; optional existing-engine R target.',
        change_limits='Strategy package only; indicators reused from root indicators.py; no changes to common execution, account, sizing, fees, leverage, reporting or renderer.',
        shortlist='Top 24 training returns with >=600 trades and DD<=25%; native validation candidates; explicit new-rule base. Old starting strategy is a comparison control, never a new-rule candidate.',
        selection='Among rebuilt candidates: activity (train>=600 and val>=100, train DD<=25 and val DD<=15), positive return on BOTH, then maximize min(seven-year train annualized return, 2025 val return), then val return. Freeze before 2026/full comparisons.',
        adoption='No acceptance merely because a candidate ranks first. Report qualified/failed status explicitly and retain all losses; test 2026, costs and neighbors after selection without reselection.',
        caveat='All historical periods have been seen before. 2025 is adaptive selection; 2026 is previously seen comparison data. No fresh holdout claim.'))


def preflight():
    from strategies.range_reversion import strategy as plugin
    target = CAMPAIGN/'preflight.json'
    if target.exists():
        return read(target)
    old, saved = read(CAMPAIGN/'starting_params.json'), read(CAMPAIGN/'before/baseline_results.json')
    rows = []
    for name in ('train', 'validation', 'secondary'):
        actual = plugin.run({**old, 'optimize': True}, *WINDOWS[name])
        parity = {key: bool(actual[key] == saved[name][key]) for key in KEYS}
        assert all(parity.values()), (name, parity)
        rows.append(dict(window=name, equal=parity))
    new = scenario(base_params(), WINDOWS['train'], CAMPAIGN/'preflight_new_training.json')
    result = dict(old_model_parity=rows, new_training={key: new[key] for key in KEYS},
                  new_validation_used=False, new_secondary_used=False)
    dump(target, result)
    print('PREFLIGHT '+json.dumps(result), flush=True)
    return result


def optimize():
    prepare()
    target = CAMPAIGN/'run_01/completed.json'
    if target.exists():
        return
    out = CAMPAIGN/'run_01'
    command = [sys.executable, '-B', 'optimize.py', '--strategy', 'range_reversion',
        '--mode', 'smart', '--profile', 'focused', '--tests', '5000', '--seed', str(read(CAMPAIGN/'protocol.json')['seed']),
        '--workers', '6', '--batch-size', '12', '--base-source', 'file',
        '--base-params', str(out/'base_params.json'), '--param-grid', str(out/'focused_grid.json'),
        '--date-policy', 'fixed', '--start', WINDOWS['train'][0], '--end', WINDOWS['train'][1],
        '--validation-start', WINDOWS['validation'][0], '--validation-end', WINDOWS['validation'][1],
        '--validation-top', '8', '--min-trades', '600', '--max-drawdown', '25',
        '--data-file', str(DATA), '--timeframe', '15m', '--excel-top', '10', '--top-n', '10',
        '--log-every', '250', '--output-dir', str(out), '--runtime-events', str(out/'progress.jsonl')]
    if (out/'optimization_results.csv').exists():
        command.append('--resume')
    dump(out/'command.json', command)
    print('START smart 5000 | serial 6 workers | 2018..2024', flush=True)
    started = time.perf_counter()
    with (VERIFY/'optimizer_5000.log').open('a', encoding='utf-8') as log:
        process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    assert process.returncode == 0, 'Public optimizer failed; inspect preserved log'
    counts = validate_optimizer_records(out)
    dump(target, dict(**counts, seconds=time.perf_counter()-started))
    print('COMPLETE optimizer 5000', flush=True)


def validate_optimizer_records(out):
    frame = pd.read_csv(out/'optimization_results.csv', usecols=['parameters_json', 'error'])
    assert len(frame) == 5000 and frame.error.isna().all()
    base = read(out/'base_params.json')
    keys = set()
    for raw in frame.parameters_json:
        key, params = identity(json.loads(raw))
        assert params['use_rejection_entry'] and not params['use_oscillator_entry']
        assert all(params[name] == base[name] for name in ('leverage', 'risk_per_trade',
            'max_gross_exposure', 'balance', 'trade_amount_percent', 'fee_rate', 'slippage_rate', 'funding_rate_per_8h'))
        keys.add(key)
    assert len(keys) == 5000 and identity(base)[0] in keys
    return dict(evaluations=5000, unique_parameters=5000, errors=0, leverage=5,
                exact_base_evaluated=True)


def recover_reporting():
    """Rebuild only presentation after the completed optimizer's dashboard failure.

    The process-local adapter normalizes the scatter plot's objective column;
    it never changes optimizer evidence, rankings, selection or engine sources.
    """
    prepare()
    out = CAMPAIGN/'run_01'
    counts = validate_optimizer_records(out)
    summary = read(out/'optimization_summary.json')
    validation = read(out/'validation_results.json')
    assert summary['completed_tests'] == summary['requested_tests'] == 5000
    assert len(validation) == 8 and all(row['error'] is None for row in validation)
    log = (VERIFY/'optimizer_5000.log').read_text(encoding='utf-8')
    assert 'SMART COMPLETE | 5,000 new' in log and 'analytics_dashboard.py' in log
    assert any(message in log for message in (
        "TypeError: '<' not supported between instances of 'str' and 'float'",
        "TypeError: '<' not supported between instances of 'float' and 'str'"))
    preserved = ('optimization_results.csv', 'validation_results.json', 'optimization_summary.json',
                 'best_params.json', 'top_results.json', 'base_params.json', 'focused_grid.json')
    hashes = {name: sha(out/name) for name in preserved}
    target = out/'reporting_recovery.json'
    if target.exists():
        saved = read(target)
        assert saved['evidence_sha256'] == hashes and Path(saved['analytics_output']).is_dir()
        return
    import analytics_dashboard
    from optimization_analytics import build_report
    from live_progress import LiveProgress
    original = analytics_dashboard.chart_tables
    normalization = []
    def typed_chart_tables(snapshot):
        tables = original(snapshot)
        if 'candidate_risk_reward' not in tables:
            return tables
        points = tables['candidate_risk_reward'].copy()
        if 'objective_score' in points:
            values = points['objective_score']
            numeric = pd.to_numeric(values, errors='coerce').replace([np.inf, -np.inf], np.nan)
            normalization.append(dict(rows=len(points), numeric=int(numeric.notna().sum()),
                unavailable=int(numeric.isna().sum())))
            points['objective_score'] = numeric
        tables['candidate_risk_reward'] = points
        return tables
    analytics_dashboard.chart_tables = typed_chart_tables
    try:
        output = build_report(out, excel=True, progress=LiveProgress(
            events_path=out/'reporting_recovery_events.jsonl'))
    finally:
        analytics_dashboard.chart_tables = original
    assert hashes == {name: sha(out/name) for name in preserved}
    assert (output/'report/optimization_report.xlsx').is_file()
    dump(target, dict(created_utc=datetime.now(timezone.utc).isoformat(),
        original_optimizer_exit_success=False, optimizer_calculations_complete=True,
        original_failure_log=str(VERIFY/'optimizer_5000.log'),
        adapter='Process-local numeric coercion of scatter objective_score only; missing/nonfinite values stay unavailable. No ranking, raw record, strategy or engine edit.',
        normalization=normalization, evidence_sha256=hashes, analytics_output=str(output)))
    dump(out/'completed.json', dict(**counts, seconds=summary['elapsed_seconds'],
        original_optimizer_exit_success=False, reporting_recovered=True,
        reporting_recovery=str(target), native_validation_candidates=8))
    print('RECOVERED 5000 completed calculations and analytics; no candidate rerun', flush=True)


def review():
    destination = CAMPAIGN/'selection_before_secondary.json'
    if destination.exists():
        return read(destination)
    assert (CAMPAIGN/'run_01/completed.json').exists()
    frame = pd.read_csv(CAMPAIGN/'run_01/optimization_results.csv', usecols=['test_index',
        'parameters_json', 'result_json', 'total_profit_percent', 'closed_trades', 'maximum_drawdown', 'error'])
    valid = frame[frame.error.isna() & (frame.closed_trades >= 600) & (frame.maximum_drawdown >= -25)]
    candidates = {}
    for _, row in valid.nlargest(24, 'total_profit_percent').iterrows():
        key, params = identity(json.loads(row.parameters_json))
        candidates[key] = dict(key=key, params=params, training=json.loads(row.result_json),
                              origin=dict(test_index=int(row.test_index), method='training_shortlist'))
    for row in read(CAMPAIGN/'run_01/validation_results.json'):
        key, params = identity(row['params'])
        candidates.setdefault(key, dict(key=key, params=params, origin=dict(method='native_validation')))
    key, params = identity(read(CAMPAIGN/'run_01/base_params.json'))
    candidates.setdefault(key, dict(key=key, params=params, origin=dict(method='new_base_control')))
    assert all(row['params']['use_rejection_entry'] for row in candidates.values())
    dump(CAMPAIGN/'shortlist.json', list(candidates.values()))
    rows = []
    for i, candidate in enumerate(candidates.values(), 1):
        out = CAMPAIGN/'candidates'/candidate['key']
        dump(out/'params.json', candidate['params'])
        if candidate.get('training') and not (out/'train.json').exists():
            dump(out/'train.json', {key: candidate['training'][key] for key in KEYS})
        train = scenario(candidate['params'], WINDOWS['train'], out/'train.json')
        val = scenario(candidate['params'], WINDOWS['validation'], out/'validation.json')
        annual = (max(0., 1+train['total_profit_percent']/100)**(1/7)-1)*100
        row = dict(key=candidate['key'], origin=candidate['origin'],
            active=bool(train['closed_trades'] >= 600 and val['closed_trades'] >= 100
                and train['maximum_drawdown'] >= -25 and val['maximum_drawdown'] >= -15),
            positive_both=bool(train['total_profit_percent'] > 0 and val['total_profit_percent'] > 0),
            train_return=train['total_profit_percent'], train_trades=train['closed_trades'],
            train_dd=train['maximum_drawdown'], train_annual_return=annual,
            validation_return=val['total_profit_percent'], validation_trades=val['closed_trades'],
            validation_dd=val['maximum_drawdown'], worst_annual_return=min(annual, val['total_profit_percent']))
        rows.append(row)
        print(f'REVIEW {i}/{len(candidates)} '+json.dumps(row), flush=True)
    rows.sort(key=lambda row: (row['active'], row['positive_both'], row['worst_annual_return'], row['validation_return']), reverse=True)
    dump(CAMPAIGN/'selection_comparison.json', rows)
    pd.DataFrame(rows).to_csv(CAMPAIGN/'selection_comparison.csv', index=False)
    selected = rows[0]
    dump(CAMPAIGN/'final/selected/params.json', read(CAMPAIGN/'candidates'/selected['key']/'params.json'))
    dump(CAMPAIGN/'final/starting/params.json', read(CAMPAIGN/'starting_params.json'))
    result = dict(selected=selected, new_candidate_qualifies=bool(selected['active'] and selected['positive_both']),
        candidates=len(rows), params_sha256=sha(CAMPAIGN/'final/selected/params.json'),
        created_utc=datetime.now(timezone.utc).isoformat(), independent_new_holdout=False,
        source_sha256=read(CAMPAIGN/'protocol.json')['source_sha256'])
    dump(destination, result)
    print('FROZEN '+json.dumps(result), flush=True)
    return result


def audit():
    before = read(CAMPAIGN/'before/architecture.json')
    # Ownership, not Git tracking, separates the intentionally edited strategy
    # from execution/reporting core. The untouched frozen model is checked below.
    core = {name: expected for name, expected in before.items()
            if not name.replace('\\', '/').startswith('strategies/range_reversion/')}
    changed = [name for name, expected in core.items() if sha(ROOT/name) != expected]
    after = {str(path.relative_to(ROOT)): sha(path) for path in source_files()}
    frozen = read(CAMPAIGN/'protocol.json')['source_sha256']
    assert after == frozen, 'Frozen strategy drifted'
    previous = read(CAMPAIGN/'before/strategy_source_sha256.json')
    modified = [name.replace('\\', '/') for name in set(previous) | set(after)
        if previous.get(name) != after.get(name) and name in after]
    result = dict(core_and_user_files_checked=len(core), original_snapshot_entries=len(before),
        core_and_user_files_changed=changed,
        modified_strategy_files=sorted(modified), data_unchanged=sha(DATA)==read(CAMPAIGN/'protocol.json')['data_sha256'])
    assert not changed and result['data_unchanged']
    dump(CAMPAIGN/'architecture_after.json', result)
    return result


def native_report(params, name, expected):
    directory = CAMPAIGN/'final/selected'
    out = directory/f'{name}_backtest'
    command = [sys.executable, '-B', '-m', 'strategies.range_reversion', '--params-file', str(directory/'params.json'),
        '--start', WINDOWS[name][0], '--end', WINDOWS[name][1], '--no-show-chart',
        '--output-dir', str(out), '--result-json', str(directory/f'{name}_normal_result.json'),
        '--runtime-events', str(directory/f'{name}_runtime_events.jsonl')]
    dump(directory/f'{name}_normal_command.json', command)
    if not (directory/f'{name}_normal_result.json').exists():
        with (VERIFY/f'{name}_native_reports.log').open('w', encoding='utf-8') as log:
            process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        assert process.returncode == 0
    actual = read(directory/f'{name}_normal_result.json')
    parity = {key: dict(normal=actual[key], optimizer=expected[key], equal=actual[key]==expected[key]) for key in
              ('total_profit_percent', 'closed_trades', 'maximum_drawdown', 'final_balance')}
    assert all(item['equal'] for item in parity.values())
    required = ['chart.png', 'chart.html', 'chart.data.json', 'report_index.html', 'run_report.xlsx',
                'run_summary.csv', 'run.log', 'trades/data_orders.csv', 'trades/data_orders.xlsx']
    assert all((out/path).is_file() and (out/path).stat().st_size for path in required)
    payload = read(Path(actual['chart_data_file']))
    panels = {series for panel in payload['panels'] for series in panel['series']}
    assert {'rejection_rsi', 'rejection_efficiency', 'rejection_drift_atr'} <= panels
    if expected['closed_trades']:
        assert any(v is not None for v in payload['overlays']['frozen_reversion_target'])
    if name == 'secondary':
        from chart_renderer import write_png
        end = min(len(payload['times']), max((e['bar'] for e in payload['events']), default=400)+97)
        view = dict(payload, times=payload['times'][:end], title=payload['title']+' | trade view; full-run statistics',
                    events=[e for e in payload['events'] if e['bar'] < end])
        write_png(view, directory/'trade_inspection.png', min(end, 500))
    result = dict(parity=parity, required=required, indicators_present=True,
                  frozen_mean_overlay_present=True, bars=len(payload['times']))
    dump(directory/f'{name}_delivery_verification.json', result)
    return result


def finalize():
    selection = review()
    assert sha(CAMPAIGN/'final/selected/params.json') == selection['params_sha256']
    models = {name: read(CAMPAIGN/f'final/{name}/params.json') for name in ('starting', 'selected')}
    scenarios, rows, yearly = {}, [], []
    for model, params in models.items():
        directory = CAMPAIGN/'final'/model
        scenarios[model] = {}
        for name, bounds in WINDOWS.items():
            scenarios[model][name] = scenario(params, bounds, directory/f'{name}.json')
        for name in ('validation', 'secondary', 'full'):
            costs = {**params, **{key: 2*params[key] for key in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h')}}
            scenarios[model][name+'_double_cost'] = scenario(costs, WINDOWS[name], directory/f'{name}_double_cost.json')
        for year in range(2018, 2027):
            bounds = (f'{year}-01-01', f'{year+1}-01-01' if year < 2026 else WINDOWS['secondary'][1])
            result = scenario(params, bounds, directory/f'year_{year}.json')
            yearly.append(dict(model=model, year=year, net_return=result['total_profit_percent'],
                trades=result['closed_trades'], drawdown=result['maximum_drawdown']))
        for name, result in scenarios[model].items():
            group = result['regime_groups'].get('range', {})
            rows.append(dict(model=model, window=name, net_return=result['total_profit_percent'], trades=result['closed_trades'],
                drawdown=result['maximum_drawdown'], pf=result['profit_factor'], range_trades=group.get('trades', 0),
                range_net_pnl=group.get('net_pnl', 0), range_pf=group.get('profit_factor')))
            print('SCENARIO '+json.dumps(rows[-1]), flush=True)
    baseline = {row['window']: row for row in rows if row['model']=='starting'}
    for row in rows:
        old = baseline[row['window']]
        row.update(return_delta_pp=row['net_return']-old['net_return'], trade_delta=row['trades']-old['trades'],
                   drawdown_depth_improvement_pp=abs(old['drawdown'])-abs(row['drawdown']))
    pd.DataFrame(rows).to_csv(CAMPAIGN/'final/comparison.csv', index=False)
    pd.DataFrame(yearly).to_csv(CAMPAIGN/'final/yearly_comparison.csv', index=False)
    neighbors = []
    params = models['selected']
    for field in ('bb_period', 'stop_atr_mult', 'rejection_max_efficiency', 'rejection_rsi_limit',
                  'rejection_cost_multiple', 'rejection_stall_bars'):
        values = grid()[field]
        index = values.index(params[field])
        for j in (index-1, index+1):
            if not 0 <= j < len(values):
                continue
            candidate = {**params, field: values[j]}
            try:
                build_strategy_config(candidate)
            except ValueError:
                continue
            value = scenario(candidate, WINDOWS['validation'], CAMPAIGN/f'final/neighbors/{field}_{values[j]}.json')
            neighbors.append(dict(parameter=field, value=values[j], net_return=value['total_profit_percent'], trades=value['closed_trades']))
    delivery = {name: native_report(params, name, scenarios['selected'][name]) for name in ('secondary', 'full')}
    result = dict(scenarios=scenarios, comparison=rows, yearly=yearly, neighbors=neighbors, selection=selection,
                  delivery=delivery, architecture=audit(), optimizer=read(CAMPAIGN/'run_01/completed.json'))
    dump(CAMPAIGN/'final_evaluation.json', result)
    write_report(result)
    dump(CAMPAIGN/'completion_audit.json', dict(optimizer_evaluations=5000, leverage=5,
        errors=0, normal_optimizer_parity=True, architecture=result['architecture'],
        new_candidate_qualifies=selection['new_candidate_qualifies'], report_sha256=sha(CAMPAIGN/'REPORT_FA.md')))
    print('COMPLETE report '+str(CAMPAIGN/'REPORT_FA.md'), flush=True)


def write_report(result):
    metrics = result['scenarios']['selected']
    selected = result['selection']
    qualifies = selected['new_candidate_qualifies']
    names = dict(train='آموزش ۲۰۱۸–۲۰۲۴', validation='انتخاب ۲۰۲۵', secondary='۲۰۲۶، نه ماه',
        full='۲۰۱۸ تا سپتامبر ۲۰۲۶ پیوسته', validation_double_cost='۲۰۲۵ هزینه دوبرابر',
        secondary_double_cost='۲۰۲۶ هزینه دوبرابر', full_double_cost='تمام تاریخچه هزینه دوبرابر')
    text = ['# بازسازی Range Reversion و smart با ۵۰۰۰ کاندید', '',
        'یک اجرای کامل `--mode smart --profile focused --tests 5000` با seed=401، شش worker و یک اجرای هم‌زمان. هر کاندید روی هفت سال BTC، تایم‌فریم ۱۵ دقیقه، از ابتدای ۲۰۱۸ تا پایان ۲۰۲۴ ارزیابی شد. اهرم ۵ و ریسک هر معامله ۰٫۵٪ ثابت‌اند.', '',
        f"منتخب جدید در ۲۰۲۶: **{metrics['secondary']['total_profit_percent']:.3f}٪** با {metrics['secondary']['closed_trades']} معامله و افت {metrics['secondary']['maximum_drawdown']:.3f}٪. در تمام تاریخچه: **{metrics['full']['total_profit_percent']:.3f}٪** با {metrics['full']['closed_trades']} معامله.", '',
        ('کاندید منتخب معیار اولیهٔ فعالیت و سود مثبت در آموزش و ۲۰۲۵ را پاس کرد؛ دوام در دوره‌های بعد و هزینهٔ دوبرابر باید از جدول زیر ارزیابی شود.' if qualifies else
         'هیچ ادعای پذیرش از صرفِ رتبهٔ اول وجود ندارد: کاندید منتخب شرط فعالیت و مثبت بودن هر دو دورهٔ آموزش و ۲۰۲۵ را هم‌زمان پاس نکرد. نسخهٔ جدید، یک نتیجهٔ پژوهشی است و به‌عنوان بهبود تأیید نمی‌شود.'), '',
        '## تغییر واقعی در منطق', '',
        '- ورود پس از لمس/عبور از باندِ محاسبه‌شده تا کندل قبلی، برگشت جهت‌دار قیمت و بسته‌شدن در بخش مناسبِ دامنهٔ کندل؛ RSI از ناحیهٔ افراطِ کندل قبلی برمی‌گردد و تقاطع دقیق K/D لازم نیست.',
        '- ADX، efficiency کندل قبلی و جابه‌جایی میانگین نسبت به ATR برای رد حرکت جهت‌دار؛ اندیکاتورهای اصلی از `indicators.py` مصرف می‌شوند و بعد از شکاف داده گرم می‌شوند.',
        '- فاصلهٔ باقی‌مانده تا میانگین باید حداقل فاصله، پاداشِ ATR و ضریب هزینهٔ رفت‌وبرگشت به‌علاوهٔ funding فرضیِ مدت نگهداری را پوشش دهد. این فقط شرط ورود است؛ تسویهٔ واقعی هزینه با موتور انجام می‌شود.',
        '- هدف میانگین در زمان ورود ثابت می‌ماند؛ خروج زودتر برای معاملهٔ زیان‌دهِ بدون برگشت یا شکست جهت‌دار رنج اضافه شد. هدف محافظتی R در صورت انتخاب با همان RiskOrder موتور اجرا می‌شود.',
        '- سیگنال روی کندل بسته و اجرای اختیاری روی open بعدی است. گپ ورود، فاصلهٔ هدف، هزینه و پاداش را با open و لغزش مدل دوباره بررسی می‌کند؛ از H/L/C آینده استفاده نمی‌شود.',
        '- فقط پکیج استراتژی تغییر کرد. موتور اجرای سفارش، حسابداری، اندازهٔ پوزیشن، اهرم، هزینه، خروج محافظتی، CSV، XLSX و رندرر تغییر نکردند. پارامترهای قدیمی روی آموزش، ۲۰۲۵ و ۲۰۲۶ عیناً بازپخش شدند.', '',
        '## نتیجه و اختلاف با نسخهٔ قبلی', '',
        '| نسخه | دوره | بازده خالص٪ | معامله | افت٪ | PF | اختلاف بازده، واحد درصد |', '|---|---|---:|---:|---:|---:|---:|']
    for row in result['comparison']:
        text.append(f"| {row['model']} | {names[row['window']]} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} | {row['pf']:.3f} | {row['return_delta_pp']:+.3f} |")
    text += ['', 'بازده پیوسته با یک موجودی اولیهٔ ۱۰۰۰ محاسبه شده؛ پوزیشن باز انتهای دوره mark-to-market است. تست‌های سالانه هر کدام با موجودی تازه شروع می‌شوند و جمعشان بازده پیوسته نیست.', '',
        '## نتیجهٔ سالانه', '', '| نسخه | سال | بازده٪ | معامله | افت٪ |', '|---|---:|---:|---:|---:|']
    for row in result['yearly']:
        text.append(f"| {row['model']} | {row['year']} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} |")
    text += ['', '## بخش رنج', '', '| نسخه | دوره | معامله رنج | سود خالص بسته‌شده | PF رنج |', '|---|---|---:|---:|---:|']
    for row in result['comparison']:
        if row['window'] in WINDOWS:
            pf = f"{row['range_pf']:.3f}" if row['range_pf'] is not None else 'ناموجود'
            text.append(f"| {row['model']} | {names[row['window']]} | {row['range_trades']} | {row['range_net_pnl']:.2f} | {pf} |")
    text += ['', 'برچسب مقایسهٔ رنج همان ADX و efficiency روز کاملِ قبل است؛ با فیلتر efficiency درون‌روزی ورود فرق دارد و برای همهٔ نسخه‌ها ثابت است. سود این گروه از receipt بسته‌شدهٔ موتور می‌آید.', '',
        '## انتخاب، کنترل و محدودیت', '',
        '- ۵۰۰۰ کاندیدِ یکتا، اهرم ۵، هزینه و سقف exposure برابر ۲ ثابت؛ صفر خطای کاندید. فایل CSV همهٔ نتایج، از جمله زیان‌ده‌ها، حفظ شده است.',
        '- نمونهٔ اولیهٔ بازسازی قبل از بهینه‌سازی، روی آموزش ۸۳٫۹۵۳٪ زیان داد؛ آن نسخه و نتایجش در `pilots/initial_rejection/` حفظ شد. سپس فیلتر ADX و برگشت از افراط RSI سریع اضافه شد. اجرای جزئیِ نسخهٔ اسکالر برای بهبود سرعت متوقف شد؛ سورس و نتیجه‌اش در مسیر predecessor حفظ است و جزء بودجهٔ ۵۰۰۰تایی کامل نیست. محاسبهٔ برداری همان قواعد ورود را با نتایج اسکالر کنترل می‌کند.',
        f"- shortlist شامل {selected['candidates']} کاندید بود؛ حداقل ۶۰۰ معاملهٔ آموزش و ۱۰۰ معاملهٔ ۲۰۲۵، سپس مثبت بودن هر دو، سپس ضعیف‌ترین بازده سالانهٔ آموزش/۲۰۲۵ ملاک رتبه‌بندی ثبت‌شده بود. کنترلِ نسخهٔ قبلی عضو رقابتِ نسخهٔ جدید نیست.",
        '- انتخاب و پارامترها قبل از مقایسهٔ ۲۰۲۶ و تمام تاریخچه فریز شدند. نتیجهٔ ۲۰۲۶، تست هزینه یا همسایه‌ها باعث بازانتخاب نشد.',
        '- همهٔ دوره‌ها در پژوهش‌های قبلی دیده شده‌اند. ۲۰۲۵ دوباره برای انتخاب مصرف شده، ۲۰۲۶ آزمون مستقل تازه نیست و یک seed معادل چند بازار مستقل نیست.',
        '- هزینهٔ هر سمت: کارمزد ۰٫۰۵٪ و لغزش ۰٫۰۱٪؛ funding ثابت ۰٫۰۰۵٪ در هشت ساعت، نه funding تاریخی صرافی. تست فشار هر سه را دوبرابر کرد.',
        '- در نسخهٔ جدید، دوبرابر شدن هزینه، شرط ورودِ پوشش هزینه را هم سخت‌تر می‌کند و ممکن است تعداد و ترکیب معاملات را تغییر دهد.',
        '- داده ۱۳ close-time غیراستاندارد دارد؛ همان سیاست موتور برای کندل کامل ۱۵ دقیقه حفظ شده است. قیمت و حجم دست‌کاری نشده‌اند.',
        '- چارت RSI، efficiency، drift، باندهای پیشین و میانگین هدفِ ثابتِ معامله را نشان می‌دهد. خروجی عادی و optimizer برای بازده، موجودی، تعداد معامله و افت روی ۲۰۲۶ و تمام تاریخچه دقیقاً برابرند.', '']
    performance = read(CAMPAIGN/'performance_parity.json')
    text += [f"- محاسبهٔ برداری برای {len(performance['real_archived_candidate_parity'])} کاندید واقعیِ نسخهٔ اسکالر، بازده، موجودی، معامله، افت و PF دقیقاً یکسان داد. کنترل هم‌شرایط روی یک بازپخش هفت‌ساله: برداری {performance['controlled_vector_seconds']:.3f} ثانیه و اسکالر {performance['controlled_scalar_seconds']:.3f} ثانیه؛ نسبت مشاهده‌شده {performance['observed_speed_ratio']:.2f} برابر، بدون تغییر قواعد معامله. این نسبت، تضمین سرعت کل optimizer نیست.", '']
    if result['neighbors']:
        positive = sum(row['net_return'] > 0 for row in result['neighbors'])
        median = float(np.median([row['net_return'] for row in result['neighbors']]))
        text.append(f"همسایه‌های تک‌پارامتری در ۲۰۲۵: {positive}/{len(result['neighbors'])} مثبت، میانهٔ بازده {median:.3f}٪. این تشخیص پس از انتخاب است.")
    text += ['', '## خروجی‌های قابل بررسی', '',
        '- [پارامتر جدید](final/selected/params.json) | [پارامتر قبلی](starting_params.json)',
        '- [مقایسه CSV](final/comparison.csv) | [سالانه CSV](final/yearly_comparison.csv)',
        '- [چارت تعاملی ۲۰۲۶](final/selected/secondary_backtest/chart.html) | [نمای معامله و اندیکاتورها](final/selected/trade_inspection.png)',
        '- [داشبورد تمام تاریخچه](final/selected/full_backtest/report_index.html) | [چارت تمام تاریخچه](final/selected/full_backtest/chart.html)',
        '- [XLSX تمام تاریخچه](final/selected/full_backtest/run_report.xlsx) | [CSV معاملات](final/selected/full_backtest/trades/data_orders.csv)',
        '- [فریز انتخاب](selection_before_secondary.json) | [بازپخش نسخه قبلی](preflight.json) | [ممیزی معماری](architecture_after.json)',
        '- [نتایج ۵۰۰۰ کاندید](run_01/optimization_results.csv) | [فرمان optimizer](run_01/command.json)', '',
        '```powershell',
        'python -m strategies.range_reversion --params-file outputs/range_reversion/rejection_rebuild_fast_5000_20261022/final/selected/params.json --start 2026-01-01 --end 2026-10-01 --no-show-chart --output-dir outputs/range_reversion/rejection_selected_replay', '```', '']
    (CAMPAIGN/'REPORT_FA.md').write_text('\n'.join(text), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=('preflight', 'optimize', 'final', 'all', 'audit', 'recover'), default='all')
    args = parser.parse_args()
    initialize()
    if args.phase == 'recover':
        recover_reporting()
    if args.phase in ('preflight', 'all'):
        preflight()
    if args.phase in ('optimize', 'all'):
        optimize()
    if args.phase in ('final', 'all'):
        finalize()
    if args.phase == 'audit':
        print(json.dumps(audit()), flush=True)


if __name__ == '__main__':
    main()
