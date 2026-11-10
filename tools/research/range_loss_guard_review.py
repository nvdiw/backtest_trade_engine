"""Descriptive enabled-guard comparisons; main 20k selection never changes."""
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research import range_loss_guard as s

D=s.P/'enabled_diagnostics'


def native_year(params,expected,out):
    from unittest.mock import patch
    actual=s.plugin.run(params,*s.WINDOWS['year_c'],trace=True,output_dir=out)
    assert all(actual[key]==expected[key] for key in s.KEYS)
    fast=s.plugin.run({**params,'optimize':True},*s.WINDOWS['year_c'],trace=True)
    with patch.object(s.plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
        scalar=s.plugin.run({**params,'optimize':True},*s.WINDOWS['year_c'],trace=True)
    equal={key:bool(fast[key]==scalar[key]==actual[key]) for key in s.KEYS}
    signature=lambda result:[(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in result['events']]
    assert all(equal.values()) and signature(fast)==signature(scalar)==signature(actual)
    from collections import Counter
    reasons=Counter(e['reason'] for e in actual['events'] if e['kind']=='close')
    losses=sum(e['result']['profit']<0 for e in actual['events'] if e['kind']=='close')
    return dict(equal=equal,event_sequence_equal=True,exit_reasons=dict(reasons),losses=int(losses),
        chart_sha256=s.sha(out/'chart.data.json'))


def main():
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),
        OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    assert (s.P/'completion_audit.json').exists()
    rows=[s.read(file) for file in (s.P/'candidates').glob('*/selection.json')]
    baseline=s.candidate(s.read(s.P/'starting_params.json'))
    leaders={}
    for flag in s.FLAGS:
        active=[row for row in rows if row['params'][flag]]
        leaders[flag]=max(active,key=lambda row:(row['validation']['total_profit_percent'],row['key']))
    conservative=max([row for row in rows if row['params']['use_entry_guard']],key=lambda row:(row['rank'],row['key']))
    joint=dict(leaders['use_entry_guard']['params'])
    for name in ('use_exit_guard','exit_guard_activation','exit_guard_giveback','exit_guard_stall_bars',
                 'exit_guard_min_progress','exit_guard_adverse_drift_atr','exit_score_threshold'):
        joint[name]=leaders['use_exit_guard']['params'][name]
    _,joint=s.identity(joint)
    frozen=D/'fixed_comparison_before_replays.json'
    payload=dict(selected_from_seen_primary_data=True,rule='Descriptive only: highest last-year normal '
        'return among the already replayed enabled candidates for each guard; fixed keys break ties. '
        'Also report the highest primary-ranked enabled entry model as a conservative tradeoff. '
        'Exactly one combination copies exit-guard fields/exit threshold into the entry representative. '
        'No search, no main-model reselection, no independent-holdout claim.',
        parent_keys={flag:row['key'] for flag,row in leaders.items()},
        conservative_key=conservative['key'],joint_params=joint,
        source_sha256=s.sources(),helper_sha256=s.sha(Path(__file__)))
    if frozen.exists():assert s.read(frozen)==payload
    else:s.dump(frozen,payload)
    comparisons={};parities={}
    for flag,row in leaders.items():
        name=flag.removeprefix('use_');out=D/name
        s.dump(out/'params.json',row['params'])
        normal=row['selection_scenarios']['year_c'];stress=row['selection_scenarios']['year_c_double_cost']
        off={key:s.scenario({**row['params'],flag:False},key,out/'disabled'/(key+'.json'))
             for key in ('year_c','year_c_double_cost','year_b_double_cost')}
        comparisons[flag]=dict(key=row['key'],params=row['params'],enabled=row['selection_scenarios'],
            disabled=off,failed_checks=[key for key,value in row['checks'].items() if not value])
        parities[flag]=native_year(row['params'],normal,out/'native_year_c')
    primary={name:s.scenario(joint,name,D/'joint'/'leader'/(name+'.json')) for name in s.PRIMARY}
    floor={name:baseline['selection_scenarios'][name] for name in ('year_c','year_c_double_cost')}
    assessment=s.assess(primary,floor)
    s.dump(D/'joint/primary_decision.json',dict(assessment=assessment,main_model_reselected=False,promoted=False))
    s.dump(D/'joint/params.json',joint)
    parities['joint']=native_year(joint,primary['year_c'],D/'joint/native_year_c')
    full={}
    if assessment['eligible']:
        # Primary decision above is persisted before full-history comparison.
        full={name:s.scenario(joint,name,D/'joint/leader'/(name+'.json')) for name in ('full','full_double_cost')}
    s.dump(D/'comparison.json',dict(comparisons=comparisons,conservative_entry=conservative,
        joint_primary=primary,joint_assessment=assessment,joint_full=full,parities=parities,
        main_model_reselected=False,promoted=False))
    lines=['# مرور محافظ‌های جدید؛ نتیجه و شکست‌ها','',
        'دو محافظ در خود strategy و با پیش‌فرض خاموش اضافه شدند. engine و indicators.py تغییر نکردند. '
        '۴ دور SMART/FOCUSED با ۵۰۰۰ ترکیب در هر دور کامل شد؛ ۸۲ تست فنی/رفتاری و ۵ تست انتخاب/نمونه‌گیری موفق بودند.', '',
        'در چرخه اصلی هیچ نامزد جدیدی همه شروط سه سال عادی/هزینه دوبرابر و حفظ سود آخرین سال را پاس نکرد؛ '
        'نسخه کنترل حفظ شد. در جدول زیر نمونه روشن با بیشترین سود سال آخر در مجموعه بازپخش‌شده گزارش می‌شود؛ '
        'این انتخاب توصیفی است، نماینده همه ترکیب‌های ممکن یا برنده پروتکل نیست.', '',
        '| حالت | سود ۱۲ماه آخر٪ | هزینه دوبرابر٪ | معاملات | افت٪ | هزینه دوبرابر دوره ضعیف‌تر٪ |',
        '|---|---:|---:|---:|---:|---:|']
    def line(label,results):
        a,b,c=(results[key] for key in ('year_c','year_c_double_cost','year_b_double_cost'))
        return f'| {label} | {a["total_profit_percent"]:.4f} | {b["total_profit_percent"]:.4f} | {a["closed_trades"]} | {a["maximum_drawdown"]:.4f} | {c["total_profit_percent"]:.4f} |'
    lines.append(line('کنترل قبلی',baseline['selection_scenarios']))
    for flag,result in comparisons.items():
        lines.append(line(flag+' روشن',result['enabled']))
        lines.append(line(flag+' خاموش؛ سایر پارامترهای همان نمونه ثابت',result['disabled']))
    lines.append(line('ورود محافظه‌کارانه؛ برتر امتیاز اصلی بین نمونه‌های روشن',conservative['selection_scenarios']))
    lines.append(line('ترکیب ثابت دو محافظ',primary))
    lines+=['',f'ترکیب ثابت شروط اصلی را پاس کرد: {assessment["eligible"]}. انتخاب اصلی بازنویسی نشد و هیچ شاخه‌ای به best یا اجرای واقعی منتقل نشده است.', '',
        'خروج محافظتی سود، پس از فعال‌شدن حتی هنگام افت سود زیر هزینه یا زیر قیمت ورود درخواست خروج می‌دهد؛ '
        'استاپ واقعی، پرشدن، هزینه و اندازه معامله همچنان با engine است. ورود دیرهنگام یا خلاف شیب نیز در کندل بسته‌شده '
        'و سپس قیمت بازشدن بعدی بررسی می‌شود. هیچ سود تضمین‌شده یا تشخیص قطعی ضرر پیش از وقوع وجود ندارد.', '',
        'بازه سود آخرین سال: ۲۰۲۵-۱۰-۰۱ تا ۲۰۲۶-۱۰-۰۱ انحصاری. دوره ضعیف‌تر: ۲۰۲۴-۱۰-۰۱ تا ۲۰۲۵-۱۰-۰۱. '
        'سال اول انتخاب با آموزش همپوشانی دارد؛ تمام تاریخچه قبلاً دیده شده و همه مقایسه‌ها پژوهشی و تطبیقی‌اند. '
        'هزینه دوبرابر شرط ورود و ترکیب معاملات را هم تغییر می‌دهد. شاخه توصیفی جایگزین پروتکل سخت‌گیرانه نیست.', '',
        '[گزارش چرخه اصلی](../REPORT_FA.md) · [کد محافظ‌ها](../../../../strategies/range_reversion/guards.py) · '
        '[چارت نمونه محافظ ورود](entry_guard/native_year_c/chart.html) · [چارت نمونه محافظ خروج](exit_guard/native_year_c/chart.html) · '
        '[پارامتر نمونه خروج](exit_guard/params.json) · [چارت ترکیب](joint/native_year_c/chart.html)', '']
    (D/'REVIEW_FA.md').write_text('\n'.join(lines),encoding='utf-8')
    s.dump(D/'completion_audit.json',dict(completed_utc=s.now(),report_sha256=s.sha(D/'REVIEW_FA.md'),
        frozen_comparison_sha256=s.sha(frozen),joint_eligible=assessment['eligible'],
        core_audit=s.audit(),main_model_reselected=False,promoted=False))
    print('ENABLED GUARD REVIEW COMPLETE',flush=True)


if __name__=='__main__':main()
