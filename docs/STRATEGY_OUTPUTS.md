# Strategy outputs

Optimizer evaluation records are independent of winner selection. A rejected,
zero-trade, or failed evaluation remains a row; it must not be presented as a
qualified winner. Empty `hall_of_fame.csv` and `candidate_catalog.csv` mean no
finalists, not no tests.

## Files

- `optimization_results.csv`: normal grid/smart evaluations, including failures.
- `cycles/cycle_*/<stage>_results.csv[.gz]`: authoritative Auto evaluation records.
- `evaluation_index.csv`: paths and row/error/eligible counts for every readable
  per-stage CSV under `evaluations/`. Auto exports use lossless `.csv.gz` files;
  follow the indexed paths (`pandas.read_csv` detects gzip automatically).
  Updated incrementally during publication. Legacy plain Auto exports are
  replaced only after the compressed export and new index are published.
- `all_evaluations.csv`: combined export generated at the end of a normal run,
  or by explicitly rebuilding Auto reports:

  ```powershell
  py optimize.py report outputs/pulse/optimize
  ```

The combined Auto export is a snapshot at rebuild time. Use `evaluation_index.csv`
for ongoing runs. Source CSVs retain full `result_json` and `parameters_json`.
The explicit combined export remains an ordinary CSV. No optimizer evidence,
detail arrays, checkpoints, temporal evidence, or seed snapshots are removed by
analytical export compression. Existing campaigns migrate on report publication;
no manual cleanup is necessary. A locked old export is retained and retried.
Readable exports expose arbitrary metrics as `result.<name>`, dictionary leaves
as dotted columns, and ordered arrays (daily results, monthly returns, trade
profits, etc.) as JSON cells. Parameters use `parameter.<name>` to prevent name
collisions. Literal dots and tildes in keys are escaped as `~1` and `~0`.

## Strategy contract

Return a mapping from the strategy callable. Ranking requires `score` and
`closed_trades` plus the configured gate metrics. Reporting stores every returned
field without a strategy-specific allowlist. Supported values are JSON scalars,
nested dictionaries/lists/tuples, NumPy scalars/arrays, dates and paths. Infinite
and NaN values are represented explicitly as strings in complete JSON payloads.
Unsupported values produce recorded worker errors. The parent process is the
only writer of shared optimizer CSVs.

New fields survive resume and export. Legacy files remain readable, including
`extra_metrics_json`. Data omitted by old versions cannot be reconstructed without
rerunning that evaluation. Rebuilding reports does not rerun trades or relax gates.

## Trade and backtest reports

Standalone strategy scripts share one CLI and one backtest output contract.
Their normal console output includes `BACKTEST START`, parameter source,
execution/report phases, `BACKTEST COMPLETE`, the same five-metric summary and
output paths. `--verbose` adds trade details, `--quiet` suppresses console logs,
and `--color auto|always|never` controls the shared palette. Optional
`--runtime-events FILE` records plain structured JSONL events, including in quiet
mode. Strategy-specific extra diagnostics remain in the complete result.

Every native `BacktestJob` publishes `result.json`, `params.json`,
`run_summary.csv`, `metric_availability.csv`, `output_contract.json`, `job.log`,
`artifact_manifest.json` and `report_index.html`. `run_report.xlsx` uses the same
worksheets and formatting for every strategy; `--no-excel` disables it and the
trade workbook while retaining CSV/JSON reports. `--no-trade-log` disables trade
and result reports; explicit `--result-json FILE` can still save the result.
Chart files use the shared renderer; overlays follow each strategy's signals.
Pulse's daily and replay diagnostics remain additional artifacts.

`run_summary.csv` includes all returned metrics, including nested diagnostics.
`TradeCSVLogger.log_trade(..., metadata={...})` accepts optional strategy-specific
trade details. Unknown row fields and nested metadata are preserved in trade CSVs.
CSV publication uses a temporary file plus atomic replacement, so an unsuccessful
write leaves the previous report intact. Archived Auto CSVs are replaced from
the current live source before that source is removed.

Optimize mode still avoids shared per-trade disk writes: its output is one complete
result per evaluation, including any detail arrays the strategy returns. For a
full order ledger of a selected configuration, run its backtest. Metrics that
a strategy never computes or returns are not invented as zeroes.
