"""One predeclared combination of primary-selected entry and exit controls.

Eight engine replay scenarios, not another optimization. Selection/admissibility
uses only the four primary paths before secondary/full replay. No main study
results or frozen quality-branch evidence are rewritten.
"""
import copy
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research import range_opportunity_control as study

P = study.P / 'hybrid_branch'


def main():
    os.environ.update(TEMP=str(ROOT / 'outputs/_tmp'), TMP=str(ROOT / 'outputs/_tmp'),
        OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    quality = study.read(study.P / 'quality_branch/selection_before_secondary.json')['leader']
    main_leader = study.read(study.P / 'stage_04/selection_before_secondary.json')['leader']
    params = dict(quality['params'])
    fields = [f'exit_{name}_weight' for name in ('drift', 'efficiency', 'stall', 'opposite', 'giveback')]
    params.update({name: main_leader['params'][name] for name in fields})
    _, params = study.identity(params)
    target = P / 'protocol_before_replays.json'
    payload = dict(frozen_utc=(study.read(target)['frozen_utc'] if target.exists() else study.now()),
        rule='Merge only five exit vote weights selected by main primary selection '
        'into the entry-quality configuration selected in its frozen primary branch. '
        'No other fields vary; no search or post-secondary reselection.',
        params=params, entry_parent_key=quality['key'], exit_parent_key=main_leader['key'],
        copied_fields=fields, financial_source_sha256=study.previous.sources(),
        source_sha256=study.sha(Path(__file__)), promoted=False)
    if target.exists():
        assert study.read(target) == payload
    else:
        study.dump(target, payload)
    baseline = {name: study.read(study.P / 'control' / (name + '.json')) for name in study.ALL}
    floors = copy.deepcopy({name: baseline[name] for name in study.SELECT})
    for row in floors.values():
        row['closed_trades'] = math.ceil(.95 * row['closed_trades'])
    scenarios = {name: study.scenario(params, name, P / 'leader' / (name + '.json')) for name in study.SELECT}
    assessment = study.assess(scenarios, floors)
    decision = dict(assessment=assessment, eligible=assessment['eligible'],
        rank_improved_over_entry_parent=assessment['rank'] > quality['assessment']['rank'],
        secondary_used_in_decision=False, promoted=False)
    frozen = P / 'primary_decision_before_secondary.json'
    if frozen.exists():
        assert study.read(frozen) == decision
    else:
        study.dump(frozen, decision)
    for name in study.ALL:
        if name not in scenarios:
            scenarios[name] = study.scenario(params, name, P / 'leader' / (name + '.json'))
    study.dump(P / 'research_params.json', params)
    native = study.previous.prior.native_delivery(params, scenarios, P)
    parity = study.previous.prior.scalar_parity(params, P)
    nonregression = all(scenarios[name]['total_profit_percent'] >= baseline[name]['total_profit_percent']
        and scenarios[name]['maximum_drawdown'] >= baseline[name]['maximum_drawdown'] for name in study.ALL)
    all_range_positive = all(r['regime_groups'].get('range', {}).get('net_pnl', 0) > 0 for r in scenarios.values())
    no_liquidations = all(not r.get('liquidations', 0) for r in scenarios.values())
    activity = scenarios['train']['closed_trades'] >= 600 and scenarios['validation']['closed_trades'] >= 100
    economic = all(scenarios[name].get('economic_qualified', False) for name in study.WINDOWS)
    result = dict(params=params, primary_decision=decision, scenarios=scenarios,
        all_paths_profit_drawdown_nonregression=nonregression, all_paths_range_positive=all_range_positive,
        zero_liquidations=no_liquidations, activity_qualified=activity, economic_qualified=economic,
        native_delivery=native, real_scalar_vector_parity=parity, core_audit=study.audit(), promoted=False)
    study.dump(P / 'evaluation.json', result)
    lines = ['# ترکیب فیلتر ورود و وزن‌های خروج', '',
        'این مقایسه یک پیکربندی ثابت است؛ جزو ۴۰هزار ترکیب optimizer نیست. قبل از بازپخش، '
        'فقط وزن‌های خروج منتخب معیار اصلی با فیلتر ورود منتخب شاخه کیفیت ترکیب شدند. '
        'شروط شاخه کیفیت با اجازه حداکثر ۵٪ کاهش تعداد معاملات حفظ شدند؛ تصمیم اصلی قبل از ۲۰۲۶/کل ثبت شد.', '',
        f'پاس شدن شروط اصلی شاخه کیفیت: {assessment["eligible"]}. '
        f'بهبود امتیاز اصلی نسبت به والد ورود: {decision["rank_improved_over_entry_parent"]}.', '',
        '| دوره | سود کنترل٪ | سود ترکیب٪ | معاملات کنترل/ترکیب | افت کنترل٪ | افت ترکیب٪ |',
        '|---|---:|---:|---:|---:|---:|']
    for name in study.ALL:
        old, new = baseline[name], scenarios[name]
        lines.append(f'| {name} | {old["total_profit_percent"]:.4f} | {new["total_profit_percent"]:.4f} | '
            f'{old["closed_trades"]}/{new["closed_trades"]} | {old["maximum_drawdown"]:.4f} | {new["maximum_drawdown"]:.4f} |')
    lines += ['', f'عدم کاهش سود و عدم افزایش افت در هر ۸ سناریو: {nonregression}. '
        f'سود رنج همه سناریوها مثبت: {all_range_positive}؛ لیکویید صفر: {no_liquidations}. '
        f'شرط ۶۰۰/۱۰۰ معامله: {activity}؛ اهداف سود دوره‌ای: {economic}.', '',
        'بازده کل برای ۲۰۱۸ تا پایان سپتامبر ۲۰۲۶ است و سالانه نیست. همه تاریخچه قبلاً دیده شده؛ '
        '۲۰۲۵ انتخاب تطبیقی و ۲۰۲۶ مقایسه تاریخی است. اهرم ۵ و تمام حدود مالی ثابت‌اند. '
        'اندیکاتور، engine و منطق مالی سورس عوض نشدند. نتیجه شاخه اصلی و کیفیت بازنویسی نشد. '
        'به best منتقل نشده و اجرای واقعی ندارد.', '',
        '[پارامتر ترکیب](research_params.json) · [چارت](leader/native_full/chart.html) · '
        '[XLSX](leader/native_full/run_report.xlsx) · [چرخه اصلی](../REPORT_FA.md)', '']
    (P / 'REPORT_FA.md').write_text('\n'.join(lines), encoding='utf-8')
    study.dump(P / 'completion_audit.json', dict(completed_utc=study.now(),
        report_sha256=study.sha(P / 'REPORT_FA.md'), core_audit=study.audit(),
        primary_eligible=assessment['eligible'], primary_rank_improved=decision['rank_improved_over_entry_parent'],
        all_paths_profit_drawdown_nonregression=nonregression, promoted=False))
    print('HYBRID COMPARISON COMPLETE', flush=True)


if __name__ == '__main__':
    main()
