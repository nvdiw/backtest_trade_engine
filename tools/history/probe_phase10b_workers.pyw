"""Windows-spawn IPC, batching, warm-cache and native CPU-profile measurements."""
import argparse
import cProfile
import json
import multiprocessing
import os
from pathlib import Path
import pickle
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))


def init(strategy,warmup):
    import optimize
    from evaluation_termination import set_policy
    set_policy()
    optimize._init_worker('2025-12-01','2026-09-01',{},True,True,strategy,False,warmup,None)


def ready(_): return os.getpid()


def task(value):
    import optimize
    cpu=time.process_time()
    row=optimize._evaluate_task(value)
    return os.getpid(),row,time.process_time()-cpu


def native_parity():
    """Compare ordered decisions and the entire ledger, not just summary metrics."""
    from dataclasses import fields,is_dataclass
    import hashlib
    import importlib.machinery,importlib.util
    import optimize,indicators,ma_strategy,pulse_strategy
    from strategy_adapter import resolve_strategy
    from runtime_settings import configure_runtime,_clear_market_caches
    from strategy_output import dumps
    output=ROOT/'outputs/phase10b/native_parity.json'
    if output.exists():print('REUSE native parity (zero evaluations)');return
    argv=['--workers','1','--data-file',str(ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'),'--timeframe','15m']
    configure_runtime(optimize.build_parser().parse_args(argv),argv)
    source=importlib.machinery.SourceFileLoader('original_native_indicators',str(ROOT/'outputs/phase10b/baseline_indicators.pyw'))
    spec=importlib.util.spec_from_loader(source.name,source);reference=importlib.util.module_from_spec(spec);source.exec_module(reference)
    original={k:getattr(indicators.Indicator,k) for k in ('get_EMA','get_ATR','get_RSI')}
    def serial(value):
        if is_dataclass(value):return {f.name:serial(getattr(value,f.name)) for f in fields(value)}
        if isinstance(value,(tuple,list)):return [serial(v) for v in value]
        return value
    report={}
    try:
        for name in ('ma','pulse'):
            adapter=resolve_strategy(name)
            pool=optimize._read_candidate_plan(ROOT/f'outputs/p6b_complete/{name}/baseline/cycles/cycle_000001/discovery_pool_candidates.json')
            warmup=max(adapter.warmup_candles(c['params']) for c in pool)
            hashes={}
            for variant in ('baseline','optimized'):
                for key,function in original.items():setattr(indicators.Indicator,key,getattr(reference.Indicator,key) if variant=='baseline' else function)
                _clear_market_caches()
                for cache in ma_strategy._INDICATOR_CACHE.values():cache.clear()
                pulse_strategy._FEATURE_CACHE.clear()
                hashes[variant]=[]
                for candidate in pool[:4]:
                    config=adapter.build_config({**candidate['params'],'optimize':True})
                    job=adapter.module.prepare_backtest(config,start='2025-12-01',end='2026-09-01',
                        data_file=argv[3],timeframe='15m',optimize=True,write_excel=False,indicator_warmup_candles=warmup)
                    job.runner.trace=[]
                    result=job.run(adapter.create(config))
                    payload=dict(result=result,ledger=serial(job.runner.engine.account),
                                 ordered_decisions=serial(job.runner.trace),positions=serial(job.runner.engine.positions))
                    hashes[variant].append(hashlib.sha256(dumps(payload).encode()).hexdigest())
            assert hashes['baseline']==hashes['optimized'],(name,'ledger/ordered decision mismatch')
            report[name]=dict(hashes=hashes,evaluations=8,exact_ledger_and_ordered_decision_parity=True)
    finally:
        for key,function in original.items():setattr(indicators.Indicator,key,function)
    output.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('16 native ledger/decision parity evaluations passed')


def main():
    import optimize
    import psutil
    from strategy_adapter import resolve_strategy
    from runtime_settings import configure_runtime,_clear_market_caches
    from optimizer_temporal import digest
    from tools.benchmark_runtime import evaluate,hotspots
    p=argparse.ArgumentParser();p.add_argument('--output',default='outputs/phase10b/worker_probe.json');p.add_argument('--parity',action='store_true');a=p.parse_args()
    if a.parity:
        native_parity();return
    output=Path(a.output)
    if output.exists(): print('REUSE worker probe (zero evaluations)');return
    argv=['--workers','2','--data-file',str(ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'),'--timeframe','15m']
    configure_runtime(optimize.build_parser().parse_args(argv),argv)
    report={}
    for name in ('ma','pulse'):
        adapter=resolve_strategy(name)
        pool=optimize._read_candidate_plan(ROOT/f'outputs/p6b_complete/{name}/baseline/cycles/cycle_000001/discovery_pool_candidates.json')
        warmup=max(adapter.warmup_candles(c['params']) for c in pool)
        tasks=[(c['candidate_id'],c['params']) for c in pool[:16]]
        trials=[];oracle=None
        for repeat in range(3):
            for chunk in ((1,4,8) if repeat%2==0 else (8,4,1)):
                began=time.perf_counter()
                with multiprocessing.get_context('spawn').Pool(2,initializer=init,initargs=(adapter.identifier,warmup)) as workers:
                    pids=workers.map(ready,range(4),chunksize=1)
                    startup=time.perf_counter()-began
                    passes=[]
                    for phase in ('cold_features','warm_features'):
                        clock=time.perf_counter()
                        values=workers.map(task,tasks,chunksize=chunk)
                        wall=time.perf_counter()-clock
                        for _,row,_ in values: assert row[4] is None,row[4]
                        hashes=[digest(row[2]) for _,row,_ in values]
                        if oracle is None:oracle=hashes
                        assert hashes==oracle,(name,chunk,'result mismatch')
                        passes.append(dict(phase=phase,wall_seconds=wall,worker_service_seconds=sum(row[3] for _,row,_ in values),
                            worker_cpu_seconds=sum(cpu for _,_,cpu in values),evaluations_per_second=len(values)/wall,
                            worker_pids=sorted({pid for pid,_,_ in values}),result_pickle_bytes=[len(pickle.dumps(row)) for _,row,_ in values],
                            memory_mb={str(w.pid):psutil.Process(w.pid).memory_info().rss/2**20 for w in workers._pool}))
                    trials.append(dict(repetition=repeat,chunksize=chunk,first_worker_ready_seconds=startup,passes=passes))
        # Repeated passes characterize cache reuse/retention, not duplicate production work.
        profiles={}
        import indicators
        import importlib.machinery,importlib.util
        source=importlib.machinery.SourceFileLoader('frozen_indicator_probe',str(ROOT/'outputs/phase10b/baseline_indicators.pyw'))
        spec=importlib.util.spec_from_loader(source.name,source);reference=importlib.util.module_from_spec(spec);source.exec_module(reference)
        originals={k:getattr(indicators.Indicator,k) for k in ('get_EMA','get_ATR','get_RSI')}
        for variant in ('baseline','optimized'):
            for k,v in originals.items():setattr(indicators.Indicator,k,getattr(reference.Indicator,k) if variant=='baseline' else v)
            _clear_market_caches()
            import ma_strategy,pulse_strategy
            for cache in ma_strategy._INDICATOR_CACHE.values():cache.clear()
            pulse_strategy._FEATURE_CACHE.clear()
            profiler=cProfile.Profile(timer=time.process_time);profiler.enable()
            for candidate in pool[:8]:
                evaluate(adapter,candidate['params'],str(ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'),'15m',
                         '2025-12-01','2026-09-01',fixed_warmup=warmup)
            profiler.disable();profiles[variant]=hotspots(profiler,8)
        for k,v in originals.items():setattr(indicators.Indicator,k,v)
        report[name]=dict(evaluations=16*2*9+16,trials=trials,profiles=profiles,
                          profile_timer='process CPU time; separate profile excluded from benchmark timings',
                          task_pickle_bytes=[len(pickle.dumps(t)) for t in tasks],
                          exact_result_parity=True,execution_errors=0,task_retries=0)
        output.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(name,'worker probe complete',flush=True)


if __name__=='__main__':main()
