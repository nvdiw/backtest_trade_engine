# Shared plugin report job

Strategies supply trading decisions and result data. `BacktestJob` submits the
completed result to `ReportJob`; strategy modules do not implement their own
CSV/XLSX serializer. Optimizer workers remain result-only: report publication
is performed by the parent process, never during worker evaluations.

The public presentation contract lives in `reporting_contract.py`, version 1.
The contract does not change score calculation, optimizer selection or RNG.

## Backtests

Every native plugin with report publication enabled gets:

- `result.json` and `params.json`: complete portable payload and configuration.
- `run_summary.csv`: the same ordered columns for every strategy, including a
  fixed `plugin_metrics_json` extension column.
- `metric_availability.csv`: metric, value, unit, status and reason, in a fixed order.
- `run_report.xlsx`: Run, Metrics, Parameters, Monthly Performance, Long vs Short,
  Plugin Data and Chart Coverage, using the shared Excel renderer and palette.
- `output_contract.json`, `chart_coverage.json`, `job.log`, an artifact manifest
  and a local `report_index.html` with links to the available outputs.

Existing trade ledgers, chart images and detailed strategy reports remain
available as evidence. The common workbook and summary are the stable entry
points; strategy-specific diagnostic values live in their extension section.
The JSON payload is authoritative for long/nested data that exceeds Excel cell
limits. No metric is reconstructed from an unrelated proxy.

Legacy/external plugins returning mappings can use the same consumer:

```python
from reporting_job import ReportJob
ReportJob(output_dir).publish_result(result, parameters)
```

Or publish an already produced result without rerunning trading:

```text
python -m reporting_job --result result.json --params params.json --output-dir outputs/my_report
```

Missing data is `UNAVAILABLE` with a reason; a genuine zero is `AVAILABLE`.
Malformed numeric metrics are `INVALID`. Ratios without a finite denominator
are `UNBOUNDED`. Source values are preserved. Author preflight rejects invalid
optional standard metrics before accepting a smoke test.

## Optimization reports

`build_report` delegates to `ReportJob` and consumes one `AnalyticsSnapshot`.
`analysis/job_results.csv` and the workbook's All Results sheet have the same
fixed core columns, with `additional_scalar_metrics_json` for plugin extensions.
Original unfiltered/lossless evaluation exports remain available for audits.
Top Candidates, monthly and direction views use standard headers. Recorded
fraction and percent monthly returns retain their distinct units.

The eleven registered chart roles always appear in `chart_coverage.json` and
the Chart Coverage worksheet. A chart is generated only with actual finite
evidence; otherwise its requirements are stated. With Excel disabled, coverage
is still exported as `DISABLED`. Existing `chart_manifest.json` describes only
charts actually generated, preserving its compatibility contract.

## Logging

Console display and JSONL persistence are independent. Disabling progress does
not discard file events. Every completed evaluation has a correlated stage,
candidate ID and evaluation index in the runtime event stream; result CSV/JSON
is the source for the complete economic payload.

TTY output uses cyan progress, green completion/best, amber warnings and red
errors. Redirected output remains plain; `NO_COLOR` disables automatic color.
Library consumers can choose `color='auto'`, `'always'` or `'never'`.
Heartbeats name the actual running phase. Status lines are clipped to terminal
width while file events retain their complete text.

## Verification

`tests/test_reporting_job.py` creates its own inputs in temporary directories.
It checks unknown, minimal, long-only and short-only payloads, layout parity,
JSON preservation, monthly units, absent/invalid metrics, chart coverage, quiet
logging, colors, narrow terminals, the public CLI and failed workbook writes.
Clean-environment analytics checks do not depend on ignored benchmark outputs.

Each individual artifact is atomically replaced. A failed report publication
propagates an exception and publishes no new index; the files of a report set
are not a multi-file transaction. Consumers requiring a completed set should
use the manifest/index published last, and immutable analytics report directories.

Verification on 2026-10-05:

- Main discovery: 714 tests passed (484.846 seconds).
- Explicit `.pyw` research/runtime/reporting suites: 135 tests passed (56.345 seconds).
- Final affected integration suites: 37 tests passed; final job unit suite: 8 passed.
- Actual native Example workbook: all seven common worksheets rendered and
  reviewed, including integer counts, monthly fraction formatting and charts.
- Minimal unknown-plugin workbook: unavailable-chart reasons rendered and
  reviewed; no synthetic profit or monthly return was inserted.

Local evidence is under `outputs/report_job_*.log` and
`outputs/report_job_demo/`; generated outputs are intentionally Git-ignored.

## Large campaigns: bounded summary reports (2026-10-06)

The analytics CLI now defaults to summary mode. It scans **all** source rows for
counts, rejection statistics, cohort summaries and descriptive selections,
but avoids retaining duplicate raw JSON, repeated constant configuration fields
and nested diagnostic/trade arrays in the analysis frame. Per-row parameters
are encoded as a delta over `optimizer_config.base_tune`; selected parameter
recommendations reconstruct the complete effective mapping.

The default detail bound is 5,000 rows per CSV/detail view. The workbook uses
`Candidate Details` and shows the displayed/total row counts. Persisted winners
are protected first, with remaining rows selected across comparable cohorts.
Export inventories explicitly state total/exported rows and scope. Counts on
the dashboard and aggregate statistics always describe the entire input.

Instead of rewriting a multi-gigabyte archive, `source_dataset.json` records
the original complete result file paths, sizes and timestamps. Existing source
files, checkpoints and optimizer decisions are not changed. Parameter
importance/stability and exact Pareto computation are deferred by default and
their absence is explicitly labelled. Source files must remain available for
the reference to serve as complete evidence; a summary is not a portable full
archive. No report mode changes the stored strategy results.

```powershell
python optimization_analytics.py "PATH_TO_CAMPAIGN" --detail-rows 1000
```

For deep analysis with small output files, add `--deep-analysis`. For the
explicitly heavy, portable archive and all result rows, add `--full`.
Library consumers use `ReportOptions`; automatic mode switches campaigns with
more than 25,000 checkpoint evaluations to summary mode, while preserving the
existing full-report behavior for small campaigns.

Full compressed CSV export now reports actual serialized row counts in bounded
chunks; the heartbeat is no longer the only indication of archive progress.
Existing running Python processes must be restarted to use these changes.

The reproducible bounded real-source benchmark is
`tools/benchmark_summary_report.py`. It isolates reporting from current market
coverage reads; its results are not an ETA for an entire live campaign.

Measured on 500 actual MA evaluations (100-row summary detail bound): full
report 9.05 seconds, summary 2.20 seconds; DataFrame storage 32.14 MB versus
1.09 MB; total artifacts 21.63 MB versus 1.77 MB; Excel 788 KB versus 212 KB.
The summary intentionally defers deep analysis and limits detail rows. These
figures do not establish a time or peak-RAM guarantee for 570,114 evaluations.
Evidence: `outputs/summary_benchmark/measurements.json`.

Verification: 47 relevant Python regression tests and all 135 explicit `.pyw`
suites passed. Final summary tests (4) and dashboard tests (16) passed after
the final layout changes. The bounded candidate sheet, total/displayed row
labels and deferred-chart reasons were visually checked using the actual XLSX.
