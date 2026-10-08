"""Read completed benchmark evidence; publication performs zero backtests."""
import csv
import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import statistics
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
loader=importlib.machinery.SourceFileLoader('phase10b_hashes',str(ROOT/'tools/history/benchmark_phase10b.pyw'))
spec=importlib.util.spec_from_loader(loader.name,loader);benchmark=importlib.util.module_from_spec(spec);loader.exec_module(benchmark)


def read(name):return json.loads((ROOT/'outputs/phase10b'/name/'metrics.json').read_text())


def median(rows,key):return statistics.median(r[key] for r in rows)


def duplication(name):
    from phase9_research.regions import ParameterSpace
    from strategy_adapter import resolve_strategy
    from strategy_output import open_csv,dumps
    folder=ROOT/'outputs/phase10b'/name
    state=json.loads((folder/'auto_state.json').read_text());config=state['config']
    space=ParameterSpace(config['parameter_grid'],resolve_strategy(config['strategy']),config.get('base_tune') or {})
    collisions=[];same_result=0;rows=0;duplicate_seconds=0.
    for path in sorted((folder/'cycles/cycle_000001').glob('*_results.csv*')):
        keys={}
        with open_csv(path) as handle:
            for record in csv.DictReader(handle):
                rows+=1
                params=json.loads(record['parameters_json'])
                key=(record['range_start'],record['range_end'],dumps(space.canonical(params)))
                if key in keys:
                    previous=keys[key]
                    collisions.append(dict(stage=record['stage'],candidate_id=record['candidate_id'],
                                           previous_id=previous['candidate_id']))
                    same_result+=record['result_json']==previous['result_json']
                    duplicate_seconds+=float(record.get('duration_s',0) or 0)
                else:keys[key]=record
    generation=json.loads((folder/'cycles/cycle_000001/candidate_generation.json').read_text())
    aliases=[json.loads(p.read_text()) for p in (folder/'cycles/cycle_000001').glob('*_reuse.json')]
    return dict(rows=rows,same_window_effective_duplicates=collisions,duplicate_worker_service_seconds=duplicate_seconds,
                duplicate_results_identical=same_result,generation={k:v for k,v in generation.items() if k not in ('selection_provenance','selection_outcomes')},
                discovery_alias_manifests=aliases)


def main():
    from market_data_audit import fingerprint_code
    code_sha=fingerprint_code(ROOT,root=ROOT)
    data_sha=hashlib.sha256((ROOT/'data_candle/btc_15m_data_2018_to_2026.csv').read_bytes()).hexdigest()
    existing=ROOT/'docs/history/phase_10b_measurements.json'
    if existing.exists():
        frozen=json.loads(existing.read_text())
        if frozen.get('publication_code_sha256',code_sha)!=code_sha or frozen['experiment_identity']['data_sha256']!=data_sha:
            raise ValueError('Publication code/data identity changed; do not silently reinterpret completed measurements')
    definitions=[('MA small','ma','small',[2,3,5],[1,2,3]),
                 ('MA medium','ma','medium',[2,3,4],[1,2,3]),
                 ('MA representative','ma','representative_plain',[1,2],[1,2]),
                 ('Pulse representative','pulse','representative',[1,2,3,4],[1,2,3,4])]
    workloads=[];all_runs=[]
    for label,strategy,size,before_ids,after_ids in definitions:
        before=[read(f'baseline_{strategy}_{size}_{i}') for i in before_ids]
        after=[read(f'optimized_{strategy}_{size}_{i}') for i in after_ids]
        oracle=benchmark.hashes(ROOT/'outputs/phase10b'/f'baseline_{strategy}_{size}_{before_ids[0]}')
        parity={}
        for variant,indices,records in [('baseline',before_ids,before),('optimized',after_ids,after)]:
            for i,row in zip(indices,records):
                name=f'{variant}_{strategy}_{size}_{i}'
                saved_state=json.loads((ROOT/'outputs/phase10b'/name/'auto_state.json').read_text())
                recorded=saved_state.get('temporal_fingerprints',{})
                assert recorded['data_sha256']==data_sha,(name,'data mismatch')
                row['recorded_code_fingerprints']=recorded
                hashes=benchmark.hashes(ROOT/'outputs/phase10b'/name)
                parity[name]={k:v==oracle[k] for k,v in hashes.items()}
                assert all(parity[name].values()),(name,parity[name])
                all_runs.append(dict(run_id=name,**{k:v for k,v in row.items() if k not in ('memory_samples','hashes')}))
        old,new=median(before,'total_wall_seconds'),median(after,'total_wall_seconds')
        workloads.append(dict(workload=label,strategy=strategy,candidates=before[0]['count'],workers=1,
            evaluations=before[0]['evaluations'],before_median_seconds=old,after_median_seconds=new,
            improvement_percent=100*(1-new/old),speedup=old/new,
            evaluations_per_second_before=before[0]['evaluations']/old,
            evaluations_per_second_after=after[0]['evaluations']/new,
            before_seconds=[r['total_wall_seconds'] for r in before],after_seconds=[r['total_wall_seconds'] for r in after],
            service_before=median(before,'worker_service_seconds'),service_after=median(after,'worker_service_seconds'),
            peak_memory_before_mb=median(before,'peak_memory_mb'),peak_memory_after_mb=median(after,'peak_memory_mb'),
            semantic_hashes=oracle,all_parity=parity))
    one=[read(f'optimized_ma_representative_plain_{i}') for i in (1,2)]
    scaling=[]
    for workers,ids in ((1,None),(2,(3,4)),(4,(2,3)),(8,(1,2))):
        trials=one if workers==1 else [read(f'scaling_ma_w{workers}_{i}') for i in ids]
        for i,row in enumerate(trials):
            folder=(ROOT/'outputs/phase10b'/f'optimized_ma_representative_plain_{i+1}' if workers==1 else
                    ROOT/'outputs/phase10b'/f'scaling_ma_w{workers}_{ids[i]}')
            assert benchmark.hashes(folder)==workloads[2]['semantic_hashes'],('scaling parity',workers)
        wall=median(trials,'total_wall_seconds');speed=median(one,'total_wall_seconds')/wall
        scaling.append(dict(workers=workers,wall_seconds=wall,evaluations_per_second=274/wall,
            speedup_vs_one=speed,parallel_efficiency=speed/workers,
            peak_memory_mb=median(trials,'peak_memory_mb'),worker_utilization=median(trials,'worker_utilization'),
            repetitions=2,exact_parity=True))
    probe=json.loads((ROOT/'outputs/phase10b/worker_probe.json').read_text())
    ledger=json.loads((ROOT/'outputs/phase10b/native_parity.json').read_text())
    protected=json.loads((ROOT/'outputs/phase10b/protected_phase9_hashes.json').read_text())
    protected_ok=all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==expected for p,expected in protected.items())
    assert protected_ok
    resume=json.loads((ROOT/'outputs/phase10b/baseline_ma_small_5/resume_metrics.json').read_text())
    assert resume['new_evaluations_executed']==0
    diagnostics=json.loads((ROOT/'outputs/phase10b/diagnostic_ma_small/optimizer_performance.json').read_text())
    ma_before=[read(f'baseline_ma_representative_plain_{i}') for i in (1,2)]
    ma_after=one
    breakdown=[]
    for key in ma_before[0]['stage_times']:
        old=statistics.median(r['stage_times'][key]['wall_seconds'] for r in ma_before)
        new=statistics.median(r['stage_times'][key]['wall_seconds'] for r in ma_after)
        breakdown.append(dict(component=key,before_seconds=old,after_seconds=new,
                              before_share=old/workloads[2]['before_median_seconds'],improvement_percent=100*(1-new/old)))
    for key in ('analytics_export','_run_research_preflight','_write_auto_reports','_write_json'):
        old=statistics.median(r['components'][key]['seconds'] for r in ma_before)
        new=statistics.median(r['components'][key]['seconds'] for r in ma_after)
        breakdown.append(dict(component=key,before_seconds=old,after_seconds=new,
                              before_share=old/workloads[2]['before_median_seconds'],improvement_percent=100*(1-new/old)))
    batch=[]
    for strategy,row in probe.items():
        for chunk in (1,4,8):
            trials=[t for t in row['trials'] if t['chunksize']==chunk]
            batch.append(dict(strategy=strategy,chunksize=chunk,repetitions=3,
                cold_features_seconds=statistics.median(t['passes'][0]['wall_seconds'] for t in trials),
                warm_features_seconds=statistics.median(t['passes'][1]['wall_seconds'] for t in trials),
                first_worker_ready_seconds=statistics.median(t['first_worker_ready_seconds'] for t in trials)))
    dead={name:duplication(name) for name in ('baseline_ma_representative_plain_1','baseline_pulse_representative_1')}
    measurement=dict(schema_version=1,publication_code_sha256=code_sha,decision='PARTIAL',economic_search_behavior_changed=False,
        implementation_optimized=True,baseline_tests=754,final_tests=764,git_diff_check='PASS',
        experiment_identity=dict(seed=42,timeframe='15m',data_sha256=hashlib.sha256((ROOT/'data_candle/btc_15m_data_2018_to_2026.csv').read_bytes()).hexdigest(),
            baseline_kernel_sha256=hashlib.sha256((ROOT/'outputs/phase10b/baseline_indicators.pyw').read_bytes()).hexdigest(),
            policy='phase10b-frozen-three-kernel-interleaved-v1',
            windows=dict(discovery=['2025-12-01','2026-09-01'],validation=['2025-09-01','2025-12-01'],
                         stress=['2025-06-01','2025-09-01'],final=['2025-09-01','2026-09-01']),
            environment='Windows spawn; 8 physical / 16 logical cores; 31.3 GiB RAM; external campaign left running'),
        excluded_trials=dict(baseline_ma_small_1='baseline-suite overlap',baseline_ma_medium_1='baseline-suite overlap',
            baseline_ma_small_4='diagnostic invocation subsequently continued this isolated campaign',
            scaling_ma_w2_1='unbounded owned diagnostic overlap',scaling_ma_w2_2='unbounded owned diagnostic overlap',
            scaling_ma_w4_1='conservative diagnostic-overlap exclusion',baseline_ma_representative_1='cProfile overhead'),
        workloads=workloads,scaling=scaling,component_breakdown=breakdown,worker_probe=probe,batching=batch,
        native_ledger_and_order_parity=ledger,duplicate_audit=dead,
        same_code_resume=dict(new_evaluations=0,wall_seconds=resume['total_wall_seconds'],
            cross_code_resume='Existing strict code/data mismatch rejection retained; observed during development'),
        phase9_frozen_files_unchanged=protected_ok,protected_file_count=len(protected),
        diagnostic_example=diagnostics,complete_trial_metrics=all_runs,
        unavailable=['true cold OS-cache timing','hardware CPU counters','pure IPC separation','long campaign drift beyond bounded workload'],
        recommendation='Retain exact rounding optimization and opt-in diagnostics. Profile analytics aggregation for Phase 10C; no search/strategy/policy change.')
    docs=ROOT/'docs';docs.mkdir(exist_ok=True)
    (docs/'phase_10b_measurements.json').write_text(json.dumps(measurement,indent=2),encoding='utf-8')
    lines=['# Phase 10B — Runtime performance and debugging','',
        '**Decision: PARTIAL.** Exact MA speedup retained; the 20% end-to-end target was not reached. Trading, search, budgets, promotions and accounting are unchanged. Diagnostics are opt-in.',
        '', '## Frozen workloads and method','',
        'Real BTC 15-minute data: 303,308 candles, 2018-01-01 through the completed 2026-09-01 boundary. Seed 42, MA full / Pulse quality profiles. Each run invokes the actual Auto CLI, including strict data audit, candidate generation, native execution, checkpointing, HOF, best parameters, and XLSX/analytics export. No Temporal audit is due in cycle 1. The representative workload is bounded at 128 proposals, not a claim to have benchmarked a full 2,000-candidate production cycle.',
        '', 'Small/medium runs retain the existing small-run protocol. Representative runs retain both Discovery rungs and three WF folds. Frozen requested budgets are 8/4/2/2, 32/8/4/2, and 128/32/16/8 (Discovery/Validation/Stress/Final); existing baseline guarantees can add aliases/candidates. Actual evaluation counts are reported below. Profiles, candidate plans and every economic result match.',
        '', 'Interleaved AB/BA repetitions use the saved pre-change EMA/ATR/RSI methods; all other implementation remains shared. This is frozen-kernel replay, not an entire historical checkout. Each observation retains its campaign code/data fingerprints. CPU profiling is excluded from timed comparisons. Cold means fresh process/feature caches, with ordinary OS caching; no OS cache purge is claimed. The external user campaign was never stopped. Background load remains a limitation.',
        '', 'Two initial pilots overlapped regression testing and are excluded. One diagnostic invocation omitted the explicit cycle limit, ran continuously under the documented resume contract, and was stopped. Its isolated folder and conservatively affected scaling trials are excluded. Replacement bounded runs provide the table below.',
        '', '## End-to-end results','', '| Workload | Workers | Evaluations | Before median s | After median s | Improvement | Eval/s before | Eval/s after |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for w in workloads:
        lines.append(f"| {w['workload']} | 1 | {w['evaluations']} | {w['before_median_seconds']:.3f} | {w['after_median_seconds']:.3f} | {w['improvement_percent']:.2f}% | {w['evaluations_per_second_before']:.3f} | {w['evaluations_per_second_after']:.3f} |")
    lines += ['', 'MA small/medium have three uncontended-by-our-tests samples per arm; representative MA has two, Pulse four. Full ranges and individual samples are in JSON. Pulse does not call the changed indicator methods: its small median slowdown is not evidence of a kernel regression, and its timing ranges overlap. No Pulse speedup is claimed.',
        '', f"Representative MA worker service: {workloads[2]['service_before']:.3f}s → {workloads[2]['service_after']:.3f}s. Sampled peak RSS: {workloads[2]['peak_memory_before_mb']:.1f} → {workloads[2]['peak_memory_after_mb']:.1f} MiB; no material memory improvement is claimed.",
        '', '## Windows spawn scaling','', '| Workers | Wall s | Eval/s | Speedup vs 1 | Efficiency | Busy-service / allocated wall | Sampled peak RSS MiB |',
        '|---:|---:|---:|---:|---:|---:|---:|']
    for s in scaling:
        lines.append(f"| {s['workers']} | {s['wall_seconds']:.3f} | {s['evaluations_per_second']:.3f} | {s['speedup_vs_one']:.3f} | {100*s['parallel_efficiency']:.1f}% | {100*s['worker_utilization']:.1f}% | {s['peak_memory_mb']:.1f} |")
    lines += ['', 'Two clean full repetitions per worker count. Utilization is elapsed candidate service divided by total wall × configured workers; it is not hardware CPU utilization or a live active-worker count. Later stages cap workers to pending tasks. RSS sums parent/children at 100 ms intervals; it is a sampled peak, not an OS high-water mark. Scaling is limited by repeated stage startup, separate worker feature caches and serial analytics.',
        '', '## Bottlenecks before and after','', 'Inclusive component timers overlap: persistence is inside stages/reporting. Do not sum shares. CPU top-20 profiles and call counts are attached in the measurement JSON and profile text files.',
        '', '| Component | Before s | After s | Before / total | Improvement |','|---|---:|---:|---:|---:|']
    for b in sorted(breakdown,key=lambda b:b['before_seconds'],reverse=True):
        lines.append(f"| {b['component']} | {b['before_seconds']:.3f} | {b['after_seconds']:.3f} | {100*b['before_share']:.1f}% | {b['improvement_percent']:.1f}% |")
    lines += ['', '## Accepted implementation','',
        '- `indicators.py`: float64 rounding uses exactly NumPy’s scale → rint → divide arithmetic. Python floats and other scalar dtypes keep built-in round. EMA feedback order, ATR’s unrounded seed, RSI smoothing, precision and scalar types are preserved.',
        '- `--profile-optimize [JSON]`: aggregated parent phase/stage timers, candidate funnel, new/reused counts, rates, worker configuration, errors and best stage score. Flags are excluded from persisted configuration and configuration fingerprints. Unknown CPU/IPC/retry/RSS counters are null, not invented.',
        '- `--debug-optimize`: parent cProfile hot functions plus JSON diagnostics; adds profiling overhead and remains off by default. It is not a child-process profiler.',
        '- Progress includes candidates/min, stage-local recent-throughput ETA, configured workers and restored results. Checkpoint cadence and error logs are preserved.',
        '', '## Debug classifications','',
        '**CONFIRMED BUGS:** No pre-existing economic/runtime correctness defect proven. A development defect where new diagnostic options entered the generic configuration serializer was corrected and covered by an on/off fingerprint-equivalence test before acceptance.',
        '', '**CONFIRMED PERFORMANCE DEFECTS:** Repeated NumPy scalar round dispatch in parameter-dependent recursive indicators. Native profiling established the preparation hotspot; complete Auto timing establishes the modest end-to-end benefit. Analytics export is also a large confirmed cost, without a proven correctness defect.',
        '', '**SUSPICIOUS BUT UNPROVEN:** Longer-campaign memory drift, pure IPC blocking, worker starvation, retry behavior after abrupt worker death and shared-memory benefits. No observed worker error/retry in the controlled probes; this does not prove crash recovery under injected failure.',
        '', '**EXPECTED BEHAVIOR:** Per-worker/per-stage preload and bounded feature caches; same candidate on distinct windows is distinct evidence; old code/data fingerprints reject cross-version resume; omitted cycle limit means continuous work; nonfinite JSON tokens remain strings under the portable contract; empty analytical groups can emit NumPy warnings.',
        '', '## Execution, caches, duplicates, persistence and IPC','',
        'Market data and strategy resolution already initialize once per worker, rather than per task. ATR/EMA/RSI are parameter-dependent and keep existing period/window cache keys; no incompatible data reuse, approximate indicator, reduced precision or financial formula was introduced. Funding clocks, shared runner/execution/accounting and strategy rules remain untouched.',
        '', 'The duplicate audit below uses effective canonical parameters and exact frozen windows, with row/result comparison. Generator rejection/alias counts are distinct from backtest execution. Discovery canonical aliases are reused under existing policy. Downstream same-configuration observations are documented rather than changing promotion/ranking semantics for a small cost opportunity. There is no new cross-stage or cross-campaign result cache.',
        '', 'Worker tasks are only candidate ID/parameters; immutable market/features are not sent for every task. Pool startup readiness below is first-worker readiness, not an all-worker barrier. Result transport residual cannot be separated reliably from imbalance and scheduling, so pure IPC seconds remain unknown.',
        '', '| Strategy | Chunk | Cold features s (16 tasks) | Warm features s | First worker ready s |','|---|---:|---:|---:|---:|']
    for b in batch:
        lines.append(f"| {b['strategy']} | {b['chunksize']} | {b['cold_features_seconds']:.3f} | {b['warm_features_seconds']:.3f} | {b['first_worker_ready_seconds']:.3f} |")
    lines += ['', 'Three repeats per task granularity and strategy. MA warm-cache locality improved with larger chunks in this bounded pool; Pulse did not. Production batching is retained because this is not sufficient complete-funnel evidence to change defaults.',
        '', 'Parent JSON persistence is measured in the table (hundreds of atomic writes, relatively small share). Per-result flush, gzip compaction, portable serialization and resume safety are unchanged. No global GC change, logging suppression, shared memory, cache-key weakening, engine rewrite, or reduced stage workload was retained.',
        '', '## Correctness and resume','',
        'All selected trials and clean 1/2/4/8-worker runs match five semantic hashes: complete candidate result rows, candidate/promotion plans, HOF, best parameters, and stage counts. Only measured durations, wall-clock timestamps and environment fingerprints are excluded. Financial metrics, scores, sample evidence and trade-duration metrics remain included. Sixteen additional native real-data evaluations match complete account ledgers, ordered decisions and positions before/after.',
        '', f'Same finalized-code resume: **0 new evaluations**, {resume["total_wall_seconds"]:.3f}s, including strict preflight and regenerated analytics. No resume speedup is claimed because the corresponding clean pre-change resume measurement was not collected. Cross-code refusal was reproduced; no campaign was migrated and no fingerprint safety was weakened. All {len(protected)} Phase 9B.2 frozen files retain their original hashes.',
        '', '**Regression: 754/754 baseline, 764/764 final.** Includes optimizer, execution/accounting, indicators, multiprocessing, resume/storage, Phase 9 and Phase 10A, plus ten new Phase 10B tests. Raw logs: `outputs/phase10b/baseline_tests.log` and `final_tests.log`. `git diff --check`: PASS.',
        '', '## Limitations and Phase 10C preparation','',
        'No 20–30% speedup is claimed. Pulse has no demonstrated material gain. No true cold OS-cache, hardware CPU-counter, pure-IPC or multi-hundred-cycle drift result is claimed. Bounded cold/warm worker RSS and throughput are retained in JSON; cache warming/scheduling changes throughput and there is no proof of a resource leak.',
        '', 'Phase 10C should consume `optimizer_performance.json` for total/stage wall time, eval/s, configured workers, funnel, reuse and best stage score. Profile analytical aggregation before assuming XLSX zip writing is the bottleneck. Workbook row/sheet/chart counts, file sizes, writer-context times and zip-save times are in trial metrics; no workbook redesign occurred.',
        '', '## Priority and decision','',
        '- P0: none.', '- P1: no proven production correctness/runtime failure.',
        '- P2: measured MA implementation inefficiency fixed; limited scaling/cache locality and substantial analytics cost documented. Further optimization requires matched end-to-end evidence.',
        '- P3: diagnostic visibility and fingerprint-isolation tests; explicit benchmark exclusions and reporting limitations.',
        '', '**Production economic/search behavior changed: NO. Implementation speed and progress display changed; debug/profiling output is opt-in. Phase decision: PARTIAL.** Retain the small exact optimization and observability. No optimizer-intelligence, trading, budget, ranking, Temporal or Phase 9 cohort change is justified here.',
        '', '## Files','',
        'Inspected: `optimize.py`, `optimizer_cli.py`, `optimizer_progress.py`, `runtime_settings.py`, `optimizer_candidates.py`, `optimizer_discovery.py`, `optimizer_temporal.py`, `optimizer_selection.py`, `optimizer_learning.py`, `strategy_adapter.py`, `strategy_contract.py`, `strategy_workspace.py`, `optimize_resume.py`, `indicators.py`, `ma_strategy.py`, `ma_backtest.py`, `pulse_strategy.py`, `pulse_backtest.py`, `pulse_logic.py`, `backtest_runner.py`, `backtest_execution.py`, `trade_engine.py`, `financial_accounting.py`, `market_data.py`, `market_data_audit.py`, `strategy_output.py`, `optimization_persistence.py`, `optimization_analytics.py`, Phase 9 region tooling, existing runtime benchmark/tests, completed campaign plans/state and runtime reports.',
        '', 'Changed in this phase: `indicators.py`, `optimize.py`, `optimizer_cli.py`, `optimizer_progress.py`, new `optimizer_performance.py`; `tools/history/benchmark_phase10b.pyw`, `tools/history/run_phase10b_benchmarks.pyw`, `tools/history/probe_phase10b_workers.pyw`, `tools/history/report_phase10b.pyw`, `tools/history/verify_phase10.pyw`; `tests/test_phase10b_runtime.pyw`; this report, measurement JSON and two profile text artifacts. Pre-existing changes in strategy config/profile JSON and three old test files were preserved.', '']
    for name,audit in dead.items():
        lines += [f'### Duplicate evidence: {name}','',f"Rows: {audit['rows']}; same-window effective duplicates: {len(audit['same_window_effective_duplicates'])}; identical duplicate result payloads: {audit['duplicate_results_identical']}; duplicate service cost: {audit['duplicate_worker_service_seconds']:.4f}s.",
                  '',f"Generator counts: `{json.dumps(audit['generation'],sort_keys=True)}`",'']
    (docs/'PHASE_10B_RUNTIME_PERFORMANCE.md').write_text('\n'.join(lines),encoding='utf-8')
    for variant in ('baseline','optimized'):
        text=[]
        for strategy,row in probe.items():
            text.append(strategy+' — process-CPU cProfile; overhead excluded from throughput')
            for r in sorted(row['profiles'][variant],key=lambda r:r['cpu_seconds'],reverse=True)[:20]:
                text.append(f"{r['function']} calls={r['calls']} self={r['cpu_seconds']:.6f} cumulative={r['cumulative_seconds']:.6f}")
        (docs/f'phase_10b_profile_{"before" if variant=="baseline" else "after"}.txt').write_text('\n'.join(text)+'\n',encoding='utf-8')
    print(json.dumps(dict(workloads=workloads,scaling=scaling,decision='PARTIAL'),indent=2))


if __name__=='__main__':main()
