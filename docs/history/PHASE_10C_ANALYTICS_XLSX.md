# Phase 10C — Analytics Performance + XLSX Dashboard

Production economic behavior changed: **NO**.
Production search behavior changed: **NO**.

Reporting remains a consumer of optimizer decisions. No strategy, scoring, promotion, candidate identity, HOF, best_params, execution, financial, sample, Temporal or Phase 9 prospective-cohort change is included.

## Architecture

Before: lossless source loading → canonical research metrics → repeated per-parameter/bin normalization and subset summaries → analytical CSV/JSON → 12 legacy Excel summaries.

After: the same source/ranking definitions → one analytical pass with session-local cohort/bin reuse → AnalyticsSnapshot → additive structured JSON, Dashboard, decision views and chart ranges. The 11 analytical CSVs, research selections, original optimizer finalists and 12 legacy sheets remain. Reporting state never feeds optimizer learning or decisions.

Inspected: optimization_analytics.py, optimization_persistence.py, optimization_ranking.py, optimizer_selection.py, optimizer_performance.py, report_style.py, existing analytics tests, Phase 10B benchmark/profiling helpers and real campaign result/generation/funnel/budget records.

Changed: optimization_analytics.py, optimization_persistence.py, report_style.py, optimizer_performance.py, tools/history/verify_phase10.pyw, tests/ma_parity_support.py, tests/test_tactical_balance_growth.py.

Added: analytics_dashboard.py, tests/test_phase10c_analytics.pyw, tools/history/benchmark_phase10c.pyw, tools/history/run_phase10c_benchmarks.pyw, tools/history/full_run_phase10c.pyw, tools/history/freeze_phase10c_execution.pyw, tools/history/report_phase10c.pyw, this report and phase_10c_measurements.json.

Existing unrelated dirty Phase 9/10A/10B changes were preserved. Other execution/profile edits occurred during this task; benchmark execution was frozen into a separate source snapshot so both reporting arms used identical code.

## Measurement protocol

Real completed MA and Pulse Auto-cycle sources from Phase 10B were copied without changing economic inputs. A larger archive uses the **first three completed cycles**, 12,900 evaluation rows, from 2026_10_01_no_monthly_v2. Its root HOF is intentionally absent because the full-campaign HOF extends beyond that declared prefix. It is not a full-archive or reconstructed-HOF claim.

Sequential interleaved before/after reporting: three repetitions for MA and Pulse, two for the archive. Each subprocess starts fresh; OS filesystem cache is not forcibly evicted. Profiled runs are excluded from timing comparisons. All analytical outputs and full results are retained. Experiment identity hashes reporting code and frozen source files; mismatch prevents silent reuse.

Reproduce/reverify with:

    python tools/history/run_phase10c_benchmarks.pyw
    python outputs/phase10c/execution_snapshot_v2/tools/history/full_run_phase10c.pyw after after_2 --resume
    python tools/history/verify_phase10.pyw
    python tools/history/report_phase10c.pyw
    git diff --check

Compatible reporting benchmark records and completed optimizer stages are reused. Raw source copies, baseline reporter sources, execution freeze and measured repetitions are preserved under outputs/phase10c/. No completed original campaign is rewritten.

<!-- MEASURED_TABLES -->

| Workload | Rows | Analytics/export before → after | XLSX build before → after | Save before → after | Total before → after | Improvement |
|---|---:|---:|---:|---:|---:|---:|
| MA | 274 | 22.98 → 10.15 s | 0.33 → 1.48 s | 0.49 → 2.69 s | 23.79 → 14.32 s | 39.8% |
| PULSE | 198 | 5.88 → 3.40 s | 0.12 → 0.51 s | 0.16 → 0.97 s | 6.16 → 4.88 s | 20.9% |
| ARCHIVE | 12,900 | 106.19 → 91.76 s | 0.50 → 7.75 s | 0.66 → 11.92 s | 107.35 → 111.43 s | -3.8% |

| Workbook | Before sheets/charts | After sheets/charts/tables | Before size | After size |
|---|---:|---:|---:|---:|
| MA | 12/0 | 26/7/13 | 197 KiB | 1387 KiB |
| PULSE | 12/0 | 26/7/13 | 53 KiB | 534 KiB |
| ARCHIVE | 12/0 | 25/5/12 | 287 KiB | 16017 KiB |

| MA component | Before seconds | After seconds | Before share |
|---|---:|---:|---:|
| parameter_analysis | 21.142 | 8.351 | 88.9% |
| other | 0.838 | 0.976 | 3.5% |
| load_candidates | 0.507 | 0.337 | 2.1% |
| xlsx_save | 0.486 | 2.691 | 2.0% |
| export_candidates | 0.365 | 0.367 | 1.5% |
| xlsx_build | 0.325 | 1.480 | 1.4% |
| direction_leaders | 0.101 | 0.100 | 0.4% |
| pareto_frontier | 0.019 | 0.012 | 0.1% |
| rejection_funnel | 0.005 | 0.005 | 0.0% |

<!-- END_MEASURED_TABLES -->

Analytics/export time is total reporting minus XLSX build and save. These differences of medians are not separate measurements of every low-level subphase. Instrumented components cover source load/normalization, lossless export, parameter analytics, directional selection, Pareto, rejection funnel and workbook build/save. Other work includes cohort/cycle/window summaries, JSON, snapshot and dispatch overhead. Grouping/sorting and cell formatting are included in their owning components, not double-counted as independent time.

## Profiling and accepted optimizations

The original representative MA CPU profile recorded 69.7 profiled seconds, of which parameter analysis took 63.5 cumulative seconds. It performed 6,413 summary calls, 37,128 numeric-normalization calls and 159,263 Series constructions. Profiling itself increases runtime; cumulative child timings overlap and must not be added. Raw profiles are in outputs/phase10c/.

The final after-profile is outputs/phase10c/ma_after_profile.txt. It validates call counts and the remaining hot paths; its timings are excluded from controlled benchmark medians. It ran alongside regression, so its elapsed time must not be compared as an end-to-end speed claim.

Confirmed performance defects:

- Repeated target normalization and DataFrame/Series construction for every parameter and bin.
- Recomputing identical parameter vectors/bin memberships within one comparable cohort.
- Eagerly constructing an unused fallback Series in ordinary numeric lookups.
- Repeated parsing of identical scalar strings; the archive profile contained millions of scalar JSON parses.

Implemented:

- Normalize target metrics once per cohort; cache identical parameter vectors and bin memberships only within that report pass.
- Use indexed numeric arrays for safe cohorts, retaining subset-specific pandas conversion for heterogeneous object columns. Reduction arithmetic/order, nonfinite/missing behavior and exact metrics remain tested.
- Avoid eagerly constructing the numeric fallback Series.
- A bounded 4,096-entry report-local cache for short immutable scalar strings. Mutable nested JSON is independently decoded; no payload aliasing or persistent cross-fingerprint cache.
- Reuse canonical tables for summaries/charts; shared workbook formats, table styles, bounded series and lazy Excel imports.

Rejected:

- Approximate reductions, altered ranking, persistent analytical caches and a new writer architecture without matched evidence.
- Duplicating full trade payloads or hundreds of tune columns in Excel.
- A fully expanded wide archive workbook: it made reporting materially slower. Instead, large All Results tables retain primary scalar columns and effective parameters, packing secondary scalar fields as typed JSON above 250,000 cells.
- Dense charts for every parameter or unsupported sparse parameter-pair heatmaps.

The new workbook is **larger and more expensive to build/save** than the old bounded-summary workbook. MA computation savings compensate; Pulse gains are smaller. The final archive medians show a small reporting regression and substantial repetition variability. Its newly comprehensive Excel data costs more to write than the old bounded summaries. The workbook-only preferred runtime target was not met. No previous analytical output was removed.

## Whole optimizer parity

Two interleaved repetitions per arm use frozen current execution/profile sources, one worker, seed 42, 128 requested candidates and 277 actual evaluations. Dates and Discovery rungs/Validation/Stress/WF/Final budgets are unchanged between arms. No reporting replay executes new backtests.

Historical reference: Phase 10B 98.330 seconds, pre-10B 106.321 seconds, **274** evaluations. The frozen current source/profile has **277** evaluations. These historical numbers are context, not a matched cumulative speedup. Exact cumulative improvement versus pre-10B is not established.

All full-run candidate results, promotions, stage summaries, HOF and best_params hashes are compared across repetitions. Source campaign byte hashes and the eight protected Phase 9 artifact hashes are checked. Unchanged execution timing still varies between repetitions; do not attribute the entire end-to-end difference to reporting.

Fingerprint policy and mismatch guards are unchanged. The existing repository-wide recursive Python code fingerprint naturally changes when reporting code or tests change; it also includes Python source snapshots under outputs. Resume proof here is **same frozen code/environment**, not a claim that an old-code campaign can bypass its mismatch guard. No historical fingerprint/cache migration or reinterpretation was performed.

## Workbook design

The standard filename remains report/optimization_report.xlsx.

First sheets: Dashboard, Top Candidates, Optimization Progress, Stage Funnel, Parameter Analysis, Parameter Importance, Monthly Performance, Long vs Short, Runtime Performance, Diagnostics. All Results and all legacy analytical views remain available.

Dashboard KPI inventory: strategy, profile, canonical best candidate and score, Final profit/drawdown/win rate/closed trades, unique configurations, evaluated rows, HOF count, workers, recorded elapsed runtime, evaluations/sec, reuse count and report identity. Missing metrics are **NA**, not invented zeros. Triage and directional sample statuses are visible beside the winner.

Dashboard charts:

- Retained-HOF best score by cycle; when unavailable, explicitly labeled best stage objective. Discarded historical HOF cannot be reconstructed.
- Top canonical optimizer candidates.
- Logical funnel, preserving eligibility versus actual promotion and distinguishing WF candidates from fold observations.
- Profit versus drawdown in one comparable stage/window, canonical duplicates removed for visualization.
- Structured recorded stage runtime.
- Supported cohort-specific research-score parameter importance.

Monthly Performance adds best-candidate Final monthly returns. Returns are fractions; partial months are retained and explicitly scoped. Monthly trades/drawdown are not invented or summed across overlapping stages.

Generated in the logical funnel counts selected candidate-plan entries. Raw proposal and canonical-unique counts are separate columns in Optimization Progress; invalid-proposal counts use the raw proposal unit. They must not be compared as though all three denominators were identical.

Top Candidates uses the production comparator, never research robust score. Final economic/sample/directional metrics and existing stage scores are supporting evidence. Parameter Analysis reuses exact grouped support/score/profit/drawdown and exploratory stability tables. Parameter importance is descriptive and cohort-specific, not causal or automatically surrogate importance.

Runtime Performance consumes structured Phase 10B telemetry or persisted compute budgets. An injected live snapshot labels elapsed time **before report**; final total is published by the performance recorder. Historical budget data does not fabricate live total/cache/worker utilization.

Diagnostics includes measured error rows, nonfinite objectives, stage-ineligible observations and invalid proposals. Unavailable duplicate/retry/serialization counters are NA. No future Phase 9 OOS labels or incompatible region metrics are joined.

In detail tables, unavailable scalar values remain blank cells (NA) and JSON null; Dashboard cards explicitly display NA. Missing telemetry is never replaced with fabricated zeros.

Formatting: real tables, filters, frozen headers, capped deterministic widths, bounded conditional formatting and shared styles. Percentage points use a literal percent sign; fractional rates/monthly returns use Excel percentage formats. No merged cells inside data tables. The Dashboard uses a compact 12-column card layout.

All Results retains every observation. At large sizes, secondary scalar fields are typed JSON; full nested original payloads remain accessible in the unchanged lossless dataset. Legacy summaries retain their existing 5,000-row cap. Scatter sampling, if needed, is deterministic, explicitly counted and capped at 2,000 configurations; calculations and ranking are never sampled.

## Validation and observability

The 11 original analytical CSV tables are **byte-for-byte identical** for MA, Pulse and the archived prefix: 33 exact files. best_candidates.json and optimizer_finalists.json compare exactly. Original campaign source files remain unchanged.

Focused tests cover snapshot stages/progress, canonical top ranking, partial-month fractions, runtime aggregation/scope, exact parameter-bin summaries, immutable parser reuse without mutable aliases, full large-result preservation, report isolation, workbook reopening, charts, tables, filters, freezes, conditional formatting and numeric meaning.

The workbook is reopened with openpyxl and visually rendered/imported with artifact-tool. Native chart/table relationships remain worksheet-backed. Visual review corrected card clipping and ensured percentages were not multiplied by 100 twice.

Report telemetry publishes analytics_build_seconds, xlsx_build_seconds, xlsx_save_seconds, json_report_seconds, total_reporting_seconds. Debug output is limited to component boundaries. Markdown timing is not fabricated: live optimization does not generate a new Markdown analytics report.

An initial full-suite attempt hit 15 identical unknown parameter tactical_balance_auto_growth_filter errors while external execution/profile edits were in progress. They occurred in the MA loader before reporting. Phase 10C did not modify strategy/profile logic to fix them; final regression supersedes that transient run.

A subsequent run exposed an independent frozen-oracle fixture issue: MA parity inputs did not pin the capture-time tactical_balance_auto_growth_filter=True, so the user's current False default changed the fixture workload. A direct two-arm reproduction proved the current implicit default differs from the oracle while the explicit capture-time value exactly matches all events and results. The fixture now explicitly supplies True, like its other capture-time switches. No production default, strategy behavior or archived oracle was changed. All five native MA architecture parity tests pass with this correction. The obsolete run was interrupted because unittest was spending substantial CPU constructing large event diffs, not backtesting.

The next completed full run passed 783/785. Its two failures were test_config_reaches_ma_execution and test_optimizer_searches_both_values in tests/test_tactical_balance_growth.py, introduced by an external tactical-growth feature commit during this task. Their assertions hard-coded True as the default and [False, True] in every profile, contradicting the user's current False default and editable full-profile [False] range. Tests now verify builder/default consistency, both explicit values reaching execution, canonical legality, exact JSON-range loading and generation of both values when explicitly requested. Production configuration, profile ranges, execution and accounting were preserved. The final full regression follows these test-contract corrections.

<!-- VALIDATION_RESULTS -->

Matched full MA median: **104.85 → 87.35 seconds**, **16.7% faster**. All five semantic hashes equal across repetitions: **True**.



Phase 9 frozen artifacts unchanged: **True**.

Distinct reporting observations reused: **13,372**; new report evaluations: **0**; controlled full-run evaluations: **1,108**.

Resume resume_after_2: **0** new evaluations; 18.76s including regenerated reporting.

Full regression: **785 tests**, passed: **True**.

Source files unchanged during the completed final suite: **True**.

Reverification: **16** compatible report runs reused; **0** new report builds/evaluations.



Representative workbook: [optimization_report.xlsx](../../outputs/phase10c/execution_snapshot_v2/outputs/phase10c/full_runs/after_2/analytics_runs/20261003T200211_507826Z_15d325/report/optimization_report.xlsx).

<!-- END_VALIDATION_RESULTS -->

## Findings and decision

P0: none proven.

P1: no economic/search correctness change or new proven defect.

P2: confirmed repeated normalization/bin construction and scalar decoding overhead, removed with exact parity.

P3: additive dashboard, structured reporting and honest missing/support diagnostics.

P3 test repair: pin the historical tactical-growth fixture input instead of allowing current user defaults to change a frozen oracle workload.

P3 test repair: respect editable defaults/profile ranges while still testing both legal explicit values and execution propagation.

Decision: **PARTIAL**. The representative MA reporting target is met, the Dashboard and metric parity contract are delivered, and Pulse reporting improves. Large-archive reporting and the workbook-only runtime target remain unresolved. This is not a claim that every workload became 30% faster.

Next phase: measured large-workbook export improvements, such as a controlled streaming/writer comparison, followed by optional drill-down and chart refinements. Preserve metric parity, lossless data access and unchanged optimizer policy.
