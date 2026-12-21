> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [strategy authoring guide](STRATEGY_AUTHORING.md). Commands and defaults below reflect the work recorded here.

# Financial accounting audit

## Scope and ownership

This audit covers the active TradeEngine, Pulse, MA and standalone RSI execution
paths, strategy output/adapter, CSV and monthly reporting, optimizer backtest
serialization, evaluation and ranking. Archived copies under `outputs/` are not
active implementations and were not edited. No entry signals, parameter grids,
ranking weights, or Pulse protective-exit precedence were changed.

The ownership path is:

```
Strategy: signals, direction, risk/size request, stop, target
  -> TradeEngine: fills, reservation, settlement, lifecycle, finalization
     -> financial_accounting: shared linear PnL, fees, slippage, funding arithmetic
     -> AccountState / Position: cash, collateral, exposure, trade journal
  -> strategy result
  -> strategy_output / reporting / optimizer (consume results)
```

Standalone RSI retains its existing dictionary-position execution adapter and
terminal policy. Its normal and liquidation settlement now use the same
`linear_close` arithmetic as TradeEngine. It is not a wholesale migration to
AccountState. MA represents scale-ins as separate Positions; there is no arbitrary
partial-quantity close API. Closing one tranche is the supported partial exposure
reduction. There is no merged position whose average price is reset on additions.

## Money map and units

All monetary amounts are linear quote-currency amounts, conventionally USDT.
`position_size` is base-asset quantity, not unleveraged quantity.

| Field / operation | Meaning |
|---|---|
| `AccountState.balance` | Free cash; excludes reserved margin. Can become negative debt on settlement. |
| `tactical_balance` | Strategy sizing baseline, not a second cash balance. |
| `save_money` | Cash moved out of active trading into savings; still part of account equity. |
| `Position.margin` | Original tranche collateral, retained as historical evidence after close. |
| `reserved_margin` | Active collateral; zero after that Position closes. |
| `position_size` | Margin times leverage divided by actual entry fill. |
| `balance_without_fee` | Free cash in the fee-free shadow ledger. |
| `margin_no_fee` / `position_size_no_fee` | Shadow reservation and exposure. Can differ from actual. |
| `deducting_fee_total` | Costs of settled trades, including the funding proxy. |
| `profits_lst` / `realized_profit` | Net settled PnL, after all trade costs. |

The only external money input in these backtests is initial capital. Reservation
moves free cash into collateral; close releases collateral and realizes PnL;
fees/funding leave the account; a savings transfer moves money internally.
No withdrawal/deposit API, borrow-interest schedule, insurance credit, or exchange
bankruptcy guarantee is modeled.

### Opening

For ordinary TradeEngine entries:

```
margin = min(requested_fraction * tactical_balance, available_cash)
notional = margin * leverage
quantity = notional / adverse_entry_fill
cash_after = cash_before - margin
```

The fraction is a margin allocation, not an exposure allocation. Leverage is
applied once through quantity. Pulse risk sizing additionally caps by stop-risk,
exposure, allocation, and fee-aware affordability, then rounds down to a quantity
step. Standalone RSI allocates a fraction of its current cash.

Opening fees are deferred liabilities, not immediate cash debits. Therefore a
100% ordinary margin reservation need not reserve enough cash to pay eventual
fees. This existing model is explicit: margin itself is capped by cash, but
settlement can leave fee debt. The audit does not introduce borrowing or erase
that debt. Risk-sized Pulse entries additionally reserve fee headroom.

### Normal, stop, gap and signal closes

```
long gross  = quantity * (exit_fill - entry_fill)
short gross = quantity * (entry_fill - exit_fill)
entry_fee   = quantity * entry_fill * entry_fee_rate
exit_fee    = quantity * exit_fill * exit_fee_rate
net_profit  = gross - entry_fee - exit_fee - funding
cash_after  = cash_before + released_margin + net_profit
```

There is no second leverage multiplication. TradeEngine and RSI now share this
settlement calculation. Entry and exit fill prices drive both PnL and fees.
Adverse slippage raises long-entry/short-exit prices and lowers
short-entry/long-exit prices exactly once. Pulse gap stops reference the opening
price before slippage. When a data gap forces an exit, that market order uses
the first observed opening price with configured adverse slippage. Fills
inside missing candles remain unknown.

The shared phased runner models fixed targets as resting limit orders. An
opening price at or beyond the target executes the limit at its order price
before later moves within the candle. For an ambiguous intrabar stop and
target touch, the stop takes precedence. Limit fills retain the configured
execution fee and ignore market-order slippage. The candle model assumes full
execution when a limit is touched and has no order-book or queue data.

Funding remains the existing deterministic proxy: entry notional times configured
rate times the number of started eight-hour holding intervals. Zero duration has
zero intervals; one hour has one; nine hours has two. It is not an exchange's
historical funding stream, and both directions pay it.

### Liquidation: explicit existing policies

TradeEngine / MA / Pulse use **isolated-margin wipe**:

```
long trigger  = entry * (1 - 1/leverage + maintenance_rate)
short trigger = entry * (1 + 1/leverage - maintenance_rate)
gross realized loss = -original_margin
fees = entry_notional * (entry_fee_rate + liquidation_fee_rate) + funding
```

This is a trigger, not an ordinary price fill. At the trigger the price loss is
`-margin + entry_notional * maintenance_rate`; the maintenance residual is
forfeited. CSV metadata explicitly records `price_pnl`, `liquidation_adjustment`
and `close_price_role=trigger_not_fill`. A gap past liquidation still consumes
isolated margin under this policy; it does not introduce an unbounded gap fill.
The wipe formula and its actual balance consequences were preserved.

Standalone RSI already used **price-based liquidation** at the corresponding
trigger, with entry fee plus liquidation fee on exit notional, and no liquidation
slippage. That policy is retained and labeled `liquidation_model=price_based`.
It now settles through shared linear arithmetic and retains any resulting debt.
These policies must not be interpreted as identical exchange simulations.

Maintenance must be below the initial-margin fraction. Invalid combinations now
fail rather than liquidating immediately at/above entry. Increasing leverage
brings both trigger prices toward entry symmetrically. At 1x and zero maintenance,
the long trigger is zero. Protective stops remain strictly inside the liquidation
boundary. The resolver ordering is unchanged:

```
gap liquidation -> gap stop -> intrabar stop -> intrabar liquidation
```

### Fee-free shadow ledger

This is **zero-cost replay of the same accepted order requests**, with independent
cash, reservation, and quantity sizing. It is not generally `actual cash + fees`:
compounding, cash caps and risk sizing can produce different exposure.

Ordinary entries reuse the tactical allocation request against shadow cash.
Risk entries apply the same risk/exposure/allocation constraints using shadow
equity and zero fee. RSI percentage sizing uses shadow cash. Shadow settlement
uses shadow quantity; shadow liquidation consumes shadow margin. Savings moves
the same amount between both cash ledgers and the shared savings bucket.

Zero-fee replay tests hold the signal/order request sequence fixed. This is not a
claim that an independently rerun strategy has identical signals after costs
alter equity-driven trading controls, eligibility, or bankruptcy. Fees cannot
simply be added back to recreate an independent strategy run.

### Equity and finalization

```
equity = free_cash + savings + sum(active_margin + unrealized_gross)
         - accrued_open_costs
```

Pulse/MA terminal results mark open positions and accrue entry fees and funding;
they do not fabricate exit fees or synthetic closing trades. RSI retains its
estimated-exit-value convention, also reserving a projected exit fee. Result
metadata distinguishes these policies. `settled_fees` separates settled costs
from `total_fees`, which includes terminal open costs; RSI also exposes
`estimated_open_exit_fee`.

Finalization need not make the account flat: open collateral is included in
terminal equity and open-position counts. Fully closed positions have zero active
reserved collateral, and repeated close attempts fail before mutating money.
Historical `.margin` remains available for charts and logs. A stale reference to
a closed Position cannot be counted again by the finalizer.

## Demonstrated bugs and corrections

| Severity | Location | Before | After / consequence |
|---|---|---|---|
| P0 | RSI close | Negative settlement cash was clamped to zero while the loss remained in trade PnL. | Debt retained. Example: balance 0 becomes -28; journal and cash reconcile. |
| P0 | TradeEngine lifecycle | Reusing a closed Position could release margin and realize PnL twice. | Closed guard; active collateral/equity zero; duplicate settlement rejected. |
| P1 | MA savings | Actual cash moved but shadow cash did not; savings was then added to both ledgers. | Signed transfers conserve assets in both ledgers; zero-fee reports no longer create/destroy savings. |
| P1 | Pulse risk entry via TradeEngine | Shadow reused actual fee-constrained sizing. | Shadow sizes with zero costs and its own capital; reported fee-free balances change. |
| P1 | RSI shadow | Added actual-sized gross PnLs back to initial capital. | Independent percentage-sized shadow replay; reported fee-free balances change. |
| P1 | Liquidation shadow reporting | Used actual margin to describe shadow loss when margins differed. | Reports shadow margin loss; actual wipe accounting unchanged. |
| P1 | Liquidation metric | `sum_trade_profit_percent` omitted liquidation returns. | Includes them; terminal account return formula unchanged. |
| P1 | MA CSV | Entry-time and batch snapshots overrode settlement balances. | Each row records settlement ledger values. |
| P1 | TradeEngine CSV | Money was rounded to cents before being journaled. | Raw precision retained; fractional fee/PnL/balance reconciliation works. |
| P1 | Drawdown | A first loss could establish the peak; MA candle marks excluded accrued costs. | Peak starts at initial capital; MA marks include accrued costs. Risk metrics/scores can change. |
| P1 | MA monthly equity | Month-end snapshot preceded liquidation on that candle. | Snapshot refreshed after settlement. Demonstrated -0.647% versus correct -50.3%. |
| P2 | Engine / RSI financial inputs | Negative costs were normalized or NaN/infinity escaped comparisons. | Reject invalid rates, nonfinite/invalid financial inputs and impossible margin/leverage combinations. |

Normal trade gross-PnL, actual quantity, fee schedules, funding policy and the
TradeEngine liquidation wipe were not changed. Historical RSI insolvent balances,
shadow results, CSV snapshots, monthly returns and drawdown-dependent rankings
can change for the reasons above. Scoring weights/search behavior are unchanged.

## Reporting reconciliation

With no external transfers and a fully closed account:

```
final_balance = free_cash + savings
final_balance - initial_balance = sum(closed net trade PnL)
sum(closed gross PnL) - settled_fees = sum(closed net trade PnL)
total_profit_percent = 100 * total_profit / initial_balance
```

With open positions, add terminal unrealized profit net of the selected open-cost
policy. `sum_trade_profit_percent` is a separate non-compounded diagnostic; it
must not be substituted for account return.

Trade CSV realized monthly PnL uses close timestamps, so a trade opened in January
and closed in February is realized once in February. Equity-monthly reports use
month-end candle snapshots, include unrealized changes, and compound percentage
returns: product(1 + monthly_return) = final_equity / initial_equity, while equity
stays positive. The final candle belongs to its opening month even if its nominal
completed-candle timestamp is next-month midnight. Realized CSV and candle-equity
months therefore have different explicit boundaries, not additive duplicates.
After equity becomes nonpositive, percentage returns with a nonpositive base are
reported as zero rather than dividing by zero; dollar PnL remains authoritative.

Result serialization and optimizer evaluation consume these fields, not a second
trade-PnL calculation. Run reporting reads final result values. Directional
statistics sum net trade profits; their fields named `gross_profit`/`gross_loss`
are positive/negative partitions of NET trade outcomes, not pre-fee exposure PnL.

### Drawdown caveats retained, not silently redefined

Account drawdown is a nonpositive percent of sampled portfolio values below the
running peak. It is not exhaustive intrabar worst-case drawdown. Directional
drawdowns use cumulative CLOSED trade results per side and initial account
capital, not separately funded long/short equity curves.

Protective settlements precede the candle-end equity sample. An opening
liquidation uses the opening timestamp and values surviving tranches at the
observed open. Tranches crossing their liquidation boundary during a settlement
reflect the isolated wipe and its costs, so the intermediate portfolio value
accounts for the same liabilities as the completed batch.

`profit_percent_per_month` compares active equity with tactical capital for MA's
monthly trading controls. Both normal closes and liquidations update it. The
calendar report derives `monthly_returns` from month-end account equity.
At the monthly reset, the engine can transfer accrued strategy profits to
savings up to available cash.

## Worked example

Initial cash 1000; long entry fill 100; 10% margin request; 10x leverage; fee rate
0.001; no slippage/funding; exit fill 110:

| Item | Value |
|---|---:|
| Reserved margin | 100 |
| Entry notional | 1000 |
| Quantity | 10 |
| Free cash after reservation | 900 |
| Entry fee (deferred) | 1 |
| Gross PnL | 100 |
| Exit notional | 1100 |
| Exit fee | 1.1 |
| Realized net PnL | 97.9 |
| Final cash/equity | 1097.9 |
| Fee-free final equity | 1100 |

Reconciliation: 900 + 100 + 100 - 1 - 1.1 = 1097.9.
For a short winning by the mirrored 10% move, gross is also 100 but exit notional
is 900 and fees are 1.9. This fee difference is economically correct, not a
long/short asymmetry bug.

## Regression coverage and precision

`tests/test_financial_accounting.py` contains 24 additional tests, with subcases:
flat trades with/without fees; mirrored moves; 5x/10x exposure; allocation/cash
caps; margin release and duplicate-close rejection; gap fill/slippage/fees;
liquidation wipe decomposition and shadow loss; fixed-request fee-free replay;
risk-sizing shadow replay; savings conservation; initial-loss drawdown; tranche
weighted exposure and conservation; terminal open marks; CSV/monthly/optimizer
payload reconciliation; invalid financial inputs; liquidation monotonicity;
fractional CSV money; funding interval boundaries; RSI nonfinite inputs, debt and
shadow sizing; MA savings and liquidation month-end snapshots.

The existing wrapper-parity test in `tests/test_trade_engine.py` now uses separate
copies of a Position for its two independent ledgers, rather than settling the
same Position twice. Protective-ordering expectations were not relaxed.

Monetary arithmetic remains binary floating point. Tests use appropriate numeric
tolerances; result presentation remains rounded to six decimals. Decimal is used
only for floor-to-quantity-step rounding. Tiny residuals are not treated as a
license to forgive real debt. No broad Decimal conversion was introduced.

Final validation:

- Accounting/TradeEngine, MA, RSI, reporting/monthly and result tests: 116 passed.
- Pulse modules: 185 passed.
- Full `python -m unittest discover -s tests -q`: 515 passed, zero failures,
  126.706 seconds (baseline 491 plus 24 added tests).
- `git diff --check`: exit 0, no whitespace errors. Git emitted line-ending
  conversion notices for working-copy files.

The first full run after adding terminal metadata exposed a label mismatch
between legacy and generic finalization. The label was aligned with the existing
contract, then affected and full suites were rerun successfully. No assertion was
weakened. Non-failing warnings remain for NumPy empty slices and market-data
timestamp normalization; there were no missing-dependency or missing-asset
failures.

Test logs: `financial_affected_tests.log`, `financial_pulse_tests.log`, and
`financial_full_suite_final.log` (runtime logs, not source changes).
