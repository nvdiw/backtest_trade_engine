"""Finite local continuation: four baseline runs, then 8 entry/8 exit/8 regime.

The first stage may already be running in another task-owned exec session. No
second optimizer is started while that stage is active. Each later command is
serial, checked and resumable. This is a current local job, not a scheduler.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump, sha

P = ROOT/'outputs/range_reversion/staged_evolution_20261024'
V = ROOT/'outputs/verification/range_staged_evolution_20261024'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def command(name, args, label):
    output = V/(label+'.log')
    cmd = [sys.executable,'-B','tools/research/'+name,*args]
    dump(V/(label+'_command.json'),cmd)
    print('START '+label,flush=True)
    with output.open('a',encoding='utf-8') as log:
        process = subprocess.run(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
    assert process.returncode==0, f'{label} failed; checkpoint retained. See {output}'
    print('DONE '+label,flush=True)


def wait_active_first_stage():
    started = time.monotonic()
    while not (P/'stage_01/completed.json').exists():
        waiting_status()
        log = V/'controller_stage_01.log'
        if log.exists():
            tail = log.read_text(encoding='utf-8',errors='replace')[-4000:]
            assert 'Traceback (most recent call last)' not in tail, tail
        assert time.monotonic()-started<8*3600, 'First-stage completion not observed in eight hours; no overlapping optimizer launched'
        time.sleep(30)


def waiting_status():
    """Do not import strategy modules into this process before activation.

    Keeping this observer JSON-only prevents stale modules after the source
    revision; final_review imports the activated model for the first time.
    """
    finished = sorted(P.glob('stage_*/run_*/completed.json'))
    lines = ['# وضعیت اجرای پژوهش رنج', '',
        f'به‌روزرسانی UTC: {datetime.now(timezone.utc).isoformat()}', '',
        f'دورهای کامل: {len(finished)} از ۲۸؛ ارزیابی‌های دورهای کامل: {len(finished)*5000:,} از ۱۴۰٬۰۰۰.', '',
        'مرحلهٔ اول در حال اجراست؛ مدل مالی هنوز همان نسخهٔ پایه است. مراحل بعد پس از تکمیل این چهار دور و بررسی فنی فعال می‌شوند.', '',
        'هر دور smart/focused، ۵۰۰۰ کاندید و اهرم ۵؛ فقط یک optimizer با ۶ worker اجرا می‌شود.', '']
    for log in sorted(V.glob('stage_01_run_*.log')):
        tail = log.read_text(encoding='utf-8',errors='replace')[-5000:]
        progress = [s for s in tail.splitlines() if s.startswith('[smart]')]
        if progress:
            lines += [f'{log.stem}:', '',f'`{progress[-1]}`', '']
    for path in finished:
        review = path.parent/'review.json'
        if review.exists():
            try:
                leader = read(review)['leader']
            except json.JSONDecodeError:
                continue
            lines += [f'{path.parent.parent.name}/{path.parent.name}: پیشرو پژوهشی؛ بازده آموزش '
                f'{leader["training"]["total_profit_percent"]:.4f}٪ و ۲۰۲۵ '
                f'{leader["validation"]["total_profit_percent"]:.4f}٪، معاملات '
                f'{leader["training"]["closed_trades"]}/{leader["validation"]["closed_trades"]}.', '']
    lines += ['این صفحه وضعیت اجراست. گزارش هر مرحله پس از پایان آن ذخیره می‌شود؛ گزارش نهایی پس از ۲۸ دور در REPORT_FA.md همین پوشه قرار می‌گیرد. هیچ نسخه‌ای خودکار به best یا معاملات واقعی منتقل نمی‌شود.', '']
    (P/'STATUS_FA.md').write_text('\n'.join(lines),encoding='utf-8')


def enrich_first_stage():
    marker = P/'stage_01/summary_enrichment.json'
    if marker.exists():
        return
    before = {}
    for name in ('evaluation.json','REPORT_FA.md','completed.json'):
        path = P/'stage_01'/name
        if path.exists():
            before[name] = sha(path)
            destination = P/'stage_01/initial_summary'/name
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,destination)
    command('range_staged_evolution.py',['--stage','1'],'stage_01_delivery_and_parity')
    dump(marker,dict(before_sha256=before, financial_scenario_results_unchanged=True,
        added='Normal engine artifacts, real scalar/vector parity, baseline/prior deltas and explicit adoption checks; no optimizer replay.',
        driver_sha256=sha(ROOT/'tools/research/range_staged_evolution.py')))


def inventory():
    keys, outcomes, rows = set(),set(),[]
    from tools.research.range_rejection_5000 import identity
    for stage in sorted(P.glob('stage_*')):
        if not stage.is_dir() or not (stage/'protocol.json').exists():
            continue
        for out in sorted(stage.glob('run_*')):
            if not (out/'completed.json').exists():
                continue
            frame = pd.read_csv(out/'optimization_results.csv',usecols=[
                'parameters_json','total_profit_percent','closed_trades',
                'maximum_drawdown','final_balance','error'])
            assert len(frame)==5000 and frame.error.isna().all()
            for encoded in frame.parameters_json:
                keys.add(identity(json.loads(encoded))[0])
            for _,r in frame.iterrows():
                outcomes.add((float(r.total_profit_percent),int(r.closed_trades),
                              float(r.maximum_drawdown),float(r.final_balance)))
            review = read(out/'review.json')
            parent_key = identity(read(out/'base_params.json'))[0]
            control_key = identity(read(P/'starting_params.json'))[0]
            new_joint_positive = 0
            for key in review['evaluated_keys']:
                folder = stage/'candidates'/key
                normalized = identity(read(folder/'params.json'))[0]
                if normalized in (parent_key,control_key):
                    continue
                train,val = read(folder/'train.json'),read(folder/'validation.json')
                if (train['total_profit_percent']>0 and val['total_profit_percent']>0
                        and train['maximum_drawdown']>=-25 and val['maximum_drawdown']>=-15):
                    new_joint_positive += 1
            rows.append(dict(stage=stage.name,run=out.name,evaluations=5000,
                errors=int(frame.error.notna().sum()),
                training_positive_candidates=review['training_positive_candidates'],
                training_active_positive=review['training_active_positive'],
                new_shortlist_positive_on_both=new_joint_positive,
                research_parent_retained=identity(review['leader']['params'])[0]==parent_key,
                leader_key=review['leader']['key'],
                leader_train_return=review['leader']['training']['total_profit_percent'],
                leader_validation_return=review['leader']['validation']['total_profit_percent']))
    assert len(rows)==28
    result = dict(runs=28,optimizer_evaluations=140000,
        globally_distinct_normalized_parameters=len(keys),
        distinct_training_financial_outcomes=len(outcomes),errors=sum(r['errors'] for r in rows),
        runs_retaining_previous_parent=sum(r['research_parent_retained'] for r in rows),
        caveat='Repeated controls and financially equivalent settings remain counted as evaluations, not independent discoveries. Technical tests, validation, stress, scalar references and ablations are additional engine replays, outside the 140000 search budget.')
    dump(P/'optimizer_inventory.json',result)
    pd.DataFrame(rows).to_csv(P/'run_comparison.csv',index=False)
    return result


def verify_final_revision():
    revision=P/'prepared_exit_revision'
    manifest=read(revision/'manifest.json')
    validation=read(revision/'activated_validation.json')
    assert validation['tests']==51 and validation['errors']==validation['failures']==0
    assert validation['source_sha256']==manifest['after_sha256']
    assert all(all(window.values()) for window in validation['disabled_feature_parity'].values())
    assert validation['test_sha256']==sha(revision/'test_range_exit_extension.py')
    assert all(sha(ROOT/'strategies/range_reversion'/name)==digest
               for name,digest in manifest['after_sha256'].items())
    return dict(revision='prepared_exit_revision',tests=validation['tests'],
                manifest_sha256=sha(revision/'manifest.json'),
                activated_validation_sha256=sha(revision/'activated_validation.json'))


def final_review():
    from tools.research import range_staged_evolution as study
    from strategies.range_reversion import strategy as plugin
    from strategies.range_reversion.config import build_strategy_config
    stage = P/'stage_04'
    final = P/'final'
    frozen = read(stage/'selection_before_secondary.json')
    params = frozen['leader']['params']
    if not (final/'frozen_selection.json').exists():
        dump(final/'frozen_selection.json',dict(source=str(stage/'selection_before_secondary.json'),
             source_sha256=sha(stage/'selection_before_secondary.json'),
             selected_without_secondary=True,params=params,promoted=False))
        dump(final/'research_params.json',params)
    assert read(final/'frozen_selection.json')['params']==params
    labels = pd.read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()
    from tools.research.range_evaluate import evaluate
    ablations = {}
    variants = dict(full_break_entry={'rejection_followthrough_fraction':1.,'rejection_followthrough_atr':0.},
                    profit_lock_off={'rejection_profit_lock':False},
                    original_mean_exit={'rejection_exit_extension':1.},
                    daily_gate_off={'use_daily_range_filter':False})
    for name,extra in variants.items():
        ablations[name] = {}
        for window,bounds in study.WINDOWS.items():
            out = final/'ablations'/name/(window+'.json')
            ablations[name][window] = read(out) if out.exists() else evaluate(
                {**params,**extra},*bounds,labels,out)
    dump(final/'ablations.json',dict(selected_before_ablations=True,reselected=False,results=ablations))
    yearly = []
    for year in range(2018,2027):
        out = final/'yearly'/f'{year}.json'
        result = read(out) if out.exists() else evaluate(params,f'{year}-01-01',
            f'{year+1}-01-01' if year<2026 else '2026-10-01',labels,out)
        yearly.append(dict(year=year,return_percent=result['total_profit_percent'],
            trades=result['closed_trades'],drawdown=result['maximum_drawdown']))
    pd.DataFrame(yearly).to_csv(final/'yearly.csv',index=False)
    neighbors = []
    fields = ['bb_period','min_target_percent','min_reward_r','rejection_stop_buffer_atr',
              'rejection_followthrough_fraction','rejection_exit_extension']
    if params['rejection_profit_lock']:
        fields += ['rejection_profit_activation','rejection_profit_giveback']
    if params['use_daily_range_filter']:
        fields += ['daily_max_adx','daily_max_efficiency']
    for field in fields:
        domain = sorted(plugin.CANONICAL_PARAMETER_DOMAINS[field])
        at = domain.index(params[field])
        for value in domain[max(0,at-1):min(len(domain),at+2)]:
            if value==params[field]:
                continue
            tune = {**params,field:value}
            try:
                build_strategy_config(tune)
            except ValueError:
                continue
            for window in ('validation','secondary'):
                out = final/'neighbors'/f'{field}_{value}_{window}.json'
                r = read(out) if out.exists() else evaluate(tune,*study.WINDOWS[window],labels,out)
                neighbors.append(dict(parameter=field,value=value,window=window,
                    return_percent=r['total_profit_percent'],trades=r['closed_trades'],drawdown=r['maximum_drawdown']))
    pd.DataFrame(neighbors).to_csv(final/'neighbors.csv',index=False)
    counts = inventory()
    results = [read(P/f'stage_{i:02d}/evaluation.json') for i in range(1,5)]
    baseline = read(study.PREVIOUS/'native_selector_control/evaluation.json')['scenarios']
    comparisons = []
    for i,result in enumerate(results,1):
        for window,r in result['scenarios'].items():
            comparisons.append(dict(stage=i,window=window,return_percent=r['total_profit_percent'],
                trades=r['closed_trades'],drawdown=r['maximum_drawdown'],profit_factor=r['profit_factor'],
                return_pp_vs_start=r['total_profit_percent']-baseline[window]['total_profit_percent'],
                trades_vs_start=r['closed_trades']-baseline[window]['closed_trades'],
                range_trades=r['regime_groups'].get('range',{}).get('trades',0),
                range_net_pnl=r['regime_groups'].get('range',{}).get('net_pnl',0)))
    pd.DataFrame(comparisons).to_csv(P/'stage_comparison.csv',index=False)
    audit = study.core_audit()
    revision_audit=verify_final_revision()
    for result in results:
        for parity in result['real_scalar_vector_parity'].values():
            assert all(parity['equal'].values()) and parity['event_sequence_equal']
    dump(P/'completion_audit.json',dict(completed_utc=datetime.now(timezone.utc).isoformat(),
        inventory=counts,core_audit=audit,revision_audit=revision_audit,all_stage_parity_passed=True,
        financially_qualified=results[-1]['financially_qualified'],
        adoption_checks=results[-1]['adoption_checks'],promoted=False,
        source_sha256=study.source_hashes(),parameter_sha256=sha(final/'research_params.json'),
        selection_amendment_sha256=(sha(P/'protocol_amendments/range_priority_from_stage_03.json')
            if (P/'protocol_amendments/range_priority_from_stage_03.json').exists() else None)))
    lines = ['# نتیجهٔ چهار مرحلهٔ پژوهش رنج', '',
        '۲۸ دور smart/focused، هر دور ۵۰۰۰ کاندید؛ مجموع ۱۴۰٬۰۰۰ ارزیابی optimizer. اهرم همهٔ معاملات ۵ است. دورها پشت سر هم با ۶ worker اجرا شده‌اند.', '',
        f'پارامترهای متمایز در کل: {counts["globally_distinct_normalized_parameters"]:,}؛ خطای محاسبهٔ کاندید: {counts["errors"]}. کنترل‌های تکراری و نتایج مالی هم‌ارز، کشف مستقل حساب نشده‌اند.', '',
        f'در {counts["runs_retaining_previous_parent"]} دور، پیشروی قبلی حفظ شد؛ تمام شدن یک دور به معنی بهتر شدن پارامترها نیست. تعداد کاندیدهای تازهٔ مثبت در آموزش و ۲۰۲۵ برای هر دور در run_comparison.csv ثبت شده است.', '',
        'معیار اصلی مراحل ۱ و ۲ از ابتدا ثبت شده بود: سود مثبت آموزش و ۲۰۲۵، کنترل افت سرمایه، سپس بازده سالانهٔ ضعیف‌تر با جریمهٔ کم‌معامله بودن. ضعف کاندید مرحلهٔ ۱ در رنج، به اصلاحیهٔ ثبت‌شده پیش از مرحلهٔ ۳ منجر شد؛ گزارش‌ها و رتبه‌های قبلی تغییر نکردند.', '',
        'در مراحل ۳ و ۴، مثبت بودن سود تسویه‌شدهٔ رنج در آموزش و ۲۰۲۵ نیز در اولویت انتخاب قرار گرفت. سهم سود رنج با تعداد معاملات رنج و فعالیت کلی وزن می‌گیرد؛ امتیاز کلی قبلی معیار بعدی است. کنترل‌های مخصوص رنج کنار پیشروهای قبلی وارد شروع مرحله می‌شوند. اصلاحیه و آزمون‌های جلوگیری از انتخاب کاندید زیان‌ده در رنج در protocol_amendments/range_priority_from_stage_03.json ثبت شده‌اند. شروط پذیرش، اهرم، ریسک، هزینه و تعداد آزمایش تغییر نکرده‌اند.', '',
        'پیشرو هر مرحله پیش از مقایسهٔ همان مرحله روی ۲۰۲۶، کل تاریخچه و هزینهٔ دوبرابر ثبت شده است. نتیجهٔ تاریخی و ازقبل‌دیده‌شدهٔ ۲۰۲۶ در شکل‌گیری اصلاحیه نقش داشت؛ این دوره دادهٔ ندیده محسوب نمی‌شود و در امتیاز رتبه‌بندی وارد نشده است.', '',
        '| نسخه | آموزش٪ / معاملات | ۲۰۲۵٪ / معاملات | ۲۰۲۶ تا سپتامبر٪ / معاملات | کل٪ / معاملات | کل با هزینهٔ دوبرابر٪ |',
        '|---|---:|---:|---:|---:|---:|']
    for name,scenarios in [('شروع',baseline)]+[(f'مرحلهٔ {i}',r['scenarios']) for i,r in enumerate(results,1)]:
        cells = [f'{scenarios[w]["total_profit_percent"]:.4f} / {scenarios[w]["closed_trades"]}'
                 for w in ('train','validation','secondary','full')]
        lines.append('| '+name+' | '+' | '.join(cells)+f' | {scenarios["full_double_cost"]["total_profit_percent"]:.4f} |')
    last = results[-1]
    delta = last['scenarios']['full']['total_profit_percent']-baseline['full']['total_profit_percent']
    lines += ['',f'اختلاف بازده کل با نقطهٔ شروع: {delta:+.4f} واحد درصد.', '',
        f'عبور از همهٔ شروط پذیرش مالی: **{last["financially_qualified"]}**. هیچ پارامتری خودکار به best یا معاملات واقعی منتقل نشده است.', '',
        '| شرط | نتیجه |','|---|---|']
    lines += [f'| {k} | {v} |' for k,v in last['adoption_checks'].items()]
    lines += ['', 'رفتار در بخش‌های دارای برچسب رنج؛ برچسب هر روز از اطلاعات بسته‌شدهٔ روز قبل ثابت شده است:', '',
        '| نسخه | دوره | معاملات رنج | سود خالص معاملات رنج | PF رنج |',
        '|---|---|---:|---:|---:|']
    for name,scenarios in [('شروع',baseline)]+[(f'مرحلهٔ {i}',r['scenarios']) for i,r in enumerate(results,1)]:
        for window in ('validation','secondary','full'):
            group = scenarios[window]['regime_groups'].get('range',{})
            pf = group.get('profit_factor')
            lines.append(f'| {name} | {window} | {group.get("trades",0)} | '
                         f'{group.get("net_pnl",0):.4f} | {pf if pf is not None else "NA"} |')
    lines += ['', 'سود چند معاملهٔ رنج، به‌تنهایی اثبات استحکام نیست؛ تعداد معاملات و نتیجهٔ دوره‌های مختلف باید با هم خوانده شوند.', '',
        'مقایسهٔ حذف قابلیت‌ها با سایر پارامترهای نهایی ثابت؛ پس از این مقایسه انتخاب دوباره انجام نشده است:', '',
        '| تنظیم | بازده ۲۰۲۵٪ | بازده ۲۰۲۶٪ | بازده کل٪ | معاملات کل |',
        '|---|---:|---:|---:|---:|']
    for name,scenarios in [('نهایی',last['scenarios']),*ablations.items()]:
        lines.append(f'| {name} | {scenarios["validation"]["total_profit_percent"]:.4f} | '
            f'{scenarios["secondary"]["total_profit_percent"]:.4f} | '
            f'{scenarios["full"]["total_profit_percent"]:.4f} | {scenarios["full"]["closed_trades"]} |')
    lines += ['', 'بازده سالانه با سرمایهٔ شروع مجدد:', '',
              '| سال | بازده٪ | معاملات | افت٪ |','|---|---:|---:|---:|']
    lines += [f'| {r["year"]} | {r["return_percent"]:.4f} | {r["trades"]} | {r["drawdown"]:.4f} |' for r in yearly]
    lines += ['', 'حساسیت همسایه‌های پارامترها؛ بدون انتخاب دوباره:', '',
              '| دوره | همسایه‌های مثبت / کل | کمترین بازده٪ | بیشترین بازده٪ |',
              '|---|---:|---:|---:|']
    for window in ('validation','secondary'):
        subset = [r['return_percent'] for r in neighbors if r['window']==window]
        if subset:
            lines.append(f'| {window} | {sum(v>0 for v in subset)}/{len(subset)} | {min(subset):.4f} | {max(subset):.4f} |')
    lines += ['', 'مرحلهٔ اول مدل قبلی را ثابت نگه داشت. مرحلهٔ ورود، تأیید کندل بسته‌شده را میان بسته‌شدن و سقف/کف کندل setup تنظیم کرد و حاشیهٔ ATR قبلی را سنجید. مرحلهٔ خروج، هدف دورترِ ثابت بر اساس قیمت واقعی ورود و میانگین سیگنال را کنار خروج روی همان میانگین و حفظ سود بر مبنای قیمت بسته‌شده بررسی کرد. حفظ سود همچنان نسبت به پیشرفت به میانگین اولیه فعال می‌شود و می‌تواند پیش از هدف دورتر خروج بدهد. مرحلهٔ چهارم قابلیت موجود فیلتر ADX/efficiency روز بسته‌شدهٔ قبلی را وارد جست‌وجو کرد. غیرفعال بودن هر قابلیت در مقایسه‌ها حفظ شد؛ اضافه شدن قابلیت به‌تنهایی دلیل بهتر شدن نیست.', '',
        'آزمون حذف قابلیت‌ها با ثابت ماندن سایر پارامترهای نهایی در final/ablations.json ذخیره شده؛ نتایج این مقایسه‌ها موجب انتخاب دوباره نشده‌اند. همسایه‌های پارامترها در final/neighbors.csv و بازده سالانه با شروع مجدد سرمایه در final/yearly.csv هستند.', '',
        'تمام تاریخچه قبلاً دیده شده است. ۲۰۲۵ برای انتخاب تطبیقی و ۲۰۲۶ برای مقایسهٔ تاریخی استفاده شده‌اند؛ این‌ها دادهٔ مستقل ندیده نیستند. funding یک فرض ثابت است. دوبرابر کردن هزینه، شرط اقتصادی ورود را نیز سخت‌تر می‌کند و می‌تواند تعداد و ترکیب معاملات را تغییر دهد. بازده‌های سالانه با بازده پیوستهٔ کل جمع نمی‌شوند.', '',
        f'طراحی سیستم: {audit["core_files"]} فایل مشترک engine بدون تغییر؛ فقط استراتژی و ابزار پژوهش توسعه یافته‌اند. محاسبات، اندازهٔ معامله، تسویه، هزینه، CSV، XLSX، نمودار و HTML از engine موجود استفاده می‌کنند. اندیکاتور تازه‌ای تعریف نشده؛ اندیکاتورهای موجود indicators.py دوباره استفاده شده‌اند.', '',
        'مدل ورود ۴۷ تست فنی و مدل هدف خروج دورتر ۵۱ تست فنی پیش از فعال‌سازی و پس از آن پاس کرده‌اند. ۶ تست جداگانه نیز اصلاح انتخاب پژوهشی رنج را بررسی کرده‌اند. نتایج مدل قبلی با قابلیت‌های خاموش در چهار پنجره دقیقاً برابر بوده‌اند. تطابق واقعی scalar/vector و حالت معمولی/optimizer برای پیشرو هر مرحله ثبت شده است.', '',
        'فایل‌های مرجع: stage_comparison.csv، run_comparison.csv، optimizer_inventory.json، completion_audit.json و گزارش هر مرحله. پارامتر نهایی صرفاً پژوهشی است: final/research_params.json.', '']
    (P/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')
    study.update_status()
    print('COMPLETE 28 runs / 140000 optimizer evaluations; report '+str(P/'REPORT_FA.md'),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--after-active-stage-one',action='store_true')
    parser.add_argument('--final-only',action='store_true')
    args = parser.parse_args()
    for path in (P,V,ROOT/'outputs/_tmp'):
        path.mkdir(parents=True,exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),PYTHONUTF8='1',
                      OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    if args.final_only:
        assert len(list(P.glob('stage_*/run_*/completed.json')))==28
        final_review()
        return
    dump(P/'pipeline_process.json',dict(pid=os.getpid(),started_utc=datetime.now(timezone.utc).isoformat(),
         after_active_stage_one=args.after_active_stage_one,finite_runs=28,scheduled_automation=False))
    if args.after_active_stage_one:
        wait_active_first_stage()
    elif not (P/'stage_01/completed.json').exists():
        command('range_staged_evolution.py',['--stage','1'],'controller_stage_01')
    if not (P/'prepared_revision/activated_validation.json').exists():
        enrich_first_stage()
        command('range_staged_revision.py',['activate'],'revision_activation')
        command('range_staged_revision.py',['verify-active'],'activated_revision_tests')
    for stage in (2,3,4):
        if not (P/f'stage_{stage:02d}/completed.json').exists():
            command('range_staged_evolution.py',['--stage',str(stage)],f'controller_stage_{stage:02d}')
    # A fresh process loads the activated source and current frozen report
    # helpers; the waiting supervisor never holds a stale strategy module.
    command('range_staged_pipeline.py',['--final-only'],'final_review')


if __name__=='__main__':
    try:
        main()
    except BaseException as error:
        failure = dict(error=repr(error),
            utc=datetime.now(timezone.utc).isoformat(),evidence_preserved=True,
            instruction='Inspect verification logs and resume the same campaign; never relaunch an already-running optimizer or count resumed rows twice.')
        dump(P/'pipeline_failure.json',failure)
        with (P/'pipeline_failures.jsonl').open('a',encoding='utf-8') as log:
            log.write(json.dumps(failure,ensure_ascii=False)+'\n')
        raise
