"""Four finite SMART/FOCUSED searches for optional strategy-owned guards."""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump,sha
from tools.research.range_rejection_5000 import read,identity
from tools.research.range_evaluate import evaluate
from tools.research.range_weighted_control import sources
from strategies.range_reversion import strategy as plugin
from strategy_adapter import resolve_strategy

P=ROOT/'outputs/range_reversion/loss_guard_20261026'
V=ROOT/'outputs/verification/range_loss_guard_20261026'
OLD=ROOT/'outputs/range_reversion/opportunity_control_20261026'
WINDOWS=dict(train=('2018-01-01','2024-10-01'),year_a=('2023-10-01','2024-10-01'),
    year_b=('2024-10-01','2025-10-01'),year_c=('2025-10-01','2026-10-01'),
    full=('2018-01-01','2026-10-01'))
YEARS=('year_a','year_b','year_c')
PRIMARY=('train',*YEARS,*[year+'_double_cost' for year in YEARS])
KEYS=('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance')
MONEY=('balance','risk_per_trade','max_gross_exposure','leverage','trade_amount_percent',
       'fee_rate','slippage_rate','funding_rate_per_8h')
FLAGS=('use_entry_guard','use_exit_guard')
FIXED=('use_rejection_entry','use_rejection_structure','rejection_require_followthrough',
    'use_box_entry','use_box_stop','use_oscillator_entry','use_range_filter','use_chop_filter',
    'use_daily_range_filter','use_reward_filter','take_profit_r','use_trade_pause',
    'use_entry_score','use_exit_score','use_regime_policy','rejection_profit_lock')


def now():return datetime.now(timezone.utc).isoformat()


def audit():
    old=read(P/'architecture_before.json')
    changed=[name for name,digest in old.items() if sha(ROOT/name)!=digest]
    assert not changed,changed
    assert sha(plugin.DATA_FILE)==read(P/'baseline_provenance.json')['data_sha256']
    assert sources()==read(P/'financial_source_frozen.json')
    return dict(core_files=len(old),changed=changed,data_unchanged=True,
                financial_source_matches_tested_revision=True)


def scenario(params,name,path):
    if path.exists():return read(path)
    import pandas as pd
    tune=dict(params)
    if name.endswith('_double_cost'):
        for key in ('fee_rate','slippage_rate','funding_rate_per_8h'):tune[key]*=2
    labels=pd.read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()
    return evaluate(tune,*WINDOWS[name.removesuffix('_double_cost')],labels,path)


def assess(results,baseline_last_year=None):
    """All three years are declared adaptive selection, never fresh holdouts."""
    assert set(results)==set(PRIMARY)
    train=results['train']
    checks=dict(training=train['total_profit_percent']>=0 and train['maximum_drawdown']>=-15
                and not train.get('liquidations',0))
    if baseline_last_year is not None:
        for name in ('year_c','year_c_double_cost'):
            checks[name+'_baseline_floor']=results[name]['total_profit_percent']>=baseline_last_year[name]['total_profit_percent']
    returns=[];stressed=[];drawdowns=[];activity=[]
    for year in YEARS:
        normal,stress=results[year],results[year+'_double_cost']
        for suffix,r,limit in (('',normal,10),('_double_cost',stress,12)):
            group=r['regime_groups'].get('range',{})
            checks[year+suffix]=bool(r['total_profit_percent']>0 and r['maximum_drawdown']>=-limit
                and not r.get('liquidations',0) and group.get('net_pnl',0)>0
                and group.get('trades',0)>=3 and (suffix or r['closed_trades']>=20))
            drawdowns.append(abs(r['maximum_drawdown']))
        returns.append(normal['total_profit_percent']);stressed.append(stress['total_profit_percent'])
        activity.append(normal['closed_trades'])
    support=min(1.,min(activity)/60)
    score=min(stressed)/max(5.,*drawdowns)*math.sqrt(support)
    median=sorted(returns)[1]
    rank=[int(all(checks.values())),score,median,min(returns),support,
          train['total_profit_percent']/max(5.,abs(train['maximum_drawdown']))]
    return dict(eligible=all(checks.values()),checks=checks,rank=rank,
        annual_activity_support=support,worst_stressed_annual_return=min(stressed))


def candidate(params):
    key,params=identity(params)
    out=P/'candidates'/key
    if (out/'selection.json').exists():
        saved=read(out/'selection.json')
        if saved.get('selector_version')==2:return saved
        historical=out/'selection_v1_prelaunch.json'
        if not historical.exists():shutil.copyfile(out/'selection.json',historical)
    dump(out/'params.json',params)
    results={name:scenario(params,name,out/(name+'.json')) for name in PRIMARY}
    baseline={name:read(P/'control'/(name+'.json')) for name in ('year_c','year_c_double_cost')}
    row=dict(key=key,params=params,selector_version=2,selection_scenarios=results,**assess(results,baseline),
        training={key:results['train'][key] for key in KEYS},
        validation={key:results['year_c'][key] for key in KEYS})
    dump(out/'selection.json',row)
    return row


def choose(rows):
    control=candidate(read(P/'starting_params.json'))
    eligible=[row for row in [control,*rows] if row['eligible']]
    return max(eligible,key=lambda r:(r['rank'],r['key']==control['key'])) if eligible else control


def proposed(index):
    if index==0:
        return dict(use_entry_guard=[False,True],entry_guard_max_confirmation_atr=[.5,1.,1.5,2.,3.,4.],
            entry_guard_max_adverse_drift_atr=[0.,.25,.5,1.,2.],
            entry_guard_min_confidence=[0.,50.,65.,75.,85.,90.],
            entry_score_threshold=[62.5,75.,87.5],
            **{'entry_'+part+'_weight':[.5,1.,2.,3.] for part in ('rsi','close','confirmation','reward','calm')})
    return dict(use_exit_guard=[False,True],exit_guard_activation=[.25,.5,.75,1.],
        exit_guard_giveback=[.25,.5,.75],exit_guard_stall_bars=[4,8,12,24,48],
        exit_guard_min_progress=[.1,.25,.5],exit_guard_adverse_drift_atr=[0.,.25,.5,1.],
        exit_score_threshold=[40.,50.,60.,70.,80.])


def grid(params,index,number,stage):
    values={key:sorted(set(levels+[params[key]])) for key,levels in proposed(index).items()}
    if number:
        import pandas as pd
        frame=pd.read_csv(stage/'run_01/optimization_results.csv')
        good=frame[frame.error.isna() & (frame.maximum_drawdown>=-15)]
        normalized=pd.json_normalize(good.parameters_json.map(json.loads))
        normalized['_return']=good.total_profit_percent.to_numpy()
        effects=[]
        for name in values:
            grouped=normalized.groupby(name)._return.agg(['median','count'])
            grouped=grouped[grouped['count']>=10]
            if len(grouped)>1:effects.append(dict(parameter=name,span=float(grouped['median'].max()-grouped['median'].min())))
        effects.sort(key=lambda r:r['span'],reverse=True)
        order=list(dict.fromkeys([FLAGS[index],*[r['parameter'] for r in effects],*values]))
        focused={}
        for name in order:
            at=values[name].index(params[name]);focused[name]=values[name][max(0,at-1):at+2]
            if len(focused)>=7 and math.prod(map(len,focused.values()))>=5000:break
        if math.prod(map(len,focused.values()))>=5000:values=focused
        dump(stage/'training_focus.json',dict(training_only=True,confounded_not_causal=True,
            effects=effects,fields=list(values),grid_size=math.prod(map(len,values.values()))))
    for key in (*FIXED,*FLAGS,'risk_per_trade','max_gross_exposure','leverage','trade_amount_percent'):
        values.setdefault(key,[params[key]])
    if not index:assert values['use_exit_guard']==[False]
    assert values[FLAGS[index]]==[False,True]
    resolve_strategy('range_reversion').validate_profile(values,profile_name='loss_guard')
    assert math.prod(map(len,values.values()))>=5000
    return values


def validate_run(out,index):
    import pandas as pd
    frame=pd.read_csv(out/'optimization_results.csv')
    assert len(frame)==frame.test_index.nunique()==5000 and frame.error.isna().all()
    original=read(P/'starting_params.json');keys=set();flags=[]
    for text in frame.parameters_json:
        key,params=identity(json.loads(text));keys.add(key);flags.append(params[FLAGS[index]])
        assert all(params[name]==original[name] for name in MONEY)
        assert params['leverage']==5 and params['risk_per_trade']==.005
        if not index:assert not params['use_exit_guard']
    assert len(keys)==5000 and identity(read(out/'base_params.json'))[0] in keys
    assert sum(flags)>=100 and not all(flags),'New guard must actually be evaluated on and off'
    assert read(out/'optimization_summary.json')['completed_tests']==5000
    validation=read(out/'validation_results.json')
    assert len(validation)==4 and all(r['error'] is None for r in validation)
    assert list(out.rglob('optimization_report.xlsx'))
    return frame


def status():
    rows=sorted(P.glob('stage_*/run_*/review.json'))
    lines=['# پژوهش محافظ زیان و برگشت سود','',f'UTC: {now()}','',
        f'{len(rows)} از ۴ دور بررسی‌شده؛ هر دور ۵۰۰۰ SMART/FOCUSED، اهرم ۵.','',
        '| مرحله/دور | آموزش٪ | یک‌سال آخر٪ | معاملات یک‌سال آخر | بدترین سال هزینه دوبرابر٪ |',
        '|---|---:|---:|---:|---:|']
    for file in rows:
        r=read(file)['leader']
        lines.append(f'| {file.parent.parent.name}/{file.parent.name} | {r["training"]["total_profit_percent"]:.4f} | '
            f'{r["validation"]["total_profit_percent"]:.4f} | {r["validation"]["closed_trades"]} | {r["worst_stressed_annual_return"]:.4f} |')
    lines+=['','هر سه سال، داده قبلاً دیده‌شده و انتخاب تطبیقی‌اند؛ آزمون مستقل تازه نداریم. نسخه پژوهشی است.','']
    (P/'STATUS_FA.md').write_text('\n'.join(lines),encoding='utf-8')


def review(out,stage,index):
    if (out/'review.json').exists():return read(out/'review.json')
    frame=validate_run(out,index)
    good=frame[(frame.total_profit_percent>0)&(frame.maximum_drawdown>=-15)]
    distinct=good.drop_duplicates(['total_profit_percent','closed_trades','maximum_drawdown','final_balance']).copy()
    distinct['quality']=distinct.total_profit_percent/distinct.maximum_drawdown.abs().clip(lower=5)
    distinct['quality']*=(distinct.closed_trades/400).clip(upper=1).pow(.5)
    tunes=[]
    for name in ('total_profit_percent','quality','closed_trades'):
        tunes.extend(json.loads(value) for value in distinct.sort_values(name,ascending=False).head(4).parameters_json)
    active=distinct[distinct.parameters_json.map(lambda value:json.loads(value)[FLAGS[index]])]
    tunes.extend(json.loads(value) for value in active.sort_values('quality',ascending=False).head(4).parameters_json)
    tunes.extend(row['params'] for row in read(out/'validation_results.json'))
    tunes.extend([read(out/'base_params.json'),read(P/'starting_params.json')])
    pool={row['key']:row for row in read(stage/'pool.json')};evaluated=[]
    for tune in tunes:
        key,_=identity(tune)
        if key not in pool:pool[key]=candidate(tune)
        evaluated.append(key)
    leader=choose(list(pool.values()))
    dump(stage/'pool.json',sorted(pool.values(),key=lambda r:r['rank'],reverse=True))
    row=dict(created_utc=now(),leader=leader,evaluated_keys=sorted(set(evaluated)),
        annual_selection_is_adaptive=True,exhaustive_validation=False,promoted=False)
    dump(out/'review.json',row);dump(stage/'research_leader_params.json',leader['params'])
    dump(P/'checkpoint.json',dict(updated_utc=now(),stage=index+1,research_leader=leader,promoted=False))
    status()
    print('REVIEW '+json.dumps(dict(stage=index+1,run=out.name,key=leader['key'],
        training=leader['training'],last_year=leader['validation'],eligible=leader['eligible'])),flush=True)
    return row


def native_and_scalar(params,results,stage):
    from unittest.mock import patch
    from zipfile import ZipFile
    native={};parity={}
    for name in ('year_c','full'):
        out=stage/'leader'/('native_'+name)
        actual=plugin.run(params,*WINDOWS[name],output_dir=out,trace=True)
        equal={key:bool(actual[key]==results[name][key]) for key in KEYS}
        assert all(equal.values()),equal
        for file in out.rglob('*.xlsx'):
            with ZipFile(file) as archive:assert archive.testzip() is None
        assert (out/'chart.png').exists() and (out/'chart.html').exists()
        for e in actual['events']:
            if e['kind']=='open':
                assert e['position']['leverage']==5 and e['bar']==e['signal']['bar']+1
        chart=read(Path(actual['chart_data_file']))
        if params['use_entry_guard']:assert 'entry_guard_long_confirmation_atr' in str(chart['panels'])
        if params['use_exit_guard']:assert 'armed_reversion_guard_floor' in chart['overlays']
        native[name]=dict(equal=equal,events=len(actual['events']),
            chart_sha256=sha(out/'chart.data.json'))
        vector=plugin.run({**params,'optimize':True},*WINDOWS[name],trace=True)
        with patch.object(plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
            scalar=plugin.run({**params,'optimize':True},*WINDOWS[name],trace=True)
        equal={key:bool(vector[key]==scalar[key]) for key in KEYS}
        events=lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in r['events']]
        assert all(equal.values()) and events(vector)==events(scalar)
        parity[name]=dict(equal=equal,event_sequence_equal=True,events=len(vector['events']))
    return native,parity


def finish_stage(stage):
    leader=choose(read(stage/'pool.json'));control=candidate(read(P/'starting_params.json'))
    target=stage/'selection_before_full.json'
    if not target.exists():dump(target,dict(created_utc=now(),leader=leader,full_used_in_selection=False,promoted=False))
    assert read(target)['leader']['key']==leader['key']
    names=(*PRIMARY,'train_double_cost','full','full_double_cost')
    results={name:scenario(leader['params'],name,stage/'leader'/(name+'.json')) for name in names}
    old=control['selection_scenarios']
    checks=dict(primary_eligible=leader['eligible'],primary_score_improved=leader['rank']>control['rank'],
        last_year_not_worse=all(results[name]['total_profit_percent']>=old[name]['total_profit_percent']
            for name in ('year_c','year_c_double_cost')),
        annual_activity=all(results[name]['closed_trades']>=60 for name in YEARS),
        positive_full_and_stress=all(results[name]['total_profit_percent']>0 and
            results[name]['regime_groups'].get('range',{}).get('net_pnl',0)>0 for name in ('full','full_double_cost')),
        zero_liquidations=all(not r.get('liquidations',0) for r in results.values()),
        original_activity_target=results['train']['closed_trades']>=600 and results['year_b']['closed_trades']>=100,
        economic_targets=all(results[name].get('economic_qualified',False) for name in YEARS))
    native,parity=native_and_scalar(leader['params'],results,stage)
    dump(stage/'evaluation.json',dict(leader=leader,scenarios=results,adoption_checks=checks,
        financially_qualified=all(checks.values()),native_delivery=native,
        real_scalar_vector_parity=parity,core_audit=audit(),promoted=False))
    dump(stage/'completed.json',dict(created_utc=now(),optimizer_evaluations=10000,promoted=False))
    print(f'STAGE {stage.name} COMPLETE; adoption {all(checks.values())}',flush=True)


def run_stage(index):
    stage=P/f'stage_{index+1:02d}';stage.mkdir(parents=True,exist_ok=True)
    if (stage/'completed.json').exists():
        for out in sorted(stage.glob('run_*')):validate_run(out,index)
        return
    if not (stage/'protocol.json').exists():
        parents=([read(P/'starting_params.json')] if not index else
                 [row['params'] for row in read(P/f'stage_{index:02d}/pool.json')[:6]])
        rows={identity(params)[0]:candidate(params) for params in parents}
        control=candidate(read(P/'starting_params.json'));rows[control['key']]=control
        dump(stage/'pool.json',sorted(rows.values(),key=lambda r:r['rank'],reverse=True))
        dump(stage/'protocol.json',dict(created_utc=now(),new_feature=FLAGS[index],
            financial_source_sha256=sources(),protocol_sha256=sha(P/'protocol.json')))
    for number in (0,1):
        out=stage/f'run_{number+1:02d}';out.mkdir(exist_ok=True)
        if not (out/'frozen_run.json').exists():
            params=choose(read(stage/'pool.json'))['params'];dump(out/'base_params.json',params)
            dump(out/'focused_grid.json',grid(params,index,number,stage))
            dump(out/'frozen_run.json',dict(created_utc=now(),seed=3109+index*101+number*17,
                base_sha256=sha(out/'base_params.json'),grid_sha256=sha(out/'focused_grid.json'),source_sha256=sources()))
        frozen=read(out/'frozen_run.json')
        assert frozen['source_sha256']==sources()
        assert frozen['base_sha256']==sha(out/'base_params.json') and frozen['grid_sha256']==sha(out/'focused_grid.json')
        if not (out/'completed.json').exists():
            command=[sys.executable,'-B','tools/research/range_weighted_optimize.py',
                '--strategy','range_reversion','--mode','smart','--profile','focused','--tests','5000',
                '--seed',str(frozen['seed']),'--workers','6','--batch-size','12','--base-source','file',
                '--base-params',str(out/'base_params.json'),'--param-grid',str(out/'focused_grid.json'),
                '--date-policy','fixed','--start','2018-01-01','--end','2024-10-01',
                '--validation-start','2024-10-01','--validation-end','2025-10-01',
                '--validation-top','4','--min-trades','0','--max-drawdown','15',
                '--data-file',str(plugin.DATA_FILE),'--timeframe','15m','--excel-top','10','--top-n','10',
                '--log-every','250','--output-dir',str(out),'--runtime-events',str(out/'progress.jsonl')]
            if (out/'optimization_results.csv').exists():command.append('--resume')
            dump(out/'command.json',command)
            print(f'START stage {index+1} run {number+1}/2 smart/focused 5000',flush=True)
            with (V/f'stage_{index+1:02d}_run_{number+1:02d}.log').open('a',encoding='utf-8') as log:
                process=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            assert process.returncode==0,'Optimizer failed; inspect and resume same campaign'
            validate_run(out,index)
            dump(out/'completed.json',dict(created_utc=now(),evaluations=5000,errors=0,core_audit=audit()))
        review(out,stage,index)
    finish_stage(stage)


def preflight():
    from optimizer_candidates import SmartCandidateGenerator
    params=read(P/'starting_params.json');params=identity(params)[1]
    assert not any(params[name] for name in FLAGS)
    tests=read(P/'regression_tests.json')
    assert tests['errors']==tests['failures']==0 and tests['financial_source_sha256']==sources()
    dump(P/'financial_source_frozen.json',sources())
    for name in sources():
        dest=P/'source_tested'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dest)
    # Exact disabled replay of all eight previous financial scenarios and the
    # freshly measured trailing year. Keep old evidence and source snapshots.
    old=read(OLD/'hybrid_branch/evaluation.json')['scenarios'];equal={}
    import pandas as pd
    labels=pd.read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()
    for name,expected in old.items():
        tune=dict(params)
        if name.endswith('double_cost'):
            for key in ('fee_rate','slippage_rate','funding_rate_per_8h'):tune[key]*=2
        target=P/'disabled_replay'/(name+'.json')
        actual=read(target) if target.exists() else evaluate(tune,expected['start'],expected['end'],labels,target)
        equal[name]={key:bool(actual[key]==expected[key]) for key in KEYS}
        assert all(equal[name].values()),(name,equal[name])
    for name in PRIMARY:scenario(params,name,P/'control'/(name+'.json'))
    expected=read(OLD/'hybrid_branch/trailing_year_20251001_20261001/normal.json')
    actual=read(P/'control/year_c.json')
    assert all(actual[key]==expected[key] for key in KEYS)
    coverage=[]
    adapter=resolve_strategy('range_reversion')
    for index in (0,1):
        space=grid(params,index,0,P)
        generator=SmartCandidateGenerator(space,seed=3109+index*101,baseline_params=params,strategy_adapter=adapter)
        rows=generator.generate(512)
        active=sum(row[FLAGS[index]] for row in rows)
        assert len(rows)==512 and 80<active<432
        assert all(adapter.validate_candidate(row) for row in rows)
        coverage.append(dict(stage=index+1,proposals=512,enabled=active,disabled=512-active))
    control=candidate(params)
    dump(P/'technical_preflight.json',dict(created_utc=now(),disabled_replay=equal,
        last_year_baseline_exact=True,smart_coverage=coverage,regression_tests=tests['tests'],
        core_audit=audit(),baseline_primary_rank=control['rank'],baseline_primary_eligible=control['eligible']))


def final_report():
    import pandas as pd
    results=[read(P/f'stage_{i:02d}/evaluation.json') for i in (1,2)]
    control=candidate(read(P/'starting_params.json'))
    base={name:scenario(control['params'],name,P/'control'/(name+'.json')) for name in (*PRIMARY,'full','full_double_cost')}
    lines=['# محافظ ورود ضعیف و برگشت سود','',
        '۴ دور SMART/FOCUSED، هر دور ۵۰۰۰ ترکیب؛ اهرم ۵، ریسک و سقف مواجهه ثابت. انتخاب با سه پنجره ۱۲ماهه عادی/هزینه دوبرابر؛ همه داده‌ها قبلاً دیده شده‌اند و انتخاب تطبیقی است. سال اول با آموزش همپوشانی دارد.','',
        '| نسخه | سود ۱۲ماه آخر٪ | معاملات | افت٪ | سود ۱۲ماه آخر هزینه دوبرابر٪ | سود کل٪ |',
        '|---|---:|---:|---:|---:|---:|']
    for name,sc in [('کنترل قبلی',base)]+[(f'مرحله {i}',r['scenarios']) for i,r in enumerate(results,1)]:
        lines.append(f'| {name} | {sc["year_c"]["total_profit_percent"]:.4f} | {sc["year_c"]["closed_trades"]} | '
            f'{sc["year_c"]["maximum_drawdown"]:.4f} | {sc["year_c_double_cost"]["total_profit_percent"]:.4f} | {sc["full"]["total_profit_percent"]:.4f} |')
    rows=[]
    for index,result in enumerate(results,1):
        flags=[name for name in FLAGS if result['leader']['params'][name]]
        lines+=['',f'مرحله {index}؛ محافظ فعال: '+(', '.join(flags) if flags else 'هیچ‌کدام'),'',
            '| دوره | سود٪ | معاملات | افت٪ | سهم سود رنج |','|---|---:|---:|---:|---:|']
        for name,r in result['scenarios'].items():
            group=r['regime_groups'].get('range',{})
            row=dict(stage=index,window=name,**{key:r[key] for key in KEYS},range_net=group.get('net_pnl',0))
            rows.append(row)
            lines.append(f'| {name} | {r["total_profit_percent"]:.4f} | {r["closed_trades"]} | {r["maximum_drawdown"]:.4f} | {row["range_net"]:.4f} |')
    pd.DataFrame(rows).to_csv(P/'stage_comparison.csv',index=False)
    final=results[-1];params=final['leader']['params'];dump(P/'final/research_params.json',params)
    lines+=['','| شرط پذیرش | نتیجه |','|---|---|']
    for name,value in final['adoption_checks'].items():lines.append(f'| {name} | {value} |')
    lines+=['',f'پاس شدن تمام شروط مالی: {final["financially_qualified"]}. انتقال به best یا اجرای واقعی انجام نشده است.','',
        'حذف هر محافظ با ثابت بودن بقیه پارامترها؛ انتخاب مجدد انجام نمی‌شود:','',
        '| خاموش‌شده | ۱۲ماه آخر٪ | هزینه دوبرابر٪ | معاملات |','|---|---:|---:|---:|']
    ablations={}
    for flag in FLAGS:
        ablations[flag]={name:scenario({**params,flag:False},name,P/'final/ablations'/flag/(name+'.json'))
                         for name in ('year_c','year_c_double_cost')}
        normal=ablations[flag]['year_c'];stress=ablations[flag]['year_c_double_cost']
        lines.append(f'| {flag} | {normal["total_profit_percent"]:.4f} | {stress["total_profit_percent"]:.4f} | {normal["closed_trades"]} |')
    dump(P/'final/ablations.json',dict(reselected=False,results=ablations))
    total=0;distinct=set();financial=set();coverage=[]
    for out in sorted(P.glob('stage_*/run_*')):
        index=int(out.parent.name[-2:])-1;frame=validate_run(out,index);total+=len(frame)
        tunes=[json.loads(text) for text in frame.parameters_json]
        distinct.update(identity(tune)[0] for tune in tunes)
        financial.update(tuple(row) for row in frame[['total_profit_percent','closed_trades','maximum_drawdown','final_balance']].itertuples(index=False,name=None))
        coverage.append(dict(run=str(out.relative_to(P)),enabled=sum(tune[FLAGS[index]] for tune in tunes),
            disabled=sum(not tune[FLAGS[index]] for tune in tunes),results_sha256=sha(out/'optimization_results.csv')))
    assert total==20000 and len(coverage)==4
    inventory=dict(evaluations=total,distinct_normalized_parameters=len(distinct),
        distinct_training_financial_outcomes=len(financial),errors=0,actual_guard_coverage=coverage)
    dump(P/'optimizer_inventory.json',inventory)
    lines+=['',f'۲۰هزار ارزیابی، {len(distinct):,} پارامتر و {len(financial):,} نتیجه مالی آموزش متمایز؛ کنترل‌های تکراری کشف مستقل نیستند.', '',
        'استاپ، سایز، محاسبه هزینه و پرشدن با engine است. محافظ خروج در بازشدن بعدی اجرا می‌شود و سود تضمین‌شده یا استاپ مصنوعی نیست. '
        'اندیکاتور تازه اضافه نشده و فایل‌های مشترک engine تغییر نکرده‌اند. معیارهای پنج‌گانه و توالی رویدادها بین اسکالر/برداری و خروجی عادی/optimizer تطبیق داده شده‌اند. '
        'بازده کل مربوط به ۲۰۱۸ تا پایان سپتامبر ۲۰۲۶ است، نه سود سالانه. سود رنج، سهم معاملات همان پرتفوی است و بازده پرتفوی مستقل فقط‌رنج نیست.','',
        '[پارامتر نهایی](final/research_params.json) · [چارت یک‌سال آخر](stage_02/leader/native_year_c/chart.html) · [گزارش XLSX](stage_02/leader/native_year_c/run_report.xlsx)','']
    (P/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')
    dump(P/'completion_audit.json',dict(completed_utc=now(),runs=4,optimizer_evaluations=20000,
        errors=0,inventory=inventory,core_audit=audit(),financially_qualified=final['financially_qualified'],
        report_sha256=sha(P/'REPORT_FA.md'),promoted=False))
    print('COMPLETE 4 runs / 20000 optimizer evaluations',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--preflight',action='store_true')
    args=parser.parse_args()
    for path in (P,V,ROOT/'outputs/_tmp'):path.mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),
        OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONUTF8='1')
    if args.preflight:preflight();return
    assert (P/'technical_preflight.json').exists();audit()
    assert read(P/'research_tests.json')['driver_sha256']==sha(Path(__file__))
    assert read(P/'research_tests.json')['failures']==read(P/'research_tests.json')['errors']==0
    dump(P/'pipeline_process.json',dict(started_utc=now(),pid=os.getpid(),finite_runs=4))
    for index in (0,1):run_stage(index)
    final_report()


if __name__=='__main__':
    try:main()
    except BaseException as error:
        if P.exists():dump(P/'pipeline_failure.json',dict(utc=now(),error=repr(error),evidence_preserved=True))
        raise
