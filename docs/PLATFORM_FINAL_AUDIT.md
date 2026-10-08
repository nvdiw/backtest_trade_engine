# Phase 8: final platform audit

The supported built-in/reference surface is **MA, Pulse, Example**. `ma_strategy`
and `pulse_strategy` remain aliases of their canonical implementations. Custom
`module:function` plugins are import-based; the renamed, modified Example was
optimized with zero generic production edits.

```text
Strategy / StrategyDecision
            ↓
      BacktestRunner
            ↓
    BacktestExecution
            ↓
        TradeEngine
            ↓
   financial_accounting
```

## Verified boundaries

Signal classes emit decisions and receive read-only account/position snapshots.
They do not execute fills or mutate financial ledgers. Frozen MA/Pulse fixtures
cover decisions, trade receipts, position quantities, fees, funding, liquidation,
monthly state, financial metrics and result payloads. Shared tests cover long and
short accounting, normal/phased ordering, pending orders, protection, gaps,
scales, open terminal positions and funding/monthly boundaries.

All 37 JSON profile files belong to the three supported strategies. Every
registered profile was loaded and validated for 1m, 15m and 1h (123 declarations
including aliases). Pulse timeframe selection, JSON authority, invalid-value
failure, canonical representability and V1 leverage `[2]` → V2 `[5]` transfer,
generation, mutation and surrogate regressions passed. Source campaigns remain
unchanged on evolve. See [authoring](STRATEGY_AUTHORING.md).

Resolver registration is boundary A. `optimizer_compat.py` is boundary B for
historical MA-default Python APIs; active production candidate paths supply an
adapter. Trade CSV workbook grouping still reads MA's historical RSI/scale leg
prefixes. TradeEngine's `rsi_ma_strategy` reason comparison changes a legacy
logged monthly percentage only, not settlement/accounting. These are reporting
compatibility debt (P3), not standalone RSI execution. CSV has no replacement
group field, and frozen MA report behavior is intentionally preserved. No named
strategy comparison leaks into generic search/evaluation policy.

Removed-strategy references remain only in resolver rejection/static guards.
Ignored old output snapshots contain four orphan `__pycache__/test_rsi_strategy`
bytecode files, without their source or importable standalone strategy. They
are historical test artifacts, not supported plugins. Shared RSI indicators and
MA RSI leg parameters remain legitimate callers. No deleted strategy module,
config, profile, migration, CLI dispatch or production fallback was found.

## Correctness fix: Pulse walk-forward resume (P1)

The old strategy-owned resume validator treated a numeric walk-forward aggregate
as a native backtest result. The aggregate correctly has no
`strategy_contract_version`, so a valid completed Pulse HOF could not resume.
The failure was reproduced on a real native campaign, not only a fabricated row.

The validator now checks every persisted native fold result, candidate ID and
**effective** parameters. Persisted `parameters_json` is the full frozen tune;
HOF `params` can be only the proposal subset. Plain and compressed fold CSVs are
accepted through the existing reader. Missing folds, mismatched parameters and
stale contracts still fail with an actionable new-campaign message. The result,
storage, scoring and execution schemas do not change. Completed HOF resume was
verified without any new evaluation. Code/data fingerprint changes still fail
explicitly; no historical fingerprint is rewritten.

## End-to-end evidence

BTC 15m, seed 77391, stress January 15–February 15 2026, recent validation from
February 15, Discovery from March 15, end April 15. Eight requested candidates,
serial workers, two walk-forward folds, one cycle. Advanced-path plumbing uses
the existing configurable minimum of one candidate and schedules an audit with
one candidate/two windows; acceptance/sample/risk rules remain unchanged.
Normal and interrupted/resumed MA completed 36 evaluations with 3 HOF records;
Pulse completed 13 with 1 HOF record. Both evolved one cycle and preserved source
bytes. Example uses the deterministic 20-bar fixture, ordered ranges 0/7/12/20
and its tiny four-value domain: 4 evaluations, exact resume, no accepted finalist.
Its independent grid/copy test produces a real best_params and closed trade.

The automatic temporal audits correctly selected no eligible candidates in these
small campaigns. Additional native temporal plumbing evaluated the actual HOF
tunes over January–April and July–October 2025, using the shared stage executor,
then compared normal against interruption/resume. Four physical evaluations per
strategy, zero result errors, exact metrics and **WATCH** labels. This proves
execution/persistence/label plumbing, not robust strategy profitability or recall.

A four-cycle generic storage workload executed 220 evaluations. Continuous and
checkpoint-interrupted runs have identical candidate order, scores, HOF, learning,
best_params and temporal state. Storage: 2,791,060 bytes, 145 files, no temporary
files; readable evaluations 108,804 bytes, source results 99,865 bytes,
checkpoints 57,240 bytes, plans 3,184 bytes, walk-forward summaries 86,197 bytes,
cache 485 bytes. Completed readable exports are gzip; current-cycle source CSVs
and compact reports remain writable. Combined plain CSV is explicit/on-demand.
Migration/failed-publication tests preserve the previous valid archive. Verified
native campaign inventories also contain zero temporary files. Historical
interrupted Phase 6 output directories are retained, not presented as completed.

Discovery experiments remain offline/default-off. No cap, rung omission,
replacement or adaptive budget is imported by the production pipeline. MaxDD
termination remains default-off; strict `abs(MaxDD) > 45` applies only when
configured, is fingerprinted, censored, non-promotable and excluded from positive
surrogate targets. Equality at 45 continues. Legacy missing metadata stays off.

## Independent performance regression baseline

[Measured baseline](measurements/performance_regression_baseline.json) uses BTC 15m January
15–April 15 2026, seed 88123, eight MA/full and Pulse/quality candidates. This is
independent of the Phase 7C seed/window/kernel periods. Market data is warmed;
feature caches are cleared for each cold pass, followed by a warm pass. Five
samples measure preparation and full native evaluations. A six-batch two-spawned-
worker run excludes the startup batch and retains five samples. Native worker
results must exactly equal serial result hashes. A separate run verified the
current default of eight spawned workers for both strategies.

Median eight-candidate baseline seconds:

| Workload | MA | Pulse |
|---|---:|---:|
| Cold preparation | 1.121 | 0.071 |
| Warm preparation | 0.023 | 0.013 |
| Cold complete evaluation batch | 1.876 | 0.499 |
| Warm complete evaluation batch | 0.862 | 0.452 |
| Warm two-worker optimizer batch wall | 0.412 | 0.171 |

The second independent measurement passed every relative check (ratios
0.923–1.356). Gate: same hardware/Python/data/profile/seed/workload identity,
exact result hashes, at least five positive samples, **median ratio ≤ 1.40**.
There is no absolute wall-clock CI deadline. A failed timing check requires a
quiet matching-host repeat before diagnosing a regression. Rebaseline explicitly
when workload or host changes; never discard a result-parity failure as noise.

ATR uses an alternating local reference comparison (ten samples), independent
period 28/seed 88723/22,000 rows, exact values, local ratio ≤ 0.80. Observed speedup
3.719×. CI runs deterministic gate-rule and bit-exact indicator tests, including
the full 303,308-row BTC array, NaNs/warmup/types and adversarial floating-point
cases. Heavy timings are opt-in:

```powershell
python tools/benchmark_regression.py --output outputs/local_perf.json
python tools/benchmark_regression.py --baseline outputs/local_perf.json --output outputs/local_perf_check.json
```

Eight-worker summed peak working sets: MA 1,120.84 MiB; Pulse 1,117.38 MiB, about
140 MiB each for this quarter. Two isolated workers peaked around 140 MiB each.
This shorter window is not an apples-to-apples memory reduction versus Phase 7C.
No runtime optimization or cache was added in Phase 8. Existing Phase 7C paired
full-window MA gain (17.50%, spawned worker time 22.10%) is retained in
[its evidence](measurements/runtime_hot_path_measurements.json); no Pulse speedup is claimed.

## Closure and remaining work

Final test counts and hashes live in [audit measurements](measurements/platform_audit_measurements.json).
P1 Pulse resume was fixed and regression-tested; no unresolved P0/P1 or measured
P2 remains. P3 report compatibility and ignored historical artifacts remain
explicitly classified. The architecture/performance refactor program can close
once final full-suite/parity/diff checks pass. Future research should obtain
independent MA/Pulse robust-region evidence; this audit neither enables Discovery
experiments nor asserts robust profitability from its bounded plumbing workloads.
