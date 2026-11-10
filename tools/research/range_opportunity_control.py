"""Finite 8 x 5000 public SMART study, keeping the financial source unchanged.

Search more useful opportunities under fixed risk, then entry/exit/pause policy.
Selection protects the previous control's adaptive 2025 normal/stressed return,
activity and weakest training year. Secondary/full windows never select a leader.
"""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research import range_weighted_control as previous
from tools.research.range_campaign import dump, sha
from tools.research.range_rejection_5000 import read, identity
from tools.research.range_evaluate import evaluate
from strategies.range_reversion import strategy as plugin
from strategy_adapter import resolve_strategy

P = ROOT / 'outputs/range_reversion/opportunity_control_20261026'
V = ROOT / 'outputs/verification/range_opportunity_control_20261026'
OLD = previous.P
WINDOWS = previous.WINDOWS
KEYS = previous.KEYS
SELECT = ('train', 'validation', 'train_double_cost', 'validation_double_cost')
ALL = SELECT + ('secondary', 'full', 'secondary_double_cost', 'full_double_cost')
MONEY = ('balance', 'risk_per_trade', 'max_gross_exposure', 'leverage',
         'trade_amount_percent', 'fee_rate', 'slippage_rate', 'funding_rate_per_8h')
FIXED = ('use_rejection_entry', 'use_rejection_structure', 'rejection_require_followthrough',
         'use_box_entry', 'use_box_stop', 'use_oscillator_entry', 'use_range_filter',
         'use_chop_filter', 'use_daily_range_filter', 'use_reward_filter', 'take_profit_r',
         'use_trade_pause', 'use_entry_score', 'use_exit_score', 'use_regime_policy')
NAMES = ('فرصت و هندسه ورود', 'وزن و تأیید ورود', 'خروج و نگهداری', 'مکث و وضعیت رنج')


def now():
    return datetime.now(timezone.utc).isoformat()


def audit():
    before = read(P / 'architecture_before.json')
    changed = [name for name, digest in before.items() if sha(ROOT / name) != digest]
    assert not changed, changed
    assert sha(plugin.DATA_FILE) == read(P / 'protocol.json')['data_sha256']
    assert previous.sources() == read(P / 'protocol.json')['source_sha256']
    return dict(core_files=len(before), changed=changed, data_unchanged=True,
                financial_source_unchanged=True)


def annual_returns(result):
    """Compound engine monthly returns of the same continuous training path."""
    years = {}
    months = result['monthly_return_months']
    returns = result['monthly_returns']
    assert len(months) == len(returns)
    for month, value in zip(months, returns):
        year = str(month)[:4]
        years[year] = years.get(year, 1.) * (1. + float(value))
    return {year: (factor - 1.) * 100 for year, factor in years.items()}


def assess(results, baseline):
    """Pure primary selection rule; no 2026 or full-window result is accepted."""
    assert set(results) == set(SELECT) and set(baseline) == set(SELECT)
    checks, global_returns, range_returns, drawdowns = {}, [], [], []
    for name, r in results.items():
        b = baseline[name]
        train = name.startswith('train')
        years = 7 if train else 1
        group = r['regime_groups'].get('range', {})
        base_group = b['regime_groups'].get('range', {})
        floor = .9 if train else 1.
        dd_limit = (14 if train else 9) if name.endswith('double_cost') else (12 if train else 8)
        checks[name] = bool(
            r['total_profit_percent'] >= floor * b['total_profit_percent'] - 1e-9
            and r['total_profit_percent'] > 0
            and r['closed_trades'] >= b['closed_trades']
            and group.get('net_pnl', 0) >= .9 * base_group.get('net_pnl', 0) - 1e-9
            and group.get('net_pnl', 0) > 0
            and group.get('trades', 0) >= (10 if train else 5)
            and r['maximum_drawdown'] >= -dd_limit and not r.get('liquidations', 0))
        amount = float(r['total_profit_percent'])
        global_returns.append(((1 + amount / 100) ** (1 / years) - 1) * 100
                              if amount > -100 else -100.)
        # All runs keep initial equity 1000. These are attributed cash returns,
        # not an independently traded range-only portfolio.
        range_returns.append(group.get('net_pnl', 0) / 1000 / years * 100)
        drawdowns.append(abs(float(r['maximum_drawdown'])))
    year_returns = {name: annual_returns(results[name]) for name in ('train', 'train_double_cost')}
    base_years = {name: annual_returns(baseline[name]) for name in year_returns}
    for name in year_returns:
        assert set(year_returns[name]) == set(base_years[name]) == {str(y) for y in range(2018, 2025)}
        checks[name + '_weakest_year'] = min(year_returns[name].values()) >= min(base_years[name].values()) - .25 - 1e-9
    activity = min(1., results['train']['closed_trades'] / 600,
                   results['validation']['closed_trades'] / 100)
    support = min(1., results['train']['regime_groups'].get('range', {}).get('trades', 0) / 100,
                  results['validation']['regime_groups'].get('range', {}).get('trades', 0) / 30)
    worst_year = min(value for rows in year_returns.values() for value in rows.values())
    quality = math.sqrt(max(0., min(global_returns)) * max(0., min(range_returns)))
    score = quality / max(5., *drawdowns) * activity * math.sqrt(support)
    score /= 1 + max(0., -worst_year) / 5
    eligible = all(checks.values())
    return dict(eligible=eligible, checks=checks, annual_training_returns=year_returns,
        activity_fraction=activity, range_sample_support=support,
        rank=[int(eligible), score, worst_year, min(global_returns), activity,
              results['validation_double_cost']['total_profit_percent']])


def scenario(params, name, destination):
    if destination.exists():
        return read(destination)
    tune = dict(params)
    if name.endswith('_double_cost'):
        for key in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h'):
            tune[key] *= 2
    import pandas as pd
    labels = pd.read_csv(P / 'causal_daily_regimes.csv', index_col=0).regime.to_dict()
    return evaluate(tune, *WINDOWS[name.removesuffix('_double_cost')], labels, destination)


def candidate(params):
    key, params = identity(params)
    out = P / 'candidates' / key
    target = out / 'selection.json'
    if target.exists():
        return read(target)
    dump(out / 'params.json', params)
    results = {name: scenario(params, name, out / (name + '.json')) for name in SELECT}
    baseline = {name: read(P / 'control' / (name + '.json')) for name in SELECT}
    row = dict(key=key, params=params, selection_scenarios=results,
        training={k: results['train'][k] for k in KEYS},
        validation={k: results['validation'][k] for k in KEYS}, **assess(results, baseline))
    dump(target, row)
    return row


def choose(rows):
    control = candidate(read(P / 'starting_params.json'))
    return max([control, *rows], key=lambda row: (row['rank'], row['key'] == control['key']))


def proposed_grid(index):
    if index == 0:
        return dict(bb_period=[60, 80, 100, 120, 160, 200], bb_std_mult=[1.5, 1.75, 2., 2.25],
            atr_period=[14, 20, 28], min_target_percent=[.25, .5, .75, 1.],
            min_reward_r=[.5, .75, 1.], rejection_reward_floor_atr=[0., 1., 1.5, 2.],
            rejection_structure_lookback=[1, 2, 3, 5], rejection_stop_buffer_atr=[.1, .25, .5],
            stop_atr_mult=[2.5, 3., 4., 5.], rejection_cost_multiple=[2., 3., 4.])
    if index == 1:
        return dict(entry_score_threshold=[50., 62.5, 75., 87.5],
            **{'entry_' + part + '_weight': [.5, 1., 2., 3.] for part in ('rsi', 'close', 'confirmation', 'reward', 'calm')},
            rejection_rsi_limit=[20., 30., 35., 40.], rejection_close_fraction=[.5, .6, .75],
            rejection_followthrough_fraction=[.25, .5, .75, 1.],
            rejection_followthrough_atr=[0., .05, .1, .2])
    if index == 2:
        return dict(exit_score_threshold=[40., 50., 60., 70., 80.],
            **{'exit_' + part + '_weight': [.5, 1., 2., 3.] for part in ('drift', 'efficiency', 'stall', 'opposite', 'giveback')},
            max_hold_bars=[48, 64, 96, 144], rejection_stall_bars=[8, 12, 24, 48],
            rejection_escape_efficiency=[.55, .7, .85, 1.], rejection_exit_extension=[1., 1.25, 1.5, 2.],
            rejection_profit_lock=[False, True], rejection_profit_activation=[.5, .75, 1.],
            rejection_profit_giveback=[.25, .5, .75])
    return dict(loss_pause_bars=[1, 4, 8, 16], win_pause_bars=[1, 2, 4, 8],
        loss_streak_limit=[2, 3, 4], loss_streak_pause_bars=[16, 32, 64, 96],
        regime_enter_threshold=[45., 60., 75.], regime_exit_threshold=[25., 35., 40.],
        regime_confirm_bars=[2, 4, 8], regime_quarantine_bars=[4, 8, 16, 32],
        regime_width_break=[1.25, 1.5, 2.], max_adx=[20., 25., 30., 35.],
        rejection_efficiency_period=[48, 96, 192], rejection_max_efficiency=[.2, .35, .5],
        max_mean_drift_atr=[.5, 1., 2., 4.], rejection_width_growth_limit=[1.25, 1.5, 2., 4.],
        **{'regime_' + part + '_weight': [.5, 1., 2., 3.] for part in ('adx', 'efficiency', 'drift', 'width')})


def grid(params, index, number, stage):
    values = {key: sorted(set(levels + [params[key]])) for key, levels in proposed_grid(index).items()}
    if number:
        import pandas as pd
        frame = pd.read_csv(stage / 'run_01/optimization_results.csv')
        valid = frame[frame.error.isna() & (frame.maximum_drawdown >= -25)]
        normalized = pd.json_normalize(valid.parameters_json.map(json.loads))
        normalized['_return'] = valid.total_profit_percent.to_numpy()
        effects = []
        for name in values:
            grouped = normalized.groupby(name)._return.agg(['median', 'count'])
            grouped = grouped[grouped['count'] >= 10]
            if len(grouped) > 1:
                effects.append(dict(parameter=name, span=float(grouped['median'].max() - grouped['median'].min())))
        effects.sort(key=lambda row: row['span'], reverse=True)
        focused = {}
        for name in dict.fromkeys([*[row['parameter'] for row in effects], *values]):
            at = values[name].index(params[name])
            focused[name] = values[name][max(0, at - 1):at + 2]
            if len(focused) >= 7 and math.prod(map(len, focused.values())) >= 5000:
                break
        if math.prod(map(len, focused.values())) >= 5000:
            values = focused
        dump(stage / 'training_focus.json', dict(training_only=True, confounded_not_causal=True,
            effects=effects, fields=list(values), grid_size=math.prod(map(len, values.values()))))
    # Money fields absent from the public search schema stay in frozen base;
    # never add undeclared constant fee/equity fields to a parameter profile.
    for key in (*FIXED, 'risk_per_trade', 'max_gross_exposure', 'leverage',
                'trade_amount_percent', 'allow_aligned_trend'):
        values.setdefault(key, [params[key]])
    domains = {**previous.RISK_DOMAINS, **plugin.CANONICAL_PARAMETER_DOMAINS}
    for name, levels in values.items():
        if len(levels) > 1:
            assert name in domains and all(v in domains[name] for v in levels), (name, levels)
        for level in levels:
            plugin.build_strategy_config({**params, name: level})
    assert math.prod(map(len, values.values())) >= 5000
    resolve_strategy('range_reversion').validate_profile(values, profile_name='opportunity_control')
    return values


def validate_run(out):
    import pandas as pd
    frame = pd.read_csv(out / 'optimization_results.csv')
    assert len(frame) == frame.test_index.nunique() == 5000
    assert frame.error.isna().all()
    base = read(out / 'base_params.json')
    original = read(P / 'starting_params.json')
    keys = set()
    for encoded in frame.parameters_json:
        key, params = identity(json.loads(encoded))
        keys.add(key)
        assert all(params[name] == original[name] for name in MONEY)
        assert params['leverage'] == 5 and params['risk_per_trade'] == .005
        assert all(params[name] == base[name] for name in FIXED)
    assert len(keys) == 5000 and identity(base)[0] in keys
    assert read(out / 'optimization_summary.json')['completed_tests'] == 5000
    native = read(out / 'validation_results.json')
    assert len(native) == 4 and all(row['error'] is None for row in native)
    assert list(out.rglob('optimization_report.xlsx'))
    return frame


def status():
    rows = sorted(P.glob('stage_*/run_*/review.json'))
    lines = ['# وضعیت چرخه فرصت و پایداری رنج', '', f'UTC: {now()}', '',
        f'{len(rows)} از ۸ دور بررسی‌شده؛ هر دور SMART/FOCUSED و ۵۰۰۰ ترکیب؛ اهرم ۵.', '',
        '| مرحله/دور | سود آموزش٪ | سود ۲۰۲۵٪ | معاملات آموزش/۲۰۲۵ |', '|---|---:|---:|---:|']
    for path in rows:
        r = read(path)['leader']
        lines.append(f'| {path.parent.parent.name}/{path.parent.name} | {r["training"]["total_profit_percent"]:.4f} | '
            f'{r["validation"]["total_profit_percent"]:.4f} | {r["training"]["closed_trades"]}/{r["validation"]["closed_trades"]} |')
    lines += ['', 'تمام تاریخچه قبلاً دیده شده؛ نسخه پژوهشی است و خودکار به best منتقل نمی‌شود.', '']
    (P / 'STATUS_FA.md').write_text('\n'.join(lines), encoding='utf-8')


def review(out, stage):
    target = out / 'review.json'
    if target.exists():
        return read(target)
    frame = validate_run(out)
    valid = frame[(frame.total_profit_percent > 0) & (frame.maximum_drawdown >= -12)]
    distinct = valid.drop_duplicates(['total_profit_percent', 'closed_trades', 'maximum_drawdown', 'final_balance']).copy()
    distinct['training_quality'] = distinct.total_profit_percent / distinct.maximum_drawdown.abs().clip(lower=5)
    distinct['training_quality'] *= (distinct.closed_trades / 600).clip(upper=1).pow(.5)
    tunes = []
    for column in ('total_profit_percent', 'closed_trades', 'training_quality'):
        tunes += [json.loads(v) for v in distinct.sort_values(column, ascending=False).head(6).parameters_json]
    tunes += [row['params'] for row in read(out / 'validation_results.json')]
    tunes += [read(out / 'base_params.json'), read(P / 'starting_params.json')]
    pool = {row['key']: row for row in read(stage / 'pool.json')}
    evaluated = []
    for tune in tunes:
        key, _ = identity(tune)
        if key not in pool:
            pool[key] = candidate(tune)
        evaluated.append(key)
    leader = choose(list(pool.values()))
    ordered = sorted(pool.values(), key=lambda row: row['rank'], reverse=True)
    dump(stage / 'pool.json', ordered)
    row = dict(created_utc=now(), leader=leader, evaluated_keys=sorted(set(evaluated)),
        shortlist_rule='Top six distinct training return, activity and training return/DD*sqrt(activity), plus four native validation controls and retained parents.',
        exhaustive_secondary_validation=False, promoted=False)
    dump(target, row)
    dump(stage / 'research_leader_params.json', leader['params'])
    dump(P / 'checkpoint.json', dict(updated_utc=now(), stage=int(stage.name[-2:]), research_leader=leader, promoted=False))
    status()
    print('REVIEW ' + json.dumps(dict(stage=stage.name, run=out.name, key=leader['key'],
        training=leader['training'], validation=leader['validation'])), flush=True)
    return row


def finish_stage(stage):
    leader = choose(read(stage / 'pool.json'))
    frozen = stage / 'selection_before_secondary.json'
    if not frozen.exists():
        dump(frozen, dict(created_utc=now(), leader=leader, secondary_used_in_selection=False, promoted=False))
    assert read(frozen)['leader']['key'] == leader['key']
    results = {name: scenario(leader['params'], name, stage / 'leader' / (name + '.json')) for name in ALL}
    baseline = {name: read(P / 'control' / (name + '.json')) for name in ALL}
    checks = dict(primary_nonregression=leader['eligible'],
        primary_rank_improved=leader['rank'] > candidate(read(P / 'starting_params.json'))['rank'],
        activity=results['train']['closed_trades'] >= 600 and results['validation']['closed_trades'] >= 100,
        every_window_and_stress_positive=all(r['total_profit_percent'] > 0 for r in results.values()),
        every_window_and_stress_range_positive=all(r['regime_groups'].get('range', {}).get('net_pnl', 0) > 0 for r in results.values()),
        zero_liquidations=all(not r.get('liquidations', 0) for r in results.values()),
        economic_targets=all(results[name].get('economic_qualified', False) for name in WINDOWS),
        full_and_secondary_nonregression=all(results[name]['total_profit_percent'] >= baseline[name]['total_profit_percent']
            for name in ('full', 'secondary', 'full_double_cost', 'secondary_double_cost')))
    native = previous.prior.native_delivery(leader['params'], results, stage)
    parity = previous.prior.scalar_parity(leader['params'], stage)
    dump(stage / 'evaluation.json', dict(leader=leader, scenarios=results, adoption_checks=checks,
        financially_qualified=all(checks.values()), native_delivery=native,
        real_scalar_vector_parity=parity, core_audit=audit(), promoted=False))
    dump(stage / 'completed.json', dict(created_utc=now(), optimizer_evaluations=10000, promoted=False))
    print(f'STAGE {stage.name} COMPLETE; financial adoption {all(checks.values())}', flush=True)


def run_stage(index):
    stage = P / f'stage_{index+1:02d}'
    stage.mkdir(parents=True, exist_ok=True)
    if (stage / 'completed.json').exists():
        for out in sorted(stage.glob('run_*')):
            validate_run(out)
        print(f'SKIP verified complete {stage.name}', flush=True)
        return
    if not (stage / 'protocol.json').exists():
        parents = ([read(P / 'starting_params.json')] if not index else
                   [row['params'] for row in read(P / f'stage_{index:02d}/pool.json')[:6]])
        rows = {identity(params)[0]: candidate(params) for params in parents}
        control = candidate(read(P / 'starting_params.json'))
        rows[control['key']] = control
        dump(stage / 'pool.json', sorted(rows.values(), key=lambda row: row['rank'], reverse=True))
        dump(stage / 'protocol.json', dict(created_utc=now(), stage=index+1, scope=NAMES[index],
            source_sha256=previous.sources(), protocol_sha256=sha(P / 'protocol.json'), seeds=[2303+index*101,2320+index*101]))
    for number in (0, 1):
        out = stage / f'run_{number+1:02d}'
        out.mkdir(exist_ok=True)
        if not (out / 'frozen_run.json').exists():
            params = choose(read(stage / 'pool.json'))['params']
            dump(out / 'base_params.json', params)
            dump(out / 'focused_grid.json', grid(params, index, number, stage))
            dump(out / 'frozen_run.json', dict(created_utc=now(), seed=2303+index*101+number*17,
                source_sha256=previous.sources(), base_sha256=sha(out / 'base_params.json'),
                grid_sha256=sha(out / 'focused_grid.json')))
        frozen = read(out / 'frozen_run.json')
        assert frozen['source_sha256'] == previous.sources()
        assert frozen['base_sha256'] == sha(out / 'base_params.json')
        assert frozen['grid_sha256'] == sha(out / 'focused_grid.json')
        if not (out / 'completed.json').exists():
            command = [sys.executable, '-B', 'tools/research/range_weighted_optimize.py',
                '--strategy', 'range_reversion', '--mode', 'smart', '--profile', 'focused', '--tests', '5000',
                '--seed', str(frozen['seed']), '--workers', '6', '--batch-size', '12',
                '--base-source', 'file', '--base-params', str(out / 'base_params.json'),
                '--param-grid', str(out / 'focused_grid.json'), '--date-policy', 'fixed',
                '--start', '2018-01-01', '--end', '2025-01-01', '--validation-start', '2025-01-01',
                '--validation-end', '2026-01-01', '--validation-top', '4', '--min-trades', '0',
                '--max-drawdown', '25', '--data-file', str(plugin.DATA_FILE), '--timeframe', '15m',
                '--excel-top', '10', '--top-n', '10', '--log-every', '250', '--output-dir', str(out),
                '--runtime-events', str(out / 'progress.jsonl')]
            if (out / 'optimization_results.csv').exists():
                command.append('--resume')
            dump(out / 'command.json', command)
            print(f'START stage {index+1} run {number+1}/2 smart/focused 5000', flush=True)
            with (V / f'stage_{index+1:02d}_run_{number+1:02d}.log').open('a', encoding='utf-8') as log:
                process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            assert process.returncode == 0, 'Optimizer failed; inspect before resuming same campaign'
            validate_run(out)
            dump(out / 'completed.json', dict(created_utc=now(), evaluations=5000, errors=0, core_audit=audit()))
        review(out, stage)
    finish_stage(stage)


def initialize():
    for path in (P, V, ROOT / 'outputs/_tmp'):
        path.mkdir(parents=True, exist_ok=True)
    if (P / 'protocol.json').exists():
        audit()
        verify_baseline()
        return
    assert previous.sources() == read(OLD / 'technical_preflight.json')['source_sha256']
    assert previous.audit()['changed'] == []
    shutil.copyfile(OLD / 'architecture_before.json', P / 'architecture_before.json')
    shutil.copyfile(OLD / 'causal_daily_regimes.csv', P / 'causal_daily_regimes.csv')
    shutil.copyfile(OLD / 'final/research_params.json', P / 'starting_params.json')
    baseline = read(OLD / 'stage_04/evaluation.json')['scenarios']
    dump(P / 'protocol.json', dict(created_utc=now(), baseline_campaign=str(OLD.relative_to(ROOT)),
        baseline_params_sha256=sha(P / 'starting_params.json'), data_sha256=sha(plugin.DATA_FILE),
        source_sha256=previous.sources(), runs=8, tests_per_run=5000, mode='smart', profile='focused',
        windows=WINDOWS, stages=NAMES, workers=6, concurrent_optimizers=1,
        risk='All financial controls fixed: risk .005, leverage 5, gross exposure 1, allocation .5; costs and initial equity unchanged.',
        selection='All four primary normal/double-cost train/2025 paths positive and range cash positive. '
            'Training total return >=90% baseline; 2025 total return >=baseline in each cost scenario. '
            'Trades in each path >=baseline; range cash >=90% baseline and samples >=10 train/5 2025. '
            'Normal DD <=12/8 train/2025, stress DD <=14/9; zero liquidation. '
            'Weakest compounded continuous training year under each cost model cannot deteriorate by >0.25 percentage points. '
            'Rank sqrt(min annual global return * min annual range cash return)/max(5,worst DD) '
            '*min(1,train trades/600,2025 trades/100)*sqrt(range sample support), '
            'divided by (1+max(0,-worst training year)/5). Tie weakest year, annual global return, activity, stressed 2025. '
            'Original control retained and wins exact ties. Freeze before 2026/full comparison.',
        shortlist='Six distinct training return, six activity and six training quality, native validation top four, retained parent/control. Limited replay pool, not exhaustive.',
        adoption='600 train /100 2025 trades, economic targets, normal/stressed all paths and range PnL positive, no liquidation, primary improvement, secondary/full nonregression and actual native/scalar parity. No automatic best or live promotion.',
        independence='All data already seen; 2025 adaptive, 2026 historical comparison only. Double costs change eligible trades. Annual training slices compound monthly returns of same continuous engine path.',
        financial_changes=False, indicators_added=False))
    for name in previous.sources():
        destination = P / 'financial_source' / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)
    verify_baseline()


def verify_baseline():
    if (P / 'baseline_parity.json').exists():
        return
    baseline = read(OLD / 'stage_04/evaluation.json')['scenarios']
    params = read(P / 'starting_params.json')
    equal = {}
    for name in ALL:
        actual = scenario(params, name, P / 'control' / (name + '.json'))
        equal[name] = {key: actual[key] == baseline[name][key] for key in KEYS}
        assert all(equal[name].values()), (name, equal[name])
    dump(P / 'baseline_parity.json', dict(created_utc=now(), exact_metrics=equal, core_audit=audit()))


def preflight():
    from optimizer_candidates import SmartCandidateGenerator
    params = read(P / 'starting_params.json')
    rows = []
    for index in range(4):
        space = grid(params, index, 0, P)
        generator = SmartCandidateGenerator(space, seed=2303+index*101,
            baseline_params=params, strategy_adapter=resolve_strategy('range_reversion'))
        proposals = generator.generate(384)
        assert len(proposals) == 384
        for row in proposals:
            assert all({**params, **row}[name] == params[name] for name in MONEY)
            plugin.build_strategy_config({**params, **row})
        varied = {name: len({row[name] for row in proposals}) for name in proposed_grid(index)}
        assert all(amount > 1 for amount in varied.values()), varied
        rows.append(dict(stage=index+1, proposals=384, actual_distinct_levels=varied))
    dump(P / 'technical_preflight.json', dict(created_utc=now(), coverage=rows,
        financial_source_unchanged=True, baseline_parity_sha256=sha(P / 'baseline_parity.json'), core_audit=audit()))


def final_report():
    import pandas as pd
    results = [read(P / f'stage_{index:02d}/evaluation.json') for index in range(1, 5)]
    baseline = {name: read(P / 'control' / (name + '.json')) for name in ALL}
    lines = ['# فرصت‌های بیشتر و پایداری رنج', '',
        '۸ دور SMART/FOCUSED با ۵۰۰۰ ترکیب در هر دور؛ اهرم ۵ و ریسک، مواجهه و allocation ثابت. '
        'سورس مالی و engine و indicators.py تغییر نکردند. همه تاریخچه قبلاً دیده شده است؛ ۲۰۲۵ انتخاب تطبیقی و ۲۰۲۶ مقایسه تاریخی است.', '',
        '| نسخه | سود کل٪ | معاملات کل | افت کل٪ | سود کل هزینه دوبرابر٪ | سود ۲۰۲۵٪ | سود ۲۰۲۶ هزینه دوبرابر٪ |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for label, scenarios in [('کنترل ۲۵ اکتبر', baseline)] + [(NAMES[i], r['scenarios']) for i, r in enumerate(results)]:
        lines.append(f'| {label} | {scenarios["full"]["total_profit_percent"]:.4f} | '
            f'{scenarios["full"]["closed_trades"]} | {scenarios["full"]["maximum_drawdown"]:.4f} | '
            f'{scenarios["full_double_cost"]["total_profit_percent"]:.4f} | {scenarios["validation"]["total_profit_percent"]:.4f} | '
            f'{scenarios["secondary_double_cost"]["total_profit_percent"]:.4f} |')
    final = results[-1]
    params = final['leader']['params']
    dump(P / 'final/research_params.json', params)
    lines += ['', 'بازده کل برای ۲۰۱۸ تا پایان سپتامبر ۲۰۲۶ است و سالانه نیست. '
        'مثبت بودن سهم رنج، سود یک پرتفوی مستقل فقط‌رنج نیست؛ برچسب علّی گزارش با تشخیص داخلی استراتژی یکسان فرض نشده است.', '',
        '| شرط پذیرش | نتیجه |', '|---|---|']
    for name, value in final['adoption_checks'].items():
        lines.append(f'| {name} | {value} |')
    lines += ['', f'پاس شدن تمام شروط مالی: {final["financially_qualified"]}. انتقال به best و اجرای واقعی انجام نشد.', '',
        'مقایسه با خاموش‌کردن هر قابلیت، با ثابت بودن بقیه پارامترهای نهایی؛ انتخاب دوباره انجام نمی‌شود:', '',
        '| قابلیت خاموش | سود کل٪ | سود ۲۰۲۵٪ | سود ۲۰۲۶ هزینه دوبرابر٪ |', '|---|---:|---:|---:|']
    ablations = {}
    for flag in previous.FLAGS:
        ablations[flag] = {name: scenario({**params, flag: False}, name,
            P / 'final/ablations' / flag / (name + '.json')) for name in ('full', 'validation', 'secondary_double_cost')}
        a = ablations[flag]
        lines.append(f'| {flag} | {a["full"]["total_profit_percent"]:.4f} | {a["validation"]["total_profit_percent"]:.4f} | '
            f'{a["secondary_double_cost"]["total_profit_percent"]:.4f} |')
    dump(P / 'final/ablations.json', dict(reselected=False, results=ablations))
    rows = []
    for index, r in enumerate(results, 1):
        for name, s in r['scenarios'].items():
            rows.append(dict(stage=index, window=name, **{key: s[key] for key in KEYS},
                range_net=s['regime_groups'].get('range', {}).get('net_pnl', 0),
                trend_net=s['regime_groups'].get('trend', {}).get('net_pnl', 0),
                transition_net=s['regime_groups'].get('transition', {}).get('net_pnl', 0)))
    pd.DataFrame(rows).to_csv(P / 'stage_comparison.csv', index=False)
    annual = []
    for name in ('train', 'train_double_cost'):
        for year, value in annual_returns(final['scenarios'][name]).items():
            annual.append(dict(path=name, year=year, continuous_year_return=value))
    pd.DataFrame(annual).to_csv(P / 'final/continuous_training_years.csv', index=False)
    distinct, financial, total = set(), set(), 0
    inventory_rows = []
    for out in sorted(P.glob('stage_*/run_*')):
        frame = validate_run(out)
        total += len(frame)
        distinct.update(identity(json.loads(value))[0] for value in frame.parameters_json)
        financial.update(tuple(row) for row in frame[['total_profit_percent', 'closed_trades', 'maximum_drawdown', 'final_balance']].itertuples(index=False, name=None))
        inventory_rows.append(dict(run=str(out.relative_to(P)), evaluations=5000, errors=0,
            result_sha256=sha(out / 'optimization_results.csv'), grid_sha256=sha(out / 'focused_grid.json')))
    assert total == 40000 and len(inventory_rows) == 8
    inventory = dict(evaluations=total, distinct_normalized_parameters=len(distinct),
        distinct_training_financial_outcomes=len(financial), errors=0, runs=inventory_rows)
    dump(P / 'optimizer_inventory.json', inventory)
    lines += ['', f'۴۰هزار ارزیابی شامل {len(distinct):,} پارامتر متمایز و {len(financial):,} نتیجه مالی آموزش متمایز است؛ '
        'کنترل تکراری و تنظیم بی‌اثر، کشف مستقل نیست.', '',
        '[پارامتر منتخب](final/research_params.json) · [چارت کل](stage_04/leader/native_full/chart.html) · '
        '[XLSX](stage_04/leader/native_full/run_report.xlsx) · [مقایسه سناریوها](stage_comparison.csv)', '']
    (P / 'REPORT_FA.md').write_text('\n'.join(lines), encoding='utf-8')
    dump(P / 'completion_audit.json', dict(completed_utc=now(), runs=8,
        optimizer_evaluations=40000, errors=0, core_audit=audit(), inventory=inventory,
        financially_qualified=final['financially_qualified'], promoted=False,
        report_sha256=sha(P / 'REPORT_FA.md')))
    print('COMPLETE 8 runs / 40000 optimizer evaluations', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preflight', action='store_true')
    args = parser.parse_args()
    os.environ.update(TEMP=str(ROOT / 'outputs/_tmp'), TMP=str(ROOT / 'outputs/_tmp'),
        PYTHONUTF8='1', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    initialize()
    if args.preflight:
        preflight()
        return
    assert (P / 'technical_preflight.json').exists()
    assert (P / 'research_tests.json').exists()
    tests = read(P / 'research_tests.json')
    assert tests['failures'] == tests['errors'] == 0
    assert tests['driver_sha256'] == sha(Path(__file__))
    dump(P / 'pipeline_process.json', dict(started_utc=now(), pid=os.getpid(), finite_runs=8))
    for index in range(4):
        run_stage(index)
    final_report()


if __name__ == '__main__':
    try:
        main()
    except BaseException as error:
        if P.exists():
            dump(P / 'pipeline_failure.json', dict(utc=now(), error=repr(error), evidence_preserved=True))
        raise
