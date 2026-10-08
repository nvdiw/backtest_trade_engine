"""Isolated real Auto CLI benchmarks; frozen kernels can run under Windows spawn."""
import argparse
import contextlib
import csv
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def baseline_kernels():
    if os.environ.get('BTE_10B_BASELINE') != '1':
        return
    source = importlib.machinery.SourceFileLoader('frozen_indicators', str(ROOT/'outputs/phase10b/baseline_indicators.pyw'))
    spec = importlib.util.spec_from_loader(source.name, source)
    module = importlib.util.module_from_spec(spec)
    source.exec_module(module)
    from indicators import Indicator
    for name in ('get_EMA', 'get_ATR', 'get_RSI'):
        setattr(Indicator, name, getattr(module.Indicator, name))


def worker_init(*args):
    baseline_kernels()
    import optimize
    # Workers import optimize afresh; the parent's wrapper is not installed.
    optimize._init_worker(*args)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def semantic(value):
    excluded = {'duration', 'duration_s', 'evaluation_timestamp', 'evaluation_started_at', 'evaluation_finished_at', 'created_at',
                'updated_at', 'timestamp', 'code_sha256', 'strategy_code_sha256',
                'temporal_environment', 'environment', 'execution_seconds', 'wall_seconds'}
    if isinstance(value, dict):
        return {k: semantic(v) for k, v in value.items() if k not in excluded}
    if isinstance(value, list):
        return [semantic(v) for v in value]
    return value


def hashes(folder):
    import optimize
    from strategy_output import open_csv
    stages, plans = {}, {}
    for path in sorted((folder/'cycles').glob('cycle_*/*_results.csv*')):
        with open_csv(path) as handle:
            rows = [semantic(r) for r in csv.DictReader(handle)]
        stages[path.name.removesuffix('.gz')] = sorted(rows, key=lambda r: r['candidate_id'])
    for path in sorted((folder/'cycles').glob('cycle_*/*candidates.json')):
        plans[path.name] = optimize._read_candidate_plan(path)
    hall = json.loads((folder/'hall_of_fame.json').read_text()) if (folder/'hall_of_fame.json').exists() else []
    best = json.loads((folder/'best_params.json').read_text()) if (folder/'best_params.json').exists() else None
    return dict(candidate_result_hash=digest(stages), promotion_hash=digest(plans),
                hof_hash=digest(semantic(hall)), best_params_hash=digest(semantic(best)),
                stage_summary_hash=digest({k: len(v) for k,v in stages.items()}))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--strategy', choices=('ma','pulse'), default='ma')
    p.add_argument('--count', type=int, default=32)
    p.add_argument('--workers', type=int, default=1)
    p.add_argument('--variant', choices=('baseline','optimized'), default='baseline')
    p.add_argument('--run-id', required=True)
    p.add_argument('--resume', action='store_true')
    p.add_argument('--profile', action='store_true')
    p.add_argument('--diagnostics', action='store_true')
    a = p.parse_args()
    folder = ROOT/'outputs/phase10b'/a.run_id
    folder.mkdir(parents=True, exist_ok=True)
    os.environ['BTE_10B_BASELINE'] = str(int(a.variant=='baseline'))
    baseline_kernels()
    import optimize
    import psutil
    original_init = optimize._init_worker
    if a.workers > 1:
        optimize._init_worker = worker_init
    argv = ['--auto','--strategy',a.strategy,'--profile','full' if a.strategy=='ma' else 'quality',
            '--auto-cycles','1','--auto-tests',str(a.count),'--workers',str(a.workers),
            '--seed','42','--date-policy','fixed','--auto-discovery-start','2025-12-01',
            '--auto-validation-start','2025-09-01','--auto-stress-start','2025-06-01',
            '--auto-stress-end','2025-09-01','--auto-end','2026-09-01',
            '--auto-validation-top',str(max(4,a.count//4)), '--auto-stress-top',str(max(2,a.count//8)),
            '--auto-final-top',str(max(2,a.count//16)), '--auto-walk-forward-top',str(max(2,a.count//16)),
            '--data-file',str(ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'),
            '--timeframe','15m','--output-dir',str(folder),'--log-every','0']
    if a.resume:
        argv += ['--resume']
    if a.diagnostics:
        argv += ['--profile-optimize',str(folder/'optimizer_performance.json')]
    previous_evaluations=json.loads((folder/'auto_state.json').read_text()).get('total_evaluations',0) if a.resume else 0
    timings = {}
    def timer(name, function):
        def timed(*args, **kwargs):
            began = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                row = timings.setdefault(name, dict(seconds=0., calls=0))
                row['seconds'] += time.perf_counter()-began
                row['calls'] += 1
        return timed
    for name in ('_write_json','_write_auto_reports','_write_surrogate_history_cache','_run_auto_stage',
                 '_profiles_from_args','_compact_auto_stage_files','_run_research_preflight',
                 '_activate_strategy_market_data'):
        if hasattr(optimize,name):
            setattr(optimize,name,timer(name,getattr(optimize,name)))
    import optimization_analytics
    optimization_analytics.build_report=timer('analytics_export',optimization_analytics.build_report)
    import openpyxl.workbook.workbook
    openpyxl.workbook.workbook.Workbook.save=timer('xlsx_zip_save',openpyxl.workbook.workbook.Workbook.save)
    import pandas as pd
    excel_enter,excel_exit=pd.ExcelWriter.__enter__,pd.ExcelWriter.__exit__
    def enter(writer):
        writer._phase10b_began=time.perf_counter()
        return excel_enter(writer)
    def leave(writer,*args):
        try:return excel_exit(writer,*args)
        finally:
            row=timings.setdefault('xlsx_analytics_population_and_save',dict(seconds=0.,calls=0))
            row['seconds']+=time.perf_counter()-writer._phase10b_began;row['calls']+=1
    pd.ExcelWriter.__enter__,pd.ExcelWriter.__exit__=enter,leave
    process = psutil.Process()
    samples = []
    stop = threading.Event()
    def sample():
        while not stop.wait(.1):
            children = process.children(recursive=True)
            workers=[]
            for child in children:
                try: workers.append(child.memory_info().rss)
                except psutil.NoSuchProcess: pass
            samples.append(dict(elapsed=time.perf_counter()-began,parent_rss=process.memory_info().rss,
                                worker_rss=sum(workers),worker_count=len(workers)))
    cpu = time.process_time(); io_before = process.io_counters()._asdict()
    began = time.perf_counter(); thread=threading.Thread(target=sample,daemon=True);thread.start()
    import cProfile
    profiler = cProfile.Profile() if a.profile else None
    with (folder/'console.log').open('w',encoding='utf-8') as log, contextlib.redirect_stdout(log):
        if profiler: profiler.enable()
        try: result=optimize.main(argv)
        finally:
            if profiler: profiler.disable()
            stop.set(); thread.join()
    wall = time.perf_counter()-began
    optimize._init_worker=original_init
    state=json.loads((folder/'auto_state.json').read_text())
    evaluations=sum(v['evaluations'] for v in state.get('compute_budget',{}).values())
    service=sum(v['evaluation_seconds'] for v in state.get('compute_budget',{}).values())
    report=dict(strategy=a.strategy,count=a.count,workers=a.workers,variant=a.variant,argv=argv,
                total_wall_seconds=wall,parent_cpu_seconds=time.process_time()-cpu,
                evaluations=evaluations,worker_service_seconds=service,evaluations_per_second=evaluations/wall,
                new_evaluations_executed=state.get('total_evaluations',0)-previous_evaluations,
                recorded_code_fingerprints=state.get('temporal_fingerprints'),
                stage_times=state.get('compute_budget',{}),components=timings,
                worker_utilization=service/(wall*a.workers),peak_memory_mb=max((s['parent_rss']+s['worker_rss'] for s in samples),default=process.memory_info().rss)/2**20,
                memory_samples=samples,io_delta={k:process.io_counters()._asdict()[k]-v for k,v in io_before.items()},
                hashes=hashes(folder),resume=a.resume)
    import zipfile
    import re
    report['xlsx_files']=[]
    for workbook in sorted(folder.rglob('*.xlsx')):
        with zipfile.ZipFile(workbook) as zipped:
            sheets=[n for n in zipped.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml',n)]
            report['xlsx_files'].append(dict(path=str(workbook.relative_to(folder)),bytes=workbook.stat().st_size,
                sheets=len(sheets),charts=len([n for n in zipped.namelist() if re.fullmatch(r'xl/charts/chart\d+\.xml',n)]),
                rows=sum(len(re.findall(rb'<row\b',zipped.read(n))) for n in sheets)))
    if profiler:
        from tools.benchmark_runtime import hotspots
        report['profile']=hotspots(profiler,evaluations or 1)
    (folder/('resume_metrics.json' if a.resume else 'metrics.json')).write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(a.run_id,round(wall,3),'seconds',evaluations,'evaluations',flush=True)


if __name__=='__main__':
    main()
