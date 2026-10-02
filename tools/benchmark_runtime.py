"""Matched native evaluations and cProfile; no optimizer policy/default changes."""
import argparse
import cProfile
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import pickle
import multiprocessing
import os
import pstats
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from evaluation_termination import EvaluationTerminationPolicy, hard_rejected, set_policy, reset_policy
from strategy_adapter import resolve_strategy
from optimizer_temporal import digest


def evaluate(adapter, params, data, timeframe, start, end, policy=None, fixed_warmup=None):
    config = adapter.build_config({**params,'optimize':True})
    job = adapter.module.prepare_backtest(config, start=start,end=end,data_file=data,
        timeframe=timeframe,optimize=True,write_excel=False,indicator_warmup_candles=fixed_warmup)
    job.runner.termination_policy = policy
    began = time.perf_counter()
    result = job.run(adapter.create(config))
    return result,job.runner,time.perf_counter()-began


def percentile(values,p):
    values=sorted(values)
    return values[min(len(values)-1,int((len(values)-1)*p))] if values else None


def hotspots(profiler,count):
    rows=[]
    for (file,line,name),(primitive,calls,total,cumulative,_) in pstats.Stats(profiler).stats.items():
        rows.append(dict(function=f'{Path(file).name}:{line}:{name}',calls=calls,
            cpu_seconds=total,cumulative_seconds=cumulative,seconds_per_evaluation=cumulative/count))
    return sorted(rows,key=lambda r:r['cumulative_seconds'],reverse=True)[:45]


def _worker_state(_):
    from evaluation_termination import current_policy
    return os.getpid(), current_policy().max_drawdown_limit


def _native_task(task):
    import optimize
    return os.getpid(),optimize._evaluate_task(task)


def overhead_probe(name,pool,data):
    """Measure the existing initializer/task/IPC path, without changing it."""
    import optimize
    from runtime_settings import configure_runtime
    adapter=resolve_strategy(name)
    candidates=optimize._read_candidate_plan(Path(pool))[:4]
    start,end='2025-12-01','2026-09-01'
    warmup=max(adapter.warmup_candles(c['params']) for c in candidates)
    args=optimize.build_parser().parse_args(['--data-file',str(data),'--timeframe','15m',
        '--workers','2'])
    environment=dict(os.environ)
    token=set_policy(45)
    try:
        configure_runtime(args,['--workers','2'])
        began=time.perf_counter()
        with multiprocessing.get_context('spawn').Pool(2,initializer=optimize._init_worker,
            initargs=(start,end,{},True,True,adapter.identifier,False,warmup,45)) as workers:
            ready=workers.map(_worker_state,range(2),chunksize=1)
            startup=time.perf_counter()-began
            began=time.perf_counter()
            results=workers.map(_native_task,[(i,c['params']) for i,c in enumerate(candidates)],chunksize=1)
            ipc_wall=time.perf_counter()-began
            try:
                import psutil
                worker_memory={str(worker.pid):psutil.Process(worker.pid).memory_info()._asdict()
                               for worker in workers._pool}
            except ImportError: worker_memory={}
        for candidate,(_,row) in zip(candidates,results):
            serial=optimize._evaluate_candidate(row[0],candidate['params'],{},start,end,
                strategy_spec=adapter.identifier,indicator_warmup_candles=warmup)
            assert row[4] is None and serial[4] is None,(row[4],serial[4])
            assert digest(row[2])==digest(serial[2]),(name,'serial/spawn parity')
        tasks=[(i,c['params']) for i,c in enumerate(candidates)]
        began=time.perf_counter()
        for _ in range(100):
            for task in tasks: pickle.loads(pickle.dumps(task))
        serialization=(time.perf_counter()-began)/400
        return dict(workers=2,first_worker_ready_seconds=startup,worker_policy_handshake=ready,
            worker_pids_evaluated=sorted({pid for pid,_ in results}),
            task_wall_seconds=ipc_wall,evaluation_worker_seconds=sum(row[3] for _,row in results),
            task_pickle_bytes=[len(pickle.dumps(task)) for task in tasks],
            result_pickle_bytes=[len(pickle.dumps(row)) for _,row in results],
            task_pickle_roundtrip_seconds=serialization,worker_memory_bytes=worker_memory,
            serial_spawn_exact_parity=True,scope='Four native optimizer tasks; startup includes existing preload')
    finally:
        reset_policy(token)
        for key in ('BTE_DATA_FILE','BTE_TIMEFRAME','BTE_PERFORMANCE','BTE_SYMBOL'):
            if key in environment: os.environ[key]=environment[key]
            else: os.environ.pop(key,None)


def moving_average_probe():
    import numpy as np
    import pandas as pd
    from indicators import Indicator
    prices=np.random.default_rng(42).normal(100,30,30000)
    def previous():
        rolling=pd.Series(prices,dtype=float).rolling(50,min_periods=50).mean()
        return [None if pd.isna(value) else round(float(value),2) for value in rolling]
    durations={'previous':[],'optimized':[]}
    for index in range(12):
        outputs={}
        for name in (('previous','optimized') if index%2==0 else ('optimized','previous')):
            began=time.perf_counter()
            outputs[name]=previous() if name=='previous' else Indicator(prices).get_MA(50)
            durations[name].append(time.perf_counter()-began)
        assert outputs['previous']==outputs['optimized']
    old,new=(statistics.median(durations[key]) for key in ('previous','optimized'))
    return dict(candles=len(prices),repetitions=12,previous_median_seconds=old,
        optimized_median_seconds=new,speedup=old/new,reduction=1-new/old,exact_parity=True)


def study(name,pool,data,count=32,timeframe='15m',start='2025-12-01',end='2026-09-01'):
    import optimize
    adapter=resolve_strategy(name)
    pool_candidates=optimize._read_candidate_plan(Path(pool))
    candidates=pool_candidates[:count]
    fixed_warmup=max(adapter.warmup_candles(c['params']) for c in pool_candidates)
    # Same saved, legal, seeded candidate pool; no outcome-based parameter tuning.
    policy=EvaluationTerminationPolicy()
    token=set_policy()
    try:
        warm=time.perf_counter()
        evaluate(adapter,candidates[0]['params'],data,timeframe,start,end,fixed_warmup=fixed_warmup)
        warm=time.perf_counter()-warm
        rows=[]; totals={'baseline':0.,'early':0.}; loop={'baseline':[],'early':[]}
        wall=time.perf_counter()
        for index,candidate in enumerate(candidates):
            runs={}
            order=('baseline','early') if index%2==0 else ('early','baseline')
            for variant in order:
                began=time.perf_counter()
                result,runner,seconds=evaluate(adapter,candidate['params'],data,timeframe,start,end,
                    policy if variant=='early' else None,fixed_warmup)
                elapsed=time.perf_counter()-began
                totals[variant]+=elapsed;loop[variant].append(seconds)
                runs[variant]=(result,runner,elapsed)
            full,base,seconds=runs['baseline'];short,early,short_seconds=runs['early']
            rejected=hard_rejected(short)
            if not rejected:
                assert full==short, f'{name}/{candidate["candidate_id"]}: completed metrics differ'
                assert asdict(base.engine.account)==asdict(early.engine.account)
                assert base.engine.position_snapshots==early.engine.position_snapshots
            else:
                reference,_,_=evaluate(adapter,candidate['params'],data,timeframe,start,end,
                    EvaluationTerminationPolicy(policy.max_drawdown_limit,False),fixed_warmup)
                assert hard_rejected(reference)
                for key,value in full.items(): assert reference[key]==value,(name,key)
            available=len(base.market['close_prices'])
            rows.append(dict(candidate=candidate['candidate_id'],signature=digest(candidate['params']),
                baseline_seconds=seconds,early_seconds=short_seconds,available_bars=available,
                processed_bars=short.get('processed_bars',available),early_rejected=rejected,
                baseline_max_drawdown=full['maximum_drawdown'],baseline_profit=full['total_profit_percent'],
                baseline_result_sha256=digest(full),early_result_sha256=digest(short),
                result_bytes=len(pickle.dumps(full)),task_bytes=len(pickle.dumps(candidate['params']))))
        wall=time.perf_counter()-wall
        profiler=cProfile.Profile()
        profiler.enable()
        for c in candidates[:min(8,len(candidates))]:
            evaluate(adapter,c['params'],data,timeframe,start,end,policy,fixed_warmup)
        profiler.disable()
        try:
            import psutil
            memory=psutil.Process().memory_info()._asdict()
        except ImportError: memory={'unavailable':True}
        skipped=sum(r['available_bars']-r['processed_bars'] for r in rows)
        terminated=[r for r in rows if r['early_rejected']]
        distributions={variant:dict(worker_seconds=totals[variant],mean_seconds=totals[variant]/len(rows),
            p50=percentile([r[variant+'_seconds'] for r in rows],.5),
            p90=percentile([r[variant+'_seconds'] for r in rows],.9),
            p99=percentile([r[variant+'_seconds'] for r in rows],.99),
            runner_seconds=sum(loop[variant])) for variant in totals}
        return dict(strategy=name,profile_pool=str(pool),data=str(data),timeframe=timeframe,
            start=start,end=end,evaluations=len(rows),fixed_optimizer_warmup=fixed_warmup,cold_initialization_seconds=warm,
            worker_compute=distributions,measurement_wall_seconds=wall,
            early_terminated=len(terminated),termination_rate=len(terminated)/len(rows),
            terminated_processed_fraction=statistics.fmean(r['processed_bars']/r['available_bars'] for r in terminated) if terminated else None,
            candles_skipped=skipped,worker_seconds_saved=totals['baseline']-totals['early'],
            worker_seconds_saved_per_1000=1000*(totals['baseline']-totals['early'])/len(rows),
            completed_exact_parity=True,configured_rejection_parity=True,memory_bytes=memory,
            profiler=hotspots(profiler,min(8,len(candidates))),samples=rows)
    finally: reset_policy(token)


def reference_atr_ma(self, atr, period=20):
    """Frozen pre-7C arithmetic, used only by the benchmark."""
    result = []
    for i in range(len(atr)):
        if atr[i] is None:
            result.append(None)
            continue
        values = []
        for j in range(max(0, i-period+1), i+1):
            if atr[j] is not None:
                values.append(atr[j])
        result.append(round(sum(values)/len(values),6) if values else None)
    return result


def _throughput_worker_init(start,end,strategy,warmup,reference):
    import optimize
    if reference:
        from indicators import Indicator
        Indicator.get_ATR_MA=reference_atr_ma
    set_policy()
    optimize._init_worker(start,end,{},True,True,strategy,False,warmup)


def _throughput_worker_ready(_):
    from evaluation_termination import current_policy
    return os.getpid(), current_policy() is None


def worker_throughput_probe(args):
    """Actual spawned optimizer tasks, unchanged task/result serialization."""
    import optimize
    import psutil
    from runtime_settings import configure_runtime
    runtime=optimize.build_parser().parse_args([
        '--data-file',args.data,'--timeframe','15m','--workers','2'])
    configure_runtime(runtime,['--workers','2'])
    report=dict(reference_atr=args.reference_atr,workers=2,early_termination_enabled=False,strategies={})
    token=set_policy()
    try:
        for name in ('ma','pulse'):
            adapter=resolve_strategy(name)
            path=Path(args.pool_root)/name/'baseline/cycles/cycle_000001/discovery_pool_candidates.json'
            pool=optimize._read_candidate_plan(path)
            warmup=max(adapter.warmup_candles(c['params']) for c in pool)
            tasks=[(i,c['params']) for i,c in enumerate(pool[:args.count])]
            row=dict(passes={},task_pickle_bytes=[len(pickle.dumps(t)) for t in tasks])
            began=time.perf_counter()
            with multiprocessing.get_context('spawn').Pool(2,initializer=_throughput_worker_init,
                    initargs=('2025-12-01','2026-09-01',adapter.identifier,warmup,args.reference_atr)) as workers:
                row['first_worker_ready']=workers.map(_throughput_worker_ready,range(2),chunksize=1)
                assert all(off for _,off in row['first_worker_ready'])
                row['first_worker_ready_seconds']=time.perf_counter()-began
                for phase in ('cold_features','warm_features'):
                    wall=time.perf_counter()
                    results=workers.map(_native_task,tasks,chunksize=1)
                    wall=time.perf_counter()-wall
                    records=[]
                    for pid,result in results:
                        index,params,metrics,seconds,error=result
                        assert error is None,(name,error)
                        records.append(dict(candidate_id=str(index),params=params,result=metrics,
                            objective_score=optimize._objective_score(metrics)))
                    row['passes'][phase]=dict(wall_seconds=wall,
                        worker_seconds=sum(r[3] for _,r in results),
                        result_sha256=[digest(r[2]) for _,r in results],
                        ranking_inputs=[r['objective_score'] for r in records],
                        promoted=optimize._promote_candidates(records,8),
                        task_result_bytes=[len(pickle.dumps(r)) for _,r in results],
                        worker_pids=sorted({pid for pid,_ in results}))
                row['startup_and_passes_seconds']=time.perf_counter()-began
                row['worker_memory_bytes']={str(w.pid):psutil.Process(w.pid).memory_info()._asdict()
                                            for w in workers._pool}
            for c,(_,result) in zip(pool[:4],results[:4]):
                serial=optimize._evaluate_candidate(result[0],c['params'],{},'2025-12-01','2026-09-01',
                    strategy_spec=adapter.identifier,indicator_warmup_candles=warmup)
                assert serial[4] is None and digest(serial[2])==digest(result[2]),(name,'serial/spawn parity')
            row['serial_spawn_exact_parity']=True
            report['strategies'][name]=row
            output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
            output.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
            print(name,'spawned',[(p,r['worker_seconds']) for p,r in row['passes'].items()],flush=True)
    finally:
        reset_policy(token)


def throughput_probe(args):
    """Run each variant in a fresh process; warm pass repeats the identical pool.

    Market preload is measured separately. CPU profiles run after timed passes,
    with feature caches cleared, and never contribute to reported throughput.
    """
    import optimize
    import psutil
    from runtime_settings import configure_runtime, _clear_market_caches
    from trade_engine import TradeEngine
    runtime = optimize.build_parser().parse_args([
        '--data-file',args.data,'--timeframe','15m','--workers','1'])
    configure_runtime(runtime,['--workers','1'])
    report = dict(reference_atr=args.reference_atr,early_termination_enabled=False,
                  profiler_timer='cProfile default elapsed timer; excluded from throughput',
                  data_sha256=hashlib.sha256(Path(args.data).read_bytes()).hexdigest(),
                  strategies={})
    token = set_policy()
    try:
        for name in ('ma','pulse'):
            adapter = resolve_strategy(name)
            path = Path(args.pool_root)/name/'baseline/cycles/cycle_000001/discovery_pool_candidates.json'
            pool = optimize._read_candidate_plan(path)
            warmup = max(adapter.warmup_candles(c['params']) for c in pool)
            _clear_market_caches()
            began = time.perf_counter()
            TradeEngine.load_market_data(start='2025-12-01',end='2026-09-01',
                warmup_candles=warmup,data_file=args.data,timeframe='15m')
            row = dict(profile='full' if name=='ma' else 'quality',timeframe='15m',
                start='2025-12-01',end='2026-09-01',fixed_warmup=warmup,
                initialization_seconds=time.perf_counter()-began,passes={})
            for phase in ('cold_features','warm_features'):
                samples=[]
                wall=time.perf_counter()
                for c in pool[:args.count]:
                    cpu=time.process_time(); began=time.perf_counter()
                    result,runner,loop=evaluate(adapter,c['params'],args.data,'15m',
                        row['start'],row['end'],fixed_warmup=warmup)
                    elapsed=time.perf_counter()-began; cpu=time.process_time()-cpu
                    samples.append(dict(candidate_signature=digest(c['params']),
                        result_sha256=digest(result),account_sha256=digest(asdict(runner.engine.account)),
                        worker_seconds=elapsed,cpu_seconds=cpu,runner_seconds=loop,
                        candles=len(runner.market['close_prices']),result_bytes=len(pickle.dumps(result))))
                wall=time.perf_counter()-wall
                row['passes'][phase]=dict(samples=samples,wall_seconds=wall,
                    worker_seconds=sum(s['worker_seconds'] for s in samples),
                    cpu_seconds=sum(s['cpu_seconds'] for s in samples),
                    runner_seconds=sum(s['runner_seconds'] for s in samples),
                    p50=percentile([s['worker_seconds'] for s in samples],.5),
                    p90=percentile([s['worker_seconds'] for s in samples],.9),
                    p99=percentile([s['worker_seconds'] for s in samples],.99))
            if name=='ma':
                import ma_strategy
                for cache in ma_strategy._INDICATOR_CACHE.values(): cache.clear()
            else:
                import pulse_strategy
                pulse_strategy._FEATURE_CACHE.clear()
            profiler=cProfile.Profile()
            profiler.enable()
            for c in pool[:8]:
                evaluate(adapter,c['params'],args.data,'15m',row['start'],row['end'],fixed_warmup=warmup)
            profiler.disable()
            row['cold_profile']=hotspots(profiler,8)
            row['memory_bytes']=psutil.Process().memory_info()._asdict()
            report['strategies'][name]=row
            output=Path(args.output); output.parent.mkdir(parents=True,exist_ok=True)
            output.write_text(json.dumps(report,indent=2),encoding='utf-8')
            print(name,[(p,r['worker_seconds']) for p,r in row['passes'].items()],flush=True)
    finally:
        reset_policy(token)


def paired_throughput_probe(args):
    """ABBA-style comparisons with identical market state and cold feature caches."""
    import optimize
    import psutil
    import ma_strategy
    import pulse_strategy
    from indicators import Indicator
    from runtime_settings import configure_runtime
    runtime=optimize.build_parser().parse_args([
        '--data-file',args.data,'--timeframe','15m','--workers','1'])
    configure_runtime(runtime,['--workers','1'])
    original=Indicator.get_ATR_MA
    order=['baseline','optimized','optimized','baseline','baseline','optimized']
    report=dict(variant_order=order,early_termination_enabled=False,strategies={})
    token=set_policy()
    try:
        for name in ('ma','pulse'):
            adapter=resolve_strategy(name)
            path=Path(args.pool_root)/name/'baseline/cycles/cycle_000001/discovery_pool_candidates.json'
            pool=optimize._read_candidate_plan(path)
            warmup=max(adapter.warmup_candles(c['params']) for c in pool)
            candidates=pool[:args.count]
            evaluate(adapter,candidates[0]['params'],args.data,'15m','2025-12-01','2026-09-01',fixed_warmup=warmup)
            trials=[];oracle=None
            for variant in order:
                Indicator.get_ATR_MA=reference_atr_ma if variant=='baseline' else original
                for cache in ma_strategy._INDICATOR_CACHE.values(): cache.clear()
                pulse_strategy._FEATURE_CACHE.clear()
                phases={}
                for phase in ('cold_features','warm_features'):
                    samples=[];wall=time.perf_counter();cpu=time.process_time()
                    for c in candidates:
                        began=time.perf_counter()
                        result,runner,loop=evaluate(adapter,c['params'],args.data,'15m',
                            '2025-12-01','2026-09-01',fixed_warmup=warmup)
                        elapsed=time.perf_counter()-began
                        samples.append(dict(signature=digest(c['params']),result_sha256=digest(result),
                            worker_seconds=elapsed,runner_seconds=loop))
                    phases[phase]=dict(samples=samples,worker_seconds=sum(s['worker_seconds'] for s in samples),
                        wall_seconds=time.perf_counter()-wall,cpu_seconds=time.process_time()-cpu)
                    identities=[(s['signature'],s['result_sha256']) for s in samples]
                    if oracle is None: oracle=identities
                    assert oracle==identities,(name,variant,phase)
                trials.append(dict(variant=variant,passes=phases,
                    memory_bytes=psutil.Process().memory_info()._asdict()))
                print(name,variant,{p:r['worker_seconds'] for p,r in phases.items()},flush=True)
            report['strategies'][name]=trials
            output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
            output.write_text(json.dumps(report,indent=2),encoding='utf-8')
    finally:
        Indicator.get_ATR_MA=original
        reset_policy(token)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--pool-root',default='outputs/p6b_verified')
    parser.add_argument('--data',default='data_candle/btc_15m_data_2018_to_2026.csv')
    parser.add_argument('--count',type=int,default=32)
    parser.add_argument('--output',default='outputs/phase7/runtime_baseline.json')
    parser.add_argument('--reference-ma-conversion',action='store_true',
        help='Benchmark-only previous scalar conversion; rolling math is identical')
    parser.add_argument('--overhead-only',action='store_true')
    parser.add_argument('--remaining-stages',action='store_true',help='Bounded eight-candidate stage windows')
    parser.add_argument('--throughput',action='store_true',help='Default-off risk, matched cold/warm native evaluations')
    parser.add_argument('--reference-atr',action='store_true',help='Benchmark-only previous ordered ATR_MA implementation')
    parser.add_argument('--worker-throughput',action='store_true',help='Default-off risk, actual two-worker optimizer tasks')
    parser.add_argument('--paired-throughput',action='store_true',help='Repeated paired baseline/optimized cold/warm evaluations')
    args=parser.parse_args()
    if args.reference_atr:
        from indicators import Indicator
        Indicator.get_ATR_MA = reference_atr_ma
    if args.paired_throughput:
        if args.reference_atr:
            parser.error('--paired-throughput already supplies its own baseline')
        paired_throughput_probe(args)
        return
    if args.worker_throughput:
        worker_throughput_probe(args)
        return
    if args.throughput:
        throughput_probe(args)
        return
    if args.reference_ma_conversion:
        from indicators import Indicator
        import pandas as pd
        def previous_ma(self,period):
            rolling=pd.Series(self.close_prices,dtype=float).rolling(period,min_periods=period).mean()
            return [None if pd.isna(value) else round(float(value),2) for value in rolling]
        Indicator.get_MA=previous_ma
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    report=dict(policy_default_enabled=False,threshold=45,threshold_semantic='new opt-in hard policy',
        data_sha256=hashlib.sha256(Path(args.data).read_bytes()).hexdigest(),strategies={})
    if args.overhead_only:
        report['moving_average']=moving_average_probe()
        for name in ('ma','pulse'):
            pool=Path(args.pool_root)/name/'baseline/cycles/cycle_000001/discovery_pool_candidates.json'
            report['strategies'][name]=overhead_probe(name,pool,args.data)
        output.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
        return
    if args.remaining_stages:
        windows={'validation':('2025-09-01','2026-09-01'),
                 'final':('2025-06-01','2026-09-01'),
                 'temporal_recent_window':('2026-03-01','2026-09-01')}
        for name in ('ma','pulse'):
            pool=Path(args.pool_root)/name/'baseline/cycles/cycle_000001/discovery_pool_candidates.json'
            report['strategies'][name]={}
            for stage,(start,end) in windows.items():
                report['strategies'][name][stage]=study(name,pool,args.data,8,start=start,end=end)
                output.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
                print(name,stage,flush=True)
        return
    for name in ('ma','pulse'):
        pool=Path(args.pool_root)/name/'baseline/cycles/cycle_000001/discovery_pool_candidates.json'
        report['strategies'][name]=study(name,pool,args.data,args.count)
        output.write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
        print(name,report['strategies'][name]['worker_seconds_saved'],flush=True)


if __name__=='__main__': main()
