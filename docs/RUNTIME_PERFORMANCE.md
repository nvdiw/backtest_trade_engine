# Phase 7: evaluation termination and runtime

## Risk semantic and activation

There was no universal 45% rejection rule. `optimize._objective_score` has an
optional `--max-drawdown` gate, Pulse supplies a 25% optimizer default, Auto's
final decision rejects above 50%, temporal policy defaults to 40%, and the
analysis shortlist defaults to 35%. These existing rules remain unchanged.

The new policy is **opt-in and default-off**. Add
`--max-drawdown-termination-limit` to an existing optimizer command to explicitly
select the new 45% hard rule, or supply a positive finite percentage after the
flag. The single default lives in
`evaluation_termination.DEFAULT_MAX_DRAWDOWN_TERMINATION_LIMIT`.

Enabling this policy is a semantic change: it permanently disqualifies an
evaluation once its authoritative raw drawdown exceeds the configured limit.
It must not be presented as equivalent to the previous production eligibility.
Exactly 45% continues; strictly greater than 45% stops. Account drawdown is a
negative percentage, updated monotonically by `TradeEngine._update_drawdown`.
The comparison uses its absolute unrounded value, not rounded result metrics.

## Execution and evidence

`BacktestJob -> BacktestRunner -> BacktestExecution/TradeEngine` owns evaluation
termination. The runner observes the existing account scalar at execution
boundaries. Protective exits settle their complete atomic batch before the
runner can inspect the result. Settlement formulas and event ordering are not
modified. No strategy hook, signal, parameter, profile or domain changes.

On termination, the generic existing account finalizer reports the actual
reached timestamp and mark, accrued costs, retained open positions, and only
completed/current partial months. It does not call strategy `on_finish` or a
strategy finalizer that assumes the real dataset end. It does not fabricate a
close or any subsequent funding/monthly snapshot.

The existing portable result extension carries:

- `evaluation_status = EARLY_REJECTED`
- `termination_reason = MAX_DRAWDOWN_LIMIT`
- `termination_threshold`, `observed_max_drawdown`
- `termination_bar` (zero-based), `termination_timestamp`
- `processed_bars`, `total_available_bars`, `evaluation_censored = true`

Full-reference tests use the same hard rule with stopping disabled, returning
`HARD_REJECTED` and `evaluation_censored = false` after a breach. Completed
nonbreaching results have no additional fields and stay exactly equal.

Explicit eligibility checks exclude terminated records from promotion, HOF,
best-parameter selection, temporal acceptance and transfer-quality inputs.
Raw result JSON retains censored evidence, but surrogate/importance targets and
compact training caches exclude it. A censored walk-forward fold remains in its
raw journal and prevents that candidate from entering a numeric fold aggregate.
CandidateEvidence structure, score formulas and normal ranking are unchanged.

The limit is saved only when configured, participates in Auto configuration,
temporal cache identity, nested walk-forward plan and holdout fingerprints, and
is propagated to serial/spawned workers. Resume inherits the saved limit. A
changed limit or attempting to enable it on a legacy checkpoint fails with an
actionable new/evolution-campaign message. Legacy absent metadata means off.

The native adapter also avoids substituting a transparent compatibility delegate
for its native callable. Explicit legacy callable overrides remain supported
when the policy is off; a nonnative callable cannot claim termination support.

## Measurements

`tools/benchmark_runtime.py` uses the first 32 saved seeded cycle-1 candidates
for MA/full and Pulse/quality from `outputs/p6b_verified`, without tuning them.
It runs fresh native jobs on BTC 15m, 2025-12-01 through 2026-09-01, with the
existing optimizer's maximum-cohort warmup. Baseline/early execution order
alternates. Full-reference breach checks and cProfile runs are additional
validation work, excluded from the matched worker totals. Worker-seconds are
elapsed evaluation service time, not measured process CPU time.

Eight-candidate checks additionally cover Validation (2025-09-01 onward),
Final (2025-06-01 onward), and a recent temporal/fold-sized window (2026-03-01
onward); all end at 2026-09-01. These are matched evaluation windows, not new
full optimizer campaigns or recall studies. Source hash, candidate signatures,
result hashes, duration quantiles, memory, per-stage totals and ranked cProfile
tables are in `runtime_performance_measurements.json`.

| Discovery measure | MA | Pulse |
|---|---:|---:|
| Candidate pairs | 32 | 32 |
| Early stops | 15 (46.875%) | 0 |
| Mean fraction processed among stops | 55.85% | n/a |
| Candles skipped | 174,187 | 0 |
| Full / early runner-seconds | 8.584 / 6.541 | 5.896 / 6.216 |
| Full / early total worker-seconds | 12.362 / 13.990 | 6.257 / 6.585 |

Early stopping reduced MA's runner time, but **did not demonstrate total worker
or wall-time savings**. Immutable preparation, cache-order effects and other
active host processes affect timings; negative savings are retained, not
hidden. Pulse samples reached at most 20.54% drawdown, so supplied no real
45%-breach parity evidence; long/short/liquidation boundary tests use synthetic
native decision plugins instead. No production default is enabled from this
evidence.

The single shipped runtime optimization replaces pandas scalar `isna` dispatch
with `math.isnan` on the float output of the existing moving average. Rolling
math and rounding order are identical. Twelve alternating paired component
runs show 12.549ms -> 8.271ms median (34.09% less time, 1.517x). The bounded
matched MA workload observed 13.548s -> 12.362s (8.76%); this host-contended
end-to-end result is not a guaranteed production speedup. Pulse's small timing
change is noise, not an attributed benefit.

No new feature cache or shared mutable worker state was introduced. Peak working
sets before/after were approximately MA 254.2/254.0 MB and Pulse 289.3/286.9 MB;
these are process-lifetime peaks, not isolated allocation measurements. The new
termination state is constant-sized per evaluation.

Existing two-worker startup/preload took about 1.5s. Four real tasks per
strategy matched serial outputs exactly. Task pickle roundtrips were about
48us (MA, 6.6KB) and 20us (Pulse, 2.6KB); no IPC/payload rewrite was justified.
Remaining warm-path hotspots are runner orchestration, strategy callbacks,
mark-to-market, daily state and funding. Cold MA preparation is dominated by
`get_ATR_MA` scanning overlapping windows. Changing it to a sliding/vectorized
sum could change floating-point addition order and is deferred pending exact
parity evidence. The separate CPU profiles use `time.process_time` in fresh
processes with preloaded market data; tables include self/cumulative time,
calls and time per evaluation. Financial and strategy rewrites are deferred.
Phase 8 should establish unconfounded campaign throughput and decide
the hard-risk policy explicitly before attempting further execution changes.

Validation includes exact frozen MA/Pulse accounting/event fixtures, explicit
boundary/censoring/gate tests, native checkpoint interruption/resume, raw
censored-stage interruption/resume and configuration mismatch checks. See the
measurement file for final test counts and `git diff --check` status.
