"""Read-only observer; never imports strategy code or launches optimizers."""
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research import range_staged_progress as base

P=ROOT/'outputs/range_reversion/weighted_control_20261025'
base.P=P
base.V=ROOT/'outputs/verification/range_weighted_control_20261025'


def observe():
    state=base.snapshot()
    state.update(requested_runs=8,requested_optimizer_evaluations=40000)
    lines=['# پیشرفت مدیریت و امتیازدهی رنج','',f'UTC: {state["observer_utc"]}','',
        f'وضعیت: {state["state"]}؛ دورهای کامل {state["completed_runs"]} از ۸؛ '
        f'ارزیابی‌های تأییدشده {state["confirmed_optimizer_evaluations"]:,} از ۴۰٬۰۰۰.','',
        'هر دور ۵۰۰۰ SMART/FOCUSED؛ اهرم ۵، فقط یک optimizer و ۶ worker.','']
    current=state['current']
    if current:
        lines += [f'مرحله {current["stage"]}، دور {current["run"]}: {current["completed"]}/5000؛ '
            f'خطا {current["errors"]}؛ آخرین نوشتهٔ لاگ {current["log_updated_utc"]}.','']
    checkpoint=base.read_json(P/'checkpoint.json')
    if checkpoint:
        row=checkpoint['research_leader']
        lines += ['پیشروی پژوهشی؛ تأیید استفادهٔ واقعی نیست.','',
            '| دوره | سود خالص٪ | معاملات | افت٪ |','|---|---:|---:|---:|']
        for name,key in (('آموزش','training'),('۲۰۲۵ تطبیقی','validation')):
            r=row[key]
            lines.append(f'| {name} | {r["total_profit_percent"]:.4f} | {r["closed_trades"]} | {r["maximum_drawdown"]:.4f} |')
    lines += ['','انتخاب شامل هزینهٔ عادی و دوبرابر و سهم سود رنج در آموزش و ۲۰۲۵ است. تاریخچه قبلاً دیده شده است.','']
    for path,content in ((P/'live_progress.json',json.dumps(state,indent=2)),
                         (P/'LIVE_STATUS_FA.md','\n'.join(lines))):
        pending=path.with_suffix(path.suffix+'.pending')
        pending.write_text(content,encoding='utf-8');pending.replace(path)
    return state


if __name__=='__main__':
    previous=0.
    while True:
        state=observe()
        if time.monotonic()-previous>=55 or state['state'] in ('complete','failure_recorded'):
            print(json.dumps(state),flush=True);previous=time.monotonic()
        if state['state'] in ('complete','failure_recorded'):break
        time.sleep(15)
