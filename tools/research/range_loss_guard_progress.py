"""Read-only observer for the four-run annual loss-guard campaign."""
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research import range_staged_progress as base

P=ROOT/'outputs/range_reversion/loss_guard_20261026'
base.P=P
base.V=ROOT/'outputs/verification/range_loss_guard_20261026'


def observe():
    s=base.snapshot();s.update(requested_runs=4,requested_optimizer_evaluations=20000)
    lines=['# پیشرفت محافظ زیان و برگشت سود','',f'UTC: {s["observer_utc"]}','',
        f'{s["completed_runs"]} از ۴ دور کامل؛ {s["confirmed_optimizer_evaluations"]:,} از ۲۰هزار ارزیابی تأییدشده.','',
        'SMART/FOCUSED؛ هر دور ۵۰۰۰ ترکیب، اهرم ۵، یک optimizer با ۶ worker.','']
    c=s['current']
    if c:lines+=[f'مرحله {c["stage"]} دور {c["run"]}: {c["completed"]}/5000؛ خطا {c["errors"]}؛ آخرین لاگ {c["log_updated_utc"]}.','']
    checkpoint=base.read_json(P/'checkpoint.json')
    if checkpoint:
        r=checkpoint['research_leader']['validation']
        lines+=[f'آخرین پیشروی پژوهشی در ۱۲ماه آخر: {r["total_profit_percent"]:.4f}٪؛ {r["closed_trades"]} معامله؛ افت {r["maximum_drawdown"]:.4f}٪.','']
    lines+=['هر سه پنجره سالانه قبلاً دیده شده و انتخاب تطبیقی‌اند. زمان مشاهده را با زمان آخرین لاگ مقایسه کنید.','']
    for path,value in ((P/'live_progress.json',json.dumps(s,indent=2)),(P/'LIVE_STATUS_FA.md','\n'.join(lines))):
        temp=path.with_suffix(path.suffix+'.pending');temp.write_text(value,encoding='utf-8');temp.replace(path)
    return s


if __name__=='__main__':
    previous=0.
    while True:
        try:
            s=observe()
        except OSError as error:
            print('Observer I/O retry: '+repr(error),flush=True)
            time.sleep(15)
            continue
        if time.monotonic()-previous>=55 or s['state'] in ('complete','failure_recorded'):
            print(json.dumps(s),flush=True);previous=time.monotonic()
        if s['state'] in ('complete','failure_recorded'):break
        time.sleep(15)
