"""Resumable 4 + 8 + 8 + 8 smart/focused studies through the public engine.

Stage transitions require an explicit strategy revision and technical checks.
All market evaluation, receipts, sizing, costs and reports use shared services.
2025 is adaptive selection; 2026 is previously seen comparison, never new OOS.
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
import time

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import dump, sha
from tools.research.range_rejection_5000 import read, identity, source_files
from tools.research.range_evaluate import evaluate
from strategies.range_reversion import strategy as plugin
from strategies._shared.config import RISK_DOMAINS

CAMPAIGN = ROOT/'outputs/range_reversion/staged_evolution_20261024'
VERIFY = ROOT/'outputs/verification/range_staged_evolution_20261024'
PREVIOUS = ROOT/'outputs/range_reversion/followthrough_learning_5000_20261024'
DATA = ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'
WINDOWS = dict(train=('2018-01-01', '2025-01-01'),
               validation=('2025-01-01', '2026-01-01'),
               secondary=('2026-01-01', '2026-10-01'),
               full=('2018-01-01', '2026-10-01'))
COUNTS = (4, 8, 8, 8)
KEYS = ('total_profit_percent', 'closed_trades', 'maximum_drawdown',
        'profit_factor', 'final_balance')
RISK = ('balance', 'risk_per_trade', 'max_gross_exposure', 'leverage',
        'trade_amount_percent', 'fee_rate', 'slippage_rate', 'funding_rate_per_8h')


def now():
    return datetime.now(timezone.utc).isoformat()


def initialize():
    for path in (CAMPAIGN, VERIFY, ROOT/'outputs/_tmp'):
        path.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'), TMP=str(ROOT/'outputs/_tmp'),
                      PYTHONUTF8='1', OPENBLAS_NUM_THREADS='1',
                      OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    target = CAMPAIGN/'protocol.json'
    if not target.exists():
        shutil.copyfile(PREVIOUS/'native_selector_control/params.json',
                        CAMPAIGN/'starting_params.json')
        shutil.copyfile(PREVIOUS/'causal_daily_regimes.csv',
                        CAMPAIGN/'causal_daily_regimes.csv')
        tracked = subprocess.check_output(['git', 'ls-files', '*.py'],
                                         cwd=ROOT, text=True).splitlines()
        core = [p for p in tracked if not p.startswith(
            ('strategies/range_reversion/', 'tests/', 'tools/', 'outputs/'))]
        dump(CAMPAIGN/'architecture_before.json', {p: sha(ROOT/p) for p in core})
        dump(target, dict(created_utc=now(), runs_per_stage=COUNTS,
            tests_per_run=5000, requested_optimizer_evaluations=140000,
            mode='smart', profile='focused', workers=6, concurrent_runs=1,
            leverage=5, windows=WINDOWS, data_sha256=sha(DATA),
            starting_sha256=sha(CAMPAIGN/'starting_params.json'),
            origin=str(PREVIOUS/'native_selector_control/frozen_control.json'),
            starting_status='Research control only; below activity gate; not approved.',
            stages=['A: unchanged model, four complementary focuses',
                    'B: causal entry confirmation revision, eight runs',
                    'C: exit revision, eight runs',
                    'D: one additional causal strategy capability, eight runs'],
            selection='Positive train AND 2025 returns and DD<=25/15 first; maximize min(train seven-year CAGR, 2025 return) multiplied by min(1,train trades/600,2025 trades/100). Then raw worst annual return, activity and 2025 return. Always retain current parent and original control. No losing candidate displaces a positive valid parent.',
            shortlist='Per run: 24 distinct best positive training outcomes at DD<=25, eight activity-qualified training leaders, eight native validation candidates, base and original control. Deduplicate financial outcomes before 2025 evaluation.',
            continuation='Warm start from highest-ranked accumulated research candidate. Stage changes evaluated with feature off as a comparison control. Freeze selection before 2026/full/stress comparisons.',
            adoption='Unchanged minimum 600 train and 100 validation trades, positive train/validation/2026/full, DD<=25 train/15 validation, doubled costs positive including 2026, positive range PnL on validation/2026/full, no liquidation, technical/scalar parity and unchanged core. No automatic promotion or live orders.',
            independence='All history has already been seen. Adaptive 2025 and historical 2026 comparison are not fresh holdouts.',
            accounting='Shared engine only; fixed risk .005, max exposure 2, balance 1000, fee .0005/slippage .0001/funding proxy .00005 per 8h. Double cost also changes economic entry filter.',
            reporting_adapter='range_staged_optimize normalizes only scatter-table objective_score in process memory. Search/results/ranking/core source unchanged.',
            pending_stage_policy='Do not launch a changed-model stage until its mechanism, source snapshot and technical validation have been frozen. No unbounded automatic extra stages.'))
    assert sha(DATA) == read(target)['data_sha256']
    assert sha(CAMPAIGN/'starting_params.json') == read(target)['starting_sha256']


def source_hashes():
    return {str(p.relative_to(ROOT)): sha(p) for p in source_files()}


def core_audit():
    before = read(CAMPAIGN/'architecture_before.json')
    changed = [p for p, digest in before.items() if sha(ROOT/p) != digest]
    # New indicators, if needed, are separately reviewed and versioned later.
    assert not changed, changed
    return dict(core_files=len(before), changed=changed, data_unchanged=(
        sha(DATA) == read(CAMPAIGN/'protocol.json')['data_sha256']))


def scenario(params, window, target):
    if target.exists():
        return read(target)
    labels = pd.read_csv(CAMPAIGN/'causal_daily_regimes.csv', index_col=0).regime.to_dict()
    return evaluate(params, *WINDOWS[window], labels, target)


def selection_amendment(stage):
    try:
        number = int(stage.name.removeprefix('stage_'))
    except ValueError:
        return None
    path = CAMPAIGN/'protocol_amendments/range_priority_from_stage_03.json'
    if not path.exists():
        return None
    amendment = read(path)
    if number < amendment['effective_from_stage']:
        return None
    assert sha(ROOT/'tools/research/range_staged_selection.py')==amendment['helper_sha256']
    return amendment


def candidate(params, stage):
    key, params = identity(params)
    out = stage/'candidates'/key
    if not (out/'params.json').exists():
        dump(out/'params.json', params)
    training = scenario(params, 'train', out/'train.json')
    validation = scenario(params, 'validation', out/'validation.json')
    tr, va = (float(r['total_profit_percent']) for r in (training, validation))
    annual = ((1+tr/100)**(1/7)-1)*100 if tr > -100 else -100.
    activity = min(1., training['closed_trades']/600, validation['closed_trades']/100)
    positive = (tr > 0 and va > 0 and training['maximum_drawdown'] >= -25
                and validation['maximum_drawdown'] >= -15)
    worst = min(annual, va)
    rank = [int(positive), worst*activity if positive else worst,
            worst, activity, va]
    result = dict(key=key, params=params, training={k: training[k] for k in KEYS},
                validation={k: validation[k] for k in KEYS},
                activity_fraction=activity, both_positive_and_risk_valid=positive,
                activity_qualified=training['closed_trades']>=600 and validation['closed_trades']>=100,
                rank=rank)
    if selection_amendment(stage):
        from tools.research.range_staged_selection import range_priority
        result.update(range_priority(training,validation,params['balance'],rank))
    return result


def baseline_preflight(stage):
    current = candidate(read(CAMPAIGN/'starting_params.json'), stage)
    previous = read(PREVIOUS/'native_selector_control/evaluation.json')['scenarios']
    equal = {w: {k: current['training' if w=='train' else 'validation'][k]
                     == previous[w][k] for k in KEYS}
             for w in ('train', 'validation')}
    assert all(all(v.values()) for v in equal.values()), equal
    dump(stage/'baseline_parity.json', dict(created_utc=now(), equal=equal))
    dump(stage/'pool.json', [current])
    return current


def focused_grid(params, run_index, stage_index):
    focuses = [
        dict(bb_period=[80,100,120,160,220], min_target_percent=[.25,.5,.75],
             min_reward_r=[.5,.75,1.,1.25], rejection_reward_floor_atr=[1.,1.5,2.,3.],
             rejection_stop_buffer_atr=[.25,.5,.75], stop_atr_mult=[2.5,3.,4.,5.],
             rejection_width_growth_limit=[1.25,1.5,2.,4.], max_hold_bars=[64,96,144,192]),
        dict(rejection_efficiency_period=[24,48,96,192], rejection_max_efficiency=[.2,.35,.5,.65],
             rejection_rsi_period=[2,3,5,7,14], rejection_rsi_limit=[20.,30.,35.,40.,45.,49.],
             rejection_close_fraction=[.5,.6,.75], max_adx=[20.,25.,30.,35.,40.],
             max_mean_drift_atr=[.5,1.,2.,4.], bb_period=[80,120,160,220],
             min_target_percent=[.25,.5,.75]),
        dict(bb_period=[60,80,100,120,160,220], bb_std_mult=[1.5,1.75,2.,2.25,2.5],
             rejection_structure_lookback=[1,2,3,5], rejection_width_growth_limit=[1.,1.25,1.5,2.,4.,99.],
             rejection_stop_buffer_atr=[.1,.25,.5,.75], stop_atr_mult=[2.5,3.,4.,5.],
             atr_period=[10,14,20,28], min_reward_r=[.5,.75,1.],
             rejection_reward_floor_atr=[1.,1.5,2.,3.]),
        dict(bb_period=[80,100,120,160,220], rejection_reward_floor_atr=[1.,1.5,2.,3.],
             min_reward_r=[.5,.75,1.,1.25], min_target_percent=[.25,.5,.75],
             rejection_cost_multiple=[2.,3.,4.], rejection_rsi_limit=[20.,30.,40.,49.],
             rejection_width_growth_limit=[1.25,1.5,2.,4.], rejection_stop_buffer_atr=[.25,.5,.75],
             max_hold_bars=[64,96,144,192], rejection_stall_bars=[4,8,12,24,48])]
    varying = focuses[run_index % len(focuses)]
    if stage_index == 1:
        entry_focus = [
            dict(rejection_rsi_period=[2,3,5,7,14],rejection_rsi_limit=[20.,30.,35.,40.,45.,49.],
                 rejection_close_fraction=[.5,.6,.75],bb_period=[60,80,120,160,220],
                 bb_std_mult=[1.5,1.75,2.,2.25],min_target_percent=[.25,.5,.75]),
            dict(rejection_efficiency_period=[24,48,96,192],rejection_max_efficiency=[.2,.35,.5,.65],
                 max_adx=[20.,25.,30.,35.,40.],max_mean_drift_atr=[.5,1.,2.,4.],
                 bb_period=[60,80,120,160,220],rejection_cost_multiple=[2.,3.,4.]),
            dict(min_reward_r=[.5,.75,1.,1.25],rejection_reward_floor_atr=[1.,1.5,2.,3.],
                 min_target_percent=[.25,.5,.75],rejection_stop_buffer_atr=[.1,.25,.5,.75],
                 stop_atr_mult=[2.5,3.,4.,5.],bb_period=[60,80,120,160,220]),
            dict(bb_period=[60,80,120,160,220],bb_std_mult=[1.5,1.75,2.,2.25,2.5],
                 atr_period=[10,14,20,28],rejection_structure_lookback=[1,2,3,5],
                 rejection_width_growth_limit=[1.,1.25,1.5,2.,4.,99.],
                 rejection_rsi_limit=[20.,30.,40.,49.])]
        varying = {**entry_focus[run_index%4],
                   'rejection_followthrough_fraction':[.25,.5,.75,1.],
                   'rejection_followthrough_atr':[0.,.05,.1,.2]}
    elif stage_index == 2:
        exit_focus = [
            dict(max_hold_bars=[64,96,144,192],rejection_stall_bars=[4,8,12,24,48],
                 rejection_escape_efficiency=[.55,.7,.85,1.],max_mean_drift_atr=[.5,1.,2.,4.],
                 min_target_percent=[.25,.5,.75],take_profit_r=[0.,.5]),
            dict(stop_atr_mult=[2.,2.5,3.,4.,5.],rejection_stop_buffer_atr=[.1,.25,.5,.75],
                 rejection_structure_lookback=[1,2,3,5],min_reward_r=[.5,.75,1.,1.25],
                 rejection_reward_floor_atr=[1.,1.5,2.,3.],max_hold_bars=[64,96,144,192]),
            dict(take_profit_r=[0.,.5],max_hold_bars=[64,96,144,192],
                 min_target_percent=[.25,.5,.75],min_reward_r=[.5,.75,1.,1.25],
                 bb_period=[60,80,120,160,220],rejection_cost_multiple=[2.,3.,4.]),
            dict(max_hold_bars=[64,96,144,192],rejection_stall_bars=[4,8,12,24,48],
                 rejection_escape_efficiency=[.55,.7,.85,1.],min_target_percent=[.25,.5,.75],
                 rejection_stop_buffer_atr=[.1,.25,.5,.75],stop_atr_mult=[2.5,3.,4.,5.])]
        # Public config requires escape efficiency >= entry efficiency.
        varying = {**exit_focus[run_index%4], 'rejection_profit_lock':[False,True],
                   'rejection_profit_activation':[.5,.75,1.],
                   'rejection_profit_giveback':[.25,.5,.75],
                   'rejection_exit_extension':[1.,1.25,1.5,2.]}
        if 'rejection_escape_efficiency' in varying:
            varying['rejection_escape_efficiency'] = [v for v in varying['rejection_escape_efficiency']
                                                      if v>=params['rejection_max_efficiency']]
    elif stage_index == 3:
        varying = {**focuses[run_index%4], 'use_daily_range_filter':[False,True],
                   'daily_adx_period':[10,14,20], 'daily_efficiency_period':[10,20,30],
                   'daily_max_adx':[20.,25.,30.], 'daily_max_efficiency':[.15,.2,.25,.35]}
        # Keep the exit model chosen by the preceding stage; tune regime gating
        # and its interaction with existing entry geometry, not a forced rewrite.
        varying.pop('rejection_stall_bars',None)
    if stage_index and run_index >= 4:
        varying = adaptive_focus(params, varying, stage_index)
    if 'rejection_max_efficiency' in varying:
        varying['rejection_max_efficiency'] = [v for v in varying['rejection_max_efficiency']
                                               if v<=params['rejection_escape_efficiency']]
    # Warm starts always belong to the grid; no unsupported public-grid values.
    varying = {k: sorted(set(v+[params[k]])) for k, v in varying.items()}
    fixed_names = ('leverage', 'use_rejection_entry', 'use_rejection_structure',
        'rejection_require_followthrough', 'use_oscillator_entry', 'use_box_entry',
        'use_box_stop', 'use_range_filter', 'use_chop_filter', 'use_daily_range_filter',
        'use_reward_filter', 'take_profit_r')
    if 'rejection_profit_lock' in params:
        fixed_names += ('rejection_profit_lock',)
    result = {**{k: [params[k]] for k in fixed_names}, **varying}
    domains = {**RISK_DOMAINS, **plugin.CANONICAL_PARAMETER_DOMAINS}
    for k, values in result.items():
        assert k in domains, k
        assert all(v in domains[k] for v in values), (k, values)
        for value in values:
            plugin.build_strategy_config({**params, k: value})
    assert math.prod(len(v) for v in result.values()) >= 5000
    return result


def adaptive_focus(params, proposed, stage_index):
    """Training-only, descriptive influence guides the latter four runs.

    Marginal effects in an adaptive search are confounded; these are a focusing
    heuristic, never causal importance or validation evidence.
    """
    stage = CAMPAIGN/f'stage_{stage_index+1:02d}'
    samples = []
    for out in sorted(stage.glob('run_*')):
        if not (out/'completed.json').exists():
            continue
        frame = pd.read_csv(out/'optimization_results.csv',usecols=[
            'parameters_json','total_profit_percent','maximum_drawdown','error'])
        frame = frame[frame.error.isna() & (frame.maximum_drawdown>=-25)]
        if frame.empty:
            continue
        values = pd.json_normalize(frame.parameters_json.map(json.loads)).reset_index(drop=True)
        values['_return'] = frame.total_profit_percent.to_numpy()
        samples.append(values)
    if not samples:
        return proposed
    frame = pd.concat(samples,ignore_index=True)
    effects = []
    for name in proposed:
        grouped = frame.groupby(name,dropna=False)._return.agg(['median','count'])
        grouped = grouped[grouped['count']>=10]
        if len(grouped)>1:
            effects.append(dict(parameter=name, median_return_span=float(
                grouped['median'].max()-grouped['median'].min()),observations=int(grouped['count'].sum())))
    effects.sort(key=lambda r:(r['median_return_span'],r['parameter']),reverse=True)
    mandatory = {1:('rejection_followthrough_fraction','rejection_followthrough_atr'),
                 2:('rejection_profit_lock','rejection_profit_activation','rejection_profit_giveback','rejection_exit_extension'),
                 3:('use_daily_range_filter','daily_max_adx','daily_max_efficiency')}[stage_index]
    names = list(dict.fromkeys([*mandatory,*[r['parameter'] for r in effects],*proposed]))
    result = {}
    for name in names:
        domain = sorted(set(proposed[name]+[params[name]]))
        at = domain.index(params[name])
        result[name] = domain[max(0,at-1):min(len(domain),at+2)]
        if len(result)>=8 and math.prod(len(v) for v in result.values())>=5000:
            break
    # Sparse/binary grids may need wider levels to reach the promised budget.
    if math.prod(len(v) for v in result.values())<5000:
        for name in names:
            result[name] = sorted(set(proposed[name]+[params[name]]))
            if math.prod(len(v) for v in result.values())>=5000:
                break
    history = stage/'focus_history'
    sequence = len(list(history.glob('*.json'))) if history.exists() else 0
    dump(history/f'focus_{sequence+1:02d}.json',dict(created_utc=now(),
        training_only=True,not_causal_importance=True,effects=effects,
        fields=list(result),grid_size=math.prod(len(v) for v in result.values())))
    return result


def prepare_stage(index):
    stage = CAMPAIGN/f'stage_{index+1:02d}'
    stage.mkdir(parents=True, exist_ok=True)
    target = stage/'protocol.json'
    if not target.exists():
        amendment = selection_amendment(stage)
        if index == 0:
            assert source_hashes() == read(PREVIOUS/'protocol.json')['source_sha256']
        else:
            previous_stage = CAMPAIGN/f'stage_{index:02d}'
            assert (previous_stage/'completed.json').exists()
            revision = 'prepared_exit_revision' if index>=2 else 'prepared_revision'
            validation = read(CAMPAIGN/revision/'activated_validation.json')
            assert validation['tests']==(51 if index>=2 else 47) and validation['errors']==validation['failures']==0
            assert all(all(v.values()) for v in validation['disabled_feature_parity'].values())
            manifest = read(CAMPAIGN/revision/'manifest.json')
            assert all(sha(ROOT/'strategies/range_reversion'/p)==digest
                       for p,digest in manifest['after_sha256'].items())
        for path in source_files():
            out = stage/'source'/path.relative_to(ROOT)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, out)
        names = ['range_staged_evolution.py', 'range_staged_optimize.py']
        if amendment:
            names.append('range_staged_selection.py')
            shutil.copyfile(CAMPAIGN/'protocol_amendments/range_priority_from_stage_03.json',
                            stage/'selection_amendment.json')
        if index>=2:
            names.append('range_staged_exit_revision.py')
            for item in ('manifest.json','activated_validation.json'):
                shutil.copyfile(CAMPAIGN/'prepared_exit_revision'/item,stage/('exit_revision_'+item))
            shutil.copyfile(CAMPAIGN/'protocol_amendments/extended_exit_from_stage_03.json',
                            stage/'exit_revision_amendment.json')
        for name in names:
            shutil.copyfile(ROOT/'tools/research'/name, stage/name)
        dump(target, dict(created_utc=now(), stage=index+1, runs=COUNTS[index],
            tests_per_run=5000, source_sha256=source_hashes(),
            source_changed=index in (1,2), strategy_activation_changed=index>0,
            hypothesis=[
                'Four complementary focused searches around the profitable follow-through research control. No rule change until all four complete.',
                'Earlier but closed fractional follow-through plus optional prior-ATR noise margin. Compare the original full break in every search. Exit additions remain disabled.',
                'Test a farther frozen target derived from actual entry and signal mean, plus optional close-based profit giveback. Compare original mean, disabled giveback and existing protective R targets. Entry quality carried forward.',
                'Add the existing previous-completed-day ADX/efficiency regime gate, with disabled controls. Reuse existing indicator implementations and chart panel.'
            ][index],
            technical_tests=('38 previously passed; same financial source. Baseline exact metric replay performed here.' if index==0 else
                             '47 tests passed; four-window disabled-feature parity exact.' if index==1 else
                             '51 strategy tests plus 6 research-selection tests; four-window disabled-feature parity exact.'),
            later_four_runs='For B/C/D, use training-only marginal median-return spans to focus local neighbors. This adaptive-search diagnostic is confounded, not causal importance.',
            seeds=[503+index*101+12*i for i in range(COUNTS[index])],
            selection=amendment['selection'] if amendment else read(CAMPAIGN/'protocol.json')['selection'],
            selection_amendment_sha256=(sha(stage/'selection_amendment.json') if amendment else None)))
        if index==0:
            baseline_preflight(stage)
        else:
            prior = read(CAMPAIGN/f'stage_{index:02d}/selection_before_secondary.json')['top_eight']
            if amendment:
                ranges = CAMPAIGN/f'stage_{index:02d}/range_watchlist_v2/watchlist.json'
                assert ranges.exists(), 'Previous range controls must be frozen before continuing'
                prior += read(ranges)['top_eight']
            pool = {r['key']:r for r in [candidate(p['params'],stage) for p in prior]}
            control = candidate(read(CAMPAIGN/'starting_params.json'),stage)
            pool[control['key']] = control
            dump(stage/'pool.json',sorted(pool.values(),key=lambda r:(r['rank'],r['key']),reverse=True))
    assert source_hashes() == read(target)['source_sha256']
    saved = read(target)
    if saved.get('selection_amendment_sha256'):
        assert saved['selection_amendment_sha256']==sha(
            CAMPAIGN/'protocol_amendments/range_priority_from_stage_03.json')
        selection_amendment(stage)
    core_audit()
    return stage


def validate_run(out):
    frame = pd.read_csv(out/'optimization_results.csv')
    assert len(frame) == 5000 and frame.error.isna().all()
    assert frame.test_index.nunique() == 5000
    base = read(out/'base_params.json')
    keys = set()
    for encoded in frame.parameters_json:
        key, params = identity(json.loads(encoded))
        assert all(params[k] == base[k] for k in RISK)
        assert params['leverage'] == 5 and params['use_rejection_entry']
        assert params['use_rejection_structure'] and params['rejection_require_followthrough']
        keys.add(key)
    assert len(keys) == 5000 and identity(base)[0] in keys
    summary = read(out/'optimization_summary.json')
    assert summary['completed_tests'] == summary['requested_tests'] == 5000
    native = read(out/'validation_results.json')
    assert len(native) == 8 and all(row['error'] is None for row in native)
    assert list(out.rglob('optimization_report.xlsx')), 'Native analytics workbook missing'
    return frame


def review_run(stage, out):
    target = out/'review.json'
    if target.exists():
        return read(target)
    frame = validate_run(out)
    positive = frame[frame.error.isna() & (frame.maximum_drawdown >= -25)
                     & (frame.total_profit_percent > 0)]
    # Distinct outcomes prevent narrow parameter aliases consuming the shortlist.
    distinct = positive.sort_values(['total_profit_percent', 'test_index'],
        ascending=[False, True], kind='stable').drop_duplicates(
            ['total_profit_percent', 'closed_trades', 'maximum_drawdown', 'final_balance'])
    shortlist = list(distinct.head(24).parameters_json)
    shortlist += list(distinct[distinct.closed_trades>=600].head(8).parameters_json)
    params = [json.loads(s) for s in shortlist]
    params += [r['params'] for r in read(out/'validation_results.json')]
    params += [read(out/'base_params.json'), read(CAMPAIGN/'starting_params.json')]
    pool = {r['key']: r for r in read(stage/'pool.json')}
    seen, evaluated = set(), []
    for p in params:
        key, _ = identity(p)
        if key in seen:
            continue
        seen.add(key)
        row = pool.get(key) or candidate(p, stage)
        pool[key] = row
        evaluated.append(row)
    ordered = sorted(pool.values(), key=lambda r: (r['rank'], r['key']), reverse=True)
    leader = ordered[0]
    assert leader['both_positive_and_risk_valid']
    result = dict(created_utc=now(), run=out.name, shortlist=len(evaluated),
        training_positive_candidates=len(positive),
        training_active_positive=int((positive.closed_trades>=600).sum()),
        positive_validation_shortlist=sum(r['both_positive_and_risk_valid'] for r in evaluated),
        evaluated_keys=[r['key'] for r in evaluated], leader=leader,
        selection_before_secondary=True, promoted=False)
    dump(target, result)
    dump(stage/'pool.json', ordered)
    dump(stage/'research_leader_params.json', leader['params'])
    dump(CAMPAIGN/'checkpoint.json', dict(updated_utc=now(), stage=read(stage/'protocol.json')['stage'],
        finished_runs=sum(len(list(p.glob('run_*/completed.json'))) for p in CAMPAIGN.glob('stage_*')),
        last_run=str(out), research_leader=leader, promoted=False))
    update_status()
    print('REVIEW '+json.dumps({k: result[k] for k in (
        'run','shortlist','training_positive_candidates','training_active_positive')})+
        ' LEADER '+json.dumps({k:leader[k] for k in ('key','training','validation','activity_fraction')}), flush=True)
    return result


def update_status():
    runs = sorted(CAMPAIGN.glob('stage_*/run_*/completed.json'))
    lines = ['# وضعیت پژوهش رنج', '',
             f'آخرین به‌روزرسانی UTC: {now()}', '',
             f'دورهای پایان‌یافته: {len(runs)} از ۲۸؛ ارزیابی‌های پایان‌یافته: {len(runs)*5000:,} از ۱۴۰٬۰۰۰.', '',
             'هر دور smart/focused و ۵۰۰۰ کاندید است؛ اهرم ۵، یک optimizer با ۶ worker.', '',
             '| مرحله | دور | بازده آموزشِ پیشرو٪ | بازده ۲۰۲۵٪ | معاملات آموزش/۲۰۲۵ |',
             '|---|---|---:|---:|---:|']
    for path in runs:
        review = path.parent/'review.json'
        if not review.exists():
            continue
        row = read(review)['leader']
        lines.append(f'| {path.parent.parent.name} | {path.parent.name} | '
            f'{row["training"]["total_profit_percent"]:.4f} | {row["validation"]["total_profit_percent"]:.4f} | '
            f'{row["training"]["closed_trades"]}/{row["validation"]["closed_trades"]} |')
    lines += ['', 'این اعداد نتیجهٔ پژوهش تاریخی‌اند؛ هیچ نسخه‌ای خودکار به best یا اجرای واقعی منتقل نمی‌شود.',
              'گزارش هر مرحله پس از تکمیل آن در REPORT_FA.md همان مرحله ذخیره می‌شود. گزارش نهایی پس از چهار مرحله در REPORT_FA.md این پوشه نوشته می‌شود.', '']
    (CAMPAIGN/'STATUS_FA.md').write_text('\n'.join(lines),encoding='utf-8')


def optimize_run(stage, number, index):
    out = stage/f'run_{number+1:02d}'
    out.mkdir(parents=True, exist_ok=True)
    if not (out/'base_params.json').exists():
        pool = read(stage/'pool.json')
        params = sorted(pool, key=lambda r:(r['rank'],r['key']), reverse=True)[0]['params']
        dump(out/'base_params.json', params)
        dump(out/'focused_grid.json', focused_grid(params, number, index))
        dump(out/'frozen_run.json', dict(created_utc=now(),
            base_sha256=sha(out/'base_params.json'), grid_sha256=sha(out/'focused_grid.json'),
            source_sha256=source_hashes(), seed=read(stage/'protocol.json')['seeds'][number],
            training_min_trades_for_search=0, adoption_training_min_trades=600,
            adoption_validation_min_trades=100))
    frozen = read(out/'frozen_run.json')
    assert frozen['base_sha256'] == sha(out/'base_params.json')
    assert frozen['grid_sha256'] == sha(out/'focused_grid.json')
    assert frozen['source_sha256'] == source_hashes()
    if not (out/'completed.json').exists():
        command = [sys.executable,'-B','tools/research/range_staged_optimize.py',
            '--strategy','range_reversion','--mode','smart','--profile','focused',
            '--tests','5000','--seed',str(frozen['seed']),'--workers','6','--batch-size','12',
            '--base-source','file','--base-params',str(out/'base_params.json'),
            '--param-grid',str(out/'focused_grid.json'),'--date-policy','fixed',
            '--start',WINDOWS['train'][0],'--end',WINDOWS['train'][1],
            '--validation-start',WINDOWS['validation'][0],'--validation-end',WINDOWS['validation'][1],
            '--validation-top','8','--min-trades','0','--max-drawdown','25',
            '--data-file',str(DATA),'--timeframe','15m','--excel-top','10','--top-n','10',
            '--log-every','250','--output-dir',str(out),'--runtime-events',str(out/'progress.jsonl')]
        if (out/'optimization_results.csv').exists():
            command.append('--resume')
        dump(out/'command.json', command)
        logpath = VERIFY/f'stage_{index+1:02d}_run_{number+1:02d}.log'
        print(f'START stage {index+1} run {number+1}/{COUNTS[index]} seed {frozen["seed"]} | smart/focused 5000 | workers 6', flush=True)
        started = time.perf_counter()
        with logpath.open('a', encoding='utf-8') as log:
            process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        assert process.returncode == 0, f'Optimizer failed: {logpath}; persisted checkpoints retained'
        validate_run(out)
        assert source_hashes() == frozen['source_sha256']
        dump(out/'completed.json', dict(created_utc=now(), evaluations=5000,
             unique_parameters=5000, errors=0, seconds=time.perf_counter()-started,
             exact_base_evaluated=True, source_unchanged=True, core_audit=core_audit()))
    return review_run(stage, out)


def stage_summary(stage):
    target = stage/'selection_before_secondary.json'
    pool = sorted(read(stage/'pool.json'), key=lambda r:(r['rank'],r['key']), reverse=True)
    leader = pool[0]
    if not target.exists():
        dump(target, dict(created_utc=now(), leader=leader, top_eight=pool[:8],
             promoted=False, secondary_used_in_selection=False))
    else:
        assert read(target)['leader']['key'] == leader['key']
    result = dict(leader=leader, scenarios={}, promoted=False)
    for window in WINDOWS:
        result['scenarios'][window] = scenario(leader['params'], window, stage/f'leader/{window}.json')
    for window in ('validation','secondary','full'):
        costs = {**leader['params'], **{k:leader['params'][k]*2 for k in (
            'fee_rate','slippage_rate','funding_rate_per_8h')}}
        result['scenarios'][window+'_double_cost'] = scenario(costs, window,
            stage/f'leader/{window}_double_cost.json')
    result['activity_qualified'] = leader['activity_qualified']
    result['core_audit'] = core_audit()
    baseline = read(PREVIOUS/'native_selector_control/evaluation.json')['scenarios']
    previous_index = read(stage/'protocol.json')['stage']-1
    parent = baseline if previous_index==0 else read(
        CAMPAIGN/f'stage_{previous_index:02d}/evaluation.json')['scenarios']
    deltas = []
    for window, r in result['scenarios'].items():
        original, prior = baseline[window], parent[window]
        deltas.append(dict(window=window,return_percent=r['total_profit_percent'],
            trades=r['closed_trades'],drawdown=r['maximum_drawdown'],
            return_pp_vs_original=r['total_profit_percent']-original['total_profit_percent'],
            return_pp_vs_prior_stage=r['total_profit_percent']-prior['total_profit_percent'],
            trades_vs_original=r['closed_trades']-original['closed_trades'],
            drawdown_pp_vs_original=r['maximum_drawdown']-original['maximum_drawdown']))
    pd.DataFrame(deltas).to_csv(stage/'comparison.csv',index=False)
    result['adoption_checks'] = dict(
        activity=leader['activity_qualified'],
        all_windows_and_double_cost_positive=all(r['total_profit_percent']>0 for r in result['scenarios'].values()),
        range_pnl_positive=all(result['scenarios'][w]['regime_groups'].get('range',{}).get('net_pnl',0)>0
                               for w in ('validation','secondary','full')),
        zero_liquidations=all(not r.get('liquidations',0) for r in result['scenarios'].values()),
        economic_targets=all(result['scenarios'][w].get('economic_qualified',False) for w in WINDOWS),
        unchanged_core=not result['core_audit']['changed'])
    result['financially_qualified'] = all(result['adoption_checks'].values())
    result['native_delivery'] = native_delivery(leader['params'],result['scenarios'],stage)
    result['real_scalar_vector_parity'] = scalar_parity(leader['params'],stage)
    dump(stage/'evaluation.json', result)
    lines = ['# ادامهٔ مرحله‌ای استراتژی رنج', '',
        f'مرحلهٔ {read(stage/"protocol.json")["stage"]}: {read(stage/"protocol.json")["runs"]} دور، هر دور ۵۰۰۰ کاندید smart/focused با اهرم ۵.', '',
        'نسخهٔ پیشرو صرفاً کاندید پژوهشی است و به best منتقل نشده است. تمام تاریخچه قبلاً دیده شده؛ سال ۲۰۲۵ برای انتخاب تطبیقی استفاده شده است.', '',
        '| دوره | بازده خالص٪ | معاملات | افت سرمایه٪ |', '|---|---:|---:|---:|']
    for name, r in result['scenarios'].items():
        lines.append(f'| {name} | {r["total_profit_percent"]:.4f} | {r["closed_trades"]} | {r["maximum_drawdown"]:.4f} |')
    lines += ['', f'شرط فعالیت ۶۰۰/۱۰۰: {leader["activity_qualified"]}. تأیید مالی همهٔ شروط: {result["financially_qualified"]}.',
        'فیلتر روزانه از روز بسته‌شدهٔ قبلی و خروج حفظ سود از قیمت‌های بسته‌شده استفاده می‌کند. خروج اختیاری در بازشدن کندل بعد اجرا می‌شود و سود اجرا را تضمین نمی‌کند.',
        'مقایسهٔ دلتا با نقطهٔ شروع و مرحلهٔ قبل در comparison.csv است. بررسی دوبربر هزینه شامل سخت‌تر شدن شرط ورود هم هست و معاملات ممکن است عوض شوند. نرخ funding یک فرض ثابت است.',
        'خروجی‌ها، گزارش‌های xlsx و نمودارهای هر دور در پوشهٔ همان دور حفظ شده‌اند.', '']
    (stage/'REPORT_FA.md').write_text('\n'.join(lines), encoding='utf-8')
    dump(stage/'completed.json', dict(created_utc=now(),
        optimizer_evaluations=read(stage/'protocol.json')['runs']*5000,
        changed_strategy_ready_for_next_stage=False, promoted=False))
    from tools.research.range_staged_range_frontier import analyze
    analyze(read(stage/'protocol.json')['stage'])
    print('STAGE COMPLETE '+str(stage), flush=True)
    update_status()


def native_delivery(params, scenarios, stage):
    from zipfile import ZipFile
    results = {}
    for window in ('secondary','full'):
        out = stage/'leader'/f'native_{window}'
        marker = out/'verified.json'
        if marker.exists():
            results[window] = read(marker)
            continue
        actual = plugin.run(params,*WINDOWS[window],output_dir=out,trace=True)
        equal = {k:actual[k]==scenarios[window][k] for k in KEYS if k!='profit_factor'}
        assert all(equal.values()), equal
        outputs = {str(p.relative_to(out)):sha(p) for p in out.rglob('*')
                   if p.is_file() and p.suffix in ('.csv','.xlsx','.png','.html','.json','.log')}
        assert any(p.endswith('.xlsx') for p in outputs)
        assert any(p.endswith('.png') for p in outputs)
        assert any(p.endswith('.html') for p in outputs)
        assert any(p.endswith('.csv') for p in outputs)
        for path in out.rglob('*.xlsx'):
            with ZipFile(path) as book:
                assert book.testzip() is None
        payload = read(Path(actual['chart_data_file']))
        assert 'frozen_reversion_target' in payload['overlays']
        if params.get('rejection_profit_lock'):
            assert 'reversion_profit_lock_level' in payload['overlays']
        if params.get('rejection_exit_extension',1.)!=1:
            assert 'frozen_extended_reversion_target' in payload['overlays']
        if params.get('rejection_require_followthrough') and 'rejection_followthrough_fraction' in params:
            assert 'rejection_long_confirmation' in payload['overlays']
        entry_count = 0
        for event in actual['events']:
            if event['kind']=='open':
                entry_count += 1
                assert event['position']['leverage']==5
                assert event['bar']==event['signal']['bar']+1
        results[window] = dict(equal=equal,entries=entry_count,outputs=outputs)
        dump(marker,results[window])
    return results


def scalar_parity(params, stage):
    from unittest.mock import patch
    target = stage/'leader/scalar_vector_parity.json'
    if target.exists():
        return read(target)
    rows = {}
    for window in ('secondary','full'):
        tune = {**params,'optimize':True}
        vector = plugin.run(tune,*WINDOWS[window],trace=True)
        with patch.object(plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
            scalar = plugin.run(tune,*WINDOWS[window],trace=True)
        equal = {k:vector[k]==scalar[k] for k in KEYS}
        assert all(equal.values()), equal
        events = lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in r['events']]
        assert events(vector)==events(scalar)
        rows[window] = dict(equal=equal,event_sequence_equal=True,events=len(vector['events']))
    dump(target,rows)
    return rows


def ensure_exit_revision(args):
    if args.stage<3:
        return False
    revision=CAMPAIGN/'prepared_exit_revision'
    assert (revision/'draft_validation.json').exists(), 'Exit draft must pass before stage C'
    if not (revision/'activated_validation.json').exists():
        assert (CAMPAIGN/'stage_02/completed.json').exists()
        for phase in ('activate','verify-active'):
            logpath=VERIFY/f'exit_revision_{phase}.log'
            with logpath.open('a',encoding='utf-8') as log:
                process=subprocess.run([sys.executable,'-B','tools/research/range_staged_exit_revision.py',phase],
                    cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            assert process.returncode==0,f'Exit revision {phase} failed: {logpath}'
    if not hasattr(plugin.build_strategy_config(),'rejection_exit_extension'):
        assert not args.exit_revision_ready,'Fresh child did not load the exit revision'
        # Keep the original parent waiting on Windows; do not use execv, whose
        # process replacement would break the supervisor's child ownership.
        process=subprocess.run([sys.executable,'-B',str(Path(__file__)),
            '--stage',str(args.stage),'--exit-revision-ready'],cwd=ROOT)
        assert process.returncode==0,'Fresh exit-stage child failed; checkpoint retained'
        return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=int, choices=(1,2,3,4), required=True)
    parser.add_argument('--exit-revision-ready',action='store_true',help=argparse.SUPPRESS)
    args = parser.parse_args()
    if ensure_exit_revision(args):
        return
    initialize()
    index = args.stage-1
    stage = prepare_stage(index)
    for number in range(COUNTS[index]):
        optimize_run(stage, number, index)
    stage_summary(stage)


if __name__ == '__main__':
    main()
