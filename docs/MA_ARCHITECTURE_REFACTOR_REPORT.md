> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [strategy authoring guide](STRATEGY_AUTHORING.md). Commands and defaults below reflect the work recorded here.

# MA backtest architecture refactor

## 1. Before

`ma_strategy.py` owned feature binding and trading rules together with candle
iteration, next-open dispatch, position creation/removal, copied account state,
drawdown, savings/compound policy, monthly equity and finalizer arguments.
TradeEngine/financial_accounting already supplied the authoritative settlement
formulas, but MA also managed the ledger's surrounding lifecycle.

## 2. After

```text
Market data / cached features
  -> BacktestRunner
  -> StrategyContext -> MAStrategy
  -> StrategyDecision
  -> BacktestExecution (TradeEngine session)
  -> AccountState / Position -> immutable execution receipt
  -> shared result/reporting -> StrategyAdapter / Optimizer
```

The full responsibilities, hook reference and extension guide are in
[BACKTEST_ENGINE_ARCHITECTURE.md](BACKTEST_ENGINE_ARCHITECTURE.md).

## 3. MA migration

Preserved: indicator arrays/caches, long/short crossover state, scoring,
filters, monthly RSI trading rules, scale eligibility, cooldowns, skip logic,
trailing observations, signal descriptions and opportunity counters.

Extracted: candle loop; engine-owned account and positions; open/close/scale
dispatch; liquidation; quantity/margin/fee/funding/PnL handling; drawdown;
savings and capital policy; settlement-group totals; monthly equity and results.
`ma_backtest.py` adapts existing runtime/chart/report options to the new job.
No production RSI/Pulse strategy or live integration was added or migrated.

## 4. Strategy contract

Required: `on_start(features)`, `on_candle(context)`, `on_finish()`.
Optional: `before_candle`, `on_protective_exit`, `position_metadata`.
Strategies can yield multiple decisions and observe immutable receipts between
them. One strategy/configuration is constructed per evaluation, never per bar.

## 5. Decision contract

`hold`, `open` (long/short), `close`, `scale`, `update_stop`, `reset_period`.
Fields express side/reason, requested allocation/leverage, position ID,
cooldown, optional capital policy, profit/report grouping, stop and descriptive
metadata. No financial settlement or balance delta is passed by the strategy.

## 6. Accounting ownership

BacktestExecution is a TradeEngine subclass and owns its AccountState and
Position collection. Its methods delegate financial arithmetic to existing
TradeEngine/financial_accounting routines. Account snapshots and position
snapshots are immutable; execution-result containers are detached and frozen.
The strategy has no canonical account mutations or calls to settlement methods.
Architecture tests enforce this boundary in addition to financial behavior tests.

## 7. Optimizer integration

The generic adapter exposes canonical domains, validated configuration building,
strategy construction, and BacktestJob execution. Factory hooks are additive:
existing callable plugins and the historical optimizer callable override remain
compatible. The optimizer contains no new MA entry/exit knowledge.

## 8. best_params lifecycle

```text
optimized effective parameters -> best_params.json
  -> plugin load/validate -> validated MA config -> MAStrategy -> same runner
```

A test exports a winner using the real staged-ranking writer, loads it through
the adapter, and checks every optimized directional parameter and the complete
configuration. Additional tests reject unknown fields, unsupported numeric
values and out-of-domain profiles. Legacy partial-default discovery retains its
existing permissive helper; actual execution uses the strict runtime builder.

## 9. Behavioral parity

The golden financial/event oracle was captured before migration. A supplementary
annotation oracle was captured from the archived source after verifying its
SHA-256 against that original baseline. Assertions compare entire event/result
objects exactly, excluding only the temporary input-directory path.

| Scenario | Closed trades, before = after | Final balance, before = after | Net profit, before = after | Max drawdown %, before = after | Fees, before = after |
|---|---:|---:|---:|---:|---:|
| Ordinary | 118 | 189255.196151 | 188255.196151 | -2.473771 | 2747.134010 |
| Scale | 354 | 7111711.942835 | 7110711.942835 | -5.189995 | 109675.644876 |
| Monthly controls | 5 | 1160.734406 | 160.734406 | -0.700974 | 3.337479 |
| Liquidation | 7 | -44.382945 | -1044.382945 | -100.952223 | 165.932235 |
| Directional | 121 | 107242.546566 | 106242.546566 | -2.484947 | 1796.068729 |

These are deliberately synthetic regression cases, not estimates of achievable
returns. Negative terminal cash and drawdown beyond 100% in the liquidation
fixture are preserved baseline behavior, not silently clamped.

All **1,210 execution events** match, including entry/exit timestamps, sides,
prices, quantities, leverage, margins, fees, funding, per-trade PnL and position
state. Monthly outputs match. Detailed entry/exit/scale/liquidation reason text,
chart event points and equity series also match. MA scored loss-lock exits
remain next-open exits; they were not converted into hard intrabar stops.

## 10. Extensibility

Add a strategy module, config builder, parameter domains, factory and preparation
hook. Separate config/features files are optional. No core execution, accounting,
runner or optimizer changes are required. The test-only TinyStrategy opens on
candle 0 and closes on candle 3; it runs through the generic optimizer adapter.
Only a convenient named CLI alias would require an optional alias-table edit.

## 11. Tests

**538 tests passed, 0 failed** in the final full unittest run (101.196 s).
This includes the existing 518 tests and **20 new tests**. The focused runner,
MA parity, TradeEngine and financial suite also passed (70 tests at that stage).
No financial assertions were weakened.

Command: `python -m unittest discover -s tests -q`.
Full output: `outputs/architecture_audit/full_suite_verified.txt`.
The final run includes optimizer/domain/export, reporting/result artifacts,
funding, MA integration, RSI/Pulse regression and the new architecture tests.

Two existing tests changed: `StrategyExecutionTimingTests` previously searched
MA's AST for direct engine calls/Position construction. Those calls moved out of
MA by design. The tests now assert actual next-open arguments and execution
timestamps on both sides. Their behavioral requirement is unchanged and stronger
than asserting a particular source-code spelling.

The new tests cover contracts, immutable receipts, generic execution, scaling,
terminal marking, stops/liquidation ordering, protection with other tranches,
timestamp-cache reuse/equivalence, generic plugin resolution, parameter export
roundtrip, architecture ownership and exact MA parity. Existing financial,
optimizer, reporting, MA, RSI and Pulse suites remain part of full discovery.

## 12. Performance

Historical supplied reference: approximately 0.175 s/evaluation, 342 evaluations
per minute, and 0.226 s for a representative warm-cache MA run. Absolute timings
vary on this machine, so the comparison uses archived pre-migration MA **and
engine** sources with the same candidates/data, alternating before/after order
for three paired rounds.

Each stage benchmark is the existing two-cycle/nine-stage workload: 36 actual
evaluations, capped at 4,000 candles/stage. Warm-cache timings use the existing
29,248-candle workload. Reports use medians, including all six warm samples per
version. All complete result dictionaries are checked for equality.

An initial regression was investigated rather than accepted: avoid repeated
empty-generator creation on guaranteed HOLD candles, cache liquidation levels,
reduce repeated context creation, and reuse the parsed market clock outside the
candle loop. Funding formulas and interval semantics are unchanged. Market clock
storage follows the existing four-window cache; scalar fallback is bounded to
4,096 timestamps per session.

| Metric | Before (paired median) | After (paired median) | Delta |
|---|---:|---:|---:|
| Seconds/evaluation | 0.247425 | 0.258497 | +4.47% |
| Evaluations/minute | 242.50 | 232.11 | -4.28% |
| Representative warm-cache MA | 0.354517 s | 0.324141 s | -8.57% |
| Total 36-evaluation benchmark runtime | 8.907314 s | 9.305906 s | +4.47% |

The final performance guard passes: the end-to-end slowdown is below 10%, and
warm-cache execution improved. All **108 stage result dictionaries** plus the
representative-run results match exactly across the three paired rounds.

New runner/strategy functions do appear in the top profiling hotspots, as
expected after extracting the monolithic loop. The final warm profile records
BacktestRunner.run at 0.057 s self / 0.326 s cumulative, MA on_candle at
0.097 / 0.113 s, engine mark_account at 0.020 / 0.085 s, funding calculation
at 0.027 / 0.041 s, and MA before_candle at 0.024 / 0.025 s. Configuration,
DataFrame construction and indicator generation are not per-candle hotspots.
These instrumented times are diagnostic and are not mixed into benchmark medians.

Checked-in measurements, all warm samples and baseline source hashes:
[MA_ARCHITECTURE_PERFORMANCE.json](measurements/MA_ARCHITECTURE_PERFORMANCE.json).
Raw run logs/results are in `outputs/architecture_audit/verified_performance_final`;
profile output is in `outputs/architecture_audit/verified_warm_profile`.

Reproduce locally with the preserved source archives:

```powershell
python tools/benchmark_ma_architecture.py --campaign outputs/ma/optimize/2026_09_24_no_monthly --baseline-ma outputs/architecture_audit/ma_strategy_before.py --baseline-engine outputs/architecture_audit/trade_engine_before.py --output outputs/architecture_audit/new_comparison
```


## 13. Files changed

Production: `ma_strategy.py`, `ma_backtest.py`, `strategy_contract.py`,
`backtest_runner.py`, `backtest_execution.py`, `trade_engine.py`,
`strategy_adapter.py`, and the additive strict runtime builder in
`ma_strategy_config.py`.

Verification: `optimizer_performance_audit.py`,
`tools/benchmark_ma_architecture.py`, `tools/freeze_ma_baseline.py`,
`tests/ma_parity_support.py`, `tests/test_backtest_runner.py`,
`tests/test_ma_architecture_parity.py`, `tests/test_trade_engine.py`, and the
compressed fixtures/provenance README. Documentation: this report and the
architecture guide and checked-in performance JSON.

Existing user edits in `optimize.py`, `tests/test_optimize.py`, and the earlier
configuration changes were preserved; they are not claimed as this refactor.

## 14. Compatibility

Existing MA callable/CLI signatures, optimizer output mappings, trade/report
artifacts, domain/profile validation, feature switches and parameter aliases
remain. No old RSI/Pulse path was deleted. Core callers of protective execution
retain their signatures; optional remaining-position arguments now allow the
generic session to preserve other tranches' equity during a protective close.

## 15. Remaining technical debt

* Optimizer: historical MA alias/callable override and optional directional
  search capabilities remain; generic new plugins do not require them.
* Runner: an explicit legacy-liquidation policy preserves historical execution
  timing. No MA import, indicator condition or strategy-name branch exists.
* TradeEngine: the old reporting finalizer still accepts MA/RSI/scale-shaped
  counters for compatibility. Generic strategies use `finalize_account`.
* Reporting: MA's adapter retains its chart overlays/metric names. MA still
  formats descriptive chart annotations from engine receipts.
* Feature/state binding remains verbose after incremental extraction; it can be
  simplified separately without moving trading rules into the engine.

## 16. Next step

Freeze independent RSI and Pulse traces, map their rules and risk requests to
the contract, preserve their own ordering/report compatibility, and repeat
parity/performance checks. No such migration or live implementation is included.

## 17. Whitespace verification

**PASS:** `git diff --check` exited 0 with no whitespace errors. Existing
CRLF-conversion notices are Git configuration warnings, not whitespace errors.
