# Phase 10D — Live Optimization UX, Progress & Logging

Decision: **PARTIAL**. Economic/search behavior changed: **NO / NO**.

The primary usability defect is addressed: Auto execution and standalone analytics now show real parent-observed work, with bounded normal output and elapsed heartbeats during opaque operations. No strategy, scoring, candidate generation, ranking, promotion, HOF, trading, cache key, checkpoint cadence or resume guard was changed. Remaining limits are listed below rather than claimed as implemented.

## Files inspected and changed

Inspected: `optimize.py`, `optimizer_cli.py`, `optimizer_progress.py`, `optimizer_learning.py`, `optimizer_performance.py`, `optimize_resume.py`, `campaign_evolution.py`, `optimization_analytics.py`, `optimization_persistence.py`, `analytics_dashboard.py`, `report_style.py`, existing progress/shutdown/Phase 10B/10C tests and benchmark tools, completed Phase 10C campaign fixtures and the interrupted-user-run metadata.

Changes in this phase:

| File | Change |
|---|---|
| `live_progress.py` | Parent-only event renderer, duration utility, rolling stage rate, heartbeat context, optional JSONL, bounded samples |
| `optimizer_cli.py` | Optional `--verbose-optimize` and `--runtime-events`; existing debug flag retained |
| `optimize_resume.py` | New display flags are invocation-local, not restored research/search policy |
| `optimize.py` | Auto stage observer, startup/completion headers, zero-new-evaluation message, live final analytics |
| `optimizer_progress.py` | No carriage returns in non-TTY loading logs |
| `optimization_persistence.py` | Optional measurable file/row loading callback; identical records |
| `optimization_analytics.py` | Optional live phases, parameter counts, save heartbeat, CLI status/quiet/events options |
| `analytics_dashboard.py` | Optional sheet-name feedback, no cell/ranking/chart changes |
| `tests/test_phase10d_live_ux.pyw` | 20 focused correctness/UX/isolation tests |
| `tests/test_optimizer_shutdown.py` | Verify additive reporting callback while preserving invocation expectations |
| `tools/history/verify_phase10.pyw` | Include new research-isolated tests |
| `tools/history/benchmark_phase10d.pyw`, `tools/history/run_phase10d.pyw`, `tools/history/report_phase10d.pyw` | Real replay, fingerprint-checked benchmark storage and measurements |

Pre-existing working-tree changes from earlier phases and editable strategy/profile settings were preserved. Diff statistics against HEAD also include earlier unfinished commits; they are not Phase 10D attribution.

## Previous and current behavior

Previously Auto printed repeated multi-line current/best/rejection blocks at the default cadence. Standalone analytics printed only the output path after finishing, including long lossless CSV compression and workbook serialization. A silent terminal could therefore look frozen.

The new central renderer observes already-completed parent results. It never orders candidates, runs evaluations, consumes optimizer RNG, supplies rankings, changes gates, or writes campaign state. Existing production code determines `is_new_best` using `_record_comparable_score`; display events only receive that decision. Score ties, missing scores, worse records and errors do not create NEW BEST events. A stage best remains a **stage-local comparable score**, not a trading approval or HOF winner.

| Mode | Console behavior |
|---|---|
| NORMAL | Startup, existing stage boundary/ranges, concise periodic counts/rate/ETA/reuse/errors, genuine stage best changes, completion |
| VERBOSE | NORMAL plus deterministic bounded representative details (approximately ten samples per 2000-result stage) |
| DEBUG | Existing opt-in parent cProfile plus bounded samples and configured worker initialization/chunksize details |
| `--log-every 0` | Disable Auto progress/best/sample events; errors remain on stderr |
| `--log-every 1–5` | Preserve legacy explicitly requested detailed test blocks and final-test output |

The default `log_every=10` and its existing checkpoint cadence are unchanged. Normal display independently throttles by count/time. No heavy terminal dependency, color requirement or cursor rewriting is introduced. Captured/CI/redirected logs use ordinary newline output. Library report calls remain quiet unless passed a progress observer.

### Real normal sample

```text
MAGNAL OPTIMIZER | ma | profile=full | AUTO
Workers configured: 1 | Seed: 42
Output: .../outputs/phase10d/normal_1_7add2471
NEW BEST [discovery] c000001-000008 | comparable score -17.66 | profit -0.01% | DD -14.56%
[discovery] 15/32 (46.9%) | 1.40 eval/s | elapsed 10.7s | ETA 12.1s | workers configured=1 | reused=0 | errors=0
DISCOVERY COMPLETE | 32 new | 0 restored | 19.0s
```

Negative results are not visually presented as economic success. Eligibility and promotion remain separate; existing subsequent stage plans are authoritative. No provisional promotion count is invented during Discovery.

Real small-MA and debug console captures are under `outputs/phase10d/*/console.log`; the two-worker console file now contains the subsequent same-version resume capture (the benchmark overwrites that log on resume). Initial two-worker timing/results remain in `metrics.json`. Completion reports cumulative evaluations/cycles/HOF and output path. Interrupted Auto still prints checkpoint success only after existing save calls succeed. Existing outer Ctrl+C cleanup remains intact.

## Throughput, ETA, workers, errors and samples

Stage throughput uses a rolling 30-second completion window, capped at 128 observations. Replayed rows are excluded from new-evaluation throughput. Remaining work is divided by measured rate; before a rate exists ETA says `calculating...`. Durations are displayed as seconds, `mm:ss`, or `hh:mm:ss`; values and stored financial precision are unchanged.

Counts advance after parent aggregation of completed evaluations, not task dispatch. Out-of-order candidate IDs do not become progress indexes. `workers configured` is explicitly a process configuration count, **not active utilization/liveness**. No retry, restart or cache-miss reason is fabricated. Errors include stage/candidate and retain stderr diagnostics even when progress is disabled. The optional event-file write failure warns once without turning into an economic rejection.

Sampling uses completed-index modulus with `ceil(total/10)`, without any RNG call. Tests preserve the global RNG state and input records exactly. NEW_BEST and throughput events can feed later dashboards through optional JSONL. These records use stage-local indices/elapsed time; they must not be interpreted as a single monotonic campaign-wide timeline without stage segmentation.

## Analytics UX and integrity

```powershell
python optimization_analytics.py "outputs/ma/optimize/2026_10_04_full_no_monthly_V2"
```

Now shows scanning/loading immediately after imports, actual completed result-file counts, row counts while reading large files, DataFrame construction, lossless export, candidate/rejection aggregation, parameter work, Pareto/window/cohort aggregation, snapshot preparation, individual worksheet names, formatting and ZIP serialization.

File percentages use actual enumerated files. Row counts inside a compressed file have an unknown total and therefore **no invented percent**. Parameter totals are actual cohort × key iterations. Worksheet names are shown as work starts; optional chart-data sheets make a premature universal `7/26` assertion inappropriate, so this implementation does not invent one. Opaque export/save phases emit elapsed heartbeats every 15 seconds, with no fake save percentage or ETA. Heartbeat threads stop/join on success, failure and interruption.

Standalone output is illustrated in `outputs/phase10d_analytics.txt`: 274 real archived observations, 26 sheets, seven charts, 13.7 seconds in this captured run; this is a UX capture, not a new reporting speed claim. Completion prints actual timing components and full XLSX path. `--quiet` suppresses progress; `--runtime-events PATH.jsonl` optionally records display events. Analytics interruption does not update optimizer state; partial reporting artifacts may remain, but the completed-report pointer is still published only after success.

Existing `report_performance.json`, AnalyticsSnapshot and optimizer performance metrics remain authoritative. No new analytics cache or no-op reuse is invented. A standalone report still rebuilds; optimizing its huge lossless output remains a separate task.

## Measured overhead and parity

Fixed real BTC MA workload: profile full, seed 42, 32 Discovery candidates, one bounded cycle, 47 total logical evaluations; stage dates and full hashes are in `phase_10d_measurements.json`. Three interleaved minimal/normal runs, one verbose, one debug, plus a two-worker normal execution.

| Mode | Workers | Repetitions | Median wall seconds | Observed difference from minimal |
|---|---:|---:|---:|---:|
| Minimal | 1 | 3 | 45.336 | — |
| NORMAL | 1 | 3 | 43.100 | -4.93% |
| VERBOSE | 1 | 1 | 40.456 | -10.76% |
| DEBUG including cProfile | 1 | 1 | 77.158 | +70.19% |
| NORMAL | 2 | 1 | 33.495 | Different worker count; not a logging overhead estimate |

Negative overhead figures are **noise, not logging speedups**. Regression/system activity overlapped and minor legacy-display/reporting repairs occurred during the initial batch. These observations do not establish a statistically isolated <2% NORMAL bound. No performance target is declared proven from microbenchmarks.

All nine runs have exactly the same five semantic hashes: candidate results, promotion plans, HOF, best_params and stage summaries. This includes serial vs two-worker execution. Reporting-only metadata, durations and changed repository code hashes are excluded; economic values are not rounded for comparison. Nine bounded runs executed 423 evaluations total. The same-version two-worker resume executed **zero new evaluations**, took 13.415 seconds including reporting, and preserved all five hashes.

A 2000-result deterministic simulated stream with nine genuine record-best events produces **30 NORMAL lines**, **100 VERBOSE/DEBUG lines**, and ten verbose samples. Five repeated observer measurements are in JSON. Simulation validates logging mechanics only; it is not optimizer-quality or real-runtime evidence. Longer stages emit additional truthful periodic/heartbeat lines; strict adversarial monotonically improving scores can naturally create many best events.

Optional event storage is default-off. Detailed `campaign.log` semantics are preserved; JSONL is an additional display-only stream, never loaded into surrogate history, importance, candidate plans, HOF, best_params or Temporal state. Resume fingerprint safety has not been loosened: an older-code campaign may still require evolution rather than same-folder resume.

## Regression and findings

The initial 785-test run found three display-contract failures introduced by this phase. Explicit `--log-every 1–5` detail compatibility was restored; the shutdown mock now checks the added observer and still verifies the original campaign and Excel setting. All 15 existing progress/shutdown tests and 20 new focused tests pass. The final suite passes **805 / 805 in 414.779 seconds**, including Phase 9, Phase 10A/B/C/D, optimizer, analytics, execution, storage and resume tests. Source identity is unchanged across that run. A real report rebuild also preserves all 25 protected campaign source/decision files. `git diff --check` passes (only existing LF/CRLF conversion warnings).

P0: none proven. P1: none proven. P2: confirmed silent long analytics operations and overly verbose default Auto detail. P3: duration formatting, non-TTY cleanup and reporting event schema.

**PARTIAL** reflects the lack of an isolated <2% representative overhead proof and the bounded Auto scope: generic/research evaluator paths retain their existing logging, worker liveness/retry telemetry is not instrumented, and save internals provide heartbeat rather than byte-level progress. These limits do not justify strategy/search modifications.

Recommended next step: a small isolated NORMAL-overhead measurement, then large-campaign lossless-export/XLSX serialization work with the new phase visibility. Do not expand optimizer intelligence or bypass fingerprint checks.
