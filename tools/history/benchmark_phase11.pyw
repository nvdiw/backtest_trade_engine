"""Bounded isolated real MA/Pulse parity and reporting measurements."""
import contextlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

def main():
    arm, strategy = sys.argv[1:3]
    source = importlib.machinery.SourceFileLoader('phase11_benchmark', str(ROOT/'tools/history/benchmark_phase10b.pyw'))
    spec = importlib.util.spec_from_loader(source.name, source)
    fixture = importlib.util.module_from_spec(spec)
    source.exec_module(fixture)
    import optimize
    from optimization_analytics import build_report
    target = ROOT/'outputs/phase11'/f'{arm}_{strategy}'
    target.mkdir(parents=True, exist_ok=False)
    argv = ['--auto','--strategy',strategy,'--profile','full' if strategy=='ma' else 'quality',
        '--auto-cycles','1','--auto-tests','8','--workers','1','--seed','42',
        '--date-policy','fixed','--auto-discovery-start','2025-12-01',
        '--auto-validation-start','2025-09-01','--auto-stress-start','2025-06-01',
        '--auto-stress-end','2025-09-01','--auto-end','2026-09-01',
        '--auto-validation-top','4','--auto-stress-top','2','--auto-final-top','2',
        '--auto-walk-forward-top','2','--data-file',str(ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'),
        '--timeframe','15m','--output-dir',str(target),'--log-every','10',
        '--profile-optimize',str(target/'optimizer_performance.json'),
        '--runtime-events',str(target/'events.jsonl')]
    start = time.perf_counter()
    with (target/'console.txt').open('w',encoding='utf-8') as log, contextlib.redirect_stdout(log):
        optimize.main(argv)
    wall = time.perf_counter()-start
    report_times=[]
    archived = ROOT/'outputs/phase10e'/f'phase11_{arm}_{strategy}_report'
    archived.mkdir(exist_ok=False)
    # Only copied sources; user campaigns and frozen Phase 9 artifacts untouched.
    original = ROOT/'outputs/phase10c'/strategy
    shutil.copytree(original/'cycles', archived/'cycles')
    for name in ('auto_state.json','campaign_config.json','hall_of_fame.json'):
        if (original/name).is_file(): shutil.copy2(original/name,archived/name)
    for index in range(3):
        began=time.perf_counter(); build_report(archived,excel=True)
        report_times.append(time.perf_counter()-began)
    (target/'measurement.json').write_text(json.dumps(dict(arm=arm,strategy=strategy,
        optimize_seconds=wall,hashes=fixture.hashes(target),report_seconds=report_times),indent=2))
    print(arm,strategy,wall,report_times,flush=True)

if __name__=='__main__': main()
