"""Opt-in independent native workloads; median ratios, never absolute CI timing."""
import argparse
import cProfile
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import platform
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))

from optimizer_temporal import digest
from tools.benchmark_runtime import evaluate, reference_atr_ma, _throughput_worker_init, _native_task

REGRESSION_RATIO=1.40


def compare_baseline(current,baseline):
    if current['identity']!=baseline['identity']:
        raise ValueError('Incompatible workload/hardware baseline; record a new local baseline')
    if current['results']!=baseline['results']:
        raise ValueError('Result parity regression')
    checks={}
    for key,samples in current['timings'].items():
        old=baseline['timings'][key]
        if len(samples)<5 or len(old)<5 or any(v<=0 for v in [*samples,*old]):
            raise ValueError('At least five positive timing samples are required')
        ratio=statistics.median(samples)/statistics.median(old)
        checks[key]=dict(ratio=ratio,limit=REGRESSION_RATIO,passed=ratio<=REGRESSION_RATIO)
    return checks


def benchmark(data,count=8):
    import optimize
    import ma_strategy
    import pulse_strategy
    import psutil
    import numpy as np
    from indicators import Indicator
    from runtime_settings import configure_runtime
    from strategy_adapter import resolve_strategy
    from optimizer_candidates import SmartCandidateGenerator
    from evaluation_termination import set_policy,reset_policy
    runtime=optimize.build_parser().parse_args(['--data-file',str(data),'--timeframe','15m','--workers','2'])
    configure_runtime(runtime,['--workers','2'])
    token=set_policy()
    report=dict(identity=dict(data_sha256=hashlib.sha256(Path(data).read_bytes()).hexdigest(),
        start='2026-01-15',end='2026-04-15',timeframe='15m',seed=88123,count=count,
        machine=dict(system=platform.system(),processor=platform.processor(),cpus=os.cpu_count(),
                     python=platform.python_version()),workloads={}),timings={},results={},memory={})
    try:
        # Independent seed, window and period, with interleaved local reference.
        atr=[None]*17+list(np.random.default_rng(88723).uniform(.1,400,22000))
        timings={'atr_reference':[],'atr_optimized':[]}
        for repeat in range(10):
            outputs={}
            for name,fn in [('atr_reference',reference_atr_ma),('atr_optimized',Indicator.get_ATR_MA)][::1 if repeat%2==0 else -1]:
                began=time.perf_counter();outputs[name]=fn(None,atr,28)
                timings[name].append(time.perf_counter()-began)
            assert outputs['atr_reference']==outputs['atr_optimized']
        report['timings'].update(timings)
        report['atr_local_reference_ratio']=statistics.median(timings['atr_optimized'])/statistics.median(timings['atr_reference'])
        report['atr_local_reference_limit']=.80
        for name,profile in [('ma','full'),('pulse','quality')]:
            adapter=resolve_strategy(name); grid=adapter.discovered_profiles('15m')[profile]
            generator=SmartCandidateGenerator(grid,seed=88123,strategy_adapter=adapter)
            params=generator.generate(count)
            warmup=adapter.maximum_optimizer_warmup(grid,{})
            report['identity']['workloads'][name]=dict(profile=profile,grid=digest(grid),params=digest(params),warmup=warmup)
            start,end=report['identity']['start'],report['identity']['end']
            evaluate(adapter,params[0],data,'15m',start,end,fixed_warmup=warmup)
            expected=None
            for repeat in range(5):
                for cache in ma_strategy._INDICATOR_CACHE.values(): cache.clear()
                pulse_strategy._FEATURE_CACHE.clear()
                for phase in ('cold','warm'):
                    prep=loops=0.;hashes=[]
                    for p in params:
                        began=time.perf_counter()
                        result,runner,loop=evaluate(adapter,p,data,'15m',start,end,fixed_warmup=warmup)
                        elapsed=time.perf_counter()-began
                        prep+=elapsed-loop;loops+=loop;hashes.append(digest(result))
                    if expected is None: expected=hashes
                    assert hashes==expected,(name,phase)
                    report['timings'].setdefault(f'{name}_{phase}_preparation',[]).append(prep)
                    report['timings'].setdefault(f'{name}_{phase}_full',[]).append(prep+loops)
            report['results'][name]=expected
            report['memory'][name+'_driver']=psutil.Process().memory_info()._asdict()
            times=[]
            with multiprocessing.get_context('spawn').Pool(2,initializer=_throughput_worker_init,
                    initargs=(start,end,adapter.identifier,warmup,False)) as pool:
                for _ in range(6):
                    began=time.perf_counter()
                    rows=pool.map(_native_task,list(enumerate(params)),chunksize=1)
                    elapsed=time.perf_counter()-began
                    assert all(row[4] is None for _,row in rows)
                    assert [digest(row[2]) for _,row in rows]==expected
                    times.append(elapsed)
                report['memory'][name+'_workers']={str(p.pid):psutil.Process(p.pid).memory_info()._asdict() for p in pool._pool}
            report['timings'][name+'_optimizer_batch_wall']=times[1:] # Exclude startup/warmup batch.
            print(name,'independent workload passed',flush=True)
        report['medians']={key:statistics.median(values) for key,values in report['timings'].items()}
        return report
    finally:
        reset_policy(token)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',default='data_candle/btc_15m_data_2018_to_2026.csv')
    parser.add_argument('--count',type=int,default=8)
    parser.add_argument('--output',required=True)
    parser.add_argument('--baseline')
    args=parser.parse_args()
    report=benchmark(args.data,args.count)
    if args.baseline: report['checks']=compare_baseline(report,json.loads(Path(args.baseline).read_text()))
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,indent=2),encoding='utf-8')
    if report['atr_local_reference_ratio']>.80 or any(not c['passed'] for c in report.get('checks',{}).values()):
        raise SystemExit('Material performance regression; repeat on a quiet matching host before diagnosis')


if __name__=='__main__': main()
