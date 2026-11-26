"""Runtime resources and optional diagnostics for the existing optimizer.

Reusable workers reactivate the exact evaluation context between stages.
Diagnostic component timers are inclusive elapsed, not additive CPU time.
"""
from contextlib import contextmanager
from functools import wraps
import json
import multiprocessing
import hashlib
import os
from pathlib import Path
import sys
import time


class PerformanceRecorder:
    def __init__(self):
        self.started = time.perf_counter()
        self.cpu_started = time.process_time()
        self.components = {}
        self.stages = []
        self.metadata = {}
        self.compute_budget = {}
        self.debug = False

    @contextmanager
    def phase(self, name):
        began = time.perf_counter()
        try:
            yield
        finally:
            row = self.components.setdefault(name, {'wall_seconds': 0., 'call_count': 0})
            row['wall_seconds'] += time.perf_counter()-began
            row['call_count'] += 1

    def instrument(self, module, name, label, originals):
        if not hasattr(module, name):
            return
        function = getattr(module, name)
        originals.append((module, name, function))
        @wraps(function)
        def measured(*args, **kwargs):
            with self.phase(label):
                if name == '_profiles_from_args' and args:
                    options=args[0]
                    adapter=getattr(options,'_strategy_adapter',None)
                    self.metadata.update(strategy=getattr(adapter,'identifier',getattr(options,'strategy',None)),
                        profile=getattr(options,'profile',None), workers=getattr(options,'workers',None),
                        seed=getattr(options,'seed',None))
                if name == 'run_optimization':
                    import csv
                    options = args[0]
                    directory = Path(options.output_dir)
                    summary_path = directory/'optimization_summary.json'
                    previous = json.loads(summary_path.read_text()) if getattr(options,'resume',False) and summary_path.is_file() else {}
                    restored = previous.get('completed_tests',0)
                    started = time.perf_counter()
                    result = function(*args, **kwargs)
                    summary = json.loads(summary_path.read_text()) if summary_path.is_file() else {}
                    count = errors = 0
                    service = 0.
                    with (directory/'optimization_results.csv').open(newline='',encoding='utf-8') as handle:
                        for count,row in enumerate(csv.DictReader(handle),1):
                            errors += bool(row.get('error'))
                            if count > restored: service += float(row.get('duration_s') or 0)
                    wall = time.perf_counter()-started
                    self.metadata = dict(strategy=summary.get('strategy'),profile=summary.get('profile'),
                        workers=options.workers,candidate_count=summary.get('requested_tests'),seed=options.seed)
                    self.stages.append(dict(stage=options.mode,cycle=None,candidates=summary.get('requested_tests'),
                        completed=count,new_evaluations=max(0,count-restored),reused_candidates=restored,
                        errors=errors,wall_seconds=wall,new_service_seconds=service,
                        telemetry_scope='grid/smart execution including legacy workbook; durations rounded by persisted CSV'))
                    return result
                if name != '_run_auto_stage':
                    if name == 'build_report':
                        import inspect
                        if 'runtime_summary' in inspect.signature(function).parameters:
                            kwargs.setdefault('runtime_summary', dict(self.report(), report_debug=self.debug,
                                runtime_scope='elapsed before analytics export; complete total is in optimizer_performance.json'))
                        result = function(*args, **kwargs)
                        performance_path = Path(result) / 'report_performance.json'
                        if performance_path.is_file():
                            for phase, seconds in json.loads(performance_path.read_text()).items():
                                metric = self.components.setdefault(phase, dict(wall_seconds=0., call_count=0))
                                metric['wall_seconds'] += seconds
                                metric['call_count'] += 1
                        return result
                    return function(*args, **kwargs)
                state = args[8] if len(args) > 8 else kwargs['state']
                config=state.get('config',{})
                self.metadata=dict(strategy=config.get('strategy'),profile=config.get('profile'),
                    workers=getattr(args[0],'workers',None),candidate_count=config.get('tests_per_cycle'),
                    seed=config.get('seed'),fingerprints=state.get('temporal_fingerprints'),
                    experiment_id=hashlib.sha256(json.dumps(dict(config=config,
                        fingerprints=state.get('temporal_fingerprints')),sort_keys=True,default=str).encode()).hexdigest())
                before = state.get('total_evaluations', 0)
                began = time.perf_counter()
                rows, interrupted = function(*args, **kwargs)
                self.compute_budget=state.get('compute_budget',{})
                new = state.get('total_evaluations', 0)-before
                wall = time.perf_counter()-began
                service = sum(float(r.get('duration', 0) or 0) for r in rows
                              if r.get('evaluation_started_at'))
                self.stages.append(dict(cycle=args[1], stage=args[2], candidates=len(args[3]),
                    completed=len(rows), new_evaluations=new, reused_candidates=max(0,len(rows)-new),
                    wall_seconds=wall, historical_and_new_service_seconds=service,
                    new_service_seconds=service if new==len(rows) else 0. if new==0 else None,
                    evaluations_per_second=new/wall if wall else 0., workers=getattr(args[0],'workers',None),
                    errors=sum(bool(r.get('error')) for r in rows), interrupted=interrupted,
                    best_score=max((r['objective_score'] for r in rows if r.get('objective_score') is not None),default=None)))
                return rows, interrupted
        setattr(module, name, measured)

    def report(self):
        wall=time.perf_counter()-self.started
        new=sum(s['new_evaluations'] for s in self.stages)
        reused=sum(s['reused_candidates'] for s in self.stages)
        return dict(schema_version=1, pid=os.getpid(), **self.metadata, total_wall_seconds=wall,
            parent_cpu_seconds=time.process_time()-self.cpu_started,
            timer_semantics='inclusive parent elapsed; components overlap; worker service is not CPU',
            components=self.components, stages=self.stages, candidate_funnel=self.compute_budget,
            stage_telemetry_available=bool(self.stages),
            new_evaluations=new if self.stages else None,
            evaluations_per_second=new/wall if wall and self.stages else None,
            reused_candidates=reused, cache_hits=reused, cache_misses=new,
            cache_semantics='completed stage results/canonical aliases only; indicator cache counters not measured',
            errors=sum(s['errors'] for s in self.stages),
            retries=None, ipc_seconds_estimated=None, peak_memory_mb=None,
            unavailable_metrics=['worker CPU/active utilization','IPC separation','peak RSS','retries'],
            production_decisions_modified=False)


def diagnostic_options(argv):
    """Extract diagnostics without parsing or changing the optimizer's arguments."""
    argv = list(sys.argv[1:] if argv is None else argv)
    profile = next((a.split('=',1)[1] for a in argv if a.startswith('--profile-optimize=')), None)
    if '--profile-optimize' in argv:
        index=argv.index('--profile-optimize')
        profile=argv[index+1] if index+1<len(argv) and not argv[index+1].startswith('-') else 'optimizer_performance.json'
    debug='--debug-optimize' in argv
    return profile or ('optimizer_performance.json' if debug else None), debug


def run_with_diagnostics(function, argv, module):
    output, debug = diagnostic_options(argv)
    if output is None:
        return function(argv)
    recorder = PerformanceRecorder()
    recorder.debug = debug
    originals=[]
    phases={'_profiles_from_args':'profile_loading', '_activate_strategy_market_data':'market_coverage',
        'run_optimization':'grid_smart_execution_and_legacy_reporting',
        '_run_research_preflight':'data_audit_and_fingerprints', '_run_auto_stage':'auto_stages',
        '_write_json':'json_persistence', '_write_auto_reports':'auto_reporting',
        '_write_surrogate_history_cache':'surrogate_persistence', '_select_surrogate_candidates':'surrogate_selection',
        '_promote_candidates':'promotion', '_combine_auto_stage_records':'funnel_aggregation'}
    profiler=None
    if debug:
        import cProfile
        profiler=cProfile.Profile()
    try:
        for name,label in phases.items():
            recorder.instrument(module,name,label,originals)
        import optimization_analytics
        recorder.instrument(optimization_analytics,'build_report','analytics_export',originals)
        if profiler:
            print('Optimizer debug: parent cProfile enabled; timings include profiler overhead.',flush=True)
            profiler.enable()
        return function(argv)
    finally:
        if profiler: profiler.disable()
        for owner,name,original in reversed(originals):
            setattr(owner,name,original)
        report=recorder.report()
        if profiler:
            import pstats
            report['parent_hot_functions']=sorted((dict(function=f'{file}:{line}:{name}',calls=calls,
                self_seconds=total,cumulative_seconds=cumulative)
                for (file,line,name),(_,calls,total,cumulative,_) in pstats.Stats(profiler).stats.items()),
                key=lambda r:r['self_seconds'],reverse=True)[:20]
        path=Path(output)
        path.parent.mkdir(parents=True,exist_ok=True)
        # Diagnostics never replace a campaign checkpoint or candidate result.
        if path.name in ('auto_state.json','best_params.json','hall_of_fame.json','temporal_state.json'):
            print(f'Optimizer diagnostics refused reserved production filename: {path}',file=sys.stderr)
        else:
            from optimization_persistence import write_json
            try:
                if path.exists():
                    previous=json.loads(path.read_text(encoding='utf-8'))
                    if previous.get('schema_version') != 1 or previous.get('production_decisions_modified') is not False:
                        raise ValueError('existing output is not an optimizer diagnostic report')
                write_json(path,report)
            except (OSError,ValueError,TypeError,AttributeError) as error:
                print(f'Optimizer diagnostics export failed: {error}',file=sys.stderr)


class CampaignWorkers:
    def __init__(self):
        self.pool = None
        self.capacity = 0
        self.report = dict(version=1, pools_created=0, worker_tasks=0, context_activations=0,
                           preparation_seconds=0., pool_start_seconds=0., worker_pids=[],
                           indicator_cache_hits=0, indicator_cache_misses=0, indicator_cache_evictions=0,
                           indicator_build_seconds=0., cache_telemetry_tasks=0, cache_telemetry_errors=0,
                           scope='observed worker elapsed and cache counters; not CPU utilization')

    def evaluate(self, function, tasks, context, workers, chunksize):
        if self.pool is None or workers > self.capacity:
            self.close()
            began = time.perf_counter()
            # Lazy context setup in each task carries the exact stage semantics;
            # no assumption that a broadcast visits every worker exactly once.
            self.pool = multiprocessing.Pool(workers)
            self.capacity = workers
            self.report['pools_created'] += 1
            self.report['pool_start_seconds'] += time.perf_counter() - began
        try:
            for evaluation, metrics in self.pool.imap_unordered(
                    function, ((context, task) for task in tasks), chunksize=chunksize):
                self.report['worker_tasks'] += 1
                pid = metrics['pid']
                if pid not in self.report['worker_pids']:
                    self.report['worker_pids'].append(pid)
                    self.report['worker_pids'].sort()
                for key in ('context_activations', 'preparation_seconds', 'indicator_cache_hits',
                            'indicator_cache_misses', 'indicator_cache_evictions', 'indicator_build_seconds',
                            'cache_telemetry_tasks', 'cache_telemetry_errors'):
                    self.report[key] += metrics.get(key, 0)
                yield evaluation
        except BaseException:
            self.close(terminate=True)
            raise

    def close(self, terminate=False):
        pool, self.pool = self.pool, None
        self.capacity = 0
        if pool is not None:
            try:
                pool.terminate() if terminate else pool.close()
            finally:
                pool.join()


def worker_session(function):
    @wraps(function)
    def wrapped(args, *positional, **kwargs):
        previous = getattr(args, '_campaign_workers', None)
        manager = CampaignWorkers()
        args._campaign_workers = manager
        failed = True
        try:
            result = function(args, *positional, **kwargs)
            failed = False
            return result
        finally:
            try:
                manager.close(terminate=failed)
            finally:
                if previous is None:
                    del args._campaign_workers
                else:
                    args._campaign_workers = previous
    return wrapped
