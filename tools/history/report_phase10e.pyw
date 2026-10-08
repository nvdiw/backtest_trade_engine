"""Publish Phase 10E measured results; never substitutes historical timings for paired runs."""
import hashlib,json,re,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'outputs/phase10e'
median=statistics.median
records={}
for workload in ('ma','pulse','archive'):
    arms={arm:[json.loads(p.read_text()) for p in sorted(OUT.glob(f'final_{workload}_{arm}_*.json'))] for arm in ('before','after')}
    summaries={}
    for arm,runs in arms.items():
        summaries[arm]=dict(total_seconds=median(r['total_seconds'] for r in runs),
            build_seconds=median(r['timings']['xlsx_build_seconds'] for r in runs),
            save_seconds=median(r['timings']['xlsx_save_seconds'] for r in runs),
            xlsx_seconds=median(r['timings']['xlsx_build_seconds']+r['timings']['xlsx_save_seconds'] for r in runs),
            peak_rss_mb=median(r['peak_rss_mb'] for r in runs),file_bytes=median(r['bytes'] for r in runs),
            components={key:median(r['timers'][key]['seconds'] for r in runs) for key in runs[0]['timers']})
    reference=arms['after'][-1];raw=next(r for r in reference['sheet_timings'] if r['sheet']=='All Results')
    records[workload]=dict(rows=raw['rows'],columns=raw['columns'],
        counts={key:reference['workbook_stats'][key] for key in ('sheets','charts','tables','styles')},
        repetitions=len(arms['before']),medians=summaries,
        improvement_percent=100*(1-summaries['after']['total_seconds']/summaries['before']['total_seconds']),
        xlsx_improvement_percent=100*(1-summaries['after']['xlsx_seconds']/summaries['before']['xlsx_seconds']),
        production_files_unchanged=all(r['production_files_unchanged'] for rs in arms.values() for r in rs),
        csv_bytes_equal_across_all_runs=all(r['csv_hashes']==arms['before'][0]['csv_hashes'] for rs in arms.values() for r in rs),
        new_backtests=0,raw_runs=arms)
    assert records[workload]['production_files_unchanged'] and records[workload]['csv_bytes_equal_across_all_runs']
parity=json.loads((OUT/'semantic_parity.json').read_text());assert all(r['equal'] for r in parity.values())
archive=records['archive'];last=archive['raw_runs']['after'][-1]
export=json.loads((Path(last['output'])/'xlsx_performance.json').read_text())
baseline=json.loads((OUT/'baseline_sheet_components.json').read_text())
libraries=json.loads((OUT/'library_probe.json').read_text())
export.update(xlsx_total_seconds=export['xlsx_build_seconds']+export['xlsx_save_seconds'],
    xlsx_prepare_seconds=sum(r['prepare_seconds'] for r in export['sheet_timings']),
    xlsx_write_seconds=sum(r['write_and_number_format_seconds'] for r in export['sheet_timings']),
    xlsx_style_seconds=export['header_style_and_conditional_formatting_seconds']+export['legacy_number_format_and_wrap_seconds'],
    xlsx_chart_seconds=sum(r['seconds'] for r in export['chart_timings']),
    xlsx_width_seconds=sum(r['width_seconds'] for r in export['sheet_timings']),
    xlsx_rows=archive['rows'],xlsx_columns=archive['columns'],
    xlsx_cells_estimated=68*12+sum((r['rows']+1)*r['columns'] for r in export['sheet_timings']),
    aggregate_provenance='Derived from the saved final archive component timers; no source artifact rewritten.')
log=(OUT/'full_suite.log').read_text(encoding='utf-8');test=re.search(r'Ran (\d+) tests in ([\d.]+)s\s+OK',log);assert test
changed=['analytics_dashboard.py','analytics_export.py','optimization_analytics.py','optimization_persistence.py','report_style.py',
    'tests/test_phase10e_export.pyw','tools/history/verify_phase10.pyw']
measurements=dict(schema_version=1,phase='10E',decision='PARTIAL',economic_behavior_changed=False,search_behavior_changed=False,
    experiment_protocol='Sequential before/after interleaving; 3 MA/Pulse and 2 archive repetitions; normal LiveProgress enabled; no backtests.',
    environment=dict(platform='Windows spawn-compatible',python='3.13.9',openpyxl='3.1.5',pandas='2.3.3',numpy='2.3.3',lxml=False,xlsxwriter=False,pyarrow=False),
    baseline_reference=dict(historical_archive_seconds=111.43,current_matched_archive_seconds=archive['medians']['before']['total_seconds'],
        note='Historical timing is context only, not a matched cumulative speedup.'),
    workloads=records,semantic_parity=parity,large_reopen=json.loads((OUT/'large_reopen.json').read_text()),
    export_timing=export,diagnostic_baseline_components=baseline,
    csv_pipeline_probe=json.loads((OUT/'csv_pipeline_probe.json').read_text()),
    bounded_writer_comparison=libraries,
    csv_pipeline_policy=dict(minimum_rows=2000,block_size_bytes=256*1024,queue_blocks=2,compression_level=3),
    compression_probe=json.loads((OUT/'compression_probe.json').read_text()),
    tests=dict(baseline=805,new_focused=16,passed=int(test.group(1)),total=int(test.group(1)),seconds=float(test.group(2)),diff_check='PASS'),
    source_sha256={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in changed},
    frozen_baseline_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.glob('baseline_*.pyw')},
    classifications=dict(P0=[],P1=[],P2=['Repeated full worksheet passes for dimensions, widths and numeric styles.','Sequential large lossless CSV formatting/compression.'],
        P3=['Additive XLSX component telemetry.','Atomic workbook/export publication and real large-sheet row progress.']),
    remaining_bottleneck='Pure-Python openpyxl/et_xmlfile serialization of 240 MB All Results XML, plus mandatory lossless CSV and unchanged parameter analytics.',
    next_phase='Full-feature, same-interpreter XlsxWriter comparison after promising raw-sheet probe; target still unmet. No optimizer intelligence integration.')
(ROOT/'docs/history/phase_10e_measurements.json').write_text(json.dumps(measurements,indent=2,allow_nan=False),encoding='utf-8')
lines=['# Phase 10E — Large Campaign XLSX & Export Performance','',
    '**Decision: PARTIAL.** Production economic behavior changed: **NO**. Production search behavior changed: **NO**.','',
    f"The matched 12,900-row archive improves {archive['improvement_percent']:.1f}% ({archive['medians']['before']['total_seconds']:.2f}s → {archive['medians']['after']['total_seconds']:.2f}s), below the 25% target. XLSX alone improves {archive['xlsx_improvement_percent']:.1f}%. All information, analytic values and existing presentation policies are retained.",'',
    '## Protocol and scope','',
    'Windows Python 3.13.9, pandas/NumPy 2.3.3, openpyxl 3.1.5; lxml, XlsxWriter and Parquet engines absent from the supported benchmark interpreter. Frozen pre-change reporting modules are retained under outputs/phase10e. Normal Phase 10D progress is enabled. Runs are serial and interleaved before/after. MA/Pulse have three repetitions per arm; the expensive archive has two. Timings include loading, analytics, lossless exports, JSON, workbook build and save; interpreter import startup and verification are outside the timed interval. Profiled runs and diagnostic component probes are excluded from acceptance medians. No new backtests were run.','',
    'MA/Pulse use the same completed-cycle evidence as Phase 10C (274/198 observations). The archive is the exact existing Phase 10C three-completed-cycle slice (12,900 observations), not the entire live 86,000-evaluation campaign. No new source truncation occurred. Archive HOF candidates outside the slice cannot be matched; existing NA dashboard values are preserved rather than inventing winners. The historical 111.43s timing is context, not a valid paired baseline for this machine/run.','',
    '## Required benchmark table','',
    '| Workload | Rows | Sheets | Charts | Before total | After total | Gain | Before save | After save | Before bytes | After bytes | Peak RSS before/after MiB |',
    '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
for name,row in records.items():
    a,b=row['medians']['before'],row['medians']['after'];counts=row['counts']
    lines.append(f"| {name} | {row['rows']:,} | {counts['sheets']} | {counts['charts']} | {a['total_seconds']:.2f}s | {b['total_seconds']:.2f}s | {row['improvement_percent']:.1f}% | {a['save_seconds']:.2f}s | {b['save_seconds']:.2f}s | {a['file_bytes']:,.0f} | {b['file_bytes']:,.0f} | {a['peak_rss_mb']:.1f} / {b['peak_rss_mb']:.1f} |")
lines+=['','Peak RSS is the median of sampled per-run peaks (100ms interval); all raw peaks are in JSON. MA improves; Pulse is 2.3% slower in this noisy short benchmark, within the 5% non-regression limit. No memory growth approaching 25% occurs.','',
    '| Workload | XLSX build before/after | XLSX total before/after | XLSX gain | Tables | Styles |',
    '|---|---:|---:|---:|---:|---:|']
for name,row in records.items():
    a,b=row['medians']['before'],row['medians']['after'];c=row['counts']
    lines.append(f"| {name} | {a['build_seconds']:.3f}s / {b['build_seconds']:.3f}s | {a['xlsx_seconds']:.3f}s / {b['xlsx_seconds']:.3f}s | {row['xlsx_improvement_percent']:.1f}% | {c['tables']} | {c['styles']} |")
a,b=archive['medians']['before'],archive['medians']['after'];ca,cb=a['components'],b['components']
lines+=['','## Ranked large-report bottlenecks','',
    '| Component | Before seconds | After seconds | Before/after % reporting time | Change |',
    '|---|---:|---:|---:|---:|']
items=[('Lossless dataset export',ca['export_candidates'],cb['export_candidates']),
       ('Parameter analysis (unchanged)',ca['parameter_analysis'],cb['parameter_analysis']),
       ('Raw result loading (unchanged)',ca['load_candidates'],cb['load_candidates']),
       ('Save / XML serialization / ZIP',a['save_seconds'],b['save_seconds']),
       ('Rich sheet cell writes / initial number formats',ca['write_table'],cb['write_table']),
       ('AnalyticsSnapshot preparation (unchanged)',ca['build_snapshot'],cb['build_snapshot']),
       ('Shared final styles / conditional formatting',ca['style_report'],cb['style_report']),
       ('Pareto analysis (unchanged)',ca['pareto_frontier'],cb['pareto_frontier']),
       ('Stage funnel aggregation (unchanged)',ca['rejection_funnel'],cb['rejection_funnel']),
       ('Charts',ca['chart'],cb['chart'])]
for label,x,y in items:lines.append(f'| {label} | {x:.4f} | {y:.4f} | {100*x/a["total_seconds"]:.2f}% / {100*y/b["total_seconds"]:.2f}% | {y-x:+.4f}s |')
lines+=['','These are observed medians, not causal credits for unchanged components. Some nested timers overlap (charts inside Dashboard, formatting inside writes); do not sum this table as an exclusive wall-time partition. The profiled baseline is 171.5s versus ~100s unprofiled and is not a performance baseline. Threading/heartbeat cumulative profile times overlap; explicit wall timers govern the decision.','',
    '## Sheet-writing phase diagnostic','',
    'A separate frozen-snapshot probe attributes pre-change rich-sheet operations. It is diagnostic, not an additional acceptance run (it ran during regression). Legacy sheets are included in the live after telemetry but are excluded below for like-for-like scope.','',
    '| Phase, rich sheets only | Before | After | Interpretation |','|---|---:|---:|---|']
rich=set(r['sheet'] for r in baseline['sheets']);new=[r for r in export['sheet_timings'] if r['sheet'] in rich]
oldsum=lambda k:sum(r[k] for r in baseline['sheets']);newsum=lambda k:sum(r[k] for r in new)
for label,x,y,note in [
 ('Raw cell writes',oldsum('write'),newsum('write_and_number_format_seconds'),'After includes number formats; compare combined work.'),
 ('Initial numeric styles',oldsum('number_format'),None,'Merged into the write pass; not claimed as zero work.'),
 ('Width calculation / column materialization',oldsum('width'),newsum('width_seconds'),'Same first-50-row policy; avoid full-column tuples.'),
 ('Table bounds / construction',oldsum('table'),newsum('table_seconds'),'Use known row/column bounds; tables retained.'),
 ('Color-scale conditional formatting',oldsum('conditional_formatting'),newsum('conditional_formatting_seconds'),'Known last row avoids repeated max_row scans.')]:
    lines.append(f'| {label} | {x:.6f}s | {y:.6f}s | {note} |' if y is not None else f'| {label} | {x:.6f}s | included | {note} |')
lines+=['','The standalone largest-sheet ZIP probe at level 6 takes ~2.54s. Openpyxl exposes one save operation; full XML and ZIP times are not separately instrumented in production, and this probe must not be subtracted to fabricate an exact serialization time. Final save remains ~10.54s.','',
    '## Top ten slowest archive sheets','',
    '| Sheet | Rows | Columns | Cell write + number format | Other measured preparation/bounds/width/CF |','|---|---:|---:|---:|---:|']
for row in sorted(export['sheet_timings'],key=lambda r:r['total_seconds'],reverse=True)[:10]:
    other=sum(row[k] for k in ('prepare_seconds','table_seconds','width_seconds','conditional_formatting_seconds'))
    lines.append(f"| {row['sheet']} | {row['rows']:,} | {row['columns']} | {row['write_and_number_format_seconds']:.6f}s | {other:.6f}s |")
lines+=['','Per-sheet numeric formatting is part of writing. Shared header/conditional styling and the legacy wrap/format pass are separately measured, not arbitrarily distributed across sheets. Every prepared summary/raw sheet is listed in machine JSON; Dashboard assembly is the residual around nested sheet/chart work. Existing legacy summary caps remain unchanged, with full analytical CSVs and complete All Results.','',
    '## Changes retained','',
    '1. Single-pass rich-sheet writer converts scalars once, assigns their final existing number formats while writing, and collects widths from the same bounded rows. Shared styling skips only already-applied numeric formats; header styles and conditional rules remain. It uses public openpyxl Cell/append APIs, not shared mutable style arrays. Known bounds replace full-sheet dimensions/max_row scans for tables and CF. Legacy width scans are bounded to the same first 100 data rows. Archive workbook build improves ~26%, while workbook total improves ~11%.','',
    '2. Reporting-only large gzip CSV export overlaps unchanged pandas CSV formatting with a bounded consumer queue (two blocks, 256KiB producer threshold, one-row overshoot possible). Compression remains level 3, ordered UTF-8 contents are exact, consumer failures propagate, and close joins the thread. Applied only from 2,000 rows; small exports retain the existing path. The two paired CSV-only probes improve ~11.5%, and every full-report CSV comparison is exact after decompression. No production checkpoint/cache serializer is changed.','',
    '3. Workbook and large CSV publish through unique temporary paths and atomic replace, with cleanup on failure. Existing standard XLSX filename is retained. This is report safety, not a proven historical economic correctness bug.','',
    '4. xlsx_performance.json is additive and keeps report_performance.json\'s existing float-only timing contract. It exposes total/prepare/write/style/chart/width/save times, source rows, columns, estimated cells, byte size, counts and per-sheet/chart timings. Large sheets emit real progress every 2,000 rows; save heartbeat remains. There is no per-cell timer, new dependency, source RNG use or data reduction.','',
    '## Ideas tested or declined','',
    '- Tested gzip level 1: ~2s compression-only savings but ~9.4% larger lossless data; rejected. XLSX ZIP level 3 saves ~0.7s on the largest member but doubles its compressed size; level 1 grows it ~2.5× for ~0.8s savings; rejected. Compression defaults remain unchanged.','- Table or chart removal: declined. Chart construction is ~0.003s; table-object creation is sub-millisecond. The expensive old table phase was repeated dimension scans, now removed. All tables and charts survive.','- New scatter sampling: declined. Phase 10C already plots one comparable cohort with a deterministic 2,000-point maximum (300 archive points); no analytical/ranking sampling occurs.','- Style reduction: declined. Only 27 archive styles, with no style explosion. The issue was repeated application, not format count.','- Streaming/write-only or mixed-file merges: declined on compatibility review. The rich Dashboard relies on merged cells and normal-mode editing; there is no supported per-sheet normal/write-only hybrid in this architecture. No fragile workbook merging was added.','- Writer migration: not implemented. A bounded All Results comparison was run in the bundled Python 3.12.14 interpreter, where both openpyxl 3.1.5 + lxml and XlsxWriter 3.2.9 are available. Both arms share that interpreter; this is a valid raw-sheet comparison but cannot be mixed with supported-interpreter whole-report timings. Median raw-sheet total is 12.38s versus 8.08s (~34.7% faster), with zero raw-cell value mismatches after reopening. Raw-sheet sizes are ~15.40MB versus ~13.17MB. This prototype does not prove full Dashboard/chart/header-style parity. Single-process RSS drifts across repetitions, so it is not a migration memory claim. No dependency or default exporter changed. A full-feature same-environment comparison is required before migration.','',
    '## Cost classification\n\nRequired: all raw/core values, complete lossless export, serialization/save, analytical aggregates. Useful: Dashboard, tables/filters, charts, conditional formatting and runtime metadata. Optional presentation retained: bounded widths and decorative styles. Redundant work eliminated: full-column tuple materialization, repeated dimension/max_row scans and duplicate numeric-format passes. No useful sheet or data was removed.\n\n## Completeness, integrity and usability','',
    'All three workload pairs pass a streaming semantic XLSX comparison of cell coordinates, types, values and number formats (generation timestamps excluded), row counts, filters/freeze panes, table XML and chart XML/source references. All 11 analytical CSV files are byte-identical across every benchmark repetition. Lossless gzip payload SHA-256 matches exactly. Candidate ranking/top/HOF-linked values and parameter/monthly/directional/runtime data therefore preserve their existing meanings. Production cycle sources, HOF, best_params and campaign state/config hashes are unchanged in all 16 report runs.','',
    'The large workbook fully reopens with openpyxl normal mode: 12,900 All Results rows × 53 columns, A1:BA12901 table, A2 freeze, 25 sheets, 5 charts, 12 tables, 27 styles, 19 conditional ranges / 37 rules. All formulas remain absent (static snapshot values), and ZIP integrity passes. The dominant member is All Results XML: 240,193,318 bytes uncompressed / ~15.5MB compressed. No duplicate chart dataset expansion or useful information removal occurred. Representative MA Dashboard, Top Candidates and Runtime views were rendered and inspected; layout is unchanged. Missing metrics remain NA, not invented zeros.','',
    '## Regression and isolation','',
    f'**{test.group(1)} / {test.group(1)} tests pass in {test.group(2)}s** (805 baseline + 16 new Phase 10E tests). Full runner includes Phases 9/10A/B/C/D/E, optimizer/execution/accounting/multiprocessing, analytics, storage and resume. New tests cover exact gzip data/types/Unicode/nonfinite values, bounded queue/closure/errors, atomic failure cleanup, scalar/number-format parity, no format leakage, bounded width including decoded bytes, full large row/table/filter/freeze/reopen behavior, nonnegative telemetry, real bounded progress, RNG/frame isolation and repeated report builds with BacktestRunner.run guarded against calls. git diff --check passes; existing LF/CRLF notices are warnings only.','',
    'A report rebuild executes zero backtests. Reverification tests preserve all source bytes and produce identical ranking CSVs. Optimizer resume/cache/scoring/promotions/strategy/accounting code and policies are unchanged; strict old-code fingerprint guards are not weakened. No frozen Phase 9 cohort/OOS artifacts were edited.','',
    '## Files and classification','',
    'Inspected: optimization_analytics.py, analytics_dashboard.py, optimization_persistence.py, report_style.py, live_progress.py, backtest_runner.py (guard target only), Phase 10C/D tests/reports, archived result/report artifacts and profiler output.','',
    'Changed in this phase: analytics_dashboard.py, analytics_export.py (new), optimization_analytics.py, optimization_persistence.py (report export only), report_style.py, tests/test_phase10e_export.pyw, tools/history/verify_phase10.pyw, Phase 10E benchmark/probe/verification/report tools and these two deliverables. Existing user strategy/profile edits were preserved.','',
    'P0: none proven. P1: none proven. P2: repeated workbook passes/bounds and sequential large CSV compression are measured reporting overhead. P3: additive export telemetry, atomic report safety and large-sheet progress. Expected behavior: rich Dashboard/table/chart serialization, complete lossless payloads, and NA where the archived slice has no matching HOF evidence.','',
    '## Decision and next step','',
    '**PARTIAL**, not PASS: the archive misses the 25% whole-report target despite ~26% faster XLSX building and ~11% faster XLSX overall. Representative regressions are below 5%, memory remains stable, contents are preserved, and full regression is green. No optimizer economic/search behavior changed.','',
    'Remaining export bottleneck: pure-Python XML serialization of the large raw sheet (~10.54s total save), plus the complete gzip dataset (~22.6s); unchanged loading/parameter analysis consume most remaining whole-report time. Complete a same-interpreter full-feature XlsxWriter comparison with exact rich-feature/value parity after the promising raw-sheet result before increasing exporter complexity. Phase 10F is not automatically recommended as a completed-export follow-on, because the Phase 10E target remains unmet. Do not weaken reporting completeness or optimizer work.','',
    'Artifacts: docs/history/phase_10e_measurements.json; outputs/phase10e/large_report/optimization_report.xlsx; outputs/phase10e/*_profile.txt, semantic_parity.json, large_reopen.json and representative PNG previews. All measurements retain raw repetitions.']
inventory=['## Optimization inventory','',
    '| Change | Reason / measured evidence | Correctness risk controlled | New tests |',
    '|---|---|---|---|',
    '| Single-pass cells/final numeric formats and known bounds | ~26% faster archive XLSX build; remove repeated scans | Type/format/width drift; no shared mutable styles | Two-pass parity, number-format isolation, scalar types, bounded widths, full rows/reopen |',
    '| Bounded gzip reporting pipeline | ~11.5% CSV-only paired gain; unchanged compression/text | Order/error propagation/thread lifetime | Exact UTF-8/nonfinite payload, bounded queue, consumer failure/closure |',
    '| Atomic report publication | Keep partial output away from final filenames | Losing previous valid report on writer failure | Success/failure cleanup and previous-file retention |',
    '| Component timers and real row progress | Machine-readable export costs with normal UX preserved | Misleading counts or state/RNG effects | Nonnegative sections, real bounded progress, frame/RNG/source isolation, zero-backtest regeneration |','']
position=lines.index('## Ideas tested or declined');lines[position:position]=inventory
(ROOT/'docs/history/PHASE_10E_LARGE_XLSX_PERFORMANCE.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print('Published Phase 10E report and measurement JSON')
