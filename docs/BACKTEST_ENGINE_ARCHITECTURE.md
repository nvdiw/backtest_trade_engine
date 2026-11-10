# Backtest ownership migration

## Before migration (working tree baseline)

| Responsibility | Current owner | Intended owner |
|---|---|---|
| Cached indicators, crossover scores, filters, scale eligibility, cooldowns | `ma_strategy.py` | Strategy |
| Candle iteration, next-open dispatch, terminal handling | `ma_strategy.py` | BacktestRunner |
| Open/close/liquidation arithmetic | TradeEngine + financial_accounting | Unchanged |
| Copies of AccountState, monthly cash transfers, capital policy, drawdown | `ma_strategy.py` | Engine/accounting |
| Position collection and creation | `ma_strategy.py` | Engine |
| Chart state, monthly equity, finalizer arguments | `ma_strategy.py` | Reporting/runner |
| Domains/configuration/candidate normalization | Config + adapter + MA hooks | Strategy plug-in |

MA's loss-lock and trailing lines contribute to its *scored next-open exit*;
they are not hard intrabar stops. Its existing liquidation checks precede
next-open decisions. The shared protective resolver's ordering remains gap
liquidation, gap stop, intrabar stop, intrabar liquidation. Migrating MA must
not silently turn its scored exits into hard stops.

Existing edits to configuration, optimizer and optimizer tests predate this
migration and are preserved. The pre-migration source is archived locally in
`outputs/architecture_audit/ma_strategy_before.py` for diagnostic comparison.

## After migration

```mermaid
flowchart TD
  Data[Market data and cached features] --> Runner[BacktestRunner]
  Runner --> Context[Immutable StrategyContext]
  Context --> Strategy[Strategy: MA reference implementation]
  Strategy --> Decision[StrategyDecision]
  Decision --> Engine[BacktestExecution: TradeEngine session]
  Engine --> Accounting[financial_accounting]
  Engine --> State[AccountState and Positions]
  State --> Receipt[Immutable ExecutionReceipt]
  Receipt --> Strategy
  State --> Result[Shared finalizer and reporting]
  Result --> Optimizer[StrategyAdapter / Optimizer]
```

`BacktestExecution` subclasses `TradeEngine`: it owns one persistent account,
the position collection, tranche IDs, protective stops, capital policy and
profit groups. Its open/close/liquidation methods are the existing TradeEngine
methods, so canonical fill, fee, funding, liquidation and PnL formulas remain
in TradeEngine/financial_accounting. The runner performs no financial arithmetic
apart from deriving reporting returns from engine-produced month-end equity.

MA retains cached indicators, crossover tracking, entry/exit scores, filters,
RSI monthly-entry rules, scale eligibility, cooldown/skip rules, descriptive
chart reasons and nonfinancial opportunity counters. Position trailing/score
observations live in a strategy-owned dictionary keyed by trade ID. They are
separate from immutable financial position snapshots. Settlement group totals
are collected by the execution layer, not calculated in the strategy.

`ma_backtest.py` is the compatibility boundary for market/feature preparation,
runtime options and the existing chart/result schema. `ma_strategy()` and its
CLI retain their signatures. No RSI/Pulse implementation is migrated.

## Contract

Required hooks:

* `on_start(features)`: called once; binds prepared feature arrays and state.
* `on_candle(context)`: returns a decision, an iterable, or a generator of
  decisions. A generator receives an `ExecutionReceipt` after each yield.
* `on_finish()`: returns optional descriptive/diagnostic metrics.

Optional hooks:

* `before_candle(context)`: updates observations before protective processing;
  returning false skips subsequent processing for that bar. This explicitly
  preserves MA's historical indicator-readiness/monthly-pause behavior.
* `on_protective_exit(context, receipt)`: observes a settled protective exit.
* `position_metadata(trade_id)`: supplies nonfinancial tracking fields for
  compatibility with existing trade records and annotations.

`StrategyContext` is an immutable lightweight tuple containing index, timestamp,
immutable account/position snapshots and an optional feature mapping. Mutable
containers in execution results are recursively detached into immutable views.
The actual AccountState and Position objects never enter strategy context.

Decisions are frozen, slotted values:

| Action | Intent |
|---|---|
| `hold` | No execution |
| `open` | Open long/short with requested allocation and leverage |
| `scale` | Execute another independently accounted tranche |
| `close` | Close a position by ID |
| `update_stop` | Set/remove a protective stop inside the liquidation boundary |
| `reset_period` | Resume the next risk period and apply configured savings policy |

Fields include side, reason, allocation, leverage, position ID, cooldown,
capital-policy application, optional profit bucket/report group, stop price,
and immutable descriptive metadata. No decision contains quantity, fee, PnL,
margin settlement or a balance mutation. Allocation/leverage are requests;
execution calculates quantity and reserves collateral.

## Ordering and finalization

The runner samples month-end equity and marks drawdown before signals, invokes
the optional observation hook, resolves protective exits, then dispatches
signals to next-open execution. MA's explicit compatibility execution policy
uses its historical adverse-extreme liquidation checks and close timestamps.
It skips new signals after liquidation. Scored loss/trailing exits remain
next-open decisions. This distinction is covered by the frozen oracle.

Ordinary protective stops use TradeEngine's existing resolver: gap liquidation,
gap stop, intrabar stop, intrabar liquidation. The final candle still marks and
resolves protection but cannot generate an order with no following open.
Open terminal positions are marked with accrued costs; no synthetic exit is
created. Optional decision tracing is off by default.

The parsed UTC market clock is prepared once outside the candle loop and reused
with the existing four-window market cache. An additional 4,096-entry scalar
fallback cache is session-local. Only timestamp conversion is cached: elapsed
intervals and funding charges still use the existing shared arithmetic. No
per-candidate indicator history or per-candle pandas frame is introduced.

### Shared close lifecycle

`BacktestExecution._execute_close` owns strategy-requested closes for both
next-open and phased execution. Each route applies tracking metadata, fees,
funding, cooldown, profit buckets, report groups and the requested capital
policy through the same implementation. Cooldown uses the actual execution
candle index. The capital policy retains the decision index, which is the
signal index for next-open orders and the current index for phased orders.
Phased execution receipts include the resulting monthly stop reason/value
and refreshed account snapshot, just like next-open receipts.

An explicit `reference_price` remains an opening-hook capability. It changes
the close reference without modifying market data or resetting the execution
index. Next-open closes continue to fill at the following candle's open.
Costs and side-specific settlement remain in `TradeEngine`.

All close routes obtain other tranches' collateral and marked equity through
`_remaining_position_state`. After a successful settlement, `_release_position`
removes the closed tranche, stop, stop reason and fixed target together. This
also covers protective exits, data gaps and legacy liquidation. Stop reasons
set by `update_stop` reach the trade journal on both execution clocks.
Strategy-requested profit buckets, report groups and capital policy apply to
explicit close decisions; protective exits retain their separate event policy.

`tests/test_execution_lifecycle.py` checks both directions, clock equivalence,
explicit references with execution costs, all exit routes, preservation of a
remaining tranche and capital-policy receipts. Frozen MA/Pulse parity tests
continue to cover existing strategy behavior.

## Temporal research reports

The shared `ReportJob` also publishes a descriptive temporal atlas from the
native job's exact market window and journal. `temporal_analysis.py` owns
calendar aggregation; `temporal_reporting.py` owns offline publication and
rebuilding; `temporal_ui/` owns presentation. Calendar dimensions do not enter
the trading loop, financial result or optimizer scoring. See
[the temporal atlas contract](TEMPORAL_ATLAS_FA.md).

## Optimizer and best parameters

The adapter exposes `parameter_domains`, `build_config(params)` and
`create(config)`. New plugins expose `create_strategy` and `prepare_backtest`;
the latter returns a `BacktestJob` containing the runner, prepared features and
an optional report adapter. Evaluation builds configuration once, constructs
one strategy and runs one job. Existing callable plugins remain supported.

MA's strict runtime builder rejects unknown fields. The legacy partial-config
builder remains permissive for existing candidate/default-discovery workflows;
it is not the runtime validation boundary. Canonical domain/profile validation
is unchanged. MA-specific parameter grouping/canonicalization remains in the
plugin/configuration, not in the runner or execution session.

```text
candidate -> adapter.build_config -> MAStrategy(config) -> BacktestJob.run
optimizer winner -> best_params.json -> load/validate -> same config -> same strategy
```

The optimizer's historical callable-replacement hook (`optimize.ma_strategy`)
is retained for backwards compatibility. That wrapper ultimately enters the
same new runner. Direct adapter evaluation uses the new factory/job hooks.
Parameter file selection remains at the CLI/plugin boundary; MAStrategy never
loads a parameter file.

## Adding another strategy

Create one strategy module with the three required hooks, a config builder,
canonical `param_grid` (and optional profiles), `create_strategy(config)`, and
`prepare_backtest(config, **options)`. The preparation hook loads data, prepares
features, constructs BacktestExecution/BacktestRunner, and returns BacktestJob.
Keep a callable entry point for the existing `module:function` CLI convention.
Config and features may be split into separate files when useful.

No TradeEngine, financial_accounting, BacktestRunner or optimizer core edit is
needed for ordinary hold/open/close/scale behavior. Select the module through
the existing CLI specification. A named CLI alias is optional and would require
an adapter alias-table edit. `tests/test_backtest_runner.py` supplies a tiny
non-MA plugin proving factory resolution and optimizer-compatible results.
The production reference is now `example_strategy.py`, with config/domains in
`example_strategy_config.py` and job preparation in `example_strategy.py`.
It demonstrates HOLD and one long open/close rule. See
[the Persian plugin guide](STRATEGY_PLUGIN_GUIDE_FA.md) and
`tests/test_example_strategy.py` for independent financial expectations.

## Compatibility and remaining debt

* MA setup retains the established array cache and report/chart options. Some
  feature/state bindings remain verbose to preserve the incremental extraction.
* MA still formats descriptive chart annotations using execution receipts; the
  chart renderer, financial summaries, CSV generation and result construction
  are outside the strategy.
* TradeEngine's pre-existing `finalize_backtest` compatibility adapter still
  accepts MA/RSI/scale-shaped reporting counters. MA's report boundary maps onto
  that schema; the new generic runner defaults to `finalize_account`.
* Existing optimizer MA aliases, compatibility callable and optional directional
  search capabilities remain. They contain no entry/exit rules. New plugins use
  their own domains and hooks without editing these paths.
* The runner's legacy-liquidation policy is explicit execution compatibility,
  not an MA signal rule. Neither runner nor execution session imports MA.
* Live execution, exchange integration and reconciliation are outside this project.
