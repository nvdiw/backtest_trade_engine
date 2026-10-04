"""Matched read-only reporting benchmark; frozen baseline, no backtests."""
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / 'outputs/phase11_1'

def main():
    arm, workload = sys.argv[1:3]
    if arm == 'before':
        for name in ('live_progress', 'analytics_dashboard', 'optimization_analytics'):
            spec = importlib.util.spec_from_file_location(name, OUT / (name+'.py'))
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
    from optimization_analytics import build_report
    from live_progress import LiveProgress
    source = ROOT / ('outputs/phase11/probe_verified/campaign' if workload == 'generic'
                     else 'outputs/phase10c/'+workload)
    protected = [p for p in source.rglob('*') if p.is_file() and 'analytics' not in str(p.relative_to(source))]
    hashes = lambda: {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
    before = hashes()
    began = time.perf_counter()
    with (OUT / f'{arm}_{workload}.log').open('w', encoding='utf-8') as log, contextlib.redirect_stdout(log):
        output = build_report(source, progress=LiveProgress())
    result = dict(seconds=time.perf_counter()-began, output=str(output),
                  source_unchanged=before == hashes(),
                  timings=json.loads((output/'report_performance.json').read_text()),
                  xlsx=json.loads((output/'xlsx_performance.json').read_text()))
    verification_only = len(sys.argv)>3 and sys.argv[3]=='verify'
    result['scope'] = 'final verification under regression load' if verification_only else 'report benchmark'
    record=OUT/f'{arm}_{workload}.json'
    history=OUT/f'{arm}_{workload}_repetitions.json'
    records=json.loads(history.read_text()) if history.exists() else ([json.loads(record.read_text())] if record.exists() else [])
    if not verification_only: records.append(result)
    history.write_text(json.dumps(records,indent=2),encoding='utf-8')
    record.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(arm, workload, result['seconds'], flush=True)

if __name__ == '__main__': main()
