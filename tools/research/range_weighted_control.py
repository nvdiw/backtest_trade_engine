"""Finite cost-aware 4 x 2 x 5000 range-policy study, through public engine."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump,sha
from tools.research.range_rejection_5000 import identity,read
from tools.research.range_evaluate import evaluate
from tools.research import range_staged_evolution as prior
from strategies.range_reversion import strategy as plugin
from strategies._shared.config import RISK_DOMAINS

P=ROOT/'outputs/range_reversion/weighted_control_20261025'
V=ROOT/'outputs/verification/range_weighted_control_20261025'
OLD=ROOT/'outputs/range_reversion/staged_evolution_20261024'
WINDOWS=prior.WINDOWS
KEYS=prior.KEYS
FLAGS=('use_trade_pause','use_entry_score','use_exit_score','use_regime_policy')


def now():
    return datetime.now(timezone.utc).isoformat()


def sources():
    return {str(f.relative_to(ROOT)):sha(f) for f in (ROOT/'strategies/range_reversion').rglob('*')
            if f.is_file() and f.suffix in ('.py','.json','.md') and '__pycache__' not in str(f)}


def audit():
    changed=[name for name,digest in read(P/'architecture_before.json').items() if sha(ROOT/name)!=digest]
    assert not changed,changed
    assert sha(plugin.DATA_FILE)==read(P/'protocol.json')['data_sha256']
    return dict(core_files=len(read(P/'architecture_before.json')),changed=changed,data_unchanged=True)


def scenario(params,name,out):
    if out.exists():
        return read(out)
    window=name.removesuffix('_double_cost')
    tune=dict(params)
    if name.endswith('_double_cost'):
        tune.update({k:params[k]*2 for k in ('fee_rate','slippage_rate','funding_rate_per_8h')})
    labels=__import__('pandas').read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()
    return evaluate(tune,*WINDOWS[window],labels,out)


def candidate(params,stage):
    key,params=identity(params)
    out=stage/'candidates'/key
    if (out/'selection.json').exists():
        return read(out/'selection.json')
    dump(out/'params.json',params)
    results={name:scenario(params,name,out/(name+'.json')) for name in (
        'train','validation','train_double_cost','validation_double_cost')}
    eligible=True
    amounts=[]; global_returns=[];drawdowns=[]
    for name,r in results.items():
        group=r['regime_groups'].get('range',{})
        train=name.startswith('train')
        years=7 if train else 1
        limit=(30 if train else 20) if name.endswith('double_cost') else (25 if train else 15)
        eligible &= (r['total_profit_percent']>0 and group.get('net_pnl',0)>0
                     and group.get('trades',0)>=(10 if train else 5)
                     and r['maximum_drawdown']>=-limit and not r.get('liquidations',0))
        amounts.append(group.get('net_pnl',0)/params['balance']/years*100)
        profit=float(r['total_profit_percent'])
        global_returns.append(((1+profit/100)**(1/years)-1)*100 if profit>-100 else -100.)
        drawdowns.append(abs(r['maximum_drawdown']))
    tr,va=results['train'],results['validation']
    activity=min(1.,tr['closed_trades']/600,va['closed_trades']/100)
    support=min(1.,tr['regime_groups'].get('range',{}).get('trades',0)/100,
                va['regime_groups'].get('range',{}).get('trades',0)/30)
    dd=max(5.,*drawdowns)
    score=min(amounts)/dd*math.sqrt(activity)*support
    row=dict(key=key,params=params,eligible=bool(eligible),selection_scenarios=results,
        training={k:tr[k] for k in KEYS},validation={k:va[k] for k in KEYS},
        activity_fraction=activity,range_sample_support=support,
        rank=[int(eligible),score,min(global_returns)/dd,activity,va['total_profit_percent']])
    dump(out/'selection.json',row)
    return row


def choose(rows,control):
    ordered=sorted(rows,key=lambda row:(row['rank'],row['key']),reverse=True)
    return next((r for r in ordered if r['eligible']),control)


def grid(params,index,number,stage):
    if index==0:
        values=dict(risk_per_trade=[.001,.0025,.005],max_gross_exposure=[.5,1.,1.5,2.],
            trade_amount_percent=[.25,.5,1.],cooldown_bars=[0,2,4,8,12,24],
            use_trade_pause=[False,True],loss_pause_bars=[1,4,8,16,32,64],
            win_pause_bars=[1,2,4,8,16],loss_streak_limit=[2,3,4],loss_streak_pause_bars=[16,32,64,96])
    elif index==1:
        values=dict(use_entry_score=[False,True],entry_score_threshold=[50.,62.5,75.,87.5],
            **{'entry_'+part+'_weight':[.5,1.,2.,3.] for part in ('rsi','close','confirmation','reward','calm')},
            rejection_rsi_limit=[20.,30.,35.],rejection_followthrough_fraction=[.25,.5,1.],
            rejection_cost_multiple=[2.,3.,4.])
    elif index==2:
        values=dict(use_exit_score=[False,True],exit_score_threshold=[40.,50.,60.,70.,80.],
            **{'exit_'+part+'_weight':[.5,1.,2.,3.] for part in ('drift','efficiency','stall','opposite','giveback')},
            rejection_stall_bars=[8,12,24,48],max_hold_bars=[64,96,144],
            rejection_profit_activation=[.5,.75,1.],rejection_profit_giveback=[.25,.5,.75])
    else:
        values=dict(use_regime_policy=[False,True],
            **{'regime_'+part+'_weight':[.5,1.,2.,3.] for part in ('adx','efficiency','drift','width')},
            regime_enter_threshold=[45.,60.,75.],regime_exit_threshold=[25.,35.,40.],
            regime_confirm_bars=[2,4,8],regime_quarantine_bars=[4,8,16,32],
            regime_width_break=[1.25,1.5,2.],allow_aligned_trend=[False,True],regime_exit_on_break=[False,True])
    values={name:sorted(set(levels+[params[name]])) for name,levels in values.items()}
    if number==1:
        import pandas as pd
        frame=pd.read_csv(stage/'run_01/optimization_results.csv')
        valid=frame[frame.error.isna() & (frame.maximum_drawdown>=-25)]
        normalized=pd.json_normalize(valid.parameters_json.map(json.loads)).reset_index(drop=True)
        normalized['_return']=valid.total_profit_percent.to_numpy()
        effects=[]
        for name in values:
            means=normalized.groupby(name)._return.agg(['median','count'])
            means=means[means['count']>=10]
            if len(means)>1:
                effects.append(dict(parameter=name,span=float(means['median'].max()-means['median'].min())))
        effects.sort(key=lambda r:r['span'],reverse=True)
        order=list(dict.fromkeys([FLAGS[index],*[r['parameter'] for r in effects],*values]))
        focused={}
        for name in order:
            at=values[name].index(params[name])
            focused[name]=values[name][max(0,at-1):at+2]
            if len(focused)>=7 and math.prod(map(len,focused.values()))>=5000:
                break
        if math.prod(map(len,focused.values()))<5000:
            focused=values
        values=focused
        dump(stage/'training_focus.json',dict(training_only=True,confounded_not_causal=True,
            effects=effects,fields=list(values),grid_size=math.prod(map(len,values.values()))))
    for name in FLAGS:
        values.setdefault(name,[params[name]])
    # SMART validates a projected candidate before merging its full base tune.
    # Declare the unchanged mechanism explicitly, so optional scores are not
    # rejected against the plain default entry mode and silently filtered out.
    for name in ('use_rejection_entry','use_rejection_structure',
                 'rejection_require_followthrough','use_box_entry','use_box_stop',
                 'use_oscillator_entry','use_range_filter','use_chop_filter',
                 'use_daily_range_filter','use_reward_filter','take_profit_r'):
        values.setdefault(name,[params[name]])
    for name in FLAGS[index+1:]:
        assert values[name]==[False]
    values['leverage']=[5.]
    domains={**RISK_DOMAINS,**plugin.CANONICAL_PARAMETER_DOMAINS}
    for name,levels in values.items():
        assert name in domains and all(v in domains[name] for v in levels),(name,levels)
        for level in levels:
            plugin.build_strategy_config({**params,name:level})
    assert math.prod(map(len,values.values()))>=5000
    from strategy_adapter import resolve_strategy
    resolve_strategy('range_reversion').validate_profile(values,profile_name='weighted_control')
    return values


def validate_run(out,index):
    import pandas as pd
    frame=pd.read_csv(out/'optimization_results.csv')
    assert len(frame)==5000 and frame.error.isna().all() and frame.test_index.nunique()==5000
    keys=set()
    base=read(out/'base_params.json')
    for encoded in frame.parameters_json:
        key,params=identity(json.loads(encoded));keys.add(key)
        assert params['leverage']==5 and 0<params['risk_per_trade']<=.005
        assert params['max_gross_exposure']<=2 and params['trade_amount_percent']<=1
        for name in ('balance','fee_rate','slippage_rate','funding_rate_per_8h'):
            assert params[name]==base[name]
        if index>0:
            for name in ('risk_per_trade','max_gross_exposure','trade_amount_percent'):
                assert params[name]==base[name]
        assert all(not params[name] for name in FLAGS[index+1:])
    assert len(keys)==5000 and identity(base)[0] in keys
    if index>=1:
        flags=[json.loads(encoded)[FLAGS[index]] for encoded in frame.parameters_json]
        assert sum(flags)>=100 and not all(flags), 'New policy must actually run on and off'
    assert read(out/'optimization_summary.json')['completed_tests']==5000
    native=read(out/'validation_results.json')
    assert len(native)==4 and all(r['error'] is None for r in native)
    assert list(out.rglob('optimization_report.xlsx'))
    return frame


def status():
    paths=sorted(P.glob('stage_*/run_*/review.json'))
    lines=['# وضعیت مدیریت و امتیازدهی رنج','',f'UTC: {now()}', '',
        f'{len(paths)} از ۸ دور بررسی شده؛ هر دور ۵۰۰۰ SMART/FOCUSED، اهرم ۵، یک optimizer با ۶ worker.','',
        '| مرحله/دور | سود آموزش٪ | سود ۲۰۲۵٪ | معاملات آموزش/۲۰۲۵ | شرایط هزینه و رنج |',
        '|---|---:|---:|---:|---|']
    for path in paths:
        row=read(path)['leader']
        lines.append(f'| {path.parent.parent.name}/{path.parent.name} | {row["training"]["total_profit_percent"]:.4f} | '
            f'{row["validation"]["total_profit_percent"]:.4f} | {row["training"]["closed_trades"]}/{row["validation"]["closed_trades"]} | {row["eligible"]} |')
    lines+=['','پیشرو پژوهشی است؛ تمام تاریخچه قبلاً دیده شده و هیچ نسخه‌ای خودکار به best منتقل نمی‌شود.','']
    (P/'STATUS_FA.md').write_text('\n'.join(lines),encoding='utf-8')


def review(out,stage,index):
    if (out/'review.json').exists():
        return read(out/'review.json')
    frame=validate_run(out,index)
    positive=frame[(frame.total_profit_percent>0)&(frame.maximum_drawdown>=-25)]
    distinct=positive.sort_values('total_profit_percent',ascending=False).drop_duplicates(
        ['total_profit_percent','closed_trades','maximum_drawdown','final_balance'])
    tunes=[json.loads(v) for v in distinct.head(12).parameters_json]
    tunes += [r['params'] for r in read(out/'validation_results.json')]
    tunes += [read(out/'base_params.json'),read(P/'starting_params.json')]
    pool={r['key']:r for r in read(stage/'pool.json')}
    evaluated=[]
    for tune in tunes:
        key,_=identity(tune)
        if key not in pool:
            pool[key]=candidate(tune,stage)
        evaluated.append(key)
    control=candidate(read(P/'starting_params.json'),stage)
    leader=choose(pool.values(),control)
    ordered=sorted(pool.values(),key=lambda r:(r['rank'],r['key']),reverse=True)
    dump(stage/'pool.json',ordered)
    row=dict(created_utc=now(),leader=leader,evaluated_keys=sorted(set(evaluated)),
             positive_training_candidates=len(positive),promoted=False)
    dump(out/'review.json',row)
    dump(stage/'research_leader_params.json',leader['params'])
    dump(P/'checkpoint.json',dict(updated_utc=now(),stage=index+1,research_leader=leader,promoted=False))
    status()
    print('REVIEW '+json.dumps(dict(stage=index+1,run=out.name,leader=leader['key'],
        eligible=leader['eligible'],train=leader['training'],validation=leader['validation'])),flush=True)
    return row


def run_stage(index):
    stage=P/f'stage_{index+1:02d}'
    stage.mkdir(parents=True,exist_ok=True)
    if (stage/'completed.json').exists():
        saved=read(stage/'protocol.json')
        assert saved['source_sha256']==sources()
        for out in sorted(stage.glob('run_*')):
            validate_run(out,index)
            assert (out/'review.json').exists()
        print(f'SKIP verified completed stage {index+1}; frozen results preserved',flush=True)
        return
    if not (stage/'protocol.json').exists():
        if index:
            assert (P/f'stage_{index:02d}/completed.json').exists()
            previous=read(P/f'stage_{index:02d}/pool.json')[:4]
        else:
            previous=[dict(params=read(P/'starting_params.json'))]
        rows=[candidate(row['params'],stage) for row in previous]
        control=candidate(read(P/'starting_params.json'),stage)
        rows.append(control)
        dump(stage/'pool.json',list({r['key']:r for r in rows}.values()))
        for name in sources():
            target=stage/'source'/name;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/name,target)
        dump(stage/'protocol.json',dict(created_utc=now(),stage=index+1,source_sha256=sources(),
            new_capability=FLAGS[index],future_capabilities_fixed_off=list(FLAGS[index+1:]),
            selector_protocol_sha256=sha(P/'protocol.json'),seeds=[941+index*101,958+index*101]))
    frozen=read(stage/'protocol.json')
    assert frozen['source_sha256']==sources()
    for number in range(2):
        out=stage/f'run_{number+1:02d}';out.mkdir(exist_ok=True)
        if not (out/'frozen_run.json').exists():
            control=candidate(read(P/'starting_params.json'),stage)
            params=choose(read(stage/'pool.json'),control)['params']
            dump(out/'base_params.json',params)
            dump(out/'focused_grid.json',grid(params,index,number,stage))
            dump(out/'frozen_run.json',dict(created_utc=now(),source_sha256=sources(),
                base_sha256=sha(out/'base_params.json'),grid_sha256=sha(out/'focused_grid.json'),
                seed=frozen['seeds'][number]))
        run=read(out/'frozen_run.json')
        assert run['source_sha256']==sources() and run['base_sha256']==sha(out/'base_params.json')
        assert run['grid_sha256']==sha(out/'focused_grid.json')
        if not (out/'completed.json').exists():
            command=[sys.executable,'-B','tools/research/range_weighted_optimize.py',
                '--strategy','range_reversion','--mode','smart','--profile','focused','--tests','5000',
                '--seed',str(run['seed']),'--workers','6','--batch-size','12','--base-source','file',
                '--base-params',str(out/'base_params.json'),'--param-grid',str(out/'focused_grid.json'),
                '--date-policy','fixed','--start','2018-01-01','--end','2025-01-01',
                '--validation-start','2025-01-01','--validation-end','2026-01-01','--validation-top','4',
                '--min-trades','0','--max-drawdown','25','--data-file',str(plugin.DATA_FILE),
                '--timeframe','15m','--excel-top','10','--top-n','10','--log-every','250',
                '--output-dir',str(out),'--runtime-events',str(out/'progress.jsonl')]
            if (out/'optimization_results.csv').exists():command.append('--resume')
            dump(out/'command.json',command)
            print(f'START stage {index+1} run {number+1}/2 smart/focused 5000',flush=True)
            with (V/f'stage_{index+1:02d}_run_{number+1:02d}.log').open('a',encoding='utf-8') as log:
                process=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            assert process.returncode==0,'Optimizer failed; resume same campaign, never duplicate active optimizer'
            validate_run(out,index)
            assert run['source_sha256']==sources()
            dump(out/'completed.json',dict(created_utc=now(),evaluations=5000,errors=0,core_audit=audit()))
        review(out,stage,index)
    finish_stage(stage,index)


def finish_stage(stage,index):
    leader=choose(read(stage/'pool.json'),candidate(read(P/'starting_params.json'),stage))
    frozen=stage/'selection_before_secondary.json'
    if not frozen.exists():dump(frozen,dict(created_utc=now(),leader=leader,secondary_used_in_selection=False,promoted=False))
    assert read(frozen)['leader']['key']==leader['key']
    scenarios={name:scenario(leader['params'],name,stage/'leader'/(name+'.json')) for name in (
        'train','validation','secondary','full','train_double_cost','validation_double_cost',
        'secondary_double_cost','full_double_cost')}
    params=leader['params']
    normal=scenarios['train']['closed_trades']>=600 and scenarios['validation']['closed_trades']>=100
    checks=dict(activity=normal,selection_costs_and_range=leader['eligible'],
        every_window_and_stress_positive=all(r['total_profit_percent']>0 for r in scenarios.values()),
        every_window_and_stress_range_positive=all(r['regime_groups'].get('range',{}).get('net_pnl',0)>0 for r in scenarios.values()),
        zero_liquidations=all(not r.get('liquidations',0) for r in scenarios.values()),
        economic_targets=all(scenarios[name].get('economic_qualified',False) for name in WINDOWS))
    native=prior.native_delivery(params,scenarios,stage)
    parity=prior.scalar_parity(params,stage)
    result=dict(leader=leader,scenarios=scenarios,adoption_checks=checks,
        financially_qualified=all(checks.values()),native_delivery=native,
        real_scalar_vector_parity=parity,core_audit=audit(),promoted=False)
    dump(stage/'evaluation.json',result)
    dump(stage/'completed.json',dict(created_utc=now(),optimizer_evaluations=10000,promoted=False))
    status()
    print(f'STAGE {index+1} COMPLETE; financial adoption: {result["financially_qualified"]}',flush=True)


def preflight():
    import random
    tests=read(P/'test_results.json')
    assert tests['tests']==65 and tests['errors']==tests['failures']==0
    assert tests['source_sha256']==sources()
    params=identity(read(P/'starting_params.json'))[1]
    assert all(not params[name] for name in FLAGS)
    expected=read(OLD/'stage_03/evaluation.json')['scenarios']
    equal={}
    for name,bounds in WINDOWS.items():
        actual=plugin.run({**params,'optimize':True},*bounds)
        equal[name]={key:actual[key]==expected[name][key] for key in KEYS}
        assert all(equal[name].values()),(name,equal[name])
    rng=random.Random(1003)
    grids=[]
    for index in range(4):
        values=grid(params,index,0,P)
        for _ in range(100):
            tune={**params,**{k:rng.choice(v) for k,v in values.items()}}
            plugin.build_strategy_config(tune)
        grids.append(dict(stage=index+1,size=math.prod(map(len,values.values())),valid_samples=100))
    dump(P/'technical_preflight.json',dict(created_utc=now(),disabled_feature_parity=equal,
        source_sha256=sources(),grids=grids,tests=tests['tests'],core_audit=audit()))


def final_report():
    import pandas as pd
    results=[read(P/f'stage_{i:02d}/evaluation.json') for i in range(1,5)]
    baseline=read(OLD/'stage_03/evaluation.json')['scenarios']
    lines=['# پژوهش مدیریت، امتیازدهی و تشخیص رنج','',
        '۸ دور SMART/FOCUSED، هر دور ۵۰۰۰ ترکیب، مجموع ۴۰٬۰۰۰ ارزیابی جست‌وجو؛ اهرم ثابت ۵. انتخاب با آموزش و ۲۰۲۵ در هزینهٔ عادی و دوبرابر؛ ۲۰۲۶ مقایسهٔ تاریخی ازقبل‌دیده‌شده است.','',
        '| نسخه | کل٪ / معاملات | افت کل٪ | کل با هزینهٔ دوبرابر٪ | ۲۰۲۶٪ | ۲۰۲۶ هزینهٔ دوبرابر٪ |',
        '|---|---:|---:|---:|---:|---:|']
    for name,scenarios in [('کنترل خروج قبلی',baseline)]+[(f'مرحلهٔ {i}',r['scenarios']) for i,r in enumerate(results,1)]:
        lines.append(f'| {name} | {scenarios["full"]["total_profit_percent"]:.4f} / {scenarios["full"]["closed_trades"]} | '
            f'{scenarios["full"]["maximum_drawdown"]:.4f} | {scenarios["full_double_cost"]["total_profit_percent"]:.4f} | '
            f'{scenarios["secondary"]["total_profit_percent"]:.4f} | {scenarios["secondary_double_cost"]["total_profit_percent"]:.4f} |')
    last=results[-1];params=last['leader']['params']
    dump(P/'final/research_params.json',params)
    lines+=['',f'پاس شدن همهٔ شروط پذیرش مالی: {last["financially_qualified"]}. انتقال خودکار به best یا اجرای واقعی انجام نشد.','',
        'فاصلهٔ بعد از معامله از نتیجهٔ خالص تسویه‌شدهٔ engine ساخته می‌شود؛ ضررهای پیاپی مکث طولانی‌تر دارند و ریسک افزایش نمی‌یابد. ریسک پایه، سقف exposure و allocation فقط در مرحلهٔ اول تنظیم شده‌اند.','',
        'ورود امتیازی، رأی RSI، کیفیت بسته‌شدن، تأیید کندل، حاشیهٔ سود و آرامش رنج را وزن می‌دهد. خروج امتیازی رأی شیب نامطلوب، efficiency، تأخیر برگشت، کندل مخالف و پس‌دادن سود را وزن می‌دهد. استاپ محافظتی، هدف ثابت و سقف نگهداری همچنان محدودیت سخت‌اند. امتیازها جایگزین اندیکاتور تازه نیستند و روی نمودار دیده می‌شوند.','',
        'تشخیص رنج از ADX، efficiency، شیب میانگین و رشد پهنای موجود استفاده می‌کند؛ ورود به رنج تأیید چندکندلی می‌خواهد و پس از شکست، مکث دارد. گزینهٔ معاملهٔ هم‌جهت روند نیز صریحاً آزمایش شده و سودآوری آن فرض نشده است.','',
        'همهٔ قابلیت‌ها پیش از جست‌وجو با پیش‌فرض خاموش اضافه شدند؛ سپس در هر مرحله یک قابلیت تازه اجازهٔ جست‌وجو گرفت و قابلیت‌های آینده خاموش ماندند. خاموش بودن قابلیت اگر بهتر بود حفظ شد.','',
        'سود مربوط به ۲۰۱۸ تا پایان سپتامبر ۲۰۲۶ است، نه سود سالانه. همهٔ داده‌ها قبلاً دیده شده‌اند و انتخاب ۲۰۲۵ تطبیقی است. هزینهٔ دوبرابر ترکیب معاملات را هم با تغییر شرط ورود تغییر می‌دهد. نرخ funding فرض ثابت دارد.','']
    annual=[];labels=pd.read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()
    for year in range(2018,2027):
        target=P/'final/yearly'/f'{year}.json'
        r=read(target) if target.exists() else evaluate(params,f'{year}-01-01',
            f'{year+1}-01-01' if year<2026 else '2026-10-01',labels,target)
        annual.append(dict(year=year,return_percent=r['total_profit_percent'],trades=r['closed_trades'],drawdown=r['maximum_drawdown']))
    pd.DataFrame(annual).to_csv(P/'final/yearly.csv',index=False)
    rows=[]
    for i,r in enumerate(results,1):
        lines+=['',f'مرحلهٔ {i}؛ قابلیت‌های فعال: '+', '.join(name for name in FLAGS if r['leader']['params'][name]),'',
            '| دوره | بازده٪ | معاملات | سهم سود رنج | سهم سود روند | سهم سود انتقال |',
            '|---|---:|---:|---:|---:|---:|']
        for name,s in r['scenarios'].items():
            groups=s['regime_groups']
            row=dict(stage=i,window=name,return_percent=s['total_profit_percent'],trades=s['closed_trades'],
                drawdown=s['maximum_drawdown'],range_net=groups.get('range',{}).get('net_pnl',0),
                trend_net=groups.get('trend',{}).get('net_pnl',0),transition_net=groups.get('transition',{}).get('net_pnl',0))
            rows.append(row)
            lines.append(f'| {name} | {row["return_percent"]:.4f} | {row["trades"]} | {row["range_net"]:.4f} | {row["trend_net"]:.4f} | {row["transition_net"]:.4f} |')
        chosen=r['leader']['params']
        lines+=['',f'ریسک هر معامله {chosen["risk_per_trade"]*100:.3f}٪؛ سقف exposure برابر '
            f'{chosen["max_gross_exposure"]}؛ سقف allocation برابر {chosen["trade_amount_percent"]*100:.1f}٪؛ '
            f'cooldown جهت {chosen["cooldown_bars"]} کندل. مکث نتیجه فعال: {chosen["use_trade_pause"]}؛ '
            f'زیان/سود {chosen["loss_pause_bars"]}/{chosen["win_pause_bars"]} کندل؛ پس از '
            f'{chosen["loss_streak_limit"]} زیان، مکث {chosen["loss_streak_pause_bars"]} کندل.','']
    pd.DataFrame(rows).to_csv(P/'stage_comparison.csv',index=False)
    ablations={}
    for flag in FLAGS:
        ablations[flag+'_off']={name:scenario({**params,flag:False},name,
            P/'final/ablations'/flag/(name+'.json')) for name in (
                'validation','secondary','full','validation_double_cost','secondary_double_cost')}
    dump(P/'final/ablations.json',dict(selected_before_ablations=True,reselected=False,results=ablations))
    lines+=['','حذف هر قابلیت با ثابت بودن سایر پارامترهای نهایی؛ انتخاب دوباره انجام نشد:','',
        '| قابلیت خاموش | ۲۰۲۵٪ | ۲۰۲۶٪ | کل٪ | ۲۰۲۶ هزینهٔ دوبرابر٪ |','|---|---:|---:|---:|---:|']
    for name,scenarios in ablations.items():
        lines.append(f'| {name} | {scenarios["validation"]["total_profit_percent"]:.4f} | '
            f'{scenarios["secondary"]["total_profit_percent"]:.4f} | {scenarios["full"]["total_profit_percent"]:.4f} | '
            f'{scenarios["secondary_double_cost"]["total_profit_percent"]:.4f} |')
    distinct=set();financial=set();total=0
    for out in sorted(P.glob('stage_*/run_*')):
        frame=validate_run(out,int(out.parent.name[-2:])-1)
        total+=len(frame)
        distinct.update(identity(json.loads(v))[0] for v in frame.parameters_json)
        financial.update(tuple(row) for row in frame[[
            'total_profit_percent','closed_trades','maximum_drawdown','final_balance']].itertuples(index=False,name=None))
    assert total==40000
    inventory=dict(evaluations=total,distinct_normalized_parameters=len(distinct),
        distinct_training_financial_outcomes=len(financial),errors=0,
        caveat='Inactive settings and repeated controls are evaluations, not independent discoveries.')
    dump(P/'optimizer_inventory.json',inventory)
    coverage=P/'protocol_amendments/search_coverage_from_stage_02.json'
    if coverage.exists():
        rejected=read(coverage)['archived_attempt']
        inventory['archived_nonfeature_full_evaluations']=rejected['full_run_evaluations']
        inventory['archived_partial_persisted_evaluations']=rejected['partial_persisted_evaluations']
        dump(P/'optimizer_inventory.json',inventory)
        lines+=['',f'جدا از ۴۰٬۰۰۰ ارزیابی چرخهٔ اصلاح‌شده، {rejected["full_run_evaluations"]:,} ارزیابی '
            f'کامل و {rejected["partial_persisted_evaluations"]:,} رکورد جزئی از تلاش با شبکهٔ ناقص حفظ شده‌اند. '
            'در آن تلاش قابلیت ورود امتیازی روشن نشده بود؛ نتیجه به‌عنوان آزمون آن قابلیت یا پیشرفت چرخه حساب نشد. '
            'مشکل در تعریف شبکهٔ پژوهش اصلاح شد؛ engine تغییر نکرد. شواهد و اصلاحیه در protocol_amendments و search_coverage_attempts هستند.','']
    lines+=['',f'از ۴۰٬۰۰۰ ارزیابی، {len(distinct):,} ترکیب پارامتر و {len(financial):,} نتیجهٔ مالی '
        'آموزش متمایز ثبت شد. کنترل‌ها و تنظیمات بی‌اثر کشف مستقل نیستند.','']
    assert len(list(P.glob('stage_*/run_*/completed.json')))==8
    assert sources()==read(P/'technical_preflight.json')['source_sha256']
    lines+=['','۶۵ تست فنی/انتخاب پژوهشی و برابری دقیق چهار پنجره با قابلیت‌های خاموش تأیید شد. تمام مراحل تطابق واقعی scalar/vector و خروجی native CSV/XLSX/HTML/PNG دارند؛ فایل‌های مشترک engine و indicators.py تغییر نکردند.','']
    (P/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')
    dump(P/'completion_audit.json',dict(completed_utc=now(),runs=8,optimizer_evaluations=40000,
        errors=0,inventory=inventory,core_audit=audit(),source_sha256=sources(),financially_qualified=last['financially_qualified'],
        adoption_checks=last['adoption_checks'],promoted=False,report_sha256=sha(P/'REPORT_FA.md')))
    print('COMPLETE 8 runs / 40000 optimizer evaluations',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preflight',action='store_true')
    args=parser.parse_args()
    for path in (P,V,ROOT/'outputs/_tmp'):path.mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),PYTHONUTF8='1',
                      OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    if args.preflight:
        preflight();return
    assert (P/'technical_preflight.json').exists()
    assert sources()==read(P/'technical_preflight.json')['source_sha256']
    dump(P/'pipeline_process.json',dict(started_utc=now(),pid=os.getpid(),finite_runs=8))
    for index in range(4):run_stage(index)
    final_report()


if __name__=='__main__':
    try:main()
    except BaseException as error:
        dump(P/'pipeline_failure.json',dict(utc=now(),error=repr(error),evidence_preserved=True))
        raise
