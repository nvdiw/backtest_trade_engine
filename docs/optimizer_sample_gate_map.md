# Sample gates before this change

This audit preceded policy edits. Counts are eligibility rules, not independent statistical confidence.

| Gate | Current setting | Scaling | Strategy source | Finding |
|---|---|---|---|---|
| Discovery | `--min-trades=0`; `--auto-min-trades-per-day=0` | Optional `duration` relative to Discovery; daily floor | CLI; legacy Pulse activity default | Several independent floors; no single reported sample status |
| Halving | min-trades proportional to rung/Discovery candles | Two expanding ranges; keep fraction with Validation-top floor | Generic optimizer | Sparse short windows can lose promotion as though poor economics |
| Validation / Stress | min-trades; daily floor | Fixed by default; optional Discovery-relative duration | CLI | Fixed counts imply different rates across ranges |
| Walk-forward | ceil(min-trades / fold count) | Duration mode overrides with Discovery-relative floor | CLI | Disjoint counts are aggregated; each fold must pass |
| Final | min-trades; 30 per enabled side for ACCEPT | Total optionally scaled; directional fixed | Generic directional evidence; legacy Pulse stage gate scales to Final | Directional requirement does not normalize Final duration |
| Temporal | 30 plus scaled min-trades | Fixed 30 in each 3–9 month window | TemporalPolicy v1 | Threefold activity inconsistency; aggregate low qualification conflates sample shortage and loss |
| Strategy quality | minimum_per_day plus preferred/extreme frequency and risk | Actual backtest days | Result-owned research_quality_policy; Pulse diagnostics/config | Duration-aware already; keep its economic/safety checks |
| Nested Research | max(min-trades, min-fold-trades=5); stitched OOS >=30 | Fixed per evaluation; total disjoint OOS | Explicit Research CLI protocol | Separate independent protocol; do not silently migrate |
| Sealed holdout | holdout-min-trades=20 per cost scenario | Fixed | Explicit sealed protocol | Frozen confirmation; never tune sample defaults here |

`optimization_dates.apply_activity_defaults` also infers a Pulse 1m daily floor of 10. This is a legacy campaign setting, not a valid generic inference that 1m implies high frequency. New sample expectations will use strategy metadata/explicit rate, never timeframe.

Activity audit (`optimizer_activity_audit.json`): first 36 available stage files per campaign, 17,225 MA rows (median 7.84/month, p10 2.60) and 9,216 Pulse rows (median 2.12/month, p10 zero). These selected, overlapping samples are not a calibration dataset. Pulse's existing configurable minimum/day remains authoritative for its result quality gate. The previous 83.65% Discovery cost artifact is retained; its original source directory is no longer present under that name.

Design choice: a generic annual reference of 30 trades (30/365.25 per day, 2.5/month), with 15 per enabled side per year. This is a transparent modest activity floor, not a claim that 30 trades proves statistical reliability. Preserve explicit fixed campaign policies; retain stronger strategy safety gates. Optional strategy metadata and explicit monthly CLI overrides supersede this generic rate. Report requirements using actual elapsed days, ceil once at the end.
