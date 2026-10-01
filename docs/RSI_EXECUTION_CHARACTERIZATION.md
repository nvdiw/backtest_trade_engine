# Phase 5A: current legacy RSI execution baseline

This is characterization only. No RSI, engine, accounting, optimizer, report,
transfer or resume production code was changed. These are **legacy RSI goldens**,
not a claim of parity with BacktestExecution and not a prescription for migration.

## Production call path

`strategy_adapter.py:resolve_strategy` resolves `rsi` to
`rsi_strategy:rsi_strategy`. `optimize.py:_evaluate_task` calls
`_evaluate_candidate`; `_evaluate_candidate` and `_evaluate_random_window_task`
call `StrategyAdapter.evaluate`. RSI exports neither `prepare_backtest` nor
`create_strategy`, so `evaluate` calls the legacy function. Direct callers can
also call `rsi_strategy.rsi_strategy`.

The function builds `RSIStrategyConfig`, calls `TradeEngine.load_market_data`,
obtains `_cached_rsi` (which calls `Indicator.get_RSI`), and runs its own loop.
It does **not** instantiate TradeEngine or BacktestExecution. It shares arithmetic
functions and the static scoring/directional-metric functions, not the engine's
account/position lifecycle. `preload_optimizer_data` is a separate adapter preload
hook. MA's internal RSI feature/config helper is not this standalone strategy.

## Exact responsibility and counterpart map

For compactness the following names are fully qualified by this legend:

- **R** = `rsi_strategy.py:rsi_strategy`; **C** = its nested `close_position`.
- **F** = `financial_accounting.py`; **T** = `trade_engine.py:TradeEngine`.
- **B** = `backtest_execution.py:BacktestExecution`.
- **Q** = `backtest_runner.py:BacktestRunner`.

The shared counterparts below describe existing ownership. None was substituted
into RSI, and matching function names do not imply matching semantics.

| Responsibility | Exact current production symbol and callers | Shared-engine/accounting counterpart |
| --- | --- | --- |
| Entry intent/timing | R, signal block at line 375; loop compares previous/current RSI while flat and outside cooldown; saves `pending_order`. Called through the adapter path above. | Strategy-owned `on_candle`/`on_open` emits `strategy_contract.py:StrategyDecision`; Q.`run`/`_run_phased` orchestrate it; B.`execute_decision` executes it. No shared RSI signal rule exists. |
| Exit intent/timing | R, signal block at line 363, queues `exit`; next loop opening block at line 281 calls C. No final-bar signal processing. | Strategy intent remains strategy-owned; Q.`run` or phased queued `on_open`; B.`execute_decision(action='close')`/`close_reference`. |
| Fill timing/price | R opening block calls `rsi_strategy.py:_adverse_fill` for entry; C calls it for ordinary exit. Helper delegates F.`adverse_fill`. Entry/queued exit use next open; stop uses adverse open/level reference; target uses target; liquidation uses raw threshold without slippage. | B.`execute_decision` chooses index+1 or explicit at-open index; T.`open_long`/`open_short` -> `_calculate_open_long`/`_calculate_open_short`; T.`close_long`/`close_short` -> corresponding `_calculate_close_*`; F.`adverse_fill`. |
| Intrabar stop ordering | R protection block at line 318, called after pending opening execution: liquidation, then stop, then target; calls C. It applies to positions opened on this bar too. | B.`phase_exits` or `protective_exits` -> T.`resolve_intrabar_exit` -> B.`close_reference`/T.`execute_protective_exit`. Phased order: opening protection before pending opening orders, then intrabar protection. Resolver order: gap liquidation, gap stop, valid intrabar stop, intrabar liquidation. |
| Liquidation | R computes threshold from entry/leverage/maintenance; C(`liquidation=True`) -> F.`linear_close` with threshold as actual price and liquidation exit-fee rate. | T.`liquidation_price` is a trigger; T.`execute_protective_exit` -> `check_liquidation_long`/`check_liquidation_short` -> `_calculate_liquidation_long`/`_calculate_liquidation_short`. These wipe isolated margin and use entry-notional liquidation fees. |
| Fees | R stores entry-fee liability on entry; `rsi_strategy.py:_position_mark` estimates exit fee via F.`execution_fee`; C -> F.`linear_close` settles entry+exit fees. | T.`_calculate_close_long`/`_calculate_close_short` -> F.`linear_close`; liquidation calculators have their own wipe ledger; T.`accrued_position_costs` includes entry fee, not an unexecuted exit fee. B.`mark_account`/`marked_equity` consume it. |
| Funding | `rsi_strategy.py:_funding_cost`, called by C, `_position_mark`, and R's terminal estimate -> F.`funding_charge`. Actual loop passes nanosecond bar-open timestamps. | T.`_funding_cost` -> F.`funding_charge`; called by normal/liquidation calculators and `accrued_position_costs`. B.`bind_market_clock`/`start_account` cache parsing only. Shared runner can use close timestamps. |
| Realized PnL | C -> F.`linear_close` -> F.`gross_pnl`; C mutates cash and appends net/gross profits and side metrics. | T.`_calculate_close_*` uses the same F functions, then `AccountState.apply_result`/`record_closed_trade`; liquidation calculators differ as above. |
| Unrealized PnL | `_position_mark`, called each R bar and at terminal; F.`gross_pnl` minus entry fee, projected exit fee and accrued funding. R reports total minus realized as unrealized. | T.`position_equity`/`position_equity_no_fee`, `open_positions_equity`, `accrued_position_costs`; B.`mark_account`/`marked_equity`; T.`finalize_account`. Shared current marking omits projected exit fee. |
| Cash/equity | R's local `cash`, `cash_without_fee`, `equity_peak`, `maximum_drawdown`; entry reserves margin; C applies settlement; `_position_mark` adds remaining margin and net open value. | `trade_engine.py:AccountState`; B.`start_account`, `_refresh_snapshot`, `mark_account`; T.`update_account_drawdown`, `_update_drawdown`, `finalize_account`. RSI returns identical static/dynamic balance values; shared static and marked values can differ. |
| Sizing | R opening block at line 295: `min(cash, cash*fraction)`, notional=margin*leverage, quantity=notional/adverse entry; shadow margin uses independent shadow cash. | B.`execute_decision` -> T.`open_long`/`open_short`/`_calculate_open_*`; optional risk path T.`open_risk_position`. No risk sizing, lot rounding or multi-position sizing exists in RSI. |
| Scale/add/reduce/partial-close | **Absent** from R and `rsi_strategy_config.py:RSIStrategyConfig`; one position dictionary, all exits settle its full quantity. Entry crossings while held do not add. | B.`execute_decision(action='scale')` opens a separate same-side tranche; `close` removes a whole identified tranche. There is no arbitrary fractional-close action in `StrategyDecision`; reducing total exposure by closing one tranche is distinct. |
| Monthly accounting | R updates `month_ends[open_time[:7]]` after each mark, then compounds successive observed month-end equity ratios at line 404; no monthly stop/savings policy. | Q.`record_month`, `run`, `_run_phased` collect marks/returns -> T.`finalize_account`; optional B.`reset_period` and `apply_capital_policy` are separate strategy-triggered capital policy. These are not implicit RSI counterparts to enable. |
| Trade metadata | R position dictionary at line 300: side, entry price/index/time/ns, margin/shadow margin/quantity, notional, entry-fee liability. C retains only aggregate side/duration/profit arrays. No persistent trade ID or exit reason. | `trade_engine.py:Position.from_open_result`; B.`execute_decision` assigns IDs/reasons, `apply_tracking` carries selected metadata, `position_snapshot` exports observations; `TradeCSVLogger.log_trade` accepts metadata. |
| Trade CSV | **No RSI emitter/caller.** R never constructs a logger; direct normal execution and optimize mode return mappings only. | T.`_calculate_close_*` and `_calculate_liquidation_*` call `trade_csv_logger.py:TradeCSVLogger.log_trade`; `run_reporting.py:publish_backtest` calls `save_csv`, which uses `strategy_output.py:atomic_csv`. |
| Result serialization | R builds its result at line 437; optional `research=True` exposes profit/monthly series. `StrategyAdapter.evaluate` checks portability. `optimize.py:_result_row`/`_auto_result_row` embed `strategy_output.py:dumps` output as `result_json`; generic CSV/export/resume retains it. | T.`finalize_account` builds shared results; same generic optimizer serialization. RSI does not call shared finalization, and its accounting model labels explicitly differ. |

## Existing tests per responsibility (before this phase)

Paths below name the actual test methods. Shared-engine tests establish existing
counterpart behavior; they are **not** prior proof of legacy RSI parity.

| Responsibility | Existing tests |
| --- | --- |
| Entry/exit timing | `tests/test_rsi_strategy.py:RSIStrategyPluginTests.test_signal_is_filled_at_next_open_and_research_series_are_compact`; shared `tests/test_backtest_runner.py:BacktestRunnerTests.test_next_open_prices_and_positions_use_execution_candle` |
| Fills/slippage | Same RSI zero-cost timing test; shared `tests/test_financial_accounting.py:FinancialAccountingTests.test_entry_slippage_used_for_quantity_exactly_once`, `test_gap_stop_fill_fees_and_slippage_both_sides`; `tests/test_trade_engine.py:TradeEngineStateTests.test_slippage_is_adverse_on_both_sides_of_a_round_trip` |
| Protection/order | No dedicated RSI collision regression; shared `tests/test_phased_execution.py:PhasedExecutionTests.test_closed_signal_next_open_and_pending_close_before_intrabar_stop`, `test_gap_liquidation_precedes_gap_stop_and_pending_close`, `test_intrabar_stop_precedes_liquidation`; `tests/test_trade_engine.py:ProtectiveExitTests.test_gap_stop_both_sides` |
| Liquidation | `tests/test_financial_accounting.py:StrategyLedgerAuditTests.test_rsi_insolvency_does_not_create_money_by_clamping_cash`; shared `FinancialAccountingTests.test_liquidation_wipes_margin_not_price_pnl_both_sides`, `test_liquidation_uses_shadow_margin_after_cash_ledgers_diverge` |
| Fees/realized PnL | `StrategyLedgerAuditTests.test_rsi_shadow_replays_percentage_sizing_independently`, `test_rsi_insolvency_does_not_create_money_by_clamping_cash` in `tests/test_financial_accounting.py`; shared `FinancialAccountingTests.test_flat_price_zero_and_nonzero_fees_both_sides`, `test_leverage_applied_once_and_exit_notional_fees`, `test_full_close_releases_collateral_once` |
| Funding | `tests/test_rsi_strategy.py:RSIStrategyPluginTests.test_funding_uses_elapsed_time_including_market_data_gaps`; shared `tests/test_financial_accounting.py:FinancialAccountingTests.test_funding_is_charged_once_per_started_eight_hour_interval`; `tests/test_backtest_runner.py:BacktestRunnerTests.test_session_timestamp_cache_preserves_shared_funding_boundaries` |
| Unrealized/cash/equity | RSI shadow/insolvency tests above; shared `tests/test_financial_accounting.py:FinancialAccountingTests.test_open_finalization_marks_without_orphaning_margin_or_forced_close`, `test_first_loss_drawdown_is_measured_from_initial_capital`; `tests/test_trade_engine.py:TradeEngineStateTests.test_open_position_mark_to_market_includes_unrealized_pnl` |
| Sizing | RSI shadow test above; shared `tests/test_financial_accounting.py:FinancialAccountingTests.test_margin_cap_and_fraction_are_applied_once`, `test_risk_sized_shadow_does_not_inherit_actual_fee_cash_cap` |
| Scale/reduce | No RSI operation/test; shared `tests/test_financial_accounting.py:FinancialAccountingTests.test_separate_scale_tranches_conserve_weighted_exposure_and_release`; `tests/test_backtest_runner.py:BacktestRunnerTests.test_scale_receipt_updates_context_before_next_decision`, `test_invalid_initial_stop_and_scale_are_rejected_before_mutation` |
| Monthly | RSI timing test checks one monthly-series item only; shared `tests/test_financial_accounting.py:FinancialAccountingTests.test_csv_monthly_result_and_optimizer_payload_reconcile`; MA-only `StrategyLedgerAuditTests.test_ma_month_end_snapshot_includes_that_candles_liquidation`, `test_ma_savings_and_monthly_equity_reconcile_at_zero_cost` |
| Metadata/trade CSV | No RSI trade export exists; shared `tests/test_strategy_output.py:StrategyOutputTests.test_trade_logger_preserves_plugin_metadata`; `tests/test_financial_accounting.py:FinancialAccountingTests.test_fractional_csv_amounts_are_not_rounded_before_reconciliation` |
| Result serialization | RSI compact research-series test above; generic `tests/test_strategy_output.py:StrategyOutputTests.test_both_result_formats_preserve_arbitrary_strategy_outputs_on_resume`, `test_new_metrics_and_large_nested_payload_survive_incremental_export` |

## New fixtures and observed ambiguities

`tests/rsi_characterization.py:fixtures` defines 11 small scenarios for **each**
side (22 captures, 6 or 8 candles each). Market arrays and precomputed RSI inputs
are deterministic; execution, accounting, scoring and aggregation are production.

| Fixture prefix | Characterized event |
| --- | --- |
| `ordinary` | Cross at bar 2, entry at 3, exit intent at 4, close at 5; nonzero slippage/fees |
| `stop` | Held position stops on bar 4 |
| `stop_liquidation_collision` | Same bar touches both; legacy liquidation wins |
| `pending_exit_stop_collision` | Exit queued on bar 3 runs at bar 4 open before its stop/liquidation checks |
| `signal_stop_collision` | Stop happens before same completed bar's RSI exit signal is considered |
| `scale_unsupported` | Repeated entry crosses while held produce one unchanged position, no add/reduce/partial-close event |
| `funding_boundary` | Entry, first positive elapsed time, exactly eight hours, eight hours plus one second, settlement |
| `month_boundary` | Open position spans January/February, followed by ordinary exit |
| `end_open` | Open final position is marked, never synthetically closed |
| `target`, `gap_stop` | Take-profit reference and adverse opening gap reference |

Ambiguities/differences are deliberately left unresolved:

- OHLC does not reveal touch order. RSI's liquidation-first selection differs from
  the shared valid-stop ordering. Pending exits are another earlier phase and can
  bypass protection for that bar. This is observed behavior, not a new chosen rule.
- RSI liquidation is price-based and retains the maintenance residual before
  costs. Shared liquidation wipes margin; its exit fee uses entry notional.
- RSI uses close price with **open timestamp** for marks/month attribution and
  timestamps all intrabar closes at the open. Shared phased execution uses actual
  open/close phase timestamps. The trace does not invent an intrabar timestamp.
- Funding is a started-elapsed-eight-hour proxy, not historical exchange funding
  or a wall-clock scheduled payment. Settlement charges it once; marks accrue it.
- Entry fees are liabilities until close. RSI's terminal equity also subtracts a
  hypothetical exit fee; shared marked equity currently does not. No terminal
  close is fabricated by either characterization or production RSI.
- RSI has no scale operation and no trade CSV. Test-only per-trade observations
  are not represented as a pre-existing production journal. Golden CSV status is
  explicitly `production_emitted: false`, empty columns/rows.
- Exit reasons in traces are labels inferred from the executed source branch;
  they are not fields the legacy strategy emits.

Still outside this small execution baseline: indicator numerics/warmup/cache
correctness, real-file market ingestion, multiprocess execution, broad random
paths, multiple successive losses, cooldown/re-entry after protective exit,
pending-exit plus opening liquidation gaps, and unsupported scale/partial-close
semantics. Existing tests cover parts of these; no new meaning was chosen here.

## Observer and trace schema

`tests/rsi_characterization.py:LegacyObserver` uses a scoped `sys.settrace` and
AST-discovered production locations. It observes completed entries, the real
nested close function's settlement dictionary, pending intents, bar marks and
terminal marking. Only input market loading and cached indicator values are
stubbed. The previous trace function is restored even on error. Tests compare
every traced result against an untraced run and check arithmetic reconciliation.

Each ordered event includes `sequence`, `bar`, `timestamp` (legacy bar-open
label), `event_kind`, `side`, `qty`, `price`, `raw_price`, `reason`, complete
`position_before`/`position_after`, post-event `average_entry`, `cash`,
`cash_without_fee`, `equity`, cumulative `realized_pnl`/`realized_gross_pnl`, and
net `unrealized_pnl`. A flat account has null average entry. Intent quantity is
zero and its price is a close reference, not a fill.

`fee_delta` excludes funding and is zero at entry (deferred liability);
`funding_delta` is settled funding. `entry_fee_liability`, `estimated_exit_fee`,
`funding_accrued`, and `funding_accrual_delta` distinguish liabilities from cash
settlements. Accrual delta tracks settled-plus-outstanding funding so closing a
position does not spuriously reverse prior accrual. Complete close settlement
fields are also preserved in ordered `trades`, independently of the event trace.

## Goldens, normalized hashes and diff commands

Goldens are in `tests/fixtures/rsi_execution/`. Each JSON contains inputs, ordered
trace, per-trade accounting, final result, month-end marks and the explicit absent
CSV record. `manifest.json` contains all component/fixture SHA-256 hashes and the
source hashes of the four production modules used for legacy financial results.

Normalization sorts object keys, retains list/event/CSV row order, converts NumPy
scalars, rounds floats to 12 decimal places, encodes nonfinite values explicitly,
and uses compact UTF-8 JSON for hashes. Hashes ignore JSON formatting/line endings,
not event order. Differences below the 12-decimal normalization precision are
outside this artifact contract. Production result rounding remains unchanged.
CSV numeric conversion is restricted to known financial columns; identifiers,
timestamps, reasons and unknown metadata remain strings (including leading zeros).

Combined baseline SHA-256:

`d1aafd419b50025f53a23062e457b933f2d5fb4347a01ef70afd8a4eda2d34ed`

```powershell
python tools/characterize_rsi_execution.py check
python tools/characterize_rsi_execution.py compare expected.json actual.json
python tools/characterize_rsi_execution.py compare expected.csv actual.csv --csv
```

Comparisons print normalized hashes and ordered field/index differences and exit
nonzero on changes. CSV normalization is available for a future real trade CSV;
the baseline does not manufacture one. CI/tests only read committed goldens.

Explicit regeneration (review the diff; never use this as a CI setup step):

```powershell
python tools/characterize_rsi_execution.py regenerate --accept-current-legacy-baseline
```

Tests reject regeneration without the acknowledgement flag. Missing golden files
fail checks and are never regenerated automatically.

## Validation and changed files

- Focused RSI, accounting, engine, phased execution, runner, export and adapter
  tests: **98 passed**.
- Full suite: **645 passed** in 185.556 seconds.
- Final diff-tool refinement preserves numeric-looking trade IDs; all six new
  characterization tests passed again afterward. CLI check matched all 22
  goldens, and JSON compare reported identical normalized hashes/content.
- `git diff --check` passed. All four captured production source hashes still
  match. Test logs are in ignored `outputs/rsi_characterization/`.
- Phase 5A adds only `tests/rsi_characterization.py`,
  `tests/test_rsi_characterization.py`, `tools/characterize_rsi_execution.py`,
  this report, and 22 golden JSONs plus their manifest under
  `tests/fixtures/rsi_execution/`.
- Earlier Phase 4 documentation/tests and the user's uncommitted
  `ma_strategy_config.py` edits were preserved. No production financial,
  execution, optimizer, transfer/resume or serialization semantics were changed.
