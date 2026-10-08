# Phase 10B — Runtime performance and debugging

**Decision: PARTIAL.** Exact MA speedup retained; the 20% end-to-end target was not reached. Trading, search, budgets, promotions and accounting are unchanged. Diagnostics are opt-in.

## Frozen workloads and method

Real BTC 15-minute data: 303,308 candles, 2018-01-01 through the completed 2026-09-01 boundary. Seed 42, MA full / Pulse quality profiles. Each run invokes the actual Auto CLI, including strict data audit, candidate generation, native execution, checkpointing, HOF, best parameters, and XLSX/analytics export. No Temporal audit is due in cycle 1. The representative workload is bounded at 128 proposals, not a claim to have benchmarked a full 2,000-candidate production cycle.

Small/medium runs retain the existing small-run protocol. Representative runs retain both Discovery rungs and three WF folds. Frozen requested budgets are 8/4/2/2, 32/8/4/2, and 128/32/16/8 (Discovery/Validation/Stress/Final); existing baseline guarantees can add aliases/candidates. Actual evaluation counts are reported below. Profiles, candidate plans and every economic result match.

Interleaved AB/BA repetitions use the saved pre-change EMA/ATR/RSI methods; all other implementation remains shared. This is frozen-kernel replay, not an entire historical checkout. Each observation retains its campaign code/data fingerprints. CPU profiling is excluded from timed comparisons. Cold means fresh process/feature caches, with ordinary OS caching; no OS cache purge is claimed. The external user campaign was never stopped. Background load remains a limitation.

Two initial pilots overlapped regression testing and are excluded. One diagnostic invocation omitted the explicit cycle limit, ran continuously under the documented resume contract, and was stopped. Its isolated folder and conservatively affected scaling trials are excluded. Replacement bounded runs provide the table below.

## End-to-end results

| Workload | Workers | Evaluations | Before median s | After median s | Improvement | Eval/s before | Eval/s after |
|---|---:|---:|---:|---:|---:|---:|---:|
| MA small | 1 | 16 | 21.975 | 20.059 | 8.72% | 0.728 | 0.798 |
| MA medium | 1 | 48 | 40.144 | 37.639 | 6.24% | 1.196 | 1.275 |
| MA representative | 1 | 274 | 106.321 | 98.330 | 7.52% | 2.577 | 2.787 |
| Pulse representative | 1 | 198 | 47.526 | 48.996 | -3.09% | 4.166 | 4.041 |

MA small/medium have three uncontended-by-our-tests samples per arm; representative MA has two, Pulse four. Full ranges and individual samples are in JSON. Pulse does not call the changed indicator methods: its small median slowdown is not evidence of a kernel regression, and its timing ranges overlap. No Pulse speedup is claimed.

Representative MA worker service: 67.332s → 59.125s. Sampled peak RSS: 419.5 → 417.8 MiB; no material memory improvement is claimed.

## Windows spawn scaling

| Workers | Wall s | Eval/s | Speedup vs 1 | Efficiency | Busy-service / allocated wall | Sampled peak RSS MiB |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 98.330 | 2.787 | 1.000 | 100.0% | 60.1% | 417.8 |
| 2 | 85.332 | 3.211 | 1.152 | 57.6% | 39.7% | 517.3 |
| 4 | 68.631 | 3.992 | 1.433 | 35.8% | 24.4% | 843.5 |
| 8 | 68.302 | 4.012 | 1.440 | 18.0% | 15.3% | 1415.8 |

Two clean full repetitions per worker count. Utilization is elapsed candidate service divided by total wall × configured workers; it is not hardware CPU utilization or a live active-worker count. Later stages cap workers to pending tasks. RSS sums parent/children at 100 ms intervals; it is a sampled peak, not an OS high-water mark. Scaling is limited by repeated stage startup, separate worker feature caches and serial analytics.

## Bottlenecks before and after

Inclusive component timers overlap: persistence is inside stages/reporting. Do not sum shares. CPU top-20 profiles and call counts are attached in the measurement JSON and profile text files.

| Component | Before s | After s | Before / total | Improvement |
|---|---:|---:|---:|---:|
| analytics_export | 24.574 | 24.790 | 23.1% | -0.9% |
| 1:discovery_rung_01 | 20.036 | 18.802 | 18.8% | 6.2% |
| 1:discovery | 17.219 | 15.438 | 16.2% | 10.3% |
| 1:discovery_rung_02 | 11.745 | 10.302 | 11.0% | 12.3% |
| 1:final | 9.012 | 6.856 | 8.5% | 23.9% |
| 1:validation | 6.043 | 5.788 | 5.7% | 4.2% |
| _run_research_preflight | 4.971 | 4.732 | 4.7% | 4.8% |
| 1:stress | 3.816 | 3.109 | 3.6% | 18.5% |
| _write_auto_reports | 3.007 | 3.185 | 2.8% | -5.9% |
| 1:walk_forward_fold_02 | 1.192 | 0.910 | 1.1% | 23.7% |
| 1:walk_forward_fold_01 | 1.080 | 0.948 | 1.0% | 12.2% |
| 1:walk_forward_fold_03 | 1.049 | 0.906 | 1.0% | 13.6% |
| _write_json | 0.874 | 0.928 | 0.8% | -6.2% |

## Accepted implementation

- `indicators.py`: float64 rounding uses exactly NumPy’s scale → rint → divide arithmetic. Python floats and other scalar dtypes keep built-in round. EMA feedback order, ATR’s unrounded seed, RSI smoothing, precision and scalar types are preserved.
- `--profile-optimize [JSON]`: aggregated parent phase/stage timers, candidate funnel, new/reused counts, rates, worker configuration, errors and best stage score. Flags are excluded from persisted configuration and configuration fingerprints. Unknown CPU/IPC/retry/RSS counters are null, not invented.
- `--debug-optimize`: parent cProfile hot functions plus JSON diagnostics; adds profiling overhead and remains off by default. It is not a child-process profiler.
- Progress includes candidates/min, stage-local recent-throughput ETA, configured workers and restored results. Checkpoint cadence and error logs are preserved.

## Debug classifications

**CONFIRMED BUGS:** No pre-existing economic/runtime correctness defect proven. A development defect where new diagnostic options entered the generic configuration serializer was corrected and covered by an on/off fingerprint-equivalence test before acceptance.

**CONFIRMED PERFORMANCE DEFECTS:** Repeated NumPy scalar round dispatch in parameter-dependent recursive indicators. Native profiling established the preparation hotspot; complete Auto timing establishes the modest end-to-end benefit. Analytics export is also a large confirmed cost, without a proven correctness defect.

**SUSPICIOUS BUT UNPROVEN:** Longer-campaign memory drift, pure IPC blocking, worker starvation, retry behavior after abrupt worker death and shared-memory benefits. No observed worker error/retry in the controlled probes; this does not prove crash recovery under injected failure.

**EXPECTED BEHAVIOR:** Per-worker/per-stage preload and bounded feature caches; same candidate on distinct windows is distinct evidence; old code/data fingerprints reject cross-version resume; omitted cycle limit means continuous work; nonfinite JSON tokens remain strings under the portable contract; empty analytical groups can emit NumPy warnings.

## Execution, caches, duplicates, persistence and IPC

Market data and strategy resolution already initialize once per worker, rather than per task. ATR/EMA/RSI are parameter-dependent and keep existing period/window cache keys; no incompatible data reuse, approximate indicator, reduced precision or financial formula was introduced. Funding clocks, shared runner/execution/accounting and strategy rules remain untouched.

The duplicate audit below uses effective canonical parameters and exact frozen windows, with row/result comparison. Generator rejection/alias counts are distinct from backtest execution. Discovery canonical aliases are reused under existing policy. Downstream same-configuration observations are documented rather than changing promotion/ranking semantics for a small cost opportunity. There is no new cross-stage or cross-campaign result cache.

Worker tasks are only candidate ID/parameters; immutable market/features are not sent for every task. Pool startup readiness below is first-worker readiness, not an all-worker barrier. Result transport residual cannot be separated reliably from imbalance and scheduling, so pure IPC seconds remain unknown.

| Strategy | Chunk | Cold features s (16 tasks) | Warm features s | First worker ready s |
|---|---:|---:|---:|---:|
| ma | 1 | 4.073 | 3.482 | 1.536 |
| ma | 4 | 4.131 | 3.247 | 1.540 |
| ma | 8 | 3.774 | 2.477 | 1.532 |
| pulse | 1 | 0.984 | 1.495 | 1.522 |
| pulse | 4 | 0.983 | 1.446 | 1.524 |
| pulse | 8 | 1.023 | 1.498 | 1.511 |

Three repeats per task granularity and strategy. MA warm-cache locality improved with larger chunks in this bounded pool; Pulse did not. Production batching is retained because this is not sufficient complete-funnel evidence to change defaults.

Parent JSON persistence is measured in the table (hundreds of atomic writes, relatively small share). Per-result flush, gzip compaction, portable serialization and resume safety are unchanged. No global GC change, logging suppression, shared memory, cache-key weakening, engine rewrite, or reduced stage workload was retained.

## Correctness and resume

All selected trials and clean 1/2/4/8-worker runs match five semantic hashes: complete candidate result rows, candidate/promotion plans, HOF, best parameters, and stage counts. Only measured durations, wall-clock timestamps and environment fingerprints are excluded. Financial metrics, scores, sample evidence and trade-duration metrics remain included. Sixteen additional native real-data evaluations match complete account ledgers, ordered decisions and positions before/after.

Same finalized-code resume: **0 new evaluations**, 9.675s, including strict preflight and regenerated analytics. No resume speedup is claimed because the corresponding clean pre-change resume measurement was not collected. Cross-code refusal was reproduced; no campaign was migrated and no fingerprint safety was weakened. All 8 Phase 9B.2 frozen files retain their original hashes.

**Regression: 754/754 baseline, 764/764 final.** Includes optimizer, execution/accounting, indicators, multiprocessing, resume/storage, Phase 9 and Phase 10A, plus ten new Phase 10B tests. Raw logs: `outputs/phase10b/baseline_tests.log` and `final_tests.log`. `git diff --check`: PASS.

## Limitations and Phase 10C preparation

No 20–30% speedup is claimed. Pulse has no demonstrated material gain. No true cold OS-cache, hardware CPU-counter, pure-IPC or multi-hundred-cycle drift result is claimed. Bounded cold/warm worker RSS and throughput are retained in JSON; cache warming/scheduling changes throughput and there is no proof of a resource leak.

Phase 10C should consume `optimizer_performance.json` for total/stage wall time, eval/s, configured workers, funnel, reuse and best stage score. Profile analytical aggregation before assuming XLSX zip writing is the bottleneck. Workbook row/sheet/chart counts, file sizes, writer-context times and zip-save times are in trial metrics; no workbook redesign occurred.

## Priority and decision

- P0: none.
- P1: no proven production correctness/runtime failure.
- P2: measured MA implementation inefficiency fixed; limited scaling/cache locality and substantial analytics cost documented. Further optimization requires matched end-to-end evidence.
- P3: diagnostic visibility and fingerprint-isolation tests; explicit benchmark exclusions and reporting limitations.

**Production economic/search behavior changed: NO. Implementation speed and progress display changed; debug/profiling output is opt-in. Phase decision: PARTIAL.** Retain the small exact optimization and observability. No optimizer-intelligence, trading, budget, ranking, Temporal or Phase 9 cohort change is justified here.

## Files

Inspected: `optimize.py`, `optimizer_cli.py`, `optimizer_progress.py`, `runtime_settings.py`, `optimizer_candidates.py`, `optimizer_discovery.py`, `optimizer_temporal.py`, `optimizer_selection.py`, `optimizer_learning.py`, `strategy_adapter.py`, `strategy_contract.py`, `strategy_workspace.py`, `optimize_resume.py`, `indicators.py`, `ma_strategy.py`, `ma_backtest.py`, `pulse_strategy.py`, `pulse_backtest.py`, `pulse_logic.py`, `backtest_runner.py`, `backtest_execution.py`, `trade_engine.py`, `financial_accounting.py`, `market_data.py`, `market_data_audit.py`, `strategy_output.py`, `optimization_persistence.py`, `optimization_analytics.py`, Phase 9 region tooling, existing runtime benchmark/tests, completed campaign plans/state and runtime reports.

Changed in this phase: `indicators.py`, `optimize.py`, `optimizer_cli.py`, `optimizer_progress.py`, new `optimizer_performance.py`; `tools/history/benchmark_phase10b.pyw`, `tools/history/run_phase10b_benchmarks.pyw`, `tools/history/probe_phase10b_workers.pyw`, `tools/history/report_phase10b.pyw`, `tools/history/verify_phase10.pyw`; `tests/test_phase10b_runtime.pyw`; this report, measurement JSON and two profile text artifacts. Pre-existing changes in strategy config/profile JSON and three old test files were preserved.

### Duplicate evidence: baseline_ma_representative_plain_1

Rows: 274; same-window effective duplicates: 2; identical duplicate result payloads: 2; duplicate service cost: 0.2045s.

Generator counts: `{"canonical_unique": 128, "canonicalized": 2474, "focused_selected": 0, "invalid": 2348, "material_region_proxy_count": 128, "previously_seen": 0, "proposed": 2476, "region_definition": "configured-domain bins; coverage proxy, not proven robust regions", "selected": 129, "sources": {"baseline": {"canonical_unique": 1, "proposed": 1}, "random": {"canonical_unique": 127, "proposed": 2475}}, "transferred_selected": 0}`

### Duplicate evidence: baseline_pulse_representative_1

Rows: 198; same-window effective duplicates: 0; identical duplicate result payloads: 0; duplicate service cost: 0.0000s.

Generator counts: `{"canonical_unique": 128, "canonicalized": 0, "focused_selected": 0, "invalid": 0, "material_region_proxy_count": 128, "previously_seen": 0, "proposed": 128, "region_definition": "configured-domain bins; coverage proxy, not proven robust regions", "selected": 128, "sources": {"baseline": {"canonical_unique": 1, "proposed": 1}, "random": {"canonical_unique": 127, "proposed": 127}}, "transferred_selected": 0}`
