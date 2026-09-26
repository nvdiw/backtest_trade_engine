Pulse uses `PulseStrategy` through `BacktestJob` / `BacktestRunner`.

`pulse_strategy.py` is the public plugin/CLI and cached feature facade.
`pulse_logic.py` owns signal and position-management state. `pulse_backtest.py`
loads the market, instantiates shared execution and finalizes reports. The
strategy receives immutable snapshots and never accesses the account ledger.

The generic optional phased clock is necessary because immediate next-open
fills cannot preserve opening liquidation/stop precedence over pending closes,
opening revalidation, entry-candle protection and missing-data exits together.
There are no strategy-name branches in the runner or execution session.

The clock is:

1. Opening protection: gap liquidation, then gap stop (missing-data exit keeps
   its prior attribution except for opening liquidation).
2. `on_open(context)`: revalidate the stored closed-candle intent; execute or
   reject it using the opening price. Receipts resume the strategy generator.
3. Intrabar stop, then liquidation, then any resting fixed target.
4. Mark the account and call `on_candle(context)` on the completed candle.
   Closed-candle exits/entries become pending opening intents. Stop updates
   apply from the next candle. The final candle is observed without fabricating
   another open or a terminal sale.

`ExecutionPolicy(phased_execution=True, exit_on_data_gap=True, interval_ns=...)`
opts into this clock. Existing MA/example execution remains on its prior policy.
`RiskOrder` describes stop-distance sizing and optional target distance in R;
the shared engine computes quantity, rounding, margin, fees and liquidation.
Risk-budgeted orders currently require a flat account. `reference_price` permits
the established capped-target exit. Fill receipts omit cumulative account
history arrays, avoiding quadratic copying; scalar financial fields and sizing
evidence remain immutable. Reporting retains the full ledger.

20% allocation means a **margin cap**, applied to current strategy equity at a
flat-account entry. In Pulse there are no savings transfers or other positions,
so this is the available strategy capital. It is not 20% gross notional and
does not force a fill to consume 20%.

Quantity is the minimum of these independent caps, before exchange rounding:

- `equity * risk_per_trade / stop_distance`
- `equity * max_gross_exposure / fill`
- `equity * allocation * leverage / fill`
- `available_cash / (fill * (1 / leverage + 2 * fee_rate))`

Minimum quantity/notional, positive stop and a stop strictly inside the
liquidation boundary still apply. Both directions require allocation `0.20`
when effective leverage is at least 5. Omitted allocations inherit that rule;
an explicitly incompatible config, best-params file or campaign fails clearly.
Runtime configs may still express larger leverage for explicit experiments,
but research profile domains stop at 10. Shared/directional inheritance is
resolved before execution.

Default research fixes allocation to 0.20, including the low-leverage part of
the main grid. `sizing_low` separately explores 1/2/3 leverage and 0.10/0.20/0.50
allocation. A Cartesian external profile mixing high leverage with other
allocations is rejected; no evaluation budget is spent on those combinations.

The 1m quality policy is configurable in PulseConfig and is not a search
dimension. Initial defaults: minimum 0.5 closed trades/day, preferred 1–8/day,
extreme 32/day, drawdown at most 25% (20% for any enabled side at leverage >=5),
positive net return, and no liquidations. Required samples are
`max(1, ceil(elapsed_days * minimum_rate))`; extreme frequency requires at least
two closed trades so one fill remains possible in very short screening windows.
The linear frequency penalty is zero in the preferred band and grows outside
it. Ranking subtracts `max(1, abs(raw_score)) * penalty`; multiplying negative
scores would accidentally reward overtrading. Financial metrics stay unchanged.

Rates include idle time and timestamp gaps, not warmup. Directional rates use
closed trades. Mean time between trades uses actual successive entry times,
including a last still-open entry. Holding durations use closed trades. Fees as
a percentage of gross profit use positive closed-trade PnL reconstructed before
modeled costs; the ratio is null when there is no gross profitable PnL.

Discovery/validation/stress/walk-forward policies remain additional gates. A
healthy frequency never overrides economic or directional failure. Existing
legacy directional minimums remain active in automatic campaigns. Saved results
must carry `pulse_generic_v1` and the matching research policy; old results are
not silently reinterpreted under a changed sizing or ranking contract. Start a
new campaign to re-evaluate old candidates. New compatible campaigns can resume.

The narrowed quality profile removes composite score/body/giveback freedom,
fixes retest tolerances and selected activation settings, and preserves separate
long/short signal domains. The wider full grid remains an explicit research
option. Staged signal/filter/exit/sizing optimization remains available. No
profitability or validated deployment-readiness is claimed by these defaults.
