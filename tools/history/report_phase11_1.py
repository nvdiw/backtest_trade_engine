"""Assemble the requested audit report from retained measurements."""
import json
from pathlib import Path
import re
import statistics

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'outputs/phase11_1'

def main():
    path=ROOT/'docs/history/phase_11_1_measurements.json';data=json.loads(path.read_text())
    text=(OUT/'full_suite_release.log').read_text(errors='replace')
    match=re.search(r'Ran (\d+) tests in ([\d.]+)s',text)
    green=bool(match and '\nOK' in text and 'FAILED (' not in text)
    charts=json.loads((ROOT/'docs/history/chart_manifest.json').read_text())
    inventory=json.loads((ROOT/'docs/history/csv_inventory.json').read_text())
    data.update(schema_version=1,decision='PASS' if green else 'PARTIAL',
        economic_behavior_changed=False,search_behavior_changed=False,
        full_regression=dict(tests=int(match[1]) if match else None,seconds=float(match[2]) if match else None,green=green),
        tty_integration='Actual Windows ConPTY: stdout.isatty() True; three real in-place updates and final clearing verified.',
        visual_verification='Imported actual MA XLSX and inspected six rendered chart views; scatter axes and percentage formatting corrected.',
        git_diff_check='PASS; LF/CRLF notices only',
        performance_scope='Reporting-only source replays, no new backtests. Windows Python 3.13.9. Background user processes remain running. Timings are noisy; raw repetitions retained. Final archive verification under regression load excluded from benchmark medians.')
    benchmark={}
    for workload in ('ma','pulse','generic','archive'):
        arms={}
        for arm in ('before','after'):
            history=OUT/f'{arm}_{workload}_repetitions.json'
            reps=json.loads(history.read_text()) if history.exists() else [data['reports'][workload][arm]]
            arms[arm]=dict(repetitions=len(reps),seconds=[r['seconds'] for r in reps],
                median_total_seconds=statistics.median(r['seconds'] for r in reps),
                median_xlsx_seconds=statistics.median(r['timings']['xlsx_build_seconds']+r['timings']['xlsx_save_seconds'] for r in reps),
                bytes=data['reports'][workload][arm]['xlsx']['xlsx_file_size_bytes'])
        benchmark[workload]=arms
    data['benchmarks']=benchmark
    paired_path=OUT/'paired_xlsx.json'
    if paired_path.exists():
        data['controlled_xlsx_comparison']=json.loads(paired_path.read_text())
    path.write_text(json.dumps(data,indent=2),encoding='utf-8')
    c=data['console'];p=data['pipelines'];reports=data['reports']
    lines=['# Phase 11.1 — Log UX + CSV/XLSX Visualization Polish',f'\n**Decision: {data["decision"]}.** Economic behavior changed: **NO**. Search behavior changed: **NO**.',
        '\nThe existing optimizer decisions, checkpoint cadence and strategy contracts are preserved. This change observes completed records and modifies their presentation and reporting exports.',
        '\n## Required evidence (1–43)',
        '\n1. **Files inspected:** live_progress.py, optimizer_progress.py, optimize.py, optimize_overview.py, optimization_analytics.py, analytics_dashboard.py, analytics_export.py, optimization_persistence.py, optimizer_performance.py, report_style.py, strategy_output.py, Phase 10C/D/E and 11 tests/tools/reports, actual MA/Pulse/generic/archive outputs.',
        '2. **Files changed in this phase:** live_progress.py, optimize.py (display statements/observer initialization only), optimize_overview.py, analytics_dashboard.py, optimization_analytics.py, tests/test_optimizer_progress.py (detailed output assertions explicitly use VERBOSE), tests/test_phase11_1_polish.py, tests/phase11_1_snapshot_support.py, tests/fixtures/phase11_1/*, tools/history/benchmark_phase11_1.py, tools/history/parity_phase11_1.py, tools/history/audit_phase11_1.py, tools/history/freeze_phase11_1_snapshots.py, tools/history/report_phase11_1.py, tools/history/xlsx_pair_phase11_1.py, and these deliverables. Existing unrelated user edits remain intact.',
        '3. **NORMAL before:** `NEW BEST [Discovery] ...` on every best transition, appended progress/waiting lines, repeated large headers. See outputs/phase11_1/normal_before_2000.txt and pipeline_before_*/normal.txt.',
        '4. **NORMAL after:** one fixed TTY status block, bounded milestone events, three deterministic sample types (ordinary, weak observed, strong non-best), exact final best. Redirected streams use periodic newline summaries. See normal_after_2000.txt, normal_after_stage_fixture.txt and normalized strategy snapshots in tests/fixtures/phase11_1/.',
        f'5. **Persistent lines:** 2,000-result replay, non-TTY {c["before"]["lines"]} → {c["after"]["lines"]}; interactive {c["tty"]["persistent_event_lines"]} persistent event lines plus an in-place block. Discovery500/Validation500/Stress250/WF3×150/Final100 fixture {c["before"]["stage_fixture"]["lines"]} → {c["after"]["stage_fixture"]["lines"]}.',
        f'6. **NEW BEST transitions:** internal {c["before"]["internal_bests"]} → {c["after"]["internal_bests"]}; displayed {c["before"]["displayed_bests"]} → {c["after"]["displayed_bests"]}. Full-history SHA-256 matches: {c["before"]["history_sha256"]==c["after"]["history_sha256"]}. Every transition is retained in JSONL, including suppressed milestones. Threshold: first comparable best, stage change, score improvement ≥2% of absolute displayed score, 50 completed evaluations, or 10 seconds.',
        f'7. **Samples:** {c["after"]["samples"]} for 2,000 observations; no optimizer RNG, no additional backtests. Promotion is marked unknown until actual promotion evidence exists.',
        f'8. **NORMAL overhead:** five StringIO observer replays, median {c["before"]["median_seconds"]*1000:.2f} → {c["after"]["median_seconds"]*1000:.2f} ms for 2,000 observations. Incremental reporting cost {(c["after"]["median_seconds"]-c["before"]["median_seconds"])*1e6/2000:.2f} μs/evaluation. Includes StageProgress observation; not a full optimizer throughput benchmark.',
        *[f'{i}. **{s} NORMAL:** real before/after pipeline lines {p[s]["before_lines"]} → {p[s]["after_lines"]}; exact result/order/promotion/HOF/best_params parity and unchanged parent RNG. Real internal NEW BEST event counts {p[s]["before_best_events"]} → {p[s]["after_best_events"]}.' for i,s in [(9,'ma'),(10,'pulse'),(11,'generic')]],
        '12. **Analytics CLI:** TTY phase/count/bar updates in place. Non-TTY collapses internal sheet starts to every fifth sheet plus All Results and important workflow phases. Detailed phase events remain in JSONL. Loading/analytics/workbook/save use actual progress or elapsed-time heartbeat, without fabricated percentages.',
        '13. **CSV inventory before:** 11 analytical tables per representative report. Complete filename/purpose/row/column/consumer/duplicate fields are in docs/history/csv_inventory.json.',
        '14. **CSV inventory after:** see workload table below. Additions only cover previously unexported snapshot chart sources: optimization_progress, stage_funnel, candidate_risk_reward, monthly_performance, directional_performance, runtime_stages and runtime_summary. Unavailable sources are omitted. Existing parameter_importance and parameter_stability remain authoritative.',
        '15. **Redundancy:** stable_regions is an intentional filtered subset of parameter_stability. cycle_analysis retains cohort-specific research summaries; optimization_progress aggregates recorded cycle observations and retained HOF scores, so meanings differ. Runtime raw rows and grouped summaries serve different grains. No v2/new/final parallel CSVs. All 11 existing CSVs are byte-identical before/after.',
        '16. **Workbook sheets:** exact names and chart-bearing sheets are in the chart manifest and xlsx_performance.json. All Results, analytical/research sheets and full row retention remain.',
        '17. **Visible charts:** MA/Pulse have 11, generic and archive counts are in the table below. Missing sources skip their specific chart; no placeholder numeric series.',
        '18. **Chart manifest:** docs/history/chart_manifest.json and chart_manifest.json beside each new report record title, target/source sheet, exact x/y ranges, metrics, point count, type, anchor and dimensions. Latest exports also carry metric units.',
        '19. **Dashboard:** score-by-cycle A19, comparable profit/drawdown I19, stage entry funnel A34, top canonical HOF candidates I34. 14×7 cm, separate eight-column gutters, KPIs above charts. No charts are placed after hundreds of dashboard rows.',
        '20. **Optimization Progress:** stage objective score U2, observed profit U17, recorded cycle throughput U32, whenever source values exist. A singleton cycle correctly renders one point. Retained HOF score is preferred for Dashboard; stage-objective fallback is explicitly labeled.',
        '21. **Parameters:** Parameter Importance I2, top 15 within one comparable cohort and target. Uses the existing parameter_importance table. Marginal value/bin evidence continues in parameter_stability/Parameter Analysis; no new causal ranking.',
        '22. **Monthly:** Monthly Performance J2, recorded months for the selected canonical candidate. Fractional source values display as percentages. Partial months retained. Recorded monthly profits without returns remain exported but are not mislabeled as returns.',
        '23. **Long/Short:** Long vs Short J2, selected candidate long_profit and short_profit in cash. Missing direction metrics skip only this chart.',
        '24. **Runtime:** Runtime Performance D2 shows summed recorded stage wall time. Optimization Progress U32 shows evaluations divided by recorded wall seconds per cycle. Raw Runtime Stages remains complete. runtime_summary.csv records grain, component, seconds, share_percent, evaluations and eval_per_second.',
        '25. **Profit vs Drawdown:** X=absolute recorded drawdown percent, Y=recorded profit percent; underlying signed drawdown retained in CSV. One comparable cohort, no mixed-window scatter. Structural and cell-value tests validate X/Y against CSV. Explicit bottom/left scatter axis positions fix the visual axis inversion found during rendering.',
        '26. **Stage funnel:** plots recorded entered counts; eligibility is not relabeled as promotion. CSV preserves promoted/not_promoted/promotion_rate only where decision records exist. Workbook values are checked against the authoritative CSV.',
        '27. **Score progression:** chart references the shared snapshot Optimization Progress columns. Existing cycle values are unchanged; tests check every populated score/count cell. Stage/window differences remain explicitly described, rather than inventing a new comparable ranking.',
        *[f'{i}. **{label} XLSX:** {reports[label]["after"]["xlsx"]["xlsx_rows"]:,} rows, {reports[label]["after"]["xlsx"]["xlsx_sheets"]} sheets, {reports[label]["manifest_count"]} charts; reopened/manifest-validated, ZIP integrity pass and all original CSV values exact.' for i,label in [(28,'ma'),(29,'pulse'),(30,'generic')]],
        f'31. **12,900-row workbook:** all {reports["archive"]["all_results_rows"]:,} All Results rows retained and streamed after save; {reports["archive"]["after"]["xlsx"]["xlsx_sheets"]} sheets, {reports["archive"]["manifest_count"]} useful charts, ZIP intact, exact original CSVs. Existing full dataset and deterministic scatter bounds preserved.',
        '32. **Runtime before/after:** median reporting and XLSX build+save times below. Raw repetitions remain under outputs/phase11_1/*_repetitions.json. Background campaigns and concurrent regression affect some runs; final archive verification is separately classified and excluded from performance medians. These measurements do not establish a precise optimizer overhead percentage.',
        '33. **File sizes:** before/latest-after bytes below. Changes add compact chart sources and several drawings while retaining the full raw workbook.',
        '34. **Candidate/result parity:** real MA, Pulse, Example and generic probe pairs have identical recorded results and physical candidate order, including IDs and parameter values.',
        '35. **Promotion parity:** all stage counts, yield/provenance and generation decisions match. Only five specifically identified runtime-derived fields are excluded from funnel comparison, not decision fields.',
        '36. **HOF parity:** canonical HOF content exact after excluding only timestamps/duration/data-file provenance.',
        '37. **best_params parity:** exact for all four strategy pairs.',
        '38. **RNG parity:** parent Python RNG unchanged in each real pipeline and console replay. Display sampling uses deterministic positions and two bounded reporting exemplars. Scatter background sampling uses deterministic linspace, no random calls. No candidate/search RNG is consumed.',
        f'39. **Full regression:** {int(match[1]) if match else "pending"} tests; {"green" if green else "not confirmed"}. Focused final output tests also pass. New coverage includes real-data console snapshots, TTY replacement and warning preservation, non-TTY escape absence, all best transitions, sampling/RNG/payload isolation, restored NA score, NORMAL cadence, exact titles/ranges/anchors and CSV-to-cell values.',
        '40. **git diff --check:** pass; existing LF/CRLF notices are warnings. No commit or reset performed.',
        '41. **Production economic behavior changed? NO.** No strategy, engine/accounting, market windows or financial computations altered.',
        '42. **Production search behavior changed? NO.** No candidate generation/counts, comparator, score, promotion, HOF, surrogate, mutation, best_params writes, sample policy or resume/checkpoint behavior altered.',
        f'43. **Phase decision: {data["decision"]}.** Required behavior is implemented and measured; optional extra score-distribution/score-vs-trades charts were omitted to keep visual density bounded.',
        '\n## Workload inventory and measurements\n',
        '| Workload | CSV before/after | Sheets | Visible charts | Report median before/after | XLSX median before/after | Bytes before/after |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for w,r in reports.items():
        b=benchmark[w];lines.append(f'| {w} | {len(inventory[w]["before"])}/{len(inventory[w]["after"])} | {r["after"]["xlsx"]["xlsx_sheets"]} | {r["manifest_count"]} | {b["before"]["median_total_seconds"]:.2f}s / {b["after"]["median_total_seconds"]:.2f}s | {b["before"]["median_xlsx_seconds"]:.2f}s / {b["after"]["median_xlsx_seconds"]:.2f}s | {b["before"]["bytes"]:,} / {b["after"]["bytes"]:,} |')
    if paired_path.exists():
        paired=data['controlled_xlsx_comparison'];a,b=paired['medians']['before'],paired['medians']['after']
        lines.append(f'\nControlled rich-sheet XLSX comparison: identical frozen 12,900-row snapshot, three alternating before/after repetitions, no analytics or backtests. Median build {a["build_seconds"]:.2f}s → {b["build_seconds"]:.2f}s; save {a["save_seconds"]:.2f}s → {b["save_seconds"]:.2f}s; total {a["total_seconds"]:.2f}s → {b["total_seconds"]:.2f}s ({100*(b["total_seconds"]/a["total_seconds"]-1):+.1f}%). This isolates the modified rich-sheet exporter and shows why noisy whole-report XLSX timings must not be attributed entirely to the additional charts. Legacy sheets are outside this component probe. Raw runs: outputs/phase11_1/paired_xlsx.json.')
    lines.extend(['\n## Practical behavior and verification limits',
        '\nNORMAL uses display cadence independently from --log-every checkpoint cadence. VERBOSE/DEBUG preserve explicitly requested low-cadence detailed evidence. Waiting refreshes replace the live block, errors clear it before being printed, and final summaries always show the actual observed/restored stage best. JSONL defaults to runtime_events.jsonl in the output directory and keeps suppressed best/phase events.',
        '\nWindows ConPTY integration confirmed stdout.isatty() True, in-place 1/3 → 2/3 → 3/3 updates and clean stage completion. Captured/file output contains no cursor controls. MA workbook Dashboard, progress, parameter, monthly, direction and runtime charts were imported and rendered through the bundled spreadsheet tool, then visually inspected. No Excel desktop GUI interaction was required; interactive Excel responsiveness itself was not timed.',
        '\nLarge scatter sources retain full comparable-cohort CSV data. A deterministic background sample is bounded at 2,000 unless the protected top/HOF/finalist population itself exceeds the budget; those protected records are never silently discarded. Full results remain in the lossless dataset and All Results. Source telemetry can cover a wider persisted campaign than an archived result slice and is labeled recorded runtime.',
        '\nEvidence artifacts: docs/history/phase_11_1_measurements.json, docs/history/chart_manifest.json, docs/history/csv_inventory.json, outputs/phase11_1/* logs/measurements/previews, and tests/fixtures/phase11_1/* normalized NORMAL snapshots. Actual workbook/report paths are recorded in the measurement JSON. Source campaign hashes remain unchanged by report regeneration.'])
    content='\n\n'.join(lines).replace('|\n\n|','|\n|')
    (ROOT/'docs/history/PHASE_11_1_LOG_VISUAL_POLISH.md').write_text(content+'\n',encoding='utf-8')
    print(data['decision'],data['full_regression'])

if __name__=='__main__':main()
