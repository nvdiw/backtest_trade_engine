# Phase 11 — Strategy-agnostic output, logging and reporting contract

**Decision: PASS.** Economic/search behavior for valid MA/Pulse candidates is unchanged. Invalid plugin diagnostics are intentionally stricter. This is tested compatibility, not a guarantee that arbitrary strategy implementations cannot contain bugs.

## Architecture and minimum contract

Existing StrategyDecision / StrategyAdapter / CandidateEvidence / portable result schemas / AnalyticsSnapshot remain authoritative. There is no new capability class, scoring model or parallel financial result model. Native plugins implement on_start(features), on_candle(context), on_finish(); create_strategy(config), prepare_backtest(config, start, end, ...) and an importable module:function entry point. Legacy callable plugins still accept tune/start/end and return a portable mapping. score and closed_trades are mandatory. closed_trades must be a finite, nonnegative integer. Numeric-coercible scores retain existing nonfinite eligibility policy; nonfinite scores are not automatically programming failures. Portable inf/-inf/nan strings and optional fields remain readable.

A common optimizer observation adds candidate identity, effective parameters, stage, objective score and gate/sample/risk evidence. Engine-produced profit/drawdown/trades/wins/losses/win rate remain common reporting metrics. Optional directional, monthly, robustness and custom metrics are driven by recorded data. Missing metrics stay NA/blank; real zeros are preserved. Native zero-trade win-rate conventions are not changed. An observed zero short count does not prove a strategy cannot short.

Before: native plugin loading and Auto reporting were already generic, but grid/smart retained legacy progress/workbooks; analytics rejected these outputs; categorical parameters had importance but no value table. One Pulse activity policy lived in a generic name branch. Required result omissions could become ordinary economic rejection, and no-stage diagnostic resumes lost strategy/worker metadata.

After: the same parent progress observer serves Auto/grid/smart, optional JSONL includes run/stage/error events, and reporting loads the original persisted search outputs. Legacy artifacts remain. Grid/smart winners come from their production manifest, not research ranking, and are not fabricated HOF records. All Results retains original payload/parameters. Snapshot uses the same common metrics, monthly extraction and dynamic chart columns; grid monthly labels state Selected instead of Final.

## Leak inventory and ownership

Unjustified strategy-name policy branches: **1 → 0**. Pulse defaults move to its existing OPTIMIZER_CAPABILITIES map: 1m=10/day, all other intervals=0/day. Explicit CLI gates and resumes remain untouched. MA has no new policy declaration.

Preserved references: strategy_adapter aliases; strategy_workspace historical short slugs; optimizer_compat old MA-default APIs; optimize missing-strategy defaults for legacy campaigns and explicit callable overrides; optimizer_candidates adapter-less legacy helpers; optimizer_performance_audit archived MA baseline mode; CLI/help examples. These are compatibility/registration/documentation, not new-strategy policy recognition. Every matching location is listed with line/text in measurement JSON. Common financial/directional column names are standardized result fields. No MA indicator/parameter names were added to analytics, dashboard, live progress or exporter.

## Capability matrix

| Capability | MA | Pulse | Example | Contract Probe |
|---|---|---|---|---|
| load/profile | PASS | PASS | PASS | PASS |
| Auto output | PASS | PASS | PASS | PASS |
| normal logs | PASS | PASS | PASS | PASS |
| debug UX | PASS | PASS | PASS | PASS |
| analytics | PASS | PASS | PASS | PASS |
| Dashboard | PASS | PASS | PASS | PASS |
| Top Candidates | PASS | PASS | PASS | PASS |
| Stage Funnel | PASS | PASS | PASS | PASS |
| Parameter Analysis | PASS | PASS | PASS | PASS |
| Runtime Performance | PASS | PASS | PASS | PASS |
| Diagnostics | PASS | PASS | PASS | PASS |
| resume | PASS | PASS | PASS | PASS |
| Windows spawn semantic parity | existing regressions | existing regressions | existing regressions | PASS, 1 vs 2 workers |
| Optional research/Temporal metrics | data-dependent | data-dependent | NA if absent | NA if absent |

The fresh fixture is long-only in its decisions, includes numeric/ordered period, boolean active, categorical style, inactive canonicalization and an unknown extra result annotation. No aliases or strategy-name branches recognize it. A second copied implementation is written only after generic hashes freeze. The frozen-copy CLI needs zero generic edits. Earlier audit freezes were superseded when unrelated output/error gaps were discovered; the final copy is rerun against the final frozen code.

## Output and log inventory

| Strategy | Evaluations | Sheets | Charts | Tables | Resume new evaluations |
|---|---:|---:|---:|---:|---:|
| example | 10 | 24 | 5 | 11 | 0 |
| probe | 12 | 24 | 5 | 11 | 0 |
| unseen_copy | 12 | 24 | 5 | 11 | 0 |
| ma (real-data smoke) | unchanged on DEBUG resume | 24 | 5 | 11 | 0 |
| pulse (real-data smoke) | unchanged on DEBUG resume | 23 | 3 | 10 | 0 |

Normal startup/stage/progress/new-best/completion events are captured in outputs/phase11/<strategy>_deliver/normal.txt and after_quiet_ma/pulse/console.txt. DEBUG resumes, analytics CLI progress, JSON files, compressed stage files and exact workbook locations are in measurement JSON. NORMAL does not promise sampled candidates; VERBOSE/DEBUG deterministic sampling remains bounded and reporting-only. NEW_BEST is emitted only when the production comparator genuinely improves. ERROR JSONL and stderr remain available even with log_every=0. ETA/rolling rate/worker-configured wording and non-TTY newline rendering reuse Phase 10D; no worker activity is invented.

The Example/probe/copy run Discovery→Validation→Stress→Final, with WF explicitly disabled for this cheap test only. This is a test workload, not a production-default change. Production MA/Pulse smoke uses the actual protocol and real BTC data. No new Temporal/OOS outcomes or Phase 9 research decisions are generated.

## Parameter and optional-metric handling

Canonical legal domains/defaults/validation belong to strategy config; JSON profiles specify optimizer ranges. Numeric bin calculations are unchanged. Boolean/categorical values now receive grouped descriptive rows with parameter_value; stability/min/max are not invented. Existing grouped-variance importance is reused. Parameter labels fall back to raw keys. Fixed/no-variance values have insufficient importance support rather than fabricated importance. Inactive configurations are strategy-canonicalized before execution.

Missing directional/monthly/region fields render NA placeholders. Unknown portable metrics remain in complete result JSON, compressed datasets and All Results/packed secondary metrics; they need no dashboard hook. Long strategy identifiers wrap/use smaller font, title row height is corrected, and categorical values sit beside parameters. Dashboard order, filters/freeze/tables, percent-point formats, existing chart policy, atomic publishing and large-report export code remain.

## Correctness, resume and storage

- ma: candidate-result, promotion, HOF, best_params and stage-summary hashes all match: True.
- pulse: candidate-result, promotion, HOF, best_params and stage-summary hashes all match: True.
- Probe serial/spawn compares every persisted result/parameter field, normalizing only different fixture data-file paths and execution timestamps/durations. Global optimizer RNG state is unchanged.
- Same-code completed resume executes zero candidates; standalone analytics never changes protected state/HOF/best_params/results. Analytics and matched reports guard BacktestRunner.run against accidental execution.
- Existing cache/storage/nonfinite read semantics remain. The stricter contract applies to new evaluation results; legacy history is not silently migrated. Code/data fingerprint safety remains strict: upgrading code may still require evolution instead of in-place resume. No guard was bypassed.
- No original user campaign or Phase 9 frozen cohort/OOS artifact was modified. All experiments use isolated outputs/phase11 or copied Phase 10 campaign sources.

## Performance evidence

| Strategy | Optimize smoke before | After | Change |
|---|---:|---:|---:|
| ma | 21.691s | 18.071s | -16.7% |
| pulse | 11.775s | 12.135s | +3.1% |

These small optimize timings have one repetition and environmental noise; they do not prove a precise <2% overhead bound. Pulse initial baseline was collected after initial logging/categorical changes, before policy ownership transfer, so it is a narrower before/after comparison. Do not call these a speedup claim.

| Strategy | Matched report before median | After median | Regression |
|---|---:|---:|---:|
| ma | 14.024s | 14.218s | +1.4% |
| pulse | 5.746s | 5.529s | -3.8% |
| archive | 92.643s | 96.634s | +4.3% |

Reporting comparison: three interleaved before/after runs for each of MA/Pulse and one matched pair for the large archive; same real completed campaign data/current exporter, exact pre-Phase11 parameter-analysis implementation vs categorical extension. This isolates the potentially expensive analytics change; it is not an archived whole-version library benchmark. CSV comparisons require all existing analytical rows/values to match, allowing only added categorical rows/value columns. Raw repetitions and file checks are retained. One archive pair is descriptive, not a precise regression bound.

Large archive reverification: 12,900 complete candidate rows, 25 sheets, 5 charts, 12 tables; 104.071s total, 1672.6 MiB peak RSS. ZIP integrity passes; production source hashes unchanged: True; new backtests: 0. Older Phase 10E timings are unmatched historical observations. Full timings and XML-member inventory are retained in JSON.

Phase 10E full large-sheet completeness/style/format/atomic/gzip tests remain in regression. No exporter-library migration, chart truncation, candidate truncation, compression change or optimizer work reduction occurs in this phase.

## Validation and classification

Full frozen regression: **834/834 passed**, 440.524s. Focused Phase 11: 13 tests. Includes Phase 9 and Phase 10 A–E, optimizer/execution/accounting/strategy adapter/analytics/storage/resume/multiprocessing. git diff --check passes (existing LF/CRLF notices are not failures).
Exploratory suites are not acceptance evidence: strict fingerprints correctly exposed code drift, including creation of the copied plugin while a concurrent resume test was running (the existing fingerprint recursively includes Python files beneath the repository). No fingerprint guard was changed. Old mocks were made contract-valid; new grid combined-export duplication was fixed rather than changing expected row counts. Final suite runs after the copy is created and all Python files freeze.

P0: none proven.
P1: missing/nonnumeric mandatory fields and invalid trade counts must be worker contract errors; new grid integration duplicate analytical export caught and fixed.
P2: categorical/boolean value analytics absent; Pulse activity default ownership leak; grid/smart modern report/telemetry gap; resume/no-stage metadata lost.
P3: structured errors; long strategy identifier display; author preflight/checklist.

**MA economic behavior changed: NO. Pulse economic behavior changed: NO. Optimizer search behavior changed: NO.** Invalid plugins now fail with explicit contract errors; reporting/logging output intentionally improves.

## Author checklist and exact commands

1. Copy Example into an importable module; implement on_start/on_candle/on_finish using StrategyDecision. Keep accounting in the shared engine.
2. Own canonical config/defaults/validation/canonicalization; accept/consume the optimizer optimize=True runtime setting. Export build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES, is_valid_candidate and canonicalize_candidate (see the probe files). Established alternative hooks remain supported.
3. Write profile JSON ranges that are subsets of canonical domains; include boolean/categorical values as their actual types.
4. Register an alias only if desired. module:function needs no core edit.
5. Run structural validation, bounded deterministic smoke, then a tiny Auto campaign. Declare required market data/window options explicitly.
6. Inspect sample/risk/Temporal status; successful output is not trading approval.

```powershell
python strategy_preflight.py --strategy my_strategy:run --profile focused
python strategy_preflight.py --strategy my_strategy:run --profile focused --smoke --data-file "data_candle/btc_15m_data_2018_to_2026.csv" --timeframe 15m --start 2025-01-01 --end 2025-01-03
python optimize.py --strategy my_strategy:run --auto --profile focused --auto-tests 6 --auto-cycles 1 -w 1 --output-dir "outputs/my_strategy/contract_smoke" --profile-optimize "outputs/my_strategy/contract_smoke/optimizer_performance.json"
python optimization_analytics.py "outputs/my_strategy/contract_smoke"
python optimize.py --resume "outputs/my_strategy/contract_smoke" -w 2
```

Preflight is opt-in and bounded (up to 16 representative configurations, two identical smoke executions). It does not create a campaign or silently change budgets/policy. Malformed profiles identify strategy/profile/parameter; missing callbacks/metrics fail explicitly. No edits to optimizer, analytics, XLSX or logging are needed to author the copied probe.

Recommended next step: use this preflight/matrix for the next real strategy, then the fixed 2,000-candidate worker-scaling benchmark. Keep Phase 9C deferred and do not introduce new optimizer intelligence or migrate XLSX libraries without separate matched evidence.
