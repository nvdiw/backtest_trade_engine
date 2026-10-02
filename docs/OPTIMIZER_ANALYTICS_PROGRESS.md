> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [strategy authoring guide](STRATEGY_AUTHORING.md). Commands and defaults below reflect the work recorded here.

# Optimizer analytics implementation checkpoint

User authorization (2026-09-13): implement the reviewed analytics/reporting upgrades;
preserve existing strategy signals, optimizer score semantics, qualification and
resume behavior. Leave durable progress so work can continue after a credit/session
interruption. No scheduled execution or automatic credit renewal is assumed.

Data policy: new automatic runs use the latest actual candle, 12 development
months for 1m; 36 for 15m, with at most 48 months including historical Stress.
Existing campaigns retain frozen dates. Stress is supplementary evidence, outside
the recent development window. Explicit fixed-date experiments remain explicit.

Observed files: `data_candle/btc_1m_data_2025_to_2026.csv` ends
2026-07-31 23:59; `btc_15m_data_2018_to_2026.csv` ends 2026-08-31 23:45.
Recheck coverage when continuing; do not infer freshness from filenames.

Initial working tree already contained many edits (including optimize.py,
optimizer_cli.py, Pulse code/tests/docs) and deleted legacy scripts. Preserve them.
No agents delegated and no existing optimization campaign started or resumed.

## Implementation plan / resume checklist

- [x] Modular candidate export from existing CSV/CSV.GZ, complete parameter JSON,
  evaluation identity distinct from configuration identity, provenance and metadata.
- [x] Research-only sample score, directional safety, explicit rejection reasons.
- [x] Cohort-specific rankings, funnel, importance, marginal stability and Pareto.
- [x] Excel executive summary and machine-readable research recommendations.
- [x] Automatic integration outside per-evaluation hot path; standalone rebuild CLI.
- [x] Timeframe-aware new-run defaults and existing resume preservation.
- [x] Focused tests, regression tests, real-data report smoke test.
- [x] Record commands, outputs, limitations and remaining work below.

Architecture: optimize.py already writes rich per-evaluation stage CSVs, archives
completed CSVs losslessly to gzip, supports validation and nested walk-forward.
optimizer_learning.py already estimates importance. optimizer_evidence.py already
uses sample size for learning. New research scores must not replace these.

## Checkpoint: implementation in progress

Added optimization_ranking.py, optimization_persistence.py,
optimization_analytics.py, optimization_dates.py and tests/test_optimization_analytics.py.
Narrow edits to optimize.py add timestamp, full merged supplied parameters,
extra scalar metrics and recorded rejection reasons in Auto stage CSV rows.
Research export runs when Auto CLI returns, not per evaluation. Standalone:

    python optimization_analytics.py outputs/pulse/optimize/2026-09-13

Report snapshots use analytics_runs/<UTC timestamp> and analytics_latest.json;
Parquet is optional; fallback is candidates.csv.gz. Ranking CSV is compact,
with evaluation IDs joining to the full candidate dataset. No duplicate raw
dataset in rankings. Original strategy/optimizer scores remain unchanged.

Passed so far: 12 new tests, 49 test_optimize.py, 5 test_optimizer_policy.py,
4 test_pulse_optimize_dates.py, 7 test_optimize_usability.py, 1 campaign test.
Full suite running with output at outputs/analytics_verification/test_suite.log.
Real report rebuild running; first prototype had 40,777 observations (one
Validation, 40,776 Discovery), no original finalists. Do not assume the live
campaign remains at this count. Source change/count status is now explicit.

Dry-run verified on actual local CSVs (no optimization launched):
1m Final 2025-08-01..2026-08-01; Validation first 3 months; historical Stress
2025-02-01..2025-08-01 (existing Pulse supplementary 6-month Stress).
15m Final 2023-09-01..2026-09-01; Validation first 6 months; historical Stress
2023-03-01..2023-09-01. Total 42 months, within the 48-month cap.

Still verify: full suite failures if any; real export counts and rejection
denominators; workbook visual QA using artifact-tool import/render; empty/error
campaign paths; exact date and CSV-schema integration tests. Write usage guide
and update this checkpoint with final results before finishing.

Known deliberate limits: marginal stability is exploratory, not joint validated
plateaus; parameter statistics are descriptive; independent nested WF/holdout
reports stay separate and never feed search rankings; cross-timeframe transfer
is not inferred without comparable runs. Existing data cannot supply missing
historical timestamps or execution metrics. Analytics currently loads a campaign
in memory, so very large campaigns may need a later partitioned backend.

## Final verified checkpoint (2026-09-13)

Completed this implementation pass. All **329 tests passed**, subprocess exit 0.
The initial full-suite failure was an obsolete filename expectation in
tests/test_strategy_plugins.py; it now matches the already-existing current
example_strategy.py data filename. No change was made to its trading logic.

Final real-data snapshot:

    outputs/pulse/optimize/2026-09-13/analytics_runs/20260913T194840_594501Z_ed0bcb/

The analytics_latest.json pointer selects it. Removed only the two intermediate
report prototypes generated during this task (one duplicated over 1 GB of raw
CSV). Final fallback dataset is about 85 MB, compact ranking CSV about 9 MB,
Excel about 100 KB; no user campaign source/checkpoint was removed or overwritten.

Independent source-file row reconciliation: 40,777 evaluations, 40,776 unique
configurations; 40,776 Discovery observations and one Validation observation.
Checkpoint has 40,775 evaluations; the report explicitly shows the two-row
difference. No source file changed during this export. No qualified original
finalist; no robust research recommendation; no qualifying Pareto/region output.
Discovery insufficient-activity rate is 95.6813% against its real stage gate;
positive-return rate 4.9367%. These are observations of this saved campaign,
not forecasts or claims about future trading performance.

Verified all 12 workbook sheets with artifact-tool import/render and visual
inspection. Fixed clipped labels and over-wide raw tables. Empty result sheets
explicitly say that no observations qualify. Independently reconciled primary
rejection counts/percentages, unique evaluation identities, research-only JSON
recommendations and workbook headline totals; zero Excel error cells.

Verification evidence (local, ignored by git):

    outputs/analytics_verification/test_suite.log
    outputs/analytics_verification/test_result.json
    outputs/analytics_verification/report_verification.json
    outputs/analytics_verification/previews/

Usage/definitions: docs/OPTIMIZER_ANALYTICS_FA.md.
New code files: optimization_ranking.py, optimization_persistence.py,
optimization_analytics.py, optimization_dates.py.
Edited existing code: narrow additions in optimize.py and one help string in
optimizer_cli.py. Added tests/test_optimization_analytics.py (16 tests), updated
one obsolete assertion in tests/test_strategy_plugins.py. All other initial
working-tree modifications belong to the pre-existing work and were preserved.
No commit made. No full historical optimizer run or live trade was launched.

## Resume after a session/credit interruption

1. Read this file and the Persian usage guide first.
2. Check git status; do not reset the user's uncommitted work.
3. Re-read actual coverage in data_candle; dates above may have advanced.
4. Do not rerun completed implementation or tests without a new change/reason.
5. Await the user's next requested scope. Logical next research extensions:
   joint parameter-neighborhood validation, comparable cross-timeframe evidence,
   and partitioned processing for multi-million-row campaigns. These are not
   silently presented as completed features of this version.

There is no scheduled job promising execution after five hours; the durable
checkpoint above is what supports continuation when the user returns.

## Follow-up: remove misleading all-n/a Auto progress

User reported Cycle 156 of the 2026-09-13 campaign printing only n/a for best,
score and rate. Checked the stored cycle: 256 evaluations, zero stage-eligible;
required_trades=2730 from the 10-trades/day policy. Raw metrics do exist.

Added StageProgress in optimizer_progress.py, with incremental counters and
separate highest-return observed vs score-ranked eligible leaders. Display
includes current raw score/return, trades/required, drawdown, per-direction
trade counts when gated, status/reasons and primary rejection totals. Errors
are separate, missing data remains unavailable, and Resume includes saved rows.
Integrated only into the _run_auto_stage console path; checkpoint selection and
qualification remain unchanged. Six targeted tests added in
tests/test_optimizer_progress.py, including actual stage execution/Resume.
An already-running Python process needs a controlled stop and restart to load
the change; the agent has not stopped or resumed the user's process.

Follow-up verified: all 335 tests passed (exit 0), plus git diff --check.
Logs: outputs/analytics_verification/progress_test_suite.log and
progress_test_result.json. Replayed 130 stored rows from Cycle 156 into the
new renderer without rerunning backtests; saved display at
outputs/analytics_verification/cycle156_progress_preview.txt. Observed leader
had +1.41% return, 23/2730 trades and remained explicitly rejected. Timing in
that preview is the user's supplied example, not a newly measured benchmark.
