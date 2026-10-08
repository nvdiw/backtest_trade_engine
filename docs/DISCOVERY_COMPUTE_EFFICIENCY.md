# Discovery compute efficiency: Phase 6

Decision **B**: retain production Discovery unchanged. The new tools are offline
and never imported by the optimizer. No acceptance tolerance has been adopted.
The primary metric is robust finalist/region recall per worker second; temporal
labels are unavailable in the audited cohorts, so that metric remains unknown.

## Reproduce the measurements

```powershell
python tools/benchmark_discovery.py replay outputs/ma/optimize/2026_10_01_no_monthly_v2 --cycles 4 --output outputs/phase6/current_replay.json
python tools/benchmark_discovery.py replay outputs/ma/optimize/2026_09_24_no_monthly --cycles 4 --output outputs/phase6/historical_replay.json
python tools/benchmark_discovery.py windows --strategy ma --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --output-dir outputs/phase6/ma_windows_release --count 24
python tools/benchmark_discovery.py windows --strategy pulse --data-file data_candle/btc_1m_data_2025_to_2026.csv --timeframe 1m --output-dir outputs/phase6/pulse_windows_release --count 24
```

[Recorded aggregates](measurements/discovery_efficiency_measurements.json) include stage counts,
worker durations, wall time where saved, score distributions, provenance yield,
selection pressure, bounded coverage, near-duplicate analytics and experiment
results. Missing uncertainty, parent, generator-origin or temporal evidence is
reported as unknown. Source labels describe acquisition provenance: a `random`
acquisition cannot establish the original generator's global-search fraction.
`final` means candidates evaluated at that stage, not accepted robust candidates.

Only completed cycle files are read; campaign files are never written. Old
parameter identities are reconstructed from saved overrides and saved base tune.
They are not canonicalized through today's adapter. Exact canonical unique counts
cannot be reconstructed reliably without the original code/configuration.
Recorded reuse markers are honored. Worker seconds are elapsed evaluation service
time, not CPU time. Timestamp spans are distinct from recorded stage wall time.

## Controlled experiments

The current campaign's first four cycles contain 8,000 rung-one evaluations,
2,000 rung-two evaluations and 2,000 full Discovery evaluations. Rung two and
full Discovery each pass all 2,000 identities onward. Rung two nevertheless
correlates better with later validation than rung one, on observed survivors.
Low rejection alone does not prove low evidence value.

Replay policies independently test 80% and 60% of the historical next-stage budget,
a region-saturation proxy, and removal of rung two. Mixed selection reserves at
least 20% seeded random exploration, up to 20% observed uncertainty, up to 20%
region novelty, and fills the remainder by unchanged saved objective scores.
The adaptive proxy is a diagnostic hypothesis, not a validated stopping rule.
It starts at the baseline budget and reduces to 80% only when its region-unique
ratio is below 10%. None of the four current real cohorts triggered that condition;
only the synthetic plumbing test exercises the reduced-budget branch.
Near-duplicate distances use all variable configured dimensions; the region
proxy uses at most eight. Categorical differences always count as a mismatch.
No nearby candidates are merged or suppressed.

Replay reports **conditional identity survival** at validation, walk-forward,
final and explicit temporal labels. It holds historical downstream promotions
fixed, and cannot simulate changed learning, rankings, future pools or acceptance.
Candidates lacking later observations stay unknown. Reported observed cost omits
unpriced survivor evaluations; total experimental cost/reduction is null whenever
new survivors have unknown next-stage outcomes. Apparent savings are not an
adoption argument. Baseline replay retains all recorded downstream identities.

The recent MA/Pulse studies use identical seeded legal pools of 24 canonical
candidates, fixed cohort warmup, 30-day Discovery and a disjoint later 14-day
validation window. Screens use the last 15 days, last 7.5 days, or a shifted recent
15-day subwindow. Each is compared independently at 80%/60% promotion budgets.
The existing objective's minimum-trade and drawdown gates are unchanged. No
candidate passed those gates in these studies; eligible top-quartile recall is
therefore null, not a tied-score signature ranking. Raw-score correlations are
diagnostic only. A narrow recent study cannot establish temporal acceptance or
regime-independent robust recall. Local data ends in August 2026 for MA and July
2026 for Pulse; these are the latest available local windows, not October data.

Window-study manifests fingerprint data, strategy/config source, execution/scoring
sources, profile, timeframe, seed, warmup, pool and ranges. Each observation is
atomically checkpointed. Matching checkpoints are reused, changed manifests
fail, and interrupted runs resume deterministically. Timing itself is not expected
to be deterministic. This checkpoint belongs to the offline experiment only;
production checkpoints, resume/evolve/transfer and storage formats are untouched.
Single-pass elapsed timings depend on machine load and preparation/cache order;
the small savings in window trials are not established performance improvements.

## Limits and next evidence

No safe production reduction shipped. Existing exact canonical duplicate reuse
remains covered by its executor tests. Same-window stored repetitions and region
concentration are diagnostics, not authorization to introduce cross-cycle caching.
Missing code/data/policy fingerprints prevent proving that repetitions are waste.
Low raw scores do not establish domination or justify removing exploration sources.
Stored acquisition provenance cannot separate all global/local/mutation origins,
and parent concentration, uncertainty reduction and HOF neighborhood saturation
remain unmeasured where metadata is absent.

Next, collect matched MA and Pulse campaigns with sufficient recent history and
explicit temporal labels, plus a bounded audit sample of baseline-rejected and
newly selected candidates evaluated through the full downstream path. Preserve
generator-origin/parent attribution and uncertainty aggregates. Agree on a recall
acceptance band before comparing policies. Measure finalist and robust-region
recall with uncertainty, all survivor compute, exploration and regime coverage.
Only then consider a rung simplification or adaptive budget experiment in a
production campaign. The present evidence does not justify changing defaults.
