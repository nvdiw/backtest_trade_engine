"""Bounded, reproducible optimizer measurements; never resumes a real campaign.

Example: python optimizer_performance_audit.py --campaign outputs/ma/optimize/RUN
    --output outputs/performance_audit/before --mode benchmark
The small benchmark replays two saved candidates through nine actual stage calls
for two cycles, capped to 4000 candles/stage. It does not simulate a full search.
"""
import argparse
import ast
import cProfile
import csv
import gzip
import json
import os
from pathlib import Path
import pstats
import subprocess
import time
from collections import defaultdict
from datetime import datetime


def worker_probe(task):
    import optimize
    return os.getpid(), optimize._evaluate_task(task)


def read_rows(path):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def history(campaign, output):
    state = json.loads((campaign/'auto_state.json').read_text())
    config = json.loads((campaign/'campaign_config.json').read_text())
    grid = state['config']['parameter_grid']
    import math
    result = dict(state={k:state.get(k) for k in ('created_at','updated_at','cycle','cycles_completed','total_evaluations')},
                  workers=config['workers'], performance=config['performance'], cpu_count=os.cpu_count(),
                  domains={k:len(v) for k,v in grid.items()}, combinations=str(math.prod(map(len,grid.values()))), cycles={})
    directories = sorted((campaign/'cycles').glob('cycle_*'))
    selected = directories if len(directories) <= 5 else [directories[0], *directories[-2:]]
    for directory in selected:
        stages = {}
        for file in directory.glob('*results.csv*'):
            started = time.perf_counter()
            rows = read_rows(file)
            if not rows:
                continue
            durations = [float(row.get('duration_s') or 0) for row in rows]
            starts = [row['evaluation_started_at'] for row in rows if row.get('evaluation_started_at')]
            ends = [row['evaluation_finished_at'] for row in rows if row.get('evaluation_finished_at')]
            span = (datetime.fromisoformat(max(ends))-datetime.fromisoformat(min(starts))).total_seconds() if starts else None
            stages[file.name] = dict(count=len(rows), mean_seconds=sum(durations)/len(rows),
                worker_seconds=sum(durations), wall_span_seconds=span, read_seconds=time.perf_counter()-started,
                bytes=file.stat().st_size, first=min(starts) if starts else None, last=max(ends) if ends else None,
                range_candles=rows[0].get('range_candles'))
        result['cycles'][directory.name] = stages
    (output/'history.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k not in ('domains','cycles')},indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--mode', choices=('benchmark','profile','history','strategy','workers'), default='benchmark')
    parser.add_argument('--legacy-head', action='store_true', help='load committed MA/engine into this process only')
    parser.add_argument('--baseline-ma', type=Path,
                        help='replay an archived local MA source in this process for a paired architecture benchmark')
    parser.add_argument('--baseline-engine', type=Path, help='optional archived engine paired with --baseline-ma')
    parser.add_argument('--warm-profile', action='store_true', help='warm indicator caches before profiling')
    parser.add_argument('--pre-fix-parser', action='store_true', help='replay the exact pre-fix funding parser in memory')
    parser.add_argument('--strategy', default='ma', help='ma, pulse, example, or module:function')
    parser.add_argument('--workers', type=int, default=1)
    args = parser.parse_args()
    output = args.output.resolve()
    if output == args.campaign.resolve() or args.campaign.resolve() in output.parents:
        parser.error('benchmark output must be outside the source campaign')
    output.mkdir(parents=True, exist_ok=False)
    if args.mode == 'history':
        history(args.campaign, output)
        return
    import optimize
    if args.baseline_engine and not args.baseline_ma:
        parser.error('--baseline-engine requires --baseline-ma')
    if args.baseline_ma:
        if args.workers != 1 or args.legacy_head or args.pre_fix_parser:
            parser.error('archived MA comparison requires one worker and current accounting')
        import types
        import sys
        if args.baseline_engine:
            engine_module = types.ModuleType('trade_engine')
            engine_module.__file__ = str(args.baseline_engine.resolve())
            sys.modules['trade_engine'] = engine_module
            exec(compile(args.baseline_engine.read_text(encoding='utf-8-sig'),
                         engine_module.__file__, 'exec'), vars(engine_module))
        archived = types.ModuleType('ma_strategy')
        archived.__file__ = str(args.baseline_ma.resolve())
        sys.modules['ma_strategy'] = archived
        source = args.baseline_ma.read_text(encoding='utf-8-sig')
        exec(compile(source, archived.__file__, 'exec'), vars(archived))
    if args.pre_fix_parser:
        if args.workers != 1 or args.legacy_head:
            parser.error('pre-fix parser comparison requires one worker and current accounting')
        import pandas as pd
        from financial_accounting import funding_charge
        from trade_engine import TradeEngine
        def previous_funding(self,notional,open_time,close_time):
            if self.funding_rate_per_8h <= 0 or notional <= 0:
                return 0.
            try:
                opened = pd.to_datetime(open_time,utc=True)
                closed = pd.to_datetime(close_time,utc=True)
                elapsed = max(0.,(closed-opened).total_seconds()/3600.)
            except (TypeError,ValueError):
                return 0.
            return funding_charge(float(notional),elapsed,self.funding_rate_per_8h)
        TradeEngine._funding_cost = previous_funding
    if args.legacy_head:
        if args.workers != 1:
            parser.error('in-memory legacy comparison requires one worker')
        import trade_engine, ma_strategy
        for module in (trade_engine, ma_strategy):
            source = subprocess.check_output(['git','show',f'HEAD:{module.__name__}.py'], text=True, encoding='utf-8')
            exec(compile(source, f'HEAD/{module.__name__}.py', 'exec'), vars(module))
    cfg = json.loads((args.campaign/'auto_state.json').read_text())['config']
    folder = args.campaign/'cycles/cycle_000001'
    stage_files = sorted(folder.glob('*results.csv*'))
    first = read_rows(next(folder.glob('discovery_rung_01_results.csv*')))[:2]
    candidates = [dict(candidate_id=f'audit_{i}', params={k:ast.literal_eval(row[k]) for k in cfg['parameter_grid']})
                  for i,row in enumerate(first)]
    base = cfg['base_tune']
    start, end = int(first[0]['range_start']), int(first[0]['range_end'])
    if args.mode == 'workers':
        import multiprocessing
        os.environ['BTE_PERFORMANCE'] = 'power_saving'
        started = time.perf_counter()
        with multiprocessing.Pool(args.workers,initializer=optimize._init_worker,
                initargs=(start,end,base,False,True,'ma')) as pool:
            results = pool.map(worker_probe,[(str(i),candidates[i%2]['params']) for i in range(args.workers)],chunksize=1)
        if any(result[-1] for _,result in results): raise RuntimeError('worker evaluation failed')
        report = dict(cpu_count=os.cpu_count(),configured_workers=args.workers,
            actual_pids=sorted({pid for pid,_ in results}),seconds=time.perf_counter()-started,
            backtest_seconds=[result[3] for _,result in results])
        (output/'workers.json').write_text(json.dumps(report,indent=2))
        print(json.dumps(report))
        return
    if args.mode in ('profile','strategy'):
        strategy = args.strategy
        if strategy != 'ma':
            base = {}
            candidates = [dict(candidate_id='audit',params={})]
        optimize._init_worker(start,end,base,strategy_spec=strategy)
        profiler = cProfile.Profile()
        results, timings = [], []
        if args.mode == 'profile' and args.warm_profile:
            warm = optimize._evaluate_candidate('audit', candidates[0]['params'], base, start, end, strategy_spec=strategy)
            if warm[-1]:
                raise RuntimeError(warm[-1])
        for iteration in range(1 if args.mode == 'profile' else 3):
            started, cpu = time.perf_counter(), time.process_time()
            if args.mode == 'profile': profiler.enable()
            result = optimize._evaluate_candidate('audit',candidates[0]['params'],base,start,end,strategy_spec=strategy)
            if args.mode == 'profile': profiler.disable()
            if result[-1]: raise RuntimeError(result[-1])
            timings.append(dict(wall=time.perf_counter()-started,cpu=time.process_time()-cpu))
            results.append(result[2])
        (output/'results.json').write_text(json.dumps(results,default=str))
        (output/'timings.json').write_text(json.dumps(timings,indent=2))
        if args.mode == 'profile':
            profiler.dump_stats(str(output/'profile.prof'))
            with (output/'top20.txt').open('w') as stream:
                for key in ('cumulative','tottime','calls'):
                    pstats.Stats(profiler,stream=stream).strip_dirs().sort_stats(key).print_stats(20)
        print(json.dumps(timings))
        return
    options = optimize.build_parser().parse_args(['--workers',str(args.workers),'--log-every','0'])
    state = dict(config=cfg,total_evaluations=0,cycle=1)
    calls = defaultdict(lambda: dict(count=0,seconds=0.))
    for name in ('_write_json','_write_auto_stage_checkpoint','_read_auto_stage_records','_maximum_candidate_warmup'):
        original = getattr(optimize,name)
        def measure(*a,_function=original,_name=name,**kw):
            started = time.perf_counter()
            try: return _function(*a,**kw)
            finally:
                calls[_name]['count'] += 1
                calls[_name]['seconds'] += time.perf_counter()-started
        setattr(optimize,name,measure)
    stages, results = [], []
    total_start, cpu_start = time.perf_counter(), time.process_time()
    for cycle in (1,2):
        directory = output/f'cycle_{cycle}'
        directory.mkdir()
        state['cycle'] = cycle
        for file in stage_files:
            row = read_rows(file)[0]
            start = optimize._bound_index(row['range_start'])
            end = min(optimize._bound_index(row['range_end']),start+4000)
            stage = file.name.split('_results')[0]
            started = time.perf_counter()
            records, interrupted = optimize._run_auto_stage(options,cycle,stage,candidates,start,end,base,
                directory,state,output/'state.json')
            if interrupted or any(r.get('error') for r in records): raise RuntimeError('benchmark evaluation failed')
            stages.append(dict(cycle=cycle,stage=stage,seconds=time.perf_counter()-started,
                               evaluations=len(records),backtest_seconds=sum(r['duration'] for r in records)))
            results.extend(r['result'] for r in records)
    elapsed = time.perf_counter()-total_start
    summary = dict(seconds=elapsed,cpu_seconds=time.process_time()-cpu_start,cycles=2,evaluations=len(results),
                   seconds_per_cycle=elapsed/2,seconds_per_evaluation=elapsed/len(results),
                   evaluations_per_minute=60*len(results)/elapsed,workers=args.workers,stages=stages,instrumentation=dict(calls))
    (output/'summary.json').write_text(json.dumps(summary,indent=2))
    (output/'results.json').write_text(json.dumps(results,default=str))
    print(json.dumps({k:v for k,v in summary.items() if k!='stages'},indent=2))


if __name__ == '__main__':
    main()
