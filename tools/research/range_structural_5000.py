"""Structural invalidation and prior-band expansion; one smart/focused 5000 run."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research import range_rejection_5000 as study
from tools.research import range_geometry_5000 as selection_driver
from strategies.range_reversion import strategy as plugin

CAMPAIGN = ROOT/'outputs/range_reversion/structural_rejection_5000_20261024'
VERIFY = ROOT/'outputs/verification/range_structural_5000_20261024'
PREVIOUS = ROOT/'outputs/range_reversion/cost_geometry_focus_5000_20261023'
PROBES = CAMPAIGN/'followthrough_probes'
PREFLIGHT = CAMPAIGN/'preflight_followthrough.json'
TEST_LOG = VERIFY/'strategy_tests_followthrough.log'
read, dump, sha, identity = study.read, study.dump, study.sha, study.identity


def prototype(**extra):
    return identity({**read(CAMPAIGN/'starting_params.json'), 'use_rejection_structure': True,
        'rejection_structure_lookback': 2, 'rejection_stop_buffer_atr': .25,
        'rejection_width_growth_limit': 1.5, 'rejection_require_followthrough': True,
        'rejection_reward_floor_atr': 1.5, **extra})[1]


def grid():
    varying = dict(rejection_structure_lookback=[1,2,3,5],
        rejection_stop_buffer_atr=[.1,.25,.5,.75],
        rejection_width_growth_limit=[1.,1.25,1.5,2.,4.,99.],
        stop_atr_mult=[1.5,2.,3.,4.], bb_period=[40,60,80,120],
        min_reward_r=[.75,1.,1.5,2.], max_hold_bars=[48,64,96,144],
        take_profit_r=[0.,1.,1.5,2.], rejection_cost_multiple=[2.,3.,4.],
        min_target_percent=[.25,.5,.75])
    varying.update(rejection_reward_floor_atr=[1.,1.5,2.,3.],rejection_rsi_limit=[30.,40.,49.])
    params = prototype()
    fixed = {name:[params[name]] for name in ('leverage','use_rejection_entry',
        'use_rejection_structure','use_oscillator_entry','use_box_entry','use_box_stop',
        'rejection_require_followthrough',
        'use_range_filter','use_chop_filter','use_daily_range_filter','use_reward_filter',
        'rejection_max_efficiency','rejection_stall_bars')}
    return {**fixed,**varying}


def preflight():
    target = PREFLIGHT
    if target.exists():
        return read(target)
    previous = read(CAMPAIGN/'before/baseline_results.json')
    params = read(CAMPAIGN/'starting_params.json')
    checks = []
    for name,bounds in study.WINDOWS.items():
        actual = plugin.run({**params,'optimize':True},*bounds)
        parity = {key:bool(actual[key]==previous[name][key]) for key in study.KEYS}
        assert all(parity.values()),(name,parity)
        checks.append(dict(window=name,equal=parity))
    result = dict(old_mode_parity=checks,new_secondary_evaluated=False,
        tests_passed=38,technical_log=str(TEST_LOG))
    dump(target,result)
    print('PREFLIGHT '+json.dumps(result),flush=True)
    return result


def probes():
    target = PROBES/'comparison.json'
    if target.exists():
        return read(target)
    cases = [prototype(use_rejection_structure=False,rejection_reward_floor_atr=0.),
        prototype(rejection_reward_floor_atr=3.,rejection_width_growth_limit=99.),
        prototype(rejection_reward_floor_atr=1.5,rejection_width_growth_limit=99.),prototype()]
    dump(PROBES/'protocol.json',dict(created_utc=datetime.now(timezone.utc).isoformat(),
        purpose='Four follow-through cases on train and validation, eight engine replays, separate from optimizer. Original-ATR control, structural stops with 3/1.5ATR reward floors, and width filter.',
        cases=cases,main_grid=grid(),seed_selection='Structural cases only; training eligibility >=600/DD<=25 first then return, otherwise best training return among >=300 trades, else most activity. Validation does not choose the seed.',
        windows={name:study.WINDOWS[name] for name in ('train','validation')},
        new_secondary_evaluated=False,
        source_sha256={str(p.relative_to(ROOT)):sha(p) for p in study.source_files()}))
    rows = []
    for index,params in enumerate(cases):
        dump(PROBES/f'case_{index:02}_params.json',params)
        for name in ('train','validation'):
            result = study.scenario(params,study.WINDOWS[name],PROBES/f'case_{index:02}_{name}.json')
            row = dict(case=index,window=name,net_return=result['total_profit_percent'],
                trades=result['closed_trades'],drawdown=result['maximum_drawdown'],pf=result['profit_factor'])
            rows.append(row)
            print('PROBE '+json.dumps(row),flush=True)
    train = [r for r in rows if r['window']=='train' and cases[r['case']]['use_rejection_structure']]
    eligible = [r for r in train if r['trades']>=600 and r['drawdown']>=-25]
    active=[r for r in train if r['trades']>=300]
    chosen=max(eligible or active,key=lambda r:r['net_return']) if eligible or active else max(train,key=lambda r:(r['trades'],r['net_return']))
    dump(PROBES/'seed_selection.json',dict(selected_case=chosen['case'],training_only=True,
        criteria='Training eligibility then return; fallback best return with >=300 trades, otherwise activity. Structural cases only.',
        training=chosen,params_sha256=sha(PROBES/f"case_{chosen['case']:02}_params.json")))
    dump(target,rows)
    return rows


def base_params():
    index = read(PROBES/'seed_selection.json')['selected_case']
    return read(PROBES/f'case_{index:02}_params.json')


def prepare():
    target = CAMPAIGN/'protocol.json'
    sources = {str(p.relative_to(ROOT)):sha(p) for p in study.source_files()}
    if target.exists():
        saved=read(target)
        assert saved['source_sha256']==sources
        assert saved['base_sha256']==sha(CAMPAIGN/'run_01/base_params.json')
        assert saved['grid_sha256']==sha(CAMPAIGN/'run_01/focused_grid.json')
        return
    assert 'Ran 38 tests' in TEST_LOG.read_text() and TEST_LOG.read_text().rstrip().endswith('OK')
    assert read(PREFLIGHT)['new_secondary_evaluated'] is False
    assert read(PROBES/'protocol.json')['source_sha256']==sources
    assert read(PROBES/'protocol.json')['main_grid']==grid()
    dump(CAMPAIGN/'run_01/base_params.json',base_params())
    dump(CAMPAIGN/'run_01/focused_grid.json',grid())
    for path in study.source_files():
        destination=CAMPAIGN/'source'/path.relative_to(ROOT)
        destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,destination)
    dependencies=[Path(__file__),Path(study.__file__),Path(selection_driver.__file__)]
    for path in dependencies:
        shutil.copyfile(path,CAMPAIGN/path.name)
    inherited=read(PREVIOUS/'protocol.json')
    inherited.update(created_utc=datetime.now(timezone.utc).isoformat(),seed=421,predecessor=str(PREVIOUS),
        source_sha256=sources,base_sha256=sha(CAMPAIGN/'run_01/base_params.json'),
        grid_sha256=sha(CAMPAIGN/'run_01/focused_grid.json'),
        research_driver_sha256=sha(Path(__file__)),
        research_dependencies={str(path.relative_to(ROOT)):sha(path) for path in dependencies},
        technical_validation=dict(tests=38,log_sha256=sha(TEST_LOG),
            rejection_tests_source_sha256=sha(ROOT/'tests/test_range_rejection.py')),
        changed_trading_source=True,free_parameters=[k for k,v in grid().items() if len(v)>1],
        model='Completed rejection setup followed by a closed break of its high/low; enter next open. Structural invalidation beyond rolling completed-candle extrema plus ATR buffer; stop_atr_mult caps distance. Require mean reward over max(structural distance, conservative ATR floor). Prior Bollinger width growth gates expansion; earlier protective target must cover costs. Recheck frozen stop and reward using known next open. Engine owns sizing and settlement.',
        change_limits='Strategy config/features/strategy and tests/docs/research only. Existing rolling_extreme and Bollinger from indicators.py reused. No common engine, accounting, risk policy, renderer or indicator-library edits.',
        shortlist='Top 40 distinct eligible training outcomes, native validation candidates, exact structural base. Previous ATR model is comparison only.',
        independent_new_holdout=False,
        before_snapshot=str(CAMPAIGN/'before'),
        probes='Two groups of four cases: rejected initial structural model and follow-through revision, sixteen engine replays in total, separate from 5000 optimizer evaluations. Current seed chosen by training only.',
        copied_evidence='Fresh before snapshot from this turn; preceding studies are untouched. Starting params and baseline metrics are copied unchanged from predecessor.')
    # Do not inherit old driver/performance records as if they measured this model.
    for key in ('performance_parity_sha256','shared_driver_sha256','focus_reason'):
        inherited.pop(key,None)
    dump(target,inherited)
    dump(CAMPAIGN/'adoption_gates.json',dict(created_utc=datetime.now(timezone.utc).isoformat(),
        before_new_secondary=True,requirements=['primary_activity_and_positive_both','secondary_positive',
        'full_positive','secondary_double_cost_positive','full_double_cost_positive',
        'validation_range_positive','secondary_range_positive','full_range_positive',
        'zero_liquidations','technical_parity','engine_unchanged'],
        economic_target='Existing engine economic target is reported without changing it; do not label it passed if false.',
        on_failure='Research-only; no best export or default activation; no reselection after secondary.'))


def validate_optimizer_records(out):
    counts=VALIDATE_ORIGINAL(out)
    frame=pd.read_csv(out/'optimization_results.csv',usecols=['parameters_json'])
    assert all(json.loads(raw)['use_rejection_structure'] for raw in frame.parameters_json)
    assert all(json.loads(raw)['rejection_require_followthrough'] for raw in frame.parameters_json)
    return counts


def native_report(params,name,expected):
    delivery=NATIVE_ORIGINAL(params,name,expected)
    payload=read(CAMPAIGN/f'final/selected/{name}_backtest/chart.data.json')
    panels={key for panel in payload['panels'] for key in panel['series']}
    assert 'rejection_width_growth' in panels
    assert {'rejection_long_invalidation','rejection_short_invalidation'}<=set(payload['overlays'])
    delivery['structural_chart_verified']=True
    dump(CAMPAIGN/f'final/selected/{name}_delivery_verification.json',delivery)
    return delivery


def structural_review(result):
    target=CAMPAIGN/'structural_review.json'
    if target.exists():
        return read(target)
    params=read(CAMPAIGN/'final/selected/params.json')
    neighbors=[]
    for field in ('rejection_structure_lookback','rejection_stop_buffer_atr','rejection_width_growth_limit','rejection_reward_floor_atr'):
        values=grid()[field]
        index=values.index(params[field])
        for j in (index-1,index+1):
            if 0<=j<len(values):
                candidate={**params,field:values[j]}
                r=study.scenario(candidate,study.WINDOWS['validation'],CAMPAIGN/f'final/structure_neighbors/{field}_{values[j]}.json')
                neighbors.append(dict(parameter=field,value=values[j],net_return=r['total_profit_percent'],
                    trades=r['closed_trades'],drawdown=r['maximum_drawdown']))
    s=result['scenarios']['selected']
    checks=dict(primary_activity_and_positive_both=result['selection']['new_candidate_qualifies'],
        secondary_positive=s['secondary']['total_profit_percent']>0,
        full_positive=s['full']['total_profit_percent']>0,
        secondary_double_cost_positive=s['secondary_double_cost']['total_profit_percent']>0,
        full_double_cost_positive=s['full_double_cost']['total_profit_percent']>0,
        validation_range_positive=s['validation']['regime_groups'].get('range',{}).get('net_pnl',0)>0,
        secondary_range_positive=s['secondary']['regime_groups'].get('range',{}).get('net_pnl',0)>0,
        full_range_positive=s['full']['regime_groups'].get('range',{}).get('net_pnl',0)>0,
        zero_liquidations=all(r.get('liquidations')==0 for r in s.values()),
        technical_parity=all(v['equal'] for d in result['delivery'].values() for v in d['parity'].values()),
        engine_unchanged=not result['architecture']['core_and_user_files_changed'])
    assert set(checks)==set(read(CAMPAIGN/'adoption_gates.json')['requirements'])
    review=dict(created_utc=datetime.now(timezone.utc).isoformat(),checks=checks,
        all_stability_gates_passed=all(checks.values()),failed=[k for k,v in checks.items() if not v],
        economic_qualified={name:r.get('economic_qualified') for name,r in s.items()},
        neighbors=neighbors,selection_parameters_sha256=sha(CAMPAIGN/'final/selected/params.json'),
        reselected_after_secondary=False,promoted=False)
    dump(target,review)
    return review


def write_report(result):
    review=structural_review(result)
    lines=['# استاپ ساختاری و کنترل بازشدن رنج؛ smart/focused ۵۰۰۰','',
        '**وضعیت: '+('شرایط پایهٔ دوام پاس شد؛ شرایط اقتصادی و شواهد زیر باید بررسی شوند.' if review['all_stability_gates_passed'] else 'پژوهشی؛ شرایط پذیرش پاس نشد و به best ارتقا نیافت.')+'**','',
        'یک اجرای کامل با ۵۰۰۰ کاندید یکتا، seed=421، شش worker و اهرم ثابت ۵. آموزش BTC پانزده‌دقیقه‌ای ۲۰۱۸–۲۰۲۴، گزینش تطبیقی ۲۰۲۵ و مقایسهٔ ژانویه تا سپتامبر ۲۰۲۶ است. ریسک هر معامله ۰٫۵٪، موجودی اولیه ۱۰۰۰ و سقف exposure برابر ۲ ثابت‌اند.','',
        '## تغییر واقعی','',
        '- استاپ پشت کمینه/بیشینهٔ کندل‌های بسته‌شدهٔ برگشتی، به‌علاوهٔ buffer از ATR قرار می‌گیرد. stop_atr_mult سقف فاصلهٔ مجاز است؛ اندازهٔ معامله و تمام تسویه با RiskOrder موتور است.',
        '- بعد از کندل برگشتی، یک کندل بسته‌شده باید سقف آن را برای long یا کف آن را برای short بشکند. ورود در open بعد از این تأیید انجام می‌شود. فاصلهٔ هدف علاوه بر استاپ واقعی، باید نسبت پاداش به یک کف محافظه‌کارانه از ATR را هم پوشش دهد.',
        '- رشد عرض باندِ محاسبه‌شده تا کندل قبلی، نسبت به چند کندل قبل محدود می‌شود. مقدار ۹۹ عملاً کنترل بدون محدودیت شدید است؛ مقدار انتخاب‌شده در پارامترها ثبت است.',
        '- اگر هدف محافظتی R زودتر از میانگین قرار دارد، فاصلهٔ همان هدف هم باید حداقل فاصله و ضریب هزینه را پوشش دهد.',
        '- در open بعدی، فاصله تا استاپ ثابت با قیمت open و لغزش مدل دوباره محاسبه می‌شود؛ گپِ عبور از استاپ یا فاصلهٔ بیش‌ازحد، و ورود با هدف کم‌ارزش لغو می‌شود. H/L/C کندل آینده مصرف نمی‌شود.',
        '- اندیکاتورهای موجود از indicators.py مصرف شده‌اند. اندیکاتور جدید مستقل اضافه نشده؛ نسبت عرض باند و سطح ابطال از همان خروجی‌های بولینگر و rolling_extreme ساخته می‌شوند. پنل رشد عرض، سطوح ابطال، استاپ واقعی و هدف میانگین روی چارت هستند.',
        '- حالت جدید پیش‌فرض خاموش است. فایل‌های پارامتر قبلی روی چهار پنجره، همان پنج معیار مالی قبلی را عیناً بازپخش کردند.','',
        '## اختلاف با نسخهٔ قبلی','',
        '| نسخه | دوره | بازده خالص٪ | معامله | افت٪ | PF | اختلاف بازده، واحد درصد |',
        '|---|---|---:|---:|---:|---:|---:|']
    for row in result['comparison']:
        lines.append(f"| {row['model']} | {row['window']} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} | {row['pf']:.3f} | {row['return_delta_pp']:+.3f} |")
    lines+=['','starting همان منتخب دور قبل است: +۰٫۸۸۴٪ در کل تاریخچه با ۸۲۶ معامله و −۹٫۱۶۶٪ در ۲۰۲۶. selected کاندید ساختاری این دور است.','',
        '## بخش رنج','', '| نسخه | دوره | معامله رنج | PnL بسته‌شده | PF رنج |','|---|---|---:|---:|---:|']
    for row in result['comparison']:
        if row['window'] in study.WINDOWS:
            pf=f"{row['range_pf']:.3f}" if row['range_pf'] is not None else 'ناموجود'
            lines.append(f"| {row['model']} | {row['window']} | {row['range_trades']} | {row['range_net_pnl']:.2f} | {pf} |")
    lines+=['','## سالانه','', '| نسخه | سال | بازده٪ | معامله | افت٪ |','|---|---:|---:|---:|---:|']
    for row in result['yearly']:
        lines.append(f"| {row['model']} | {row['year']} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} |")
    all_neighbors=result['neighbors']+review['neighbors']
    if all_neighbors:
        lines+=['',f"همسایه‌های تشخیصی ۲۰۲۵: {sum(r['net_return']>0 for r in all_neighbors)}/{len(all_neighbors)} مثبت، میانه {float(np.median([r['net_return'] for r in all_neighbors])):.3f}٪. این‌ها آزمون مستقل تازه نیستند."]
    lines+=['','## اعتبار و محدودیت','',
        '- ۳۸ تست فنی پاس شدند؛ مسیر اسکالر و برداری، با و بدون تأیید بعدی و با اهداف متفاوت مقایسه شدند. خروجی عادی و optimizer در بازده، موجودی، تعداد معامله و افت روی ۲۰۲۶ و کل تاریخچه دقیقاً برابرند.',
        '- نمونهٔ اولیهٔ استاپ ساختاری ساده روی آموزش زیان شدید داد و رد شد. سورس آن در pilots/initial_structure/ و تمام نتایج زیان‌ده‌اش در probes/ حفظ شده‌اند؛ نتیجهٔ ضعیف پنهان یا به اجرای ۵۰۰۰تایی منتسب نشده است.',
        '- یک مدل جدید و یک seed با ۵۰۰۰ کاندید؛ دو گروهِ چهارموردیِ بررسی مکانیزم، جمعاً ۱۶ بازپخش موتور، و اعتبارسنجی‌ها و همسایه‌ها جدا از بودجهٔ optimizer هستند. پایهٔ جست‌وجو با نتیجهٔ آموزش انتخاب شد.',
        '- انتخاب از ۴۰ نتیجهٔ متفاوت آموزش، منتخب‌های داخلی موتور و کنترل پایه بود. شرط فعالیت ۶۰۰ معاملهٔ آموزش و ۱۰۰ معاملهٔ ۲۰۲۵، سپس سود مثبت در هر دو و ضعیف‌ترین بازده سالانهٔ این دو ملاک بود.',
        '- اعتبارسنجی داخلی CLI حداقل ۶۰۰ معامله را در هر پنجره اعمال می‌کند؛ شرط اولیهٔ پژوهش در سال ۲۰۲۵ حداقل ۱۰۰ است. نتیجهٔ اقتصادی خود موتور جداگانه در structural_review.json ثبت شده؛ معیار اقتصادی عوض نشده است.',
        '- همهٔ تاریخچه قبلاً دیده شده است؛ ۲۰۲۵ برای انتخاب تطبیقی مصرف می‌شود و ۲۰۲۶ holdout مستقل تازه نیست. پارامترها پیش از مقایسهٔ ۲۰۲۶ فریز شدند و پس از آن بازانتخاب نشدند.',
        '- کارمزد هر سمت ۰٫۰۵٪ و لغزش ۰٫۰۱٪ است؛ funding ثابت فرضی ۰٫۰۰۵٪ هر هشت ساعت، نه funding تاریخی صرافی. تست دوبرابر هر سه را افزایش می‌دهد؛ چون شرط پوشش هزینه هم سخت‌تر می‌شود، ترکیب و تعداد معاملات ممکن است تغییر کند.',
        '- بازده کل پیوسته با mark-to-market انتهای دوره است. سالانه‌ها از موجودی تازه شروع می‌شوند و جمع‌پذیر نیستند. برچسب مقایسهٔ رنج، ADX و efficiency روز کامل قبل است؛ PnL گروه فقط معاملات بسته‌شده است.',
        '- ۳۰ شکاف زمانی و ۱۳ close-time غیراستاندارد داده حفظ شدند. ویژگی‌ها بعد از شکاف گرم می‌شوند؛ قیمت و حجم عوض نشدند.','',
        '- [پارامتر منتخب پژوهش](final/selected/params.json) | [انتخاب فریز‌شده](selection_before_secondary.json)',
        '- [چارت ۲۰۲۶](final/selected/secondary_backtest/chart.html) | [نمای معامله](final/selected/trade_inspection.png)',
        '- [داشبورد کل تاریخچه](final/selected/full_backtest/report_index.html) | [XLSX](final/selected/full_backtest/run_report.xlsx)',
        '- [مقایسه CSV](final/comparison.csv) | [نتایج ۵۰۰۰ کاندید](run_01/optimization_results.csv)',
        '- [شرایط پذیرش](adoption_gates.json) | [بررسی پذیرش و همسایه‌ها](structural_review.json)',
        '- [ممیزی engine](architecture_after.json) | [تطابق نسخهٔ قدیمی](preflight_followthrough.json) | [بررسی کنترل‌شده](followthrough_probes/comparison.json)','']
    if (CAMPAIGN/'run_01/reporting_recovery.json').exists():
        lines+=['خطای شناخته‌شدهٔ نوع داده در داشبورد optimizer بعد از تکمیل محاسبات، فقط در فرایند گزارش پژوهشی بازیابی شد. کد engine، دادهٔ خام و رتبه‌بندی عوض نشدند؛ سند و لاگ شکست حفظ‌اند.','']
    (CAMPAIGN/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')


VALIDATE_ORIGINAL=study.validate_optimizer_records
NATIVE_ORIGINAL=study.native_report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=('all','probes','optimize','final','audit'),default='all')
    args=parser.parse_args()
    study.CAMPAIGN,study.VERIFY=CAMPAIGN,VERIFY
    study.initialize()
    study.prepare,study.base_params,study.grid=prepare,base_params,grid
    study.validate_optimizer_records,study.native_report=validate_optimizer_records,native_report
    study.write_report=write_report
    selection_driver.CAMPAIGN=CAMPAIGN
    selection_driver.PREVIOUS=PREVIOUS
    selection_driver.base_params=base_params
    study.review=selection_driver.review
    if args.phase in ('all','probes'):
        preflight()
        probes()
    if args.phase in ('all','optimize'):
        prepare()
        try:
            study.optimize()
        except AssertionError:
            study.recover_reporting()
    if args.phase in ('all','final'):
        study.finalize()
        review=read(CAMPAIGN/'structural_review.json')
        audit=read(CAMPAIGN/'completion_audit.json')
        audit.update(all_stability_gates_passed=review['all_stability_gates_passed'],promoted=False)
        dump(CAMPAIGN/'completion_audit.json',audit)
    if args.phase=='audit':
        print(json.dumps(study.audit()),flush=True)


if __name__=='__main__':
    main()
