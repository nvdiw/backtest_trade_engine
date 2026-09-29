> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [EMA/SMA tutorial](EMA_CROSS_TUTORIAL_FA.md). Commands and defaults below reflect the work recorded here.

# Minimal reference strategy acceptance report

## 1. Files changed in this task

- `example_strategy.py`: replaced the self-contained moving-average backtest with
  the production `ExampleStrategy` contract and public plugin hooks.
- `example_strategy_config.py`: added immutable config, validation, tiny domains,
  JSON loading, and optional one-phase staged discovery.
- `example_backtest.py`: added dataset/session/job preparation using existing runtime.
- `tests/test_example_strategy.py`: added six acceptance tests with deterministic OHLC.
- `tests/test_strategy_plugins.py`: migrated obsolete crossover expectations to the
  four-candidate grid, added real optimizer winner reload, and retained grid,
  auto and staged execution tests.
- `tests/test_strategy_workspace.py`: updated the example's grid key to allocation.
- `docs/STRATEGY_PLUGIN_GUIDE_FA.md`: replaced the old template guide with the
  seven-step contract workflow, executable commands and hand-calculated example.
- `docs/BACKTEST_ENGINE_ARCHITECTURE.md`: linked the official reference.
- This report and `docs/EXAMPLE_STRATEGY_PERFORMANCE.json`: acceptance evidence.

The workspace already contained the previous MA migration and other uncommitted
changes. They were preserved; this list describes only this task's changes.

## 2. Final behavior

No indicators, pandas, quantity calculation, account mutation, or settlement in
the strategy. It reads only config and public context/position snapshots. It opens
only while flat and closes only the matching existing side, using its actual ID.
There is no scale-in, pyramiding, trailing stop or overlapping entry request.

## 3. Decision sequence

The 20-candle fixture emits 19 decisions: 15 HOLD and four trade decisions.

| Signal candle (zero-based) | Intent | Execution candle / open price |
|---|---|---|
| 5 | OPEN LONG | 6 / 100 |
| 8 | CLOSE LONG | 9 / 110 |
| 12 | OPEN SHORT | 13 / 100 |
| 15 | CLOSE SHORT | 16 / 90 |

Reasons are `example_open_long`, `example_close_long`, `example_open_short`,
`example_close_short`. Open reasons are retained on engine-created positions and
in trade IDs; close reasons are retained in the engine journal. The final candle
does not receive an executable strategy callback. Short windows retain existing
runner terminal marking behavior; they never manufacture a close or a next open.

## 4. Parameters exposed

Signal parameters: `open_long_candle=5`, `close_long_candle=8`,
`open_short_candle=12`, `close_short_candle=15`, `allocation=0.10`, `leverage=1.0`.
Indexes must be nonnegative integers in strictly increasing order. Config also
owns initial balance, execution costs, maintenance margin, liquidation fee, and
the optimizer runtime flag. Only preparation consumes these execution settings.
Old `fast_period`, `slow_period` and crossover settings are deliberately rejected.

## 5. Adapter discovery

`resolve_strategy('example_strategy:example_strategy')` imports the module and
discovers its domains, config builder, validator and JSON loader. It constructs
the config, calls `create_strategy(config)` and runs the `BacktestJob` returned by
`prepare_backtest`. The factory is `ExampleStrategy`; no named alias was added.

## 6. Optimizer execution

`allocation: [0.10, 0.20]` and `leverage: [1.0, 2.0]` produce exactly four
combinations. Profiles `focused`, `full` and `risk` expose this same small grid.
Optional staged execution contains one `risk` phase. See the Persian guide for
the complete CLI invocation with data, timeframe, date bounds and output path.

Real grid/auto/staged tests execute the plugin through the existing optimizer.
The staged test supplies a short audit window because its fixture spans hours,
while the real random-window generator requires months. Only window generation
is substituted; evaluation, accounting and publication remain real. The actual
grid winner and a separately exported custom schedule both reload, validate and
recreate the same configuration. A two-trade teaching example can be rejected by
research minimum-trade gates; it is not a proposed trading system.

## 7. Example backtest result

Initial capital 1000, allocation 0.10, leverage 1, fee rate 0.001, zero slippage
and funding. Existing engine sizing uses fixed tactical capital, so each margin
is 100 and each quantity is 1, including the second entry after the first gain.

| Trade | Gross PnL | Entry + exit fees | Net PnL |
|---|---:|---:|---:|
| Long: 100 to 110 | 10 | 0.21 | 9.79 |
| Short: 100 to 90 | 10 | 0.19 | 9.81 |
| Total | 20 | 0.40 | 19.60 |

Final balance **1019.60**, completed trades **2**, final open positions **0**.
The fixture also tests zero fees, independently expecting final balance 1020.
The public wrapper was run with real CSV output; evidence is in
`outputs/example_architecture_audit/backtest/` and `example_result.json`.

## 8. Added tests

Six new tests cover the exact decision trace, actual Position creation/closure,
next-open price/time, independent quantity/margin/fee/PnL expectations, reason
propagation, immutable observations, position guards, custom schedules, terminal
behavior, invalid config, absence of financial dependencies in strategy source,
adapter domains/hooks, export/load/validate/create and wrapper/adapter equality.
Existing plugin and workspace tests were adapted to the intentional new config.

## 9. Full test result

**544 tests passed, 0 failures/errors, 100.082 seconds.** This is six more tests
than the 538-test MA architecture baseline. The final full run includes example,
contract, runner, engine, adapter, optimizer integration, parameter roundtrip,
workspace isolation and MA parity tests. Log:
`outputs/example_architecture_audit/full_suite_verified.log`.

## 10. Core modifications

**Zero core modifications in this task.** SHA-256 comparisons with the start of
the task match for `backtest_runner.py`, `backtest_execution.py`, `trade_engine.py`,
`financial_accounting.py`, `optimize.py`, `strategy_adapter.py`, and `ma_strategy.py`.
Evidence: `outputs/example_architecture_audit/core_unchanged.json`. No real
contract gap was exposed, so no architecture redesign was required.

## 11. MA regression

The focused 106-test run passed, including the frozen MA full-result/event oracle
and detailed reason/chart oracle. The 1210 frozen execution events remain exact.
The full suite repeats these checks. Pulse and RSI were not migrated or edited.

## 12. Performance

The existing 36-evaluation, two-cycle MA benchmark is run against the same saved
campaign (`outputs/ma/optimize/2026_09_24_no_monthly`), outside the campaign itself.
Four final runs measured **0.230140, 0.249113, 0.245734, 0.253537 seconds/evaluation**;
median **0.247424 seconds/evaluation**, approximately **242.50 evaluations/minute**.
All 144 final evaluation results exactly match the corresponding reference
results. The most recent documented post-MA-migration baseline is 0.258497,
so these final runs show no material slowdown relative to that recorded baseline.

Timing limitation: the earlier same-task observation was 0.172973 (close to the
historical 0.175 quoted in the request), despite byte-identical runtime sources.
The final median is slower than that single observation. Measurements from
different moments/sessions are not a controlled paired comparison, so no speedup
is claimed and the timing variation is retained in the evidence. No hot-loop
abstractions were added; all runtime files have unchanged hashes. Machine-readable
measurements and this qualification are in `EXAMPLE_STRATEGY_PERFORMANCE.json`.

## 13. Documentation

The Persian plugin guide explains config, domains, contract hooks, decisions,
factory/preparation hooks, backtest and optimizer execution, parameter reload,
market overrides, terminal behavior, and independent financial expectations.

## 14. Whitespace validation

**PASS:** `git diff --check` exited 0. Git's LF-to-CRLF notices are line-ending
configuration warnings, not whitespace errors.
