# Phase 10E — Large Campaign XLSX & Export Performance

**Decision: PARTIAL.** Production economic behavior changed: **NO**. Production search behavior changed: **NO**.

The matched 12,900-row archive improves 6.1% (99.67s → 93.55s), below the 25% target. XLSX alone improves 10.8%. All information, analytic values and existing presentation policies are retained.

## Protocol and scope

Windows Python 3.13.9, pandas/NumPy 2.3.3, openpyxl 3.1.5; lxml, XlsxWriter and Parquet engines absent from the supported benchmark interpreter. Frozen pre-change reporting modules are retained under outputs/phase10e. Normal Phase 10D progress is enabled. Runs are serial and interleaved before/after. MA/Pulse have three repetitions per arm; the expensive archive has two. Timings include loading, analytics, lossless exports, JSON, workbook build and save; interpreter import startup and verification are outside the timed interval. Profiled runs and diagnostic component probes are excluded from acceptance medians. No new backtests were run.

MA/Pulse use the same completed-cycle evidence as Phase 10C (274/198 observations). The archive is the exact existing Phase 10C three-completed-cycle slice (12,900 observations), not the entire live 86,000-evaluation campaign. No new source truncation occurred. Archive HOF candidates outside the slice cannot be matched; existing NA dashboard values are preserved rather than inventing winners. The historical 111.43s timing is context, not a valid paired baseline for this machine/run.

## Required benchmark table

| Workload | Rows | Sheets | Charts | Before total | After total | Gain | Before save | After save | Before bytes | After bytes | Peak RSS before/after MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ma | 274 | 26 | 7 | 13.09s | 12.67s | 3.2% | 2.33s | 2.31s | 1,419,792 | 1,419,793 | 192.4 / 191.8 |
| pulse | 198 | 26 | 7 | 4.80s | 4.91s | -2.3% | 0.91s | 0.90s | 546,820 | 546,820 | 184.0 / 183.8 |
| archive | 12,900 | 25 | 5 | 99.67s | 93.55s | 6.1% | 10.62s | 10.54s | 16,401,320 | 16,401,321 | 1661.2 / 1659.9 |

Peak RSS is the median of sampled per-run peaks (100ms interval); all raw peaks are in JSON. MA improves; Pulse is 2.3% slower in this noisy short benchmark, within the 5% non-regression limit. No memory growth approaching 25% occurs.

| Workload | XLSX build before/after | XLSX total before/after | XLSX gain | Tables | Styles |
|---|---:|---:|---:|---:|---:|
| ma | 1.242s / 1.064s | 3.573s / 3.375s | 5.5% | 13 | 28 |
| pulse | 0.487s / 0.448s | 1.397s / 1.353s | 3.2% | 13 | 28 |
| archive | 6.847s / 5.037s | 17.464s / 15.575s | 10.8% | 12 | 27 |

## Ranked large-report bottlenecks

| Component | Before seconds | After seconds | Before/after % reporting time | Change |
|---|---:|---:|---:|---:|
| Lossless dataset export | 24.8418 | 22.6882 | 24.92% / 24.25% | -2.1535s |
| Parameter analysis (unchanged) | 24.3062 | 23.9346 | 24.39% / 25.58% | -0.3716s |
| Raw result loading (unchanged) | 21.2772 | 19.6792 | 21.35% / 21.04% | -1.5980s |
| Save / XML serialization / ZIP | 10.6167 | 10.5375 | 10.65% / 11.26% | -0.0792s |
| Rich sheet cell writes / initial number formats | 5.7060 | 4.5335 | 5.73% / 4.85% | -1.1724s |
| AnalyticsSnapshot preparation (unchanged) | 3.9814 | 4.0138 | 3.99% / 4.29% | +0.0324s |
| Shared final styles / conditional formatting | 0.7362 | 0.1206 | 0.74% / 0.13% | -0.6155s |
| Pareto analysis (unchanged) | 0.1553 | 0.1650 | 0.16% / 0.18% | +0.0096s |
| Stage funnel aggregation (unchanged) | 0.0559 | 0.0615 | 0.06% / 0.07% | +0.0056s |
| Charts | 0.0025 | 0.0026 | 0.00% / 0.00% | +0.0000s |

These are observed medians, not causal credits for unchanged components. Some nested timers overlap (charts inside Dashboard, formatting inside writes); do not sum this table as an exclusive wall-time partition. The profiled baseline is 171.5s versus ~100s unprofiled and is not a performance baseline. Threading/heartbeat cumulative profile times overlap; explicit wall timers govern the decision.

## Sheet-writing phase diagnostic

A separate frozen-snapshot probe attributes pre-change rich-sheet operations. It is diagnostic, not an additional acceptance run (it ran during regression). Legacy sheets are included in the live after telemetry but are excluded below for like-for-like scope.

| Phase, rich sheets only | Before | After | Interpretation |
|---|---:|---:|---|
| Raw cell writes | 2.903538s | 4.509685s | After includes number formats; compare combined work. |
| Initial numeric styles | 1.292395s | included | Merged into the write pass; not claimed as zero work. |
| Width calculation / column materialization | 0.726318s | 0.000944s | Same first-50-row policy; avoid full-column tuples. |
| Table bounds / construction | 0.140834s | 0.000514s | Use known row/column bounds; tables retained. |
| Color-scale conditional formatting | 0.148771s | 0.000393s | Known last row avoids repeated max_row scans. |

The standalone largest-sheet ZIP probe at level 6 takes ~2.54s. Openpyxl exposes one save operation; full XML and ZIP times are not separately instrumented in production, and this probe must not be subtracted to fabricate an exact serialization time. Final save remains ~10.54s.

## Top ten slowest archive sheets

| Sheet | Rows | Columns | Cell write + number format | Other measured preparation/bounds/width/CF |
|---|---:|---:|---:|---:|
| All Results | 12,900 | 53 | 4.053855s | 0.000824s |
| Parameter Analysis | 4,137 | 18 | 0.393829s | 0.000374s |
| Parameter Importance | 5,000 | 7 | 0.148111s | 0.006008s |
| Runtime Stages | 1,611 | 11 | 0.057028s | 0.000365s |
| Top Robust Candidates | 409 | 16 | 0.025661s | 0.002998s |
| Stable Regions | 210 | 18 | 0.015892s | 0.002876s |
| Pareto Frontier | 73 | 16 | 0.007669s | 0.002157s |
| Direction Leaders | 27 | 23 | 0.004707s | 0.002440s |
| Research Selections | 90 | 8 | 0.004280s | 0.001671s |
| Executive Summary | 13 | 2 | 0.004643s | 0.000418s |

Per-sheet numeric formatting is part of writing. Shared header/conditional styling and the legacy wrap/format pass are separately measured, not arbitrarily distributed across sheets. Every prepared summary/raw sheet is listed in machine JSON; Dashboard assembly is the residual around nested sheet/chart work. Existing legacy summary caps remain unchanged, with full analytical CSVs and complete All Results.

## Changes retained

1. Single-pass rich-sheet writer converts scalars once, assigns their final existing number formats while writing, and collects widths from the same bounded rows. Shared styling skips only already-applied numeric formats; header styles and conditional rules remain. It uses public openpyxl Cell/append APIs, not shared mutable style arrays. Known bounds replace full-sheet dimensions/max_row scans for tables and CF. Legacy width scans are bounded to the same first 100 data rows. Archive workbook build improves ~26%, while workbook total improves ~11%.

2. Reporting-only large gzip CSV export overlaps unchanged pandas CSV formatting with a bounded consumer queue (two blocks, 256KiB producer threshold, one-row overshoot possible). Compression remains level 3, ordered UTF-8 contents are exact, consumer failures propagate, and close joins the thread. Applied only from 2,000 rows; small exports retain the existing path. The two paired CSV-only probes improve ~11.5%, and every full-report CSV comparison is exact after decompression. No production checkpoint/cache serializer is changed.

3. Workbook and large CSV publish through unique temporary paths and atomic replace, with cleanup on failure. Existing standard XLSX filename is retained. This is report safety, not a proven historical economic correctness bug.

4. xlsx_performance.json is additive and keeps report_performance.json's existing float-only timing contract. It exposes total/prepare/write/style/chart/width/save times, source rows, columns, estimated cells, byte size, counts and per-sheet/chart timings. Large sheets emit real progress every 2,000 rows; save heartbeat remains. There is no per-cell timer, new dependency, source RNG use or data reduction.

## Optimization inventory

| Change | Reason / measured evidence | Correctness risk controlled | New tests |
|---|---|---|---|
| Single-pass cells/final numeric formats and known bounds | ~26% faster archive XLSX build; remove repeated scans | Type/format/width drift; no shared mutable styles | Two-pass parity, number-format isolation, scalar types, bounded widths, full rows/reopen |
| Bounded gzip reporting pipeline | ~11.5% CSV-only paired gain; unchanged compression/text | Order/error propagation/thread lifetime | Exact UTF-8/nonfinite payload, bounded queue, consumer failure/closure |
| Atomic report publication | Keep partial output away from final filenames | Losing previous valid report on writer failure | Success/failure cleanup and previous-file retention |
| Component timers and real row progress | Machine-readable export costs with normal UX preserved | Misleading counts or state/RNG effects | Nonnegative sections, real bounded progress, frame/RNG/source isolation, zero-backtest regeneration |

## Ideas tested or declined

- Tested gzip level 1: ~2s compression-only savings but ~9.4% larger lossless data; rejected. XLSX ZIP level 3 saves ~0.7s on the largest member but doubles its compressed size; level 1 grows it ~2.5× for ~0.8s savings; rejected. Compression defaults remain unchanged.
- Table or chart removal: declined. Chart construction is ~0.003s; table-object creation is sub-millisecond. The expensive old table phase was repeated dimension scans, now removed. All tables and charts survive.
- New scatter sampling: declined. Phase 10C already plots one comparable cohort with a deterministic 2,000-point maximum (300 archive points); no analytical/ranking sampling occurs.
- Style reduction: declined. Only 27 archive styles, with no style explosion. The issue was repeated application, not format count.
- Streaming/write-only or mixed-file merges: declined on compatibility review. The rich Dashboard relies on merged cells and normal-mode editing; there is no supported per-sheet normal/write-only hybrid in this architecture. No fragile workbook merging was added.
- Writer migration: not implemented. A bounded All Results comparison was run in the bundled Python 3.12.14 interpreter, where both openpyxl 3.1.5 + lxml and XlsxWriter 3.2.9 are available. Both arms share that interpreter; this is a valid raw-sheet comparison but cannot be mixed with supported-interpreter whole-report timings. Median raw-sheet total is 12.38s versus 8.08s (~34.7% faster), with zero raw-cell value mismatches after reopening. Raw-sheet sizes are ~15.40MB versus ~13.17MB. This prototype does not prove full Dashboard/chart/header-style parity. Single-process RSS drifts across repetitions, so it is not a migration memory claim. No dependency or default exporter changed. A full-feature same-environment comparison is required before migration.

## Cost classification

Required: all raw/core values, complete lossless export, serialization/save, analytical aggregates. Useful: Dashboard, tables/filters, charts, conditional formatting and runtime metadata. Optional presentation retained: bounded widths and decorative styles. Redundant work eliminated: full-column tuple materialization, repeated dimension/max_row scans and duplicate numeric-format passes. No useful sheet or data was removed.

## Completeness, integrity and usability

All three workload pairs pass a streaming semantic XLSX comparison of cell coordinates, types, values and number formats (generation timestamps excluded), row counts, filters/freeze panes, table XML and chart XML/source references. All 11 analytical CSV files are byte-identical across every benchmark repetition. Lossless gzip payload SHA-256 matches exactly. Candidate ranking/top/HOF-linked values and parameter/monthly/directional/runtime data therefore preserve their existing meanings. Production cycle sources, HOF, best_params and campaign state/config hashes are unchanged in all 16 report runs.

The large workbook fully reopens with openpyxl normal mode: 12,900 All Results rows × 53 columns, A1:BA12901 table, A2 freeze, 25 sheets, 5 charts, 12 tables, 27 styles, 19 conditional ranges / 37 rules. All formulas remain absent (static snapshot values), and ZIP integrity passes. The dominant member is All Results XML: 240,193,318 bytes uncompressed / ~15.5MB compressed. No duplicate chart dataset expansion or useful information removal occurred. Representative MA Dashboard, Top Candidates and Runtime views were rendered and inspected; layout is unchanged. Missing metrics remain NA, not invented zeros.

## Regression and isolation

**821 / 821 tests pass in 381.757s** (805 baseline + 16 new Phase 10E tests). Full runner includes Phases 9/10A/B/C/D/E, optimizer/execution/accounting/multiprocessing, analytics, storage and resume. New tests cover exact gzip data/types/Unicode/nonfinite values, bounded queue/closure/errors, atomic failure cleanup, scalar/number-format parity, no format leakage, bounded width including decoded bytes, full large row/table/filter/freeze/reopen behavior, nonnegative telemetry, real bounded progress, RNG/frame isolation and repeated report builds with BacktestRunner.run guarded against calls. git diff --check passes; existing LF/CRLF notices are warnings only.

A report rebuild executes zero backtests. Reverification tests preserve all source bytes and produce identical ranking CSVs. Optimizer resume/cache/scoring/promotions/strategy/accounting code and policies are unchanged; strict old-code fingerprint guards are not weakened. No frozen Phase 9 cohort/OOS artifacts were edited.

## Files and classification

Inspected: optimization_analytics.py, analytics_dashboard.py, optimization_persistence.py, report_style.py, live_progress.py, backtest_runner.py (guard target only), Phase 10C/D tests/reports, archived result/report artifacts and profiler output.

Changed in this phase: analytics_dashboard.py, analytics_export.py (new), optimization_analytics.py, optimization_persistence.py (report export only), report_style.py, tests/test_phase10e_export.pyw, tools/history/verify_phase10.pyw, Phase 10E benchmark/probe/verification/report tools and these two deliverables. Existing user strategy/profile edits were preserved.

P0: none proven. P1: none proven. P2: repeated workbook passes/bounds and sequential large CSV compression are measured reporting overhead. P3: additive export telemetry, atomic report safety and large-sheet progress. Expected behavior: rich Dashboard/table/chart serialization, complete lossless payloads, and NA where the archived slice has no matching HOF evidence.

## Decision and next step

**PARTIAL**, not PASS: the archive misses the 25% whole-report target despite ~26% faster XLSX building and ~11% faster XLSX overall. Representative regressions are below 5%, memory remains stable, contents are preserved, and full regression is green. No optimizer economic/search behavior changed.

Remaining export bottleneck: pure-Python XML serialization of the large raw sheet (~10.54s total save), plus the complete gzip dataset (~22.6s); unchanged loading/parameter analysis consume most remaining whole-report time. Complete a same-interpreter full-feature XlsxWriter comparison with exact rich-feature/value parity after the promising raw-sheet result before increasing exporter complexity. Phase 10F is not automatically recommended as a completed-export follow-on, because the Phase 10E target remains unmet. Do not weaken reporting completeness or optimizer work.

Artifacts: docs/history/phase_10e_measurements.json; outputs/phase10e/large_report/optimization_report.xlsx; outputs/phase10e/*_profile.txt, semantic_parity.json, large_reopen.json and representative PNG previews. All measurements retain raw repetitions.
