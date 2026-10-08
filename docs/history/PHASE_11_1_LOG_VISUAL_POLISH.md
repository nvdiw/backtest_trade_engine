# Phase 11.1 — Log UX + CSV/XLSX Visualization Polish


**Decision: PASS.** Economic behavior changed: **NO**. Search behavior changed: **NO**.


The existing optimizer decisions, checkpoint cadence and strategy contracts are preserved. This change observes completed records and modifies their presentation and reporting exports.


## Required evidence (1–43)


1. **Files inspected:** live_progress.py, optimizer_progress.py, optimize.py, optimize_overview.py, optimization_analytics.py, analytics_dashboard.py, analytics_export.py, optimization_persistence.py, optimizer_performance.py, report_style.py, strategy_output.py, Phase 10C/D/E and 11 tests/tools/reports, actual MA/Pulse/generic/archive outputs.

2. **Files changed in this phase:** live_progress.py, optimize.py (display statements/observer initialization only), optimize_overview.py, analytics_dashboard.py, optimization_analytics.py, tests/test_optimizer_progress.py (detailed output assertions explicitly use VERBOSE), tests/test_phase11_1_polish.py, tests/phase11_1_snapshot_support.py, tests/fixtures/phase11_1/*, tools/history/benchmark_phase11_1.py, tools/history/parity_phase11_1.py, tools/history/audit_phase11_1.py, tools/history/freeze_phase11_1_snapshots.py, tools/history/report_phase11_1.py, tools/history/xlsx_pair_phase11_1.py, and these deliverables. Existing unrelated user edits remain intact.

3. **NORMAL before:** `NEW BEST [Discovery] ...` on every best transition, appended progress/waiting lines, repeated large headers. See outputs/phase11_1/normal_before_2000.txt and pipeline_before_*/normal.txt.

4. **NORMAL after:** one fixed TTY status block, bounded milestone events, three deterministic sample types (ordinary, weak observed, strong non-best), exact final best. Redirected streams use periodic newline summaries. See normal_after_2000.txt, normal_after_stage_fixture.txt and normalized strategy snapshots in tests/fixtures/phase11_1/.

5. **Persistent lines:** 2,000-result replay, non-TTY 2022 → 65; interactive 45 persistent event lines plus an in-place block. Discovery500/Validation500/Stress250/WF3×150/Final100 fixture 1834 → 91.

6. **NEW BEST transitions:** internal 2000 → 2000; displayed 2000 → 40. Full-history SHA-256 matches: True. Every transition is retained in JSONL, including suppressed milestones. Threshold: first comparable best, stage change, score improvement ≥2% of absolute displayed score, 50 completed evaluations, or 10 seconds.

7. **Samples:** 3 for 2,000 observations; no optimizer RNG, no additional backtests. Promotion is marked unknown until actual promotion evidence exists.

8. **NORMAL overhead:** five StringIO observer replays, median 14.74 → 16.61 ms for 2,000 observations. Incremental reporting cost 0.93 μs/evaluation. Includes StageProgress observation; not a full optimizer throughput benchmark.

9. **ma NORMAL:** real before/after pipeline lines 158 → 98; exact result/order/promotion/HOF/best_params parity and unchanged parent RNG. Real internal NEW BEST event counts 7 → 7.

10. **pulse NORMAL:** real before/after pipeline lines 144 → 86; exact result/order/promotion/HOF/best_params parity and unchanged parent RNG. Real internal NEW BEST event counts 3 → 3.

11. **generic NORMAL:** real before/after pipeline lines 152 → 85; exact result/order/promotion/HOF/best_params parity and unchanged parent RNG. Real internal NEW BEST event counts 4 → 4.

12. **Analytics CLI:** TTY phase/count/bar updates in place. Non-TTY collapses internal sheet starts to every fifth sheet plus All Results and important workflow phases. Detailed phase events remain in JSONL. Loading/analytics/workbook/save use actual progress or elapsed-time heartbeat, without fabricated percentages.

13. **CSV inventory before:** 11 analytical tables per representative report. Complete filename/purpose/row/column/consumer/duplicate fields are in docs/history/csv_inventory.json.

14. **CSV inventory after:** see workload table below. Additions only cover previously unexported snapshot chart sources: optimization_progress, stage_funnel, candidate_risk_reward, monthly_performance, directional_performance, runtime_stages and runtime_summary. Unavailable sources are omitted. Existing parameter_importance and parameter_stability remain authoritative.

15. **Redundancy:** stable_regions is an intentional filtered subset of parameter_stability. cycle_analysis retains cohort-specific research summaries; optimization_progress aggregates recorded cycle observations and retained HOF scores, so meanings differ. Runtime raw rows and grouped summaries serve different grains. No v2/new/final parallel CSVs. All 11 existing CSVs are byte-identical before/after.

16. **Workbook sheets:** exact names and chart-bearing sheets are in the chart manifest and xlsx_performance.json. All Results, analytical/research sheets and full row retention remain.

17. **Visible charts:** MA/Pulse have 11, generic and archive counts are in the table below. Missing sources skip their specific chart; no placeholder numeric series.

18. **Chart manifest:** docs/history/chart_manifest.json and chart_manifest.json beside each new report record title, target/source sheet, exact x/y ranges, metrics, point count, type, anchor and dimensions. Latest exports also carry metric units.

19. **Dashboard:** score-by-cycle A19, comparable profit/drawdown I19, stage entry funnel A34, top canonical HOF candidates I34. 14×7 cm, separate eight-column gutters, KPIs above charts. No charts are placed after hundreds of dashboard rows.

20. **Optimization Progress:** stage objective score U2, observed profit U17, recorded cycle throughput U32, whenever source values exist. A singleton cycle correctly renders one point. Retained HOF score is preferred for Dashboard; stage-objective fallback is explicitly labeled.

21. **Parameters:** Parameter Importance I2, top 15 within one comparable cohort and target. Uses the existing parameter_importance table. Marginal value/bin evidence continues in parameter_stability/Parameter Analysis; no new causal ranking.

22. **Monthly:** Monthly Performance J2, recorded months for the selected canonical candidate. Fractional source values display as percentages. Partial months retained. Recorded monthly profits without returns remain exported but are not mislabeled as returns.

23. **Long/Short:** Long vs Short J2, selected candidate long_profit and short_profit in cash. Missing direction metrics skip only this chart.

24. **Runtime:** Runtime Performance D2 shows summed recorded stage wall time. Optimization Progress U32 shows evaluations divided by recorded wall seconds per cycle. Raw Runtime Stages remains complete. runtime_summary.csv records grain, component, seconds, share_percent, evaluations and eval_per_second.

25. **Profit vs Drawdown:** X=absolute recorded drawdown percent, Y=recorded profit percent; underlying signed drawdown retained in CSV. One comparable cohort, no mixed-window scatter. Structural and cell-value tests validate X/Y against CSV. Explicit bottom/left scatter axis positions fix the visual axis inversion found during rendering.

26. **Stage funnel:** plots recorded entered counts; eligibility is not relabeled as promotion. CSV preserves promoted/not_promoted/promotion_rate only where decision records exist. Workbook values are checked against the authoritative CSV.

27. **Score progression:** chart references the shared snapshot Optimization Progress columns. Existing cycle values are unchanged; tests check every populated score/count cell. Stage/window differences remain explicitly described, rather than inventing a new comparable ranking.

28. **ma XLSX:** 274 rows, 29 sheets, 11 charts; reopened/manifest-validated, ZIP integrity pass and all original CSV values exact.

29. **pulse XLSX:** 198 rows, 29 sheets, 11 charts; reopened/manifest-validated, ZIP integrity pass and all original CSV values exact.

30. **generic XLSX:** 12 rows, 25 sheets, 8 charts; reopened/manifest-validated, ZIP integrity pass and all original CSV values exact.

31. **12,900-row workbook:** all 12,900 All Results rows retained and streamed after save; 27 sheets, 8 useful charts, ZIP intact, exact original CSVs. Existing full dataset and deterministic scatter bounds preserved.

32. **Runtime before/after:** median reporting and XLSX build+save times below. Raw repetitions remain under outputs/phase11_1/*_repetitions.json. Background campaigns and concurrent regression affect some runs; final archive verification is separately classified and excluded from performance medians. These measurements do not establish a precise optimizer overhead percentage.

33. **File sizes:** before/latest-after bytes below. Changes add compact chart sources and several drawings while retaining the full raw workbook.

34. **Candidate/result parity:** real MA, Pulse, Example and generic probe pairs have identical recorded results and physical candidate order, including IDs and parameter values.

35. **Promotion parity:** all stage counts, yield/provenance and generation decisions match. Only five specifically identified runtime-derived fields are excluded from funnel comparison, not decision fields.

36. **HOF parity:** canonical HOF content exact after excluding only timestamps/duration/data-file provenance.

37. **best_params parity:** exact for all four strategy pairs.

38. **RNG parity:** parent Python RNG unchanged in each real pipeline and console replay. Display sampling uses deterministic positions and two bounded reporting exemplars. Scatter background sampling uses deterministic linspace, no random calls. No candidate/search RNG is consumed.

39. **Full regression:** 841 tests; green. Focused final output tests also pass. New coverage includes real-data console snapshots, TTY replacement and warning preservation, non-TTY escape absence, all best transitions, sampling/RNG/payload isolation, restored NA score, NORMAL cadence, exact titles/ranges/anchors and CSV-to-cell values.

40. **git diff --check:** pass; existing LF/CRLF notices are warnings. No commit or reset performed.

41. **Production economic behavior changed? NO.** No strategy, engine/accounting, market windows or financial computations altered.

42. **Production search behavior changed? NO.** No candidate generation/counts, comparator, score, promotion, HOF, surrogate, mutation, best_params writes, sample policy or resume/checkpoint behavior altered.

43. **Phase decision: PASS.** Required behavior is implemented and measured; optional extra score-distribution/score-vs-trades charts were omitted to keep visual density bounded.


## Workload inventory and measurements


| Workload | CSV before/after | Sheets | Visible charts | Report median before/after | XLSX median before/after | Bytes before/after |
|---|---:|---:|---:|---:|---:|---:|
| ma | 11/18 | 29 | 11 | 12.13s / 12.04s | 3.39s / 3.49s | 1,455,684 / 1,466,925 |
| pulse | 11/18 | 29 | 11 | 4.84s / 4.61s | 1.44s / 1.56s | 548,361 / 559,487 |
| generic | 11/16 | 25 | 8 | 0.80s / 0.77s | 0.57s / 0.52s | 62,971 / 68,090 |
| archive | 11/16 | 27 | 8 | 92.33s / 90.17s | 14.18s / 19.11s | 16,434,881 / 16,453,567 |


Controlled rich-sheet XLSX comparison: identical frozen 12,900-row snapshot, three alternating before/after repetitions, no analytics or backtests. Median build 4.16s → 4.11s; save 10.85s → 10.71s; total 14.63s → 14.80s (+1.2%). This isolates the modified rich-sheet exporter and shows why noisy whole-report XLSX timings must not be attributed entirely to the additional charts. Legacy sheets are outside this component probe. Raw runs: outputs/phase11_1/paired_xlsx.json.


## Practical behavior and verification limits


NORMAL uses display cadence independently from --log-every checkpoint cadence. VERBOSE/DEBUG preserve explicitly requested low-cadence detailed evidence. Waiting refreshes replace the live block, errors clear it before being printed, and final summaries always show the actual observed/restored stage best. JSONL defaults to runtime_events.jsonl in the output directory and keeps suppressed best/phase events.


Windows ConPTY integration confirmed stdout.isatty() True, in-place 1/3 → 2/3 → 3/3 updates and clean stage completion. Captured/file output contains no cursor controls. MA workbook Dashboard, progress, parameter, monthly, direction and runtime charts were imported and rendered through the bundled spreadsheet tool, then visually inspected. No Excel desktop GUI interaction was required; interactive Excel responsiveness itself was not timed.


Large scatter sources retain full comparable-cohort CSV data. A deterministic background sample is bounded at 2,000 unless the protected top/HOF/finalist population itself exceeds the budget; those protected records are never silently discarded. Full results remain in the lossless dataset and All Results. Source telemetry can cover a wider persisted campaign than an archived result slice and is labeled recorded runtime.


Evidence artifacts: docs/history/phase_11_1_measurements.json, docs/history/chart_manifest.json, docs/history/csv_inventory.json, outputs/phase11_1/* logs/measurements/previews, and tests/fixtures/phase11_1/* normalized NORMAL snapshots. Actual workbook/report paths are recorded in the measurement JSON. Source campaign hashes remain unchanged by report regeneration.
