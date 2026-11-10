"""Separate, prospectively frozen quality/count tradeoff; never reselect main study.

Freeze before any secondary/full replay of this selected configuration. All
original safeguards remain, except a disclosed maximum five-percent reduction
in primary trade counts. The original 600/100 adoption target is unchanged.
"""
import argparse
import copy
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research import range_opportunity_control as study

P = study.P / 'quality_branch'


def freeze():
    target = P / 'selection_before_secondary.json'
    if target.exists():
        return study.read(target)
    baseline = {name: study.read(study.P / 'control' / (name + '.json')) for name in study.SELECT}
    floors = copy.deepcopy(baseline)
    for row in floors.values():
        row['closed_trades'] = math.ceil(.95 * row['closed_trades'])
    rows, evidence = [], {}
    for file in sorted((study.P / 'candidates').glob('*/selection.json')):
        row = study.read(file)
        assessed = study.assess(row['selection_scenarios'], floors)
        evidence[row['key']] = study.sha(file)
        if assessed['eligible']:
            rows.append(dict(**{k: row[k] for k in ('key', 'params', 'training', 'validation')},
                             assessment=assessed))
    control_key = study.identity(study.read(study.P / 'starting_params.json'))[0]
    # A control wins exact score ties; otherwise the input order is stable.
    leader = max(rows, key=lambda r: (r['assessment']['rank'], r['key'] == control_key))
    payload = dict(frozen_utc=study.now(), rule='Separate quality tradeoff: all original '
        'return, range, weakest-year, DD and liquidation guards retained. Minimum '
        'trade counts ceil(95% of original baseline) in each of four primary paths. '
        'Ranking and activity penalty unchanged. Choose only from primary candidates '
        'already replayed when this branch freezes; later main-stage candidates are '
        'not silently added. Original main study and 600/100 adoption gate unchanged.',
        completed_main_runs_at_freeze=len(list(study.P.glob('stage_*/run_*/completed.json'))),
        eligible=len(rows), candidate_evidence=evidence, leader=leader,
        count_floors={name: row['closed_trades'] for name, row in floors.items()},
        secondary_used_in_selection=False, main_leader_reselected=False, promoted=False,
        financial_source_sha256=study.previous.sources(),
        helper_sha256=study.sha(Path(__file__)))
    study.dump(target, payload)
    return payload


def evaluate():
    assert (study.P / 'completion_audit.json').exists(), 'Wait for main optimizer pipeline'
    frozen = freeze()
    assert frozen['helper_sha256'] == study.sha(Path(__file__))
    assert frozen['financial_source_sha256'] == study.previous.sources()
    leader = frozen['leader']
    params = leader['params']
    study.dump(P / 'research_params.json', params)
    scenarios = {name: study.scenario(params, name, P / 'leader' / (name + '.json')) for name in study.ALL}
    baseline = {name: study.read(study.P / 'control' / (name + '.json')) for name in study.ALL}
    native = study.previous.prior.native_delivery(params, scenarios, P)
    parity = study.previous.prior.scalar_parity(params, P)
    comparisons = {name: dict(
        profit_not_worse=scenarios[name]['total_profit_percent'] >= baseline[name]['total_profit_percent'],
        drawdown_not_worse=scenarios[name]['maximum_drawdown'] >= baseline[name]['maximum_drawdown'],
        return_difference=scenarios[name]['total_profit_percent'] - baseline[name]['total_profit_percent'],
        trade_difference=scenarios[name]['closed_trades'] - baseline[name]['closed_trades']) for name in study.ALL}
    activity = scenarios['train']['closed_trades'] >= 600 and scenarios['validation']['closed_trades'] >= 100
    quality = all(c['profit_not_worse'] and c['drawdown_not_worse'] for c in comparisons.values())
    lines = ['# شاخه جدا: کیفیت در برابر تعداد معاملات', '',
        'این شاخه جایگزین نتایج چرخه اصلی نیست. نامزد قبل از بازپخش ۲۰۲۶ و کل تاریخچه ثابت شد. '
        'تنها تفاوت معیار، اجازه حداکثر ۵٪ کاهش تعداد معاملات در چهار مسیر آموزش/۲۰۲۵ عادی/هزینه دوبرابر است؛ '
        'سایر شروط و امتیاز فعالیت حفظ شدند. شرط نهایی ۶۰۰/۱۰۰ معامله عوض نشده است.', '',
        '| دوره | سود کنترل٪ | سود نامزد٪ | معاملات کنترل/نامزد | افت کنترل٪ | افت نامزد٪ |',
        '|---|---:|---:|---:|---:|---:|']
    for name in study.ALL:
        old, new = baseline[name], scenarios[name]
        lines.append(f'| {name} | {old["total_profit_percent"]:.4f} | {new["total_profit_percent"]:.4f} | '
            f'{old["closed_trades"]}/{new["closed_trades"]} | {old["maximum_drawdown"]:.4f} | {new["maximum_drawdown"]:.4f} |')
    lines += ['', f'عدم کاهش سود و عدم افزایش افت در همه ۸ سناریو: {quality}. '
        f'پاس شدن شرط تعداد معامله ۶۰۰/۱۰۰: {activity}.', '',
        'افزایش تعداد معاملات حاصل نشده است. بازده کل مربوط به ۲۰۱۸ تا پایان سپتامبر ۲۰۲۶ است، نه سود سالانه. '
        'کل تاریخچه قبلاً دیده شده و این مقایسه آزمون مستقل تازه نیست. هزینه دوبرابر ترکیب معاملات را نیز تغییر می‌دهد. '
        'اهرم ۵ و ریسک، مواجهه و allocation ثابت ماندند. engine، indicators.py و منطق مالی استراتژی تغییر نکردند. '
        'تطابق واقعی اسکالر/برداری، خروجی عادی/optimizer و فایل‌های CSV/XLSX/چارت با مسیر عمومی engine بررسی شد. '
        'انتقال به best یا اجرای واقعی انجام نشده است.', '',
        '[پارامتر نامزد](research_params.json) · [چارت](leader/native_full/chart.html) · '
        '[گزارش XLSX](leader/native_full/run_report.xlsx) · [چرخه اصلی](../REPORT_FA.md)', '']
    (P / 'REPORT_FA.md').write_text('\n'.join(lines), encoding='utf-8')
    study.dump(P / 'evaluation.json', dict(leader=leader, scenarios=scenarios, comparisons=comparisons,
        quality_nonregression_all_paths=quality, activity_qualified=activity,
        native_delivery=native, real_scalar_vector_parity=parity, core_audit=study.audit(),
        main_leader_reselected=False, promoted=False))
    study.dump(P / 'completion_audit.json', dict(completed_utc=study.now(), quality_nonregression_all_paths=quality,
        activity_qualified=activity, report_sha256=study.sha(P / 'REPORT_FA.md'),
        frozen_selection_sha256=study.sha(P / 'selection_before_secondary.json'), core_audit=study.audit(), promoted=False))
    print('QUALITY BRANCH COMPLETE', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--freeze', action='store_true')
    args = parser.parse_args()
    os.environ.update(TEMP=str(ROOT / 'outputs/_tmp'), TMP=str(ROOT / 'outputs/_tmp'),
                      OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    if args.freeze:
        result = freeze()
        print(dict(key=result['leader']['key'], eligible=result['eligible'], floors=result['count_floors']))
    else:
        evaluate()


if __name__ == '__main__':
    main()
