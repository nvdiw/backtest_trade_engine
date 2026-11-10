"""Read-only live observer of the finite range campaign.

It never starts, stops or modifies an optimizer. Files owned by the observer
are separate from checkpoints, frozen evidence and ordinary stage reports.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time

ROOT = Path(__file__).resolve().parents[2]
P = ROOT/'outputs/range_reversion/staged_evolution_20261024'
V = ROOT/'outputs/verification/range_staged_evolution_20261024'
PATTERN = re.compile(r'\[smart\]\s+([\d,]+)/([\d,]+).*?errors=(\d+)')


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,json.JSONDecodeError):
        return None


def tail(path):
    with path.open('rb') as stream:
        stream.seek(max(0,path.stat().st_size-16000))
        return stream.read().decode('utf-8',errors='replace')


def snapshot():
    complete = []
    for path in sorted(P.glob('stage_*/run_*/completed.json')):
        record = read_json(path)
        if record and record.get('evaluations')==5000:
            complete.append(path)
    confirmed = sum(read_json(path)['evaluations'] for path in complete)
    done_runs = {(path.parent.parent.name,path.parent.name) for path in complete}
    active = []
    stamp = datetime.now(timezone.utc)
    for path in sorted(V.glob('stage_*_run_*.log')):
        parts = re.fullmatch(r'stage_(\d+)_run_(\d+)\.log',path.name)
        if not parts:
            continue
        stage,run = map(int,parts.groups())
        if (f'stage_{stage:02d}',f'run_{run:02d}') in done_runs:
            continue
        matches = list(PATTERN.finditer(tail(path)))
        progress = int(matches[-1][1].replace(',','')) if matches else 0
        errors = int(matches[-1][3]) if matches else 0
        changed = datetime.fromtimestamp(path.stat().st_mtime,timezone.utc)
        active.append(dict(stage=stage,run=run,completed=progress,requested=5000,
            errors=errors,log_updated_utc=changed.isoformat(),
            seconds_since_log_update=round((stamp-changed).total_seconds(),1)))
    current = active[-1] if active else None
    finished = (P/'completion_audit.json').exists() and (P/'REPORT_FA.md').exists()
    failure_path = P/'pipeline_failure.json'
    failure = read_json(failure_path) if failure_path.exists() else None
    process = read_json(P/'pipeline_process.json')
    # Historical failures remain evidence. A later supervisor start makes them
    # old attempts; do not mark the resumed job failed solely by file existence.
    if failure and process and failure.get('utc','')<process.get('started_utc',''):
        failure = None
    state = ('complete' if finished else 'failure_recorded' if failure else
        'log_stale' if current and current['seconds_since_log_update']>300 else
        'optimizer_progress' if current and current['completed']<5000 else
        'reports_or_comparisons')
    return dict(observer_utc=stamp.isoformat(),state=state,completed_runs=len(complete),
        requested_runs=28,confirmed_optimizer_evaluations=confirmed,
        observed_evaluations_including_active=confirmed+(current['completed'] if current else 0),
        requested_optimizer_evaluations=140000,current=current,
        leverage=5,configured_workers=6,concurrent_optimizer_limit=1,
        note='Fresh observer time is not proof of fresh computation; inspect log_updated_utc. No process-liveness inference is made from inaccessible Windows process APIs.')


def write(state):
    descriptions = dict(complete='همهٔ دورها و گزارش نهایی تکمیل شده‌اند.',
        failure_recorded='خطای اجرای جدید ثبت شده؛ لاگ باید بررسی شود.',
        log_stale='بیش از پنج دقیقه از آخرین نوشتهٔ لاگ گذشته؛ وضعیت پردازش نیاز به بررسی دارد.',
        optimizer_progress='پیشرفت optimizer در لاگ ثبت می‌شود.',
        reports_or_comparisons='محاسبات کاندیدها پایان یافته یا اجرا بین گزارش‌ها و مقایسه‌هاست.')
    lines = ['# پیشرفت اجرای پژوهش رنج', '',
        f'زمان خواندن وضعیت UTC: {state["observer_utc"]}', '', descriptions[state['state']], '',
        f'دورهای تأییدشده: **{state["completed_runs"]} از ۲۸**؛ ارزیابی‌های دورهای تأییدشده: **{state["confirmed_optimizer_evaluations"]:,}**.', '',
        'هر دور smart/focused و ۵۰۰۰ کاندید؛ اهرم ۵، فقط یک optimizer با ۶ worker.', '']
    current = state['current']
    if current:
        lines += [f'مرحلهٔ {current["stage"]}، دور {current["run"]}: **{current["completed"]:,} از ۵۰۰۰** '
            f'({current["completed"]/50:.1f}٪)، خطاهای ثبت‌شده: {current["errors"]}.', '',
            f'آخرین نوشتهٔ لاگ UTC: {current["log_updated_utc"]}.', '']
    checkpoint = read_json(P/'checkpoint.json')
    if checkpoint and checkpoint.get('research_leader'):
        row = checkpoint['research_leader']
        lines += ['آخرین پیشروی پژوهشیِ ثبت‌شده؛ تأیید برای استفادهٔ واقعی محسوب نمی‌شود:', '',
            '| دوره | سود خالص٪ | معاملات | افت سرمایه٪ |', '|---|---:|---:|---:|']
        for name,key in (('آموزش','training'),('۲۰۲۵ انتخاب تطبیقی','validation')):
            r = row[key]
            lines.append(f'| {name} | {r["total_profit_percent"]:.4f} | {r["closed_trades"]} | {r["maximum_drawdown"]:.4f} |')
        lines += ['']
    lines += ['معیارِ به‌روزشدهٔ مراحل ۳ و ۴، مثبت بودن سهم سود تسویه‌شدهٔ معاملات رنج در آموزش و ۲۰۲۵ را نیز در اولویت قرار می‌دهد. معیار و نتایج مراحل ۱ و ۲ حفظ شده‌اند.', '',
        'تاریخ این صفحه زمان مشاهده است. برای تشخیص فعالیت محاسبات، تاریخ آخرین نوشتهٔ لاگ را بخوانید. هیچ اندیکاتور، استراتژی، حساب یا فایل نتیجه‌ای توسط این مشاهده‌گر تغییر نمی‌کند.', '']
    for path,content in ((P/'LIVE_STATUS_FA.md','\n'.join(lines)),
            (P/'live_progress.json',json.dumps(state,indent=2,ensure_ascii=False))):
        temporary = path.with_suffix(path.suffix+'.pending')
        temporary.write_text(content,encoding='utf-8')
        temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once',action='store_true')
    args = parser.parse_args()
    last_print = 0.
    while True:
        state = snapshot()
        try:
            write(state)
        except OSError as error:
            print('Observer write retry: '+str(error),flush=True)
        if args.once or time.monotonic()-last_print>=55 or state['state']=='complete':
            print(json.dumps(state,ensure_ascii=False),flush=True)
            last_print=time.monotonic()
        if args.once or state['state'] in ('complete','failure_recorded'):
            return
        time.sleep(15)


if __name__=='__main__':
    main()
