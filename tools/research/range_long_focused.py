"""Ten unchanged-strategy smart searches: two broad, eight sensitivity focused.

Public optimizer and public strategy own all trading calculations and reports.
This driver only freezes the research plan, supplies grids and compares evidence.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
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
from tools.research.range_focused_evolution import identity, read, source_files
from strategies.range_reversion.config import CANONICAL_PARAMETER_DOMAINS as DOMAINS, build_strategy_config

CAMPAIGN = ROOT/'outputs/range_reversion/long_focused_ten_20261021'
VERIFY = ROOT/'outputs/verification/range_long_focused_ten_20261021'
PREVIOUS = ROOT/'outputs/range_reversion/focused_evolution_20261021'
DATA = ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'
TESTS = 1024
SEEDS = (211, 223, 227, 239, 251, 263, 277, 281, 293, 307)
WINDOWS = dict(train=('2018-01-01', '2025-01-01'), validation=('2025-01-01', '2026-01-01'),
               secondary=('2026-01-01', '2026-10-01'), full=('2018-01-01', '2026-10-01'))
FIELDS = ('bb_period', 'bb_std_mult', 'atr_period', 'stop_atr_mult', 'take_profit_r',
          'max_hold_bars', 'cooldown_bars', 'stoch_period', 'stoch_smooth',
          'stoch_signal_period', 'stoch_extreme', 'entry_band_fraction',
          'min_reward_r', 'min_target_percent', 'chop_period', 'min_choppiness')
KEYS = ('total_profit_percent', 'closed_trades', 'maximum_drawdown', 'profit_factor', 'final_balance')


def initialize():
    for path in (CAMPAIGN, VERIFY, ROOT/'outputs/_tmp'):
        path.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'), TMP=str(ROOT/'outputs/_tmp'), PYTHONUTF8='1',
                      OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    target = CAMPAIGN/'protocol.json'
    if not target.exists():
        tracked = subprocess.check_output(['git', 'ls-files', '*.py'], cwd=ROOT, text=True).splitlines()
        core = [p for p in tracked if not p.startswith(('tests/', 'tools/', 'outputs/'))]
        extra = ['backtest_chart_dashboard.py', 'tests/test_backtest_chart_dashboard.py',
                 'tests/test_backtest_workbook_layout.py', 'tests/test_monthly_equity_dashboard.py']
        dump(CAMPAIGN/'architecture_before.json', {p: sha(ROOT/p) for p in core+extra})
        shutil.copyfile(PREVIOUS/'final/B/params.json', CAMPAIGN/'starting_params.json')
        shutil.copyfile(PREVIOUS/'causal_daily_regimes.csv', CAMPAIGN/'causal_daily_regimes.csv')
        hashes = {str(p.relative_to(ROOT)): sha(p) for p in source_files()}
        for path in source_files():
            destination = CAMPAIGN/'source'/path.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
        dump(target, dict(created_utc=datetime.now(timezone.utc).isoformat(), tests_per_run=TESTS,
            runs=10, total_optimizer_evaluations=10*TESTS, mode='smart', profile='focused', seeds=SEEDS,
            windows=WINDOWS, source_sha256=hashes, data_sha256=sha(DATA),
            starting_parameter_sha256=sha(CAMPAIGN/'starting_params.json'),
            leverage=5, risk_per_trade=.005, max_gross_exposure=2,
            costs=dict(fee_per_fill=.0005, slippage_per_fill=.0001, funding_per_8h_proxy=.00005),
            broad='Runs 1 and 2 vary all sixteen active oscillator/CHOP/exit parameters over canonical domains; both explicitly warm-start current B.',
            sensitivity='Before validation or new 2026 results: seven anchors (starting plus six training leaders); change one parameter to adjacent canonical levels, replay the shared strategy. Rank by median absolute annualized training-return change across anchors. This is local sensitivity, not causal global importance.',
            focused='Runs 3..10 carry eight unique broad training leaders. Vary the six highest sensitivity parameters over their canonical domains; lock all others to the parent. Add the next ranked field only if raw grid size <2048.',
            activity='Native optimizer train>=600 closed trades, DD<=25%; final activity train>=600, validation>=100, validation DD<=15%.',
            shortlist='Top twelve training return candidates from each run passing train activity/DD; plus native validation candidates and exact warm-start parents.',
            selection='Activity, positive train AND validation, then maximize min(annualized seven-year train return, 2025 validation return), then validation return. Freeze selected params before 2026 and all-history final comparison.',
            strategy_change=False, independent_new_holdout=False,
            caveat='2018..2026 has been seen in previous studies. 2025 is reused selection data, 2026 is previously seen secondary comparison. Ten seeds are not ten independent market samples.',
            diagnostic_only='Yearly replays, doubled costs, target on/off and one-axis final neighbors do not trigger reselection.'))
    saved = read(target)
    assert saved['data_sha256'] == sha(DATA)
    assert saved['source_sha256'] == {str(p.relative_to(ROOT)): sha(p) for p in source_files()}, 'Strategy changed during fixed-rule study'
    assert saved['starting_parameter_sha256'] == sha(CAMPAIGN/'starting_params.json')


def grid_for(parent, varied):
    grid = {name: list(DOMAINS[name]) if name in varied else [parent[name]] for name in FIELDS}
    grid.update(leverage=[5.], use_oscillator_entry=[True], use_chop_filter=[True],
        use_box_entry=[False], use_box_stop=[False], use_range_filter=[False],
        use_daily_range_filter=[False], use_reward_filter=[True])
    return grid


def freeze_runs(items, destination):
    target = CAMPAIGN/destination
    if target.exists():
        assert read(target) == items
        return items
    for item in items:
        directory = CAMPAIGN/f"run_{item['run']:02d}"
        dump(directory/'base_params.json', item['params'])
        dump(directory/'focused_grid.json', item['grid'])
        item['base_sha256'] = sha(directory/'base_params.json')
        item['grid_sha256'] = sha(directory/'focused_grid.json')
    dump(target, items)
    return items


def broad_plan():
    if (CAMPAIGN/'broad_plan.json').exists():
        return read(CAMPAIGN/'broad_plan.json')
    key, params = identity(read(CAMPAIGN/'starting_params.json'))
    return freeze_runs([dict(run=i, seed=SEEDS[i-1], phase='broad', parent_key=key, params=params,
        varied=list(FIELDS), grid=grid_for(params, FIELDS)) for i in (1, 2)], 'broad_plan.json')


def run_one(item):
    initialize()
    out = CAMPAIGN/f"run_{item['run']:02d}"
    assert sha(out/'base_params.json') == item['base_sha256']
    assert sha(out/'focused_grid.json') == item['grid_sha256']
    if (out/'completed.json').exists():
        return read(out/'completed.json')
    command = [sys.executable, '-B', 'optimize.py', '--strategy', 'range_reversion', '--mode', 'smart',
        '--profile', 'focused', '--tests', str(TESTS), '--seed', str(item['seed']), '--workers', '6',
        '--batch-size', '12', '--base-source', 'file', '--base-params', str(out/'base_params.json'),
        '--param-grid', str(out/'focused_grid.json'), '--date-policy', 'fixed',
        '--start', WINDOWS['train'][0], '--end', WINDOWS['train'][1],
        '--validation-start', WINDOWS['validation'][0], '--validation-end', WINDOWS['validation'][1],
        '--validation-top', '5', '--min-trades', '600', '--max-drawdown', '25',
        '--data-file', str(DATA), '--timeframe', '15m', '--excel-top', '10', '--top-n', '10',
        '--log-every', '128', '--output-dir', str(out), '--runtime-events', str(out/'progress.jsonl')]
    if (out/'optimization_results.csv').exists():
        command.append('--resume')
    dump(out/'command.json', command)
    start = time.perf_counter()
    print(f"START run={item['run']}/10 phase={item['phase']} seed={item['seed']} tests={TESTS}", flush=True)
    with (VERIFY/f"run_{item['run']:02d}.log").open('a', encoding='utf-8') as log:
        process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    assert process.returncode == 0, f"Optimizer failed run {item['run']}"
    frame = pd.read_csv(out/'optimization_results.csv', usecols=['parameters_json', 'error'])
    assert len(frame) == TESTS and frame.error.isna().all()
    assert frame.parameters_json.map(lambda value: json.loads(value)['leverage'] == 5).all()
    matches = int(frame.parameters_json.map(lambda value: identity(json.loads(value))[0] == item['parent_key']).sum())
    assert matches >= 1, 'Warm-start parent missing from evaluated candidates'
    result = dict(run=item['run'], seed=item['seed'], phase=item['phase'], evaluations=len(frame),
                  errors=0, parent_evaluations=matches, seconds=time.perf_counter()-start)
    dump(out/'completed.json', result)
    print('COMPLETE '+json.dumps(result), flush=True)
    return result


def run_batch(plan):
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run_one, plan))


def training_leaders(plan, count=12):
    candidates = {}
    for item in plan:
        out = CAMPAIGN/f"run_{item['run']:02d}"
        assert (out/'completed.json').exists()
        frame = pd.read_csv(out/'optimization_results.csv', usecols=['test_index', 'parameters_json',
            'result_json', 'total_profit_percent', 'closed_trades', 'maximum_drawdown', 'error'])
        frame = frame[frame.error.isna() & (frame.closed_trades >= 600) & (frame.maximum_drawdown >= -25)]
        for _, row in frame.nlargest(count, 'total_profit_percent').iterrows():
            key, params = identity(json.loads(row.parameters_json))
            candidates.setdefault(key, dict(key=key, params=params, training=json.loads(row.result_json),
                origin=dict(run=item['run'], test_index=int(row.test_index), method='training_return')))
    return sorted(candidates.values(), key=lambda row: row['training']['total_profit_percent'], reverse=True)


def probe_task(task):
    from strategies.range_reversion import strategy as plugin
    key, params = task
    result = plugin.run({**params, 'optimize': True}, *WINDOWS['train'])
    return key, {name: result[name] for name in KEYS}


def sensitivity():
    target = CAMPAIGN/'sensitivity/summary.json'
    if target.exists():
        return read(target)
    leaders = training_leaders(broad_plan(), 16)
    anchors = leaders[:6]
    key, params = identity(read(CAMPAIGN/'starting_params.json'))
    if key not in {row['key'] for row in anchors}:
        anchors.append(dict(key=key, params=params, origin=dict(method='starting_reference')))
    assert len(anchors) >= 6
    tasks, definitions = {}, []
    for anchor in anchors:
        tasks[anchor['key']] = anchor['params']
        for name in FIELDS:
            values = sorted(DOMAINS[name])
            index = values.index(anchor['params'][name])
            for j in (index-1, index+1):
                if not 0 <= j < len(values):
                    continue
                params = {**anchor['params'], name: values[j]}
                try:
                    build_strategy_config(params)
                except ValueError:
                    continue
                key, params = identity(params)
                tasks[key] = params
                definitions.append(dict(anchor=anchor['key'], parameter=name, baseline_value=anchor['params'][name],
                                        value=values[j], key=key))
    dump(CAMPAIGN/'sensitivity/frozen_before_probes.json', dict(anchors=anchors, definitions=definitions,
         parameter_sha256={key: identity(params)[0] for key, params in tasks.items()},
         data_used=WINDOWS['train'], validation_used=False, secondary_used=False))
    cache = CAMPAIGN/'sensitivity/probe_results.json'
    results = read(cache) if cache.exists() else {}
    todo = [(key, params) for key, params in tasks.items() if key not in results]
    with ProcessPoolExecutor(max_workers=6) as pool:
        for i, (key, result) in enumerate(pool.map(probe_task, todo), 1):
            results[key] = result
            dump(cache, results)
            if i % 24 == 0:
                print(f'SENSITIVITY {i}/{len(todo)}', flush=True)
    rows = []
    for definition in definitions:
        base, perturbed = results[definition['anchor']], results[definition['key']]
        annual = lambda r: ((max(0., 1+r/100))**(1/7)-1)*100
        rows.append({**definition, 'baseline_return': base['total_profit_percent'],
            'perturbed_return': perturbed['total_profit_percent'],
            'return_delta_pp': perturbed['total_profit_percent']-base['total_profit_percent'],
            'annual_return_delta_pp': annual(perturbed['total_profit_percent'])-annual(base['total_profit_percent']),
            'trade_delta': perturbed['closed_trades']-base['closed_trades'],
            'drawdown_depth_delta_pp': abs(perturbed['maximum_drawdown'])-abs(base['maximum_drawdown'])})
    pd.DataFrame(rows).to_csv(CAMPAIGN/'sensitivity/controlled_probes.csv', index=False)
    ranking = []
    for name in FIELDS:
        per_anchor = {}
        for row in rows:
            if row['parameter'] == name:
                per_anchor.setdefault(row['anchor'], []).append(abs(row['annual_return_delta_pp']))
        influence = float(np.median([np.mean(values) for values in per_anchor.values()])) if per_anchor else 0.
        ranking.append(dict(parameter=name, median_absolute_annual_return_effect_pp=influence,
                            anchors=len(per_anchor), probes=sum(row['parameter'] == name for row in rows)))
    ranking.sort(key=lambda row: (-row['median_absolute_annual_return_effect_pp'], row['parameter']))
    result = dict(ranking=ranking, anchors=len(anchors), evaluations=len(tasks), paired_probes=len(rows),
                  training_only=True, limits='Local one-axis effects at selected anchors; interactions and adaptive-search confounding remain.')
    dump(target, result)
    print('SENSITIVITY RANK '+json.dumps(ranking), flush=True)
    return result


def focused_plan():
    target = CAMPAIGN/'focused_plan.json'
    if target.exists():
        return read(target)
    influence = sensitivity()
    ranked = [row['parameter'] for row in influence['ranking']]
    parents = training_leaders(broad_plan(), 20)[:8]
    assert len(parents) == 8
    varied = ranked[:6]
    while math.prod(len(DOMAINS[name]) for name in varied) < 2*TESTS:
        varied.append(ranked[len(varied)])
    dump(CAMPAIGN/'focus_decision.json', dict(created_utc=datetime.now(timezone.utc).isoformat(),
        varied=varied, ranked_parameters=ranked, parents=parents, reason=read(CAMPAIGN/'protocol.json')['focused'],
        selection_data=WINDOWS['train'], validation_used=False, secondary_used=False))
    return freeze_runs([dict(run=i, seed=SEEDS[i-1], phase='focused', parent_key=parent['key'],
        params=parent['params'], origin=parent['origin'], varied=varied, grid=grid_for(parent['params'], varied))
        for i, parent in zip(range(3, 11), parents)], 'focused_plan.json')


def labels():
    return pd.read_csv(CAMPAIGN/'causal_daily_regimes.csv', index_col=0).regime.to_dict()


def scenario(params, start, end, path):
    return read(path) if path.exists() else evaluate(params, start, end, labels(), path)


def review():
    target = CAMPAIGN/'selection_before_secondary.json'
    if target.exists():
        return read(target)
    plan = broad_plan()+focused_plan()
    candidates = {row['key']: row for row in training_leaders(plan)}
    for item in plan:
        out = CAMPAIGN/f"run_{item['run']:02d}"
        for row in read(out/'validation_results.json'):
            key, params = identity(row['params'])
            candidates.setdefault(key, dict(key=key, params=params, origin=dict(run=item['run'], method='native_validation')))
        key, params = identity(item['params'])
        candidates.setdefault(key, dict(key=key, params=params, origin=dict(run=item['run'], method='warm_start_control')))
    dump(CAMPAIGN/'shortlist.json', list(candidates.values()))
    rows = []
    for i, candidate in enumerate(candidates.values(), 1):
        out = CAMPAIGN/'candidates'/candidate['key']
        dump(out/'params.json', candidate['params'])
        if 'training' in candidate and not (out/'train.json').exists():
            dump(out/'train.json', {name: candidate['training'][name] for name in KEYS})
        train = scenario(candidate['params'], *WINDOWS['train'], out/'train.json')
        val = scenario(candidate['params'], *WINDOWS['validation'], out/'validation.json')
        annual = ((max(0., 1+train['total_profit_percent']/100))**(1/7)-1)*100
        active = train['closed_trades'] >= 600 and val['closed_trades'] >= 100 and train['maximum_drawdown'] >= -25 and val['maximum_drawdown'] >= -15
        row = dict(key=candidate['key'], origin=candidate['origin'], active=bool(active),
            positive_both=bool(train['total_profit_percent'] > 0 and val['total_profit_percent'] > 0),
            train_return=train['total_profit_percent'], train_annual_return=annual,
            train_trades=train['closed_trades'], train_dd=train['maximum_drawdown'],
            validation_return=val['total_profit_percent'], validation_trades=val['closed_trades'],
            validation_dd=val['maximum_drawdown'], worst_annual_return=min(annual, val['total_profit_percent']))
        rows.append(row)
        if i % 16 == 0:
            print(f'REVIEW {i}/{len(candidates)}', flush=True)
    rows.sort(key=lambda row: (row['active'], row['positive_both'], row['worst_annual_return'], row['validation_return']), reverse=True)
    dump(CAMPAIGN/'selection_comparison.json', rows)
    pd.DataFrame(rows).to_csv(CAMPAIGN/'selection_comparison.csv', index=False)
    selected = rows[0]
    dump(CAMPAIGN/'final/selected/params.json', read(CAMPAIGN/'candidates'/selected['key']/'params.json'))
    dump(CAMPAIGN/'final/starting/params.json', read(CAMPAIGN/'starting_params.json'))
    result = dict(selected=selected, params_sha256=sha(CAMPAIGN/'final/selected/params.json'),
        created_utc=datetime.now(timezone.utc).isoformat(), independent_new_holdout=False,
        source_sha256=read(CAMPAIGN/'protocol.json')['source_sha256'], candidates=len(rows))
    dump(target, result)
    print('FROZEN SELECTED '+json.dumps(selected), flush=True)
    return result


def audit():
    before = read(CAMPAIGN/'architecture_before.json')
    changed = [p for p, expected in before.items() if sha(ROOT/p) != expected]
    saved = read(CAMPAIGN/'protocol.json')
    strategy_changed = [p for p, expected in saved['source_sha256'].items() if sha(ROOT/p) != expected]
    result = dict(core_and_user_files_checked=len(before), core_and_user_files_changed=changed,
        strategy_files_changed=strategy_changed, data_unchanged=sha(DATA) == saved['data_sha256'])
    assert not changed and not strategy_changed and result['data_unchanged']
    dump(CAMPAIGN/'architecture_after.json', result)
    return result


def native_report(params, expected):
    directory = CAMPAIGN/'final/selected'
    command = [sys.executable, '-B', '-m', 'strategies.range_reversion', '--params-file', str(directory/'params.json'),
        '--start', WINDOWS['secondary'][0], '--end', WINDOWS['secondary'][1], '--no-show-chart',
        '--output-dir', str(directory/'backtest'), '--result-json', str(directory/'normal_result.json'),
        '--runtime-events', str(directory/'runtime_events.jsonl')]
    dump(directory/'normal_command.json', command)
    if not (directory/'normal_result.json').exists():
        with (VERIFY/'selected_native_reports.log').open('w', encoding='utf-8') as log:
            process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        assert process.returncode == 0
    normal = read(directory/'normal_result.json')
    parity = {name: dict(normal=normal[name], optimizer=expected[name], equal=normal[name] == expected[name])
              for name in ('total_profit_percent', 'closed_trades', 'maximum_drawdown', 'final_balance')}
    assert all(row['equal'] for row in parity.values())
    dump(directory/'financial_parity.json', parity)
    required = ['chart.png', 'chart.html', 'chart.data.json', 'report_index.html', 'run_report.xlsx',
                'run_summary.csv', 'run.log', 'trades/data_orders.csv', 'trades/data_orders.xlsx']
    assert all((directory/'backtest'/name).is_file() and (directory/'backtest'/name).stat().st_size for name in required)
    payload = read(Path(normal['chart_data_file']))
    names = {name for panel in payload['panels'] for name in panel['series']}
    assert {'stoch_k', 'stoch_d', 'choppiness'} <= names
    if params['take_profit_r'] > 0:
        assert any(v is not None for v in payload['overlays']['profit_target'])
    from chart_renderer import write_png
    end = min(len(payload['times']), max((event['bar'] for event in payload['events']), default=400)+97)
    view = dict(payload, times=payload['times'][:end], title=payload['title']+' | trade view; full-run statistics',
                events=[event for event in payload['events'] if event['bar'] < end])
    write_png(view, directory/'trade_inspection.png', min(end, 500))
    return dict(parity=parity, required=required, indicators_present=True)


def finalize():
    selection = review()
    assert selection['params_sha256'] == sha(CAMPAIGN/'final/selected/params.json')
    models = {name: read(CAMPAIGN/'final'/name/'params.json') for name in ('starting', 'selected')}
    scenarios, rows, yearly = {}, [], []
    for model, params in models.items():
        out = CAMPAIGN/'final'/model
        scenarios[model] = {}
        for name, bounds in WINDOWS.items():
            scenarios[model][name] = scenario(params, *bounds, out/f'{name}.json')
        for name in ('validation', 'secondary', 'full'):
            costs = {**params, **{key: 2*params[key] for key in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h')}}
            scenarios[model][name+'_double_cost'] = scenario(costs, *WINDOWS[name], out/f'{name}_double_cost.json')
        for year in range(2018, 2027):
            end = f'{year+1}-01-01' if year < 2026 else WINDOWS['secondary'][1]
            result = scenario(params, f'{year}-01-01', end, out/f'year_{year}.json')
            group = result['regime_groups'].get('range', {})
            yearly.append(dict(model=model, year=year, net_return=result['total_profit_percent'],
                trades=result['closed_trades'], drawdown=result['maximum_drawdown'], pf=result['profit_factor'],
                range_trades=group.get('trades', 0), range_net_pnl=group.get('net_pnl', 0)))
        for name, result in scenarios[model].items():
            group = result['regime_groups'].get('range', {})
            rows.append(dict(model=model, window=name, net_return=result['total_profit_percent'],
                trades=result['closed_trades'], drawdown=result['maximum_drawdown'], pf=result['profit_factor'],
                range_trades=group.get('trades', 0), range_net_pnl=group.get('net_pnl', 0), range_pf=group.get('profit_factor')))
    baseline = {row['window']: row for row in rows if row['model'] == 'starting'}
    for row in rows:
        base = baseline[row['window']]
        row.update(return_delta_pp=row['net_return']-base['net_return'], trade_delta=row['trades']-base['trades'],
                   drawdown_depth_improvement_pp=abs(base['drawdown'])-abs(row['drawdown']))
    pd.DataFrame(rows).to_csv(CAMPAIGN/'final/comparison.csv', index=False)
    pd.DataFrame(yearly).to_csv(CAMPAIGN/'final/yearly_comparison.csv', index=False)
    current = read(PREVIOUS/'final/B/secondary.json')
    assert all(scenarios['starting']['secondary'][name] == current[name] for name in KEYS)
    params = models['selected']
    ablation_params = {**params, 'take_profit_r': 0. if params['take_profit_r'] else .5}
    build_strategy_config(ablation_params)
    dump(CAMPAIGN/'final/target_toggle/params.json', ablation_params)
    ablation = {}
    for name in ('train', 'validation', 'secondary'):
        result = scenario(ablation_params, *WINDOWS[name], CAMPAIGN/f'final/target_toggle/{name}.json')
        ablation[name] = dict(selected_target=params['take_profit_r'], toggled_target=ablation_params['take_profit_r'],
            selected_return=scenarios['selected'][name]['total_profit_percent'], toggled_return=result['total_profit_percent'],
            toggle_effect_pp=result['total_profit_percent']-scenarios['selected'][name]['total_profit_percent'])
    neighbors = []
    for name in read(CAMPAIGN/'focus_decision.json')['varied']:
        values = sorted(DOMAINS[name])
        index = values.index(params[name])
        for j in (index-1, index+1):
            if not 0 <= j < len(values):
                continue
            candidate = {**params, name: values[j]}
            try:
                build_strategy_config(candidate)
            except ValueError:
                continue
            value = scenario(candidate, *WINDOWS['validation'], CAMPAIGN/f'final/neighbors/{name}_{values[j]}.json')
            neighbors.append(dict(parameter=name, value=values[j], net_return=value['total_profit_percent'], trades=value['closed_trades']))
    run_summary = []
    for item in broad_plan()+focused_plan():
        out = CAMPAIGN/f"run_{item['run']:02d}"
        complete = read(out/'completed.json')
        winner = read(out/'best_params.json')
        key, _ = identity(winner)
        value = scenario(winner, *WINDOWS['validation'], CAMPAIGN/f'native_winners/{key}.json')
        frame = pd.read_csv(out/'optimization_results.csv', usecols=['total_profit_percent'])
        run_summary.append({**complete, 'best_training_return': float(frame.total_profit_percent.max()),
            'median_training_return': float(frame.total_profit_percent.median()),
            'positive_training_candidates': int((frame.total_profit_percent > 0).sum()),
            'native_winner_validation_return': value['total_profit_percent'], 'native_winner_validation_trades': value['closed_trades']})
    delivery = native_report(params, scenarios['selected']['secondary'])
    result = dict(scenarios=scenarios, comparison=rows, yearly=yearly, runs=run_summary,
        sensitivity=read(CAMPAIGN/'sensitivity/summary.json'), focused=read(CAMPAIGN/'focus_decision.json')['varied'],
        selection=selection, ablation=ablation, neighbors=neighbors, delivery=delivery, architecture=audit(),
        total_optimizer_evaluations=sum(row['evaluations'] for row in run_summary), independent_new_holdout=False)
    assert len(run_summary) == 10 and result['total_optimizer_evaluations'] == 10240
    dump(CAMPAIGN/'final_evaluation.json', result)
    write_report(result)
    dump(CAMPAIGN/'completion_audit.json', dict(runs=10, optimizer_evaluations=10240,
        sensitivity_evaluations=result['sensitivity']['evaluations'], errors=0, leverage=5,
        architecture=result['architecture'], financial_parity=True, report_sha256=sha(CAMPAIGN/'REPORT_FA.md')))
    print('FINAL '+json.dumps(rows), flush=True)


def write_report(result):
    selected = result['scenarios']['selected']
    text = ['# ده اجرای بلندمدت: دو جست‌وجوی باز، هشت جست‌وجوی متمرکز', '',
        f"۱۰ اجرا × ۱۰۲۴ = **۱۰۲۴۰ ارزیابی آموزشی**؛ هر کاندید روی هفت سال ۲۰۱۸ تا پایان ۲۰۲۴. اهرم ۵، ریسک هر معامله ۰٫۵٪ و سقف exposure برابر ۲ ثابت ماندند.", '',
        f"منتخب در ۲۰۲۶ (ژانویه تا سپتامبر): **{selected['secondary']['total_profit_percent']:.3f}٪**، {selected['secondary']['closed_trades']} معامله، افت {selected['secondary']['maximum_drawdown']:.3f}٪.", '',
        'منطق استراتژی و موتور در این دور تغییر نکرد. دو اجرای اول روی تمام پارامترهای فعال دامنهٔ باز داشتند؛ هشت اجرای بعدی روی پارامترهای مؤثرتر با انتقال هشت parent برتر آموزشی اجرا شدند. همه با `--mode smart --profile focused` و فایل grid صریح انجام شدند.', '',
        '۲۰۲۵ در انتخاب مصرف شده و همهٔ سال‌ها در پژوهش‌های قبلی دیده شده‌اند؛ نتیجهٔ ۲۰۲۶ پس از فریز انتخاب بازپخش شد و آزمون مستقل تازه نیست.', '',
        '## نتیجه و اختلاف با نسخهٔ B قبلی', '',
        '| نسخه | دوره | بازده خالص٪ | معامله | افت٪ | PF | اختلاف بازده، واحد درصد |',
        '|---|---|---:|---:|---:|---:|---:|']
    names = dict(train='۲۰۱۸–۲۰۲۴ آموزش', validation='۲۰۲۵ انتخاب', secondary='۲۰۲۶، ۹ ماه',
        full='۲۰۱۸ تا سپتامبر ۲۰۲۶ پیوسته', validation_double_cost='۲۰۲۵ هزینه دوبرابر',
        secondary_double_cost='۲۰۲۶ هزینه دوبرابر', full_double_cost='کل دوره هزینه دوبرابر')
    for row in result['comparison']:
        text.append(f"| {row['model']} | {names[row['window']]} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} | {row['pf']:.3f} | {row['return_delta_pp']:+.3f} |")
    text += ['', 'بازده پیوسته با شروع موجودی ۱۰۰۰ محاسبه شده و با جمع بازده تست‌های سالانه متفاوت است. تست‌های سالانه هر بار موجودی را ریست می‌کنند؛ پوزیشن باز انتهای دوره در بازده کل mark-to-market می‌شود.', '',
        '## اثر پارامترها پیش از تمرکز', '',
        f"{result['sensitivity']['evaluations']} بازپخش تک‌متغیره/پایه روی {result['sensitivity']['anchors']} anchor آموزشی انجام شد. رتبه بر اساس میانهٔ قدرمطلق تغییر بازده سالانهٔ هفت‌ساله است؛ این حساسیت محلی است و تعامل پارامترها را اثبات نمی‌کند.", '',
        '| پارامتر | اندازه اثر سالانه، واحد درصد | تعداد anchor |', '|---|---:|---:|']
    for row in result['sensitivity']['ranking']:
        text.append(f"| {row['parameter']} | {row['median_absolute_annual_return_effect_pp']:.4f} | {row['anchors']} |")
    text += ['', 'پارامترهای متغیر در هشت اجرای متمرکز: '+', '.join(f'`{name}`' for name in result['focused'])+'. سایر تنظیمات هر اجرا روی parent همان اجرا ثابت شدند.', '',
        '## هر ده اجرا؛ بدون حذف نتایج ضعیف', '',
        '| اجرا | فاز | ارزیابی | بهترین آموزش٪ | میانه آموزش٪ | کاندید آموزشی مثبت | برندهٔ خود موتور در ۲۰۲۵٪ |',
        '|---|---|---:|---:|---:|---:|---:|']
    for row in result['runs']:
        text.append(f"| {row['run']} | {row['phase']} | {row['evaluations']} | {row['best_training_return']:.3f} | {row['median_training_return']:.3f} | {row['positive_training_candidates']} | {row['native_winner_validation_return']:.3f} |")
    text += ['', 'برندهٔ گزارش نهایی ممکن است با `best_params.json` هر optimizer تفاوت داشته باشد: از shortlist آموزشی و validation، ابتدا فعالیت، سپس مثبت بودن هر دو دوره و سپس ضعیف‌ترین بازده سالانه میان آموزش و ۲۰۲۵ سنجیده شد. این قاعده پیش از اجرا ثبت شد؛ امتیاز و حسابداری موتور تغییر نکرد.', '',
        '## مقایسهٔ سالانه', '', '| نسخه | سال | بازده٪ | معامله | افت٪ |', '|---|---:|---:|---:|---:|']
    for row in result['yearly']:
        text.append(f"| {row['model']} | {row['year']} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} |")
    text += ['', '## معاملات رنج', '', '| نسخه | دوره | معامله رنج | سود خالص بسته‌شده | PF رنج |', '|---|---|---:|---:|---:|']
    for row in result['comparison']:
        if row['window'] in ('train', 'validation', 'secondary', 'full'):
            pf = f"{row['range_pf']:.3f}" if row['range_pf'] is not None else 'ناموجود'
            text.append(f"| {row['model']} | {names[row['window']]} | {row['range_trades']} | {row['range_net_pnl']:.2f} | {pf} |")
    text += ['', 'برچسب رنج از ADX و efficiency روز کامل قبلی می‌آید و با CHOP ورود متفاوت است. سود گروه از receipt بسته‌شدهٔ موتور استخراج شده و تمام هزینه‌های مدل را دربر دارد.', '',
        '## کنترل هدف و همسایگی', '', '| دوره | هدف منتخب R | هدف کنترل R | منتخب٪ | کنترل٪ | اثر کنترل، واحد درصد |', '|---|---:|---:|---:|---:|---:|']
    for name, row in result['ablation'].items():
        text.append(f"| {names[name]} | {row['selected_target']} | {row['toggled_target']} | {row['selected_return']:.3f} | {row['toggled_return']:.3f} | {row['toggle_effect_pp']:+.3f} |")
    if result['neighbors']:
        positive = sum(row['net_return'] > 0 for row in result['neighbors'])
        median = float(np.median([row['net_return'] for row in result['neighbors']]))
        text += ['', f"همسایه‌های تک‌پارامتری در ۲۰۲۵: {positive}/{len(result['neighbors'])} مثبت، میانه {median:.3f}٪. این تشخیص و کنترل هدف پس از فریز انتخاب‌اند و باعث بازانتخاب نشده‌اند."]
    text += ['', '## تنظیمات و شواهد', '', '| پارامتر | شروع B | منتخب |', '|---|---:|---:|']
    before, after = (read(CAMPAIGN/f'final/{name}/params.json') for name in ('starting', 'selected'))
    for name in FIELDS:
        text.append(f'| {name} | {before[name]} | {after[name]} |')
    text += ['', '- هزینهٔ هر سمت: کارمزد ۰٫۰۵٪، لغزش ۰٫۰۱٪؛ funding ثابت ۰٫۰۰۵٪ هر هشت ساعت، نمایندهٔ funding تاریخی نیست. تست فشار هر سه را دوبرابر می‌کند.',
        '- محاسبات سفارش، سایز، استاپ/هدف، هزینه و گزارش از موتور مشترک است. برابری عددی حالت عادی و optimizer برای بازده، موجودی، تعداد معامله و افت تأیید شد.',
        '- ۱۰ seed معادل ۱۰ بازار مستقل نیست. استفادهٔ دوباره از ۲۰۲۵ ریسک بیش‌برازش دارد؛ نتایج سودده آموزش به‌تنهایی تأیید استراتژی نیستند.', '',
        '- [پارامتر منتخب](final/selected/params.json)', '- [مقایسه CSV](final/comparison.csv)',
        '- [مقایسه سالانه CSV](final/yearly_comparison.csv)', '- [حساسیت کنترل‌شده CSV](sensitivity/controlled_probes.csv)',
        '- [چارت تعاملی](final/selected/backtest/chart.html)', '- [معاملات و اندیکاتورها PNG](final/selected/trade_inspection.png)',
        '- [داشبورد و فایل‌های موتور](final/selected/backtest/report_index.html)', '- [گزارش XLSX موتور](final/selected/backtest/run_report.xlsx)',
        '- [فریز انتخاب](selection_before_secondary.json)', '- [ممیزی معماری](architecture_after.json)', '',
        '```powershell',
        'python -m strategies.range_reversion --params-file outputs/range_reversion/long_focused_ten_20261021/final/selected/params.json --start 2026-01-01 --end 2026-10-01 --no-show-chart --output-dir outputs/range_reversion/long_focused_selected_replay', '```', '']
    (CAMPAIGN/'REPORT_FA.md').write_text('\n'.join(text), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=('broad', 'focus', 'final', 'all', 'audit'), default='all')
    args = parser.parse_args()
    initialize()
    if args.phase in ('broad', 'all'):
        run_batch(broad_plan())
    if args.phase in ('focus', 'all'):
        run_batch(focused_plan())
    if args.phase in ('final', 'all'):
        finalize()
    if args.phase == 'audit':
        print(json.dumps(audit()), flush=True)


if __name__ == '__main__':
    main()
