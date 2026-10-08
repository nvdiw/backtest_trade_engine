"""Sequential matched repeats. Completed measurements are never rerun."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]


def run(strategy,count,workers,variant,name,resume=False):
    target=ROOT/'outputs/phase10b'/name/('resume_metrics.json' if resume else 'metrics.json')
    if target.exists():
        print('REUSE',name,flush=True)
        return
    command=[sys.executable,str(ROOT/'tools/history/benchmark_phase10b.pyw'),'--strategy',strategy,
             '--count',str(count),'--workers',str(workers),'--variant',variant,'--run-id',name]
    if resume: command+=['--resume']
    subprocess.run(command,cwd=ROOT,check=True)


def main():
    p=argparse.ArgumentParser();p.add_argument('--scaling',action='store_true');p.add_argument('--finish-all',action='store_true')
    p.add_argument('--final-checks',action='store_true');p.add_argument('--clean-scaling',action='store_true');a=p.parse_args()
    if a.clean_scaling:
        for workers,repeat in ((2,4),(4,3)):
            run('ma',128,workers,'optimized',f'scaling_ma_w{workers}_{repeat}')
        return
    if a.final_checks:
        run('ma',8,1,'baseline','baseline_ma_small_5')
        run('ma',8,1,'baseline','baseline_ma_small_5',resume=True)
        for variant in ('baseline','optimized'):
            run('pulse',128,1,variant,f'{variant}_pulse_representative_4')
        run('ma',128,2,'optimized','scaling_ma_w2_3')
        if not (ROOT/'outputs/phase10b/diagnostic_ma_small/metrics.json').exists():
            subprocess.run([sys.executable,str(ROOT/'tools/history/benchmark_phase10b.pyw'),'--count','8',
                            '--variant','optimized','--run-id','diagnostic_ma_small','--diagnostics'],cwd=ROOT,check=True)
        return
    if a.scaling:
        # One-worker reference is the existing two full interleaved runs.
        for workers in (2,4,8):
            for repeat in ((1,2,3) if workers==2 else (1,2)):
                run('ma',128,workers,'optimized',f'scaling_ma_w{workers}_{repeat}')
        return
    for strategy,count,label,repetitions in [('ma',8,'small',3),('ma',32,'medium',3),
                                            ('ma',128,'representative_plain',2),('pulse',128,'representative',3)]:
        for index in range(1,repetitions+1):
            # Interleave AB / BA, avoiding a single favorable cache/order.
            for variant in (('baseline','optimized') if index%2 else ('optimized','baseline')):
                run(strategy,count,1,variant,f'{variant}_{strategy}_{label}_{index}')
    # Initial small/medium pilots overlapped the baseline suite; replace those
    # pilot timings in the final uncontended (by our tests) median calculation.
    for count,label in ((8,'small'),(32,'medium')):
        run('ma',count,1,'baseline',f'baseline_ma_{label}_{5 if count==8 else 4}')
    run('ma',8,1,'baseline','baseline_ma_small_5',resume=True)
    if a.finish_all:
        subprocess.run([sys.executable,__file__,'--scaling'],cwd=ROOT,check=True)
        subprocess.run([sys.executable,str(ROOT/'tools/history/probe_phase10b_workers.pyw')],cwd=ROOT,check=True)
        with (ROOT/'outputs/phase10b/final_tests.log').open('w',encoding='utf-8') as log:
            subprocess.run([sys.executable,str(ROOT/'tools/history/verify_phase10.pyw')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)


if __name__=='__main__':main()
