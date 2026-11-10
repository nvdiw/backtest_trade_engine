"""Second 5000-candidate campaign: focused exit geometry, unchanged engine/rules."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research import range_rejection_5000 as study

PREVIOUS = study.CAMPAIGN
CAMPAIGN = ROOT/'outputs/range_reversion/cost_geometry_focus_5000_20261023'
VERIFY = ROOT/'outputs/verification/range_geometry_5000_20261023'
read, dump, sha, identity = study.read, study.dump, study.sha, study.identity


def base_params():
    return identity({**read(PREVIOUS/'final/selected/params.json'),
        'bb_period': 100, 'bb_std_mult': 2.25, 'stop_atr_mult': 3.,
        'take_profit_r': 1., 'min_reward_r': 1., 'max_hold_bars': 96,
        'rejection_stall_bars': 48, 'min_target_percent': .5})[1]


def grid():
    params = base_params()
    varying = dict(bb_period=[60, 80, 100, 120, 160, 220],
        bb_std_mult=[1.75, 2., 2.25, 2.5], stop_atr_mult=[2., 2.5, 3., 4.],
        take_profit_r=[0., .75, 1., 1.5], min_reward_r=[.75, 1., 1.25, 1.5],
        max_hold_bars=[64, 96, 144, 192], rejection_stall_bars=[24, 48],
        min_target_percent=[.25, .5, .75], rejection_cost_multiple=[2., 3., 4.])
    fixed = {key: [params[key]] for key in study.grid_original() if key not in varying}
    return {**fixed, **varying}


def prepare():
    target = CAMPAIGN/'protocol.json'
    sources = {str(path.relative_to(ROOT)): sha(path) for path in study.source_files()}
    if target.exists():
        saved = read(target)
        assert saved['source_sha256'] == sources
        assert saved['base_sha256'] == sha(CAMPAIGN/'run_01/base_params.json')
        assert saved['grid_sha256'] == sha(CAMPAIGN/'run_01/focused_grid.json')
        return
    assert (PREVIOUS/'completion_audit.json').exists()
    for name in ('before', 'pilots'):
        shutil.copytree(PREVIOUS/name, CAMPAIGN/name, dirs_exist_ok=True)
    for name in ('starting_params.json', 'causal_daily_regimes.csv', 'performance_parity.json'):
        shutil.copyfile(PREVIOUS/name, CAMPAIGN/name)
    dump(CAMPAIGN/'previous_round_params.json', read(PREVIOUS/'final/selected/params.json'))
    dump(CAMPAIGN/'run_01/base_params.json', base_params())
    dump(CAMPAIGN/'run_01/focused_grid.json', grid())
    for path in study.source_files():
        destination = CAMPAIGN/'source'/path.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    shutil.copyfile(Path(__file__), CAMPAIGN/'research_driver.py')
    shutil.copyfile(Path(study.__file__), CAMPAIGN/'shared_research_driver.py')
    protocol = read(PREVIOUS/'protocol.json')
    protocol.update(created_utc=datetime.now(timezone.utc).isoformat(), seed=409,
        predecessor=str(PREVIOUS), source_sha256=sources,
        base_sha256=sha(CAMPAIGN/'run_01/base_params.json'),
        grid_sha256=sha(CAMPAIGN/'run_01/focused_grid.json'),
        research_driver_sha256=sha(Path(__file__)),
        shared_driver_sha256=sha(Path(study.__file__)),
        changed_trading_source=False, free_parameters=[key for key, value in grid().items() if len(value)>1],
        focus_reason='Prior candidate failed 2025 and 2026. Eight controlled geometry ablations: later losing-trade exit reduced 2025 losses; 1R gave positive 2025 but only 55 trades. Broaden mean-distance geometry while retaining activity requirement; no success claimed from ablations.',
        shortlist='Top 40 eligible training returns with distinct hashes of training monthly-return vectors, closed trades, drawdown and balance; plus native validation candidates and exact new base. This is selection diversity, not a claim of statistical independence.',
        copied_evidence='before/, pilots/, performance parity and starting params are unchanged copies from predecessor; historical provenance retained.')
    dump(target, protocol)


def review():
    target = CAMPAIGN/'selection_before_secondary.json'
    if target.exists():
        return read(target)
    assert (CAMPAIGN/'run_01/completed.json').exists()
    frame = pd.read_csv(CAMPAIGN/'run_01/optimization_results.csv', usecols=[
        'test_index', 'parameters_json', 'result_json', 'total_profit_percent',
        'closed_trades', 'maximum_drawdown', 'error'])
    eligible = frame[frame.error.isna() & (frame.closed_trades>=600) & (frame.maximum_drawdown>=-25)]
    candidates, fingerprints = {}, set()
    for _, row in eligible.sort_values('total_profit_percent', ascending=False, kind='stable').iterrows():
        result = json.loads(row.result_json)
        fingerprint = hashlib.sha256(json.dumps({key: result.get(key) for key in (
            'monthly_returns', 'monthly_return_months', 'closed_trades', 'maximum_drawdown', 'final_balance')}, sort_keys=True).encode()).hexdigest()
        if fingerprint in fingerprints:
            continue
        fingerprints.add(fingerprint)
        key, params = identity(json.loads(row.parameters_json))
        candidates[key] = dict(key=key, params=params, training=result,
            origin=dict(test_index=int(row.test_index), method='distinct_training_outcomes', fingerprint=fingerprint))
        if len(candidates)>=40:
            break
    for row in read(CAMPAIGN/'run_01/validation_results.json'):
        key, params = identity(row['params'])
        candidates.setdefault(key, dict(key=key, params=params, origin=dict(method='native_validation')))
    key, params = identity(base_params())
    candidates.setdefault(key, dict(key=key, params=params, origin=dict(method='new_base_control')))
    dump(CAMPAIGN/'shortlist.json', list(candidates.values()))
    rows = []
    for i, candidate in enumerate(candidates.values(), 1):
        out = CAMPAIGN/'candidates'/candidate['key']
        dump(out/'params.json', candidate['params'])
        if candidate.get('training') and not (out/'train.json').exists():
            dump(out/'train.json', {key: candidate['training'][key] for key in study.KEYS})
        train = study.scenario(candidate['params'], study.WINDOWS['train'], out/'train.json')
        val = study.scenario(candidate['params'], study.WINDOWS['validation'], out/'validation.json')
        annual = (max(0., 1+train['total_profit_percent']/100)**(1/7)-1)*100
        row = dict(key=candidate['key'], origin=candidate['origin'],
            active=bool(train['closed_trades']>=600 and val['closed_trades']>=100
                and train['maximum_drawdown']>=-25 and val['maximum_drawdown']>=-15),
            positive_both=bool(train['total_profit_percent']>0 and val['total_profit_percent']>0),
            train_return=train['total_profit_percent'], train_trades=train['closed_trades'],
            train_dd=train['maximum_drawdown'], train_annual_return=annual,
            validation_return=val['total_profit_percent'], validation_trades=val['closed_trades'],
            validation_dd=val['maximum_drawdown'], worst_annual_return=min(annual,val['total_profit_percent']))
        rows.append(row)
        print(f'REVIEW {i}/{len(candidates)} '+json.dumps(row),flush=True)
    rows.sort(key=lambda row:(row['active'],row['positive_both'],row['worst_annual_return'],row['validation_return']),reverse=True)
    dump(CAMPAIGN/'selection_comparison.json', rows)
    pd.DataFrame(rows).to_csv(CAMPAIGN/'selection_comparison.csv',index=False)
    selected=rows[0]
    dump(CAMPAIGN/'final/selected/params.json', read(CAMPAIGN/'candidates'/selected['key']/'params.json'))
    dump(CAMPAIGN/'final/starting/params.json', read(CAMPAIGN/'starting_params.json'))
    selection=dict(selected=selected,new_candidate_qualifies=bool(selected['active'] and selected['positive_both']),
        candidates=len(rows),distinct_training_outcomes=len(fingerprints),
        params_sha256=sha(CAMPAIGN/'final/selected/params.json'),created_utc=datetime.now(timezone.utc).isoformat(),
        independent_new_holdout=False,source_sha256=read(CAMPAIGN/'protocol.json')['source_sha256'])
    dump(target,selection)
    print('FROZEN '+json.dumps(selection),flush=True)
    return selection


def write_report(result):
    selection=result['selection']
    lines=['# دور دوم smart/focused؛ هندسهٔ هدف و زمان خروج', '',
        'یک اجرای تازه با ۵۰۰۰ کاندید یکتا، seed=409 و شش worker. آموزش ۲۰۱۸–۲۰۲۴، انتخاب تطبیقی ۲۰۲۵ و مقایسهٔ ازقبل‌دیده‌شدهٔ ژانویه تا سپتامبر ۲۰۲۶؛ تایم‌فریم BTC پانزده دقیقه. اهرم ۵، ریسک هر معامله ۰٫۵٪ و سقف exposure برابر ۲ ثابت‌اند.', '',
        'در این دور سورس قواعد معامله و engine تغییر نکرد. نه پارامترِ فاصلهٔ میانگین، باند، استاپ، هدف و زمان نگهداری جست‌وجو شدند. ۸ بررسی کنترل‌شدهٔ قبل از جست‌وجو، ۵۰۰۰ کاندید optimizer محسوب نمی‌شوند.', '',
        f"وضعیت شرط اولیهٔ فعالیت و سود مثبت آموزش/۲۰۲۵: **{'پاس شد' if selection['new_candidate_qualifies'] else 'پاس نشد'}**. این شرط به‌تنهایی مجوز پذیرش نیست؛ هزینه، دورهٔ بعد، افت و سود بخش رنج هم بررسی می‌شوند.", '',
        '| نسخه | دوره | بازده خالص٪ | معاملات | افت٪ | PF | اختلاف با مبنا، واحد درصد |',
        '|---|---|---:|---:|---:|---:|---:|']
    for row in result['comparison']:
        lines.append(f"| {row['model']} | {row['window']} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} | {row['pf']:.3f} | {row['return_delta_pp']:+.3f} |")
    previous=read(PREVIOUS/'final_evaluation.json')['scenarios']['selected']
    lines+=['','مبنای starting همان نسخهٔ قبل از بازسازی است. مقایسه با منتخب ردشدهٔ دور اول:', '',
        '| دوره | دور اول٪ | این دور٪ | اختلاف، واحد درصد |','|---|---:|---:|---:|']
    for name in study.WINDOWS:
        old=previous[name]['total_profit_percent']
        new=result['scenarios']['selected'][name]['total_profit_percent']
        lines.append(f'| {name} | {old:.3f} | {new:.3f} | {new-old:+.3f} |')
    lines+=['','## بخش رنج','', '| نسخه | دوره | معاملات رنج | PnL خالص بسته‌شده | PF رنج |','|---|---|---:|---:|---:|']
    for row in result['comparison']:
        if row['window'] in study.WINDOWS:
            pf=f"{row['range_pf']:.3f}" if row['range_pf'] is not None else 'ناموجود'
            lines.append(f"| {row['model']} | {row['window']} | {row['range_trades']} | {row['range_net_pnl']:.2f} | {pf} |")
    lines+=['','## سالانه','', '| نسخه | سال | بازده٪ | معاملات | افت٪ |','|---|---:|---:|---:|---:|']
    for row in result['yearly']:
        lines.append(f"| {row['model']} | {row['year']} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} |")
    neighbors=result['neighbors']
    lines+=['',f"همسایه‌های تشخیصی ۲۰۲۵: {sum(row['net_return']>0 for row in neighbors)}/{len(neighbors)} مثبت؛ میانه {float(np.median([row['net_return'] for row in neighbors])):.3f}٪." if neighbors else '', '',
        f"shortlist شامل {selection['candidates']} تنظیم بود؛ {selection['distinct_training_outcomes']} نتیجهٔ آموزشِ متفاوت قبل از افزودن منتخب‌های موتور و کنترل پایه. شرط فعالیت حداقل ۶۰۰ معامله در آموزش و ۱۰۰ معامله در سال ۲۰۲۵ است. این تنوع نشانهٔ استقلال آماری نیست.", '',
        'انتخاب و پارامترها قبل از ارزیابی مجدد ۲۰۲۶ فریز شدند. همهٔ تاریخچه قبلاً دیده شده؛ ۲۰۲۵ بارها برای انتخاب مصرف شده است. این ارزیابی holdout مستقل تازه ندارد و یک seed چند بازار نیست.', '',
        'کارمزد هر سمت ۰٫۰۵٪، لغزش هر سمت ۰٫۰۱٪ و funding فرضی هر هشت ساعت ۰٫۰۰۵٪ است. هزینهٔ دوبرابر، شرط پوشش هزینهٔ ورود را هم سخت‌تر می‌کند؛ تعداد و ترکیب معاملات ممکن است عوض شود. funding تاریخی صرافی در دسترس این مدل نیست.', '',
        'بازده پیوسته با ۱۰۰۰ واحد موجودی اولیه و mark-to-market انتهای دوره محاسبه می‌شود. سالانه‌ها هر بار از موجودی تازه شروع می‌شوند و با هم جمع‌پذیر نیستند. برچسب رنج از ADX و efficiency روز کامل قبلی است و با فیلتر درون‌روزی ورود فرق دارد. PnL گروه‌ها فقط معاملات بسته‌شده را شامل می‌شود.', '',
        '۳۳ آزمون فنی قبلاً روی همین سورس پاس شده‌اند؛ سورس این دور تغییر نکرده است. تطابق خروجی عادی و optimizer روی بازده، موجودی، افت و تعداد معامله در دورهٔ ۲۰۲۶ و کل تاریخچه کنترل شد. ممیزی فایل‌های مشترک و داده در architecture_after.json ثبت است.', '',
        '- [پارامتر منتخب پژوهش](final/selected/params.json) | [انتخاب فریز‌شده](selection_before_secondary.json)',
        '- [چارت تعاملی ۲۰۲۶](final/selected/secondary_backtest/chart.html) | [نمای معامله](final/selected/trade_inspection.png)',
        '- [داشبورد کل تاریخچه](final/selected/full_backtest/report_index.html) | [XLSX](final/selected/full_backtest/run_report.xlsx)',
        '- [CSV مقایسه](final/comparison.csv) | [۵۰۰۰ نتیجه](run_01/optimization_results.csv)',
        '- [پروتکل](protocol.json) | [ممیزی معماری](architecture_after.json) | [بررسی علت و خروج](diagnostics/comparison.json)', '']
    if (CAMPAIGN/'run_01/reporting_recovery.json').exists():
        lines+=['داشبورد optimizer پس از اتمام محاسبات به خطای نوع داده خورد؛ گزارش با تبدیل عددیِ فقط ستون هدفِ نمودار scatter در همان فرایند پژوهشی بازیابی شد. دادهٔ خام، رتبه‌بندی، سورس engine و نتایج محاسباتی تغییر نکردند. لاگ شکست و سند بازیابی حفظ شده‌اند.', '']
    (CAMPAIGN/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=('all','optimize','final','audit'),default='all')
    args=parser.parse_args()
    CAMPAIGN.mkdir(parents=True,exist_ok=True)
    VERIFY.mkdir(parents=True,exist_ok=True)
    study.CAMPAIGN,study.VERIFY=CAMPAIGN,VERIFY
    study.grid_original=study.grid
    study.base_params,study.grid,study.prepare=base_params,grid,prepare
    study.review,study.write_report=review,write_report
    # initialize needs preserved data provenance before the first new write.
    if not (CAMPAIGN/'before').exists():
        shutil.copytree(PREVIOUS/'before',CAMPAIGN/'before')
    study.initialize()
    prepare()
    if args.phase in ('all','optimize'):
        study.preflight()
        try:
            study.optimize()
        except AssertionError:
            # Recovery asserts full 5000 records, 8 successful validations and
            # the exact known ancillary failure; any other failure still raises.
            study.recover_reporting()
    if args.phase in ('all','final'):
        study.finalize()
    if args.phase=='audit':
        print(json.dumps(study.audit()),flush=True)


if __name__=='__main__':
    main()
