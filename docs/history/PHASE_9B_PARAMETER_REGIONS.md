# Phase 9B — Robust Parameter Regions

Decision: **Outcome D. Measure further; no region-based production promotion or ranking.**

Real BTC 15m source campaigns: interrupted MA `2026_10_01_no_monthly_v2` and completed Pulse `p6b_complete/pulse/baseline`.
Three completed cycles each; top five finite finalists per cycle; 20 neighbors per center/seed; seeds 11, 29, 47.
Validation and Final windows are frozen from each source. The three seeds reuse the same centers and overlapping neighbors;
pooled summaries deduplicate effective configurations. They are not three independently generated campaigns.
Initial short-window pilots and earlier development runs are excluded from the main research comparison.

## Method and safety

Distance is L1 over effective canonical configurations. Ordered numeric values use index coordinates in the strategy-owned
canonical numeric domain (sorted numerically, since some declarations append sentinels). Off-grid values interpolate using
`research_statistics.grid_ordinal_position`; beyond-bound values extrapolate at boundary spacing. Categorical/boolean changes
cost one. Singleton search parameters are fixed. Strategy-owned inheritance is resolved; strategy canonicalizers and disabled
directions collapse inactive values. Registered profile gaps are respected for on-grid centers. Fingerprints include the strategy,
search/profile, canonical center, distance policy, production code/data, research code and frozen window/environment.

Neighborhoods include radius-one/radius-two single-axis moves and bounded pair controls for important parameters.
At most a third of the budget is reserved for pair controls; remaining slots split importance priority and seeded exploration.
Canonical duplicates and invalid combinations are removed. Existing global importance is reused; local fragility is separate.
Per-parameter sensitivity and exact A/B/A+B residuals are descriptive, not causal estimates.

Each candidate's percentile is measured against a **frozen cycle stage reference**, not its own neighborhood.
Across windows the worst percentile / profit and largest drawdown summarize collapse. A pass requires actual valid sufficient
evidence, positive net return and the existing eligibility policy in both windows. Missing/error/sample/censored categories
remain explicit. Observed denominators and radius-specific sample counts are reported. Weak centers cannot be tagged broad regions.

Robustness = observed pass rate × median worst-window percentile × sample-sufficiency rate × observation coverage.
All four components and every requested metric are reported. Fragility is the fraction of measured neighbors dropping at least
.25 percentile points from the center. Broad/isolated report tags are exploratory thresholds, never production policy.
Baseline-not-viable and insufficient tags prevent high relative ranks in losing batches from becoming robustness claims.

Research uses separate manifest/centers/compact gzip observations/summary files under `outputs/phase9/completed_*_regions`.
No completed source files, surrogate cache, HOF or best_params are rewritten. Exact effective params/window/environment keys
reuse observations across overlapping centers and seeds. Atomic checkpoints pin the plan and survive interruption.
Explicit `--reuse-research-dir` permits a new analysis of raw research observations only after exact production
code/data/config/window equality and row-identity verification; it never migrates production history or accepts changed execution code.
Production recursively hashes `.py` files. These explicit `.pyw` research scripts have their own complete code hash,
preserving the production fingerprint algorithm, inputs and resume contract.

### MA

15 unique centers, 45 center/seed measurements; classifications {'ISOLATED_PEAK': 7, 'MIXED': 8}.

| Center | Neighbor n | Pass rate | Median percentile | Worst percentile | Median/worst profit % | Fragility | Robustness | Tag |
|---|---:|---:|---:|---:|---|---:|---:|---|
| c000001-001205 | 42 | 0.905 | 0.000 | 0.000 | 346.378/-45.915 | 0.684 | 0.000 | ISOLATED_PEAK |
| c000001-001207 | 42 | 0.905 | 0.000 | 0.000 | 346.378/-45.915 | 0.684 | 0.000 | ISOLATED_PEAK |
| c000001-001209 | 42 | 0.929 | 0.066 | 0.000 | 348.846/-49.782 | 0.590 | 0.057 | ISOLATED_PEAK |
| c000001-001211 | 42 | 0.905 | 0.000 | 0.000 | 346.378/-44.741 | 0.684 | 0.000 | ISOLATED_PEAK |
| c000001-001213 | 41 | 0.927 | 0.076 | 0.000 | 351.621/-50.118 | 0.553 | 0.065 | ISOLATED_PEAK |
| c000002-001335 | 41 | 0.951 | 0.591 | 0.000 | 354.464/-24.991 | 0.538 | 0.535 | ISOLATED_PEAK |
| c000002-001268 | 42 | 0.929 | 0.682 | 0.000 | 351.924/-49.304 | 0.436 | 0.588 | MIXED |
| c000002-001281 | 42 | 0.929 | 0.773 | 0.000 | 351.924/-34.842 | 0.410 | 0.666 | MIXED |
| c000002-001311 | 42 | 0.929 | 0.682 | 0.000 | 351.924/-49.304 | 0.436 | 0.588 | MIXED |
| c000002-001322 | 42 | 0.929 | 0.773 | 0.000 | 351.924/-44.743 | 0.410 | 0.666 | MIXED |
| c000003-001916 | 41 | 0.927 | 0.626 | 0.000 | 355.081/-49.274 | 0.526 | 0.538 | ISOLATED_PEAK |
| c000003-001896 | 41 | 0.902 | 0.732 | 0.000 | 355.855/-51.290 | 0.432 | 0.596 | MIXED |
| c000003-001932 | 41 | 0.927 | 0.697 | 0.000 | 355.855/-45.769 | 0.421 | 0.599 | MIXED |
| c000003-001449 | 41 | 0.829 | 0.881 | 0.000 | 351.215/-51.914 | 0.353 | 0.606 | MIXED |
| c000003-001248 | 41 | 0.902 | 0.662 | 0.000 | 351.924/-49.304 | 0.405 | 0.539 | MIXED |

Most fragile local samples (percentile deltas, descriptive):

- c000003-001916 / long_entry_atr_threshold: n=1, median Δ=-0.929, worst Δ=-0.929, pass=1.000.
- c000003-001916 / long_exit_score_ema_slope: n=1, median Δ=-0.929, worst Δ=-0.929, pass=1.000.
- c000003-001916 / long_exit_score_threshold: n=1, median Δ=-0.929, worst Δ=-0.929, pass=1.000.
- c000003-001916 / long_trade_amount_percent: n=1, median Δ=-0.929, worst Δ=-0.929, pass=1.000.
- c000003-001916 / short_adx_exit_lookback: n=1, median Δ=-0.929, worst Δ=-0.929, pass=1.000.

Measured pair controls with lowest residuals (negative means excess combined collapse):

- c000003-001449 / long_ma_50_period + long_sharp_move_threshold_pct: combined Δ=-0.388, independent Δ=-0.467, residual=0.080.
- c000003-001248 / long_ma_50_period + long_sharp_move_threshold_pct: combined Δ=-0.439, independent Δ=-0.525, residual=0.086.
- c000003-001896 / long_ma_50_period + long_sharp_move_threshold_pct: combined Δ=-0.384, independent Δ=-0.520, residual=0.136.
- c000003-001932 / long_ma_50_period + long_sharp_move_threshold_pct: combined Δ=-0.384, independent Δ=-0.520, residual=0.136.

No negative interaction residual was observed in these matched pair controls.


HOF: 100 candidates, 64 effective regions at L1 radius 2; largest share 18.0%; median pairwise distance 14.000. Nearest distances: [1.0, 3.0, 5.0, 5.0, 6.0, 3.0, 4.0, 5.0, 1.0, 2.0, 5.0, 4.0, 2.0, 1.0, 4.0, 3.0, 2.0, 4.0, 3.0, 5.0, 2.0, 7.0, 2.0, 6.0, 6.0, 6.0, 7.0, 2.0, 3.0, 4.0, 8.0, 2.0, 3.0, 4.0, 8.0, 2.0, 6.0, 1.0, 1.0, 2.0, 3.0, 1.0, 3.0, 3.0, 7.0, 2.0, 5.0, 4.0, 8.0, 1.0, 7.0, 6.0, 5.0, 2.0, 4.0, 2.0, 3.0, 4.0, 3.0, 2.0, 6.0, 5.0, 3.0, 4.0, 2.0, 3.0, 6.0, 2.0, 2.0, 4.0, 4.0, 4.0, 3.0, 3.0, 3.0, 4.0, 5.0, 2.0, 2.0, 2.0, 1.0, 1.0, 1.0, 1.0, 1.0, 2.0, 3.0, 1.0, 3.0, 1.0, 1.0, 6.0, 1.0, 1.0, 3.0, 1.0, 1.0, 1.0, 1.0, 1.0].

Rejected audits (next-stage eligibility; seed overlaps do not create independent population samples):

| Cycle | Seed | Audited/valid | Pass | Rejected pass rate (95% CI) | Estimated FN rate | Estimated recall | Promotion precision |
|---|---:|---:|---:|---|---:|---:|---:|
| 000001 | 11 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000001 | 29 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000001 | 47 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000002 | 11 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000002 | 29 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000002 | 47 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000003 | 11 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000003 | 29 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |
| 000003 | 47 | 10/10 | 10 | 1.000 (0.722,1.000) | 0.500 | 0.500 | 1.000 |

Deduplicated audit: 87/87 unique evaluations passed eligibility; 90 sampling draws. This union is descriptive, not an independent probability sample.


Center winner vs region winner:

- cycle_000001 seed 11: UNKNOWN; center c000001-001205, region c000001-001205, score difference 0.000, region-pass-rate difference 0.000, later evidence difference UNKNOWN.
- cycle_000001 seed 29: NO; center c000001-001205, region c000001-001209, score difference 0.867, region-pass-rate difference 0.000, later evidence difference UNKNOWN.
- cycle_000001 seed 47: NO; center c000001-001205, region c000001-001209, score difference 0.867, region-pass-rate difference 0.000, later evidence difference UNKNOWN.
- cycle_000002 seed 11: UNKNOWN; center c000002-001335, region c000002-001281, score difference 3.529, region-pass-rate difference 0.000, later evidence difference UNKNOWN.
- cycle_000002 seed 29: UNKNOWN; center c000002-001335, region c000002-001268, score difference 3.222, region-pass-rate difference 0.000, later evidence difference UNKNOWN.
- cycle_000002 seed 47: UNKNOWN; center c000002-001335, region c000002-001281, score difference 3.529, region-pass-rate difference 0.000, later evidence difference UNKNOWN.
- cycle_000003 seed 11: NO; center c000003-001916, region c000003-001932, score difference 1.827, region-pass-rate difference 0.000, later evidence difference UNKNOWN.
- cycle_000003 seed 29: NO; center c000003-001916, region c000003-001449, score difference 4.681, region-pass-rate difference -0.050, later evidence difference UNKNOWN.
- cycle_000003 seed 47: NO; center c000003-001916, region c000003-001896, score difference 1.392, region-pass-rate difference 0.000, later evidence difference UNKNOWN.

Worker cost: 1351 unique evaluations; 917.291 elapsed service seconds. Original evaluation run wall time 547.756s; explicit re-analysis wall time 66.811s; new evaluations in re-analysis 87. Worker service time is not CPU time.

### PULSE

15 unique centers, 45 center/seed measurements; classifications {'BASELINE_NOT_VIABLE': 15}.

| Center | Neighbor n | Pass rate | Median percentile | Worst percentile | Median/worst profit % | Fragility | Robustness | Tag |
|---|---:|---:|---:|---:|---|---:|---:|---|
| c000001-000102 | 39 | 0.000 | 0.775 | 0.245 | -4.766/-8.253 | 0.026 | 0.000 | BASELINE_NOT_VIABLE |
| c000001-000072 | 38 | 0.000 | 0.804 | 0.578 | -6.454/-12.473 | 0.000 | 0.000 | BASELINE_NOT_VIABLE |
| c000001-000205 | 38 | 0.000 | 0.314 | 0.000 | -4.480/-10.704 | 0.029 | 0.000 | BASELINE_NOT_VIABLE |
| c000001-000068 | 39 | 0.000 | 0.444 | 0.000 | -8.775/-15.929 | 0.231 | 0.000 | BASELINE_NOT_VIABLE |
| c000001-000170 | 38 | 0.000 | 0.510 | 0.278 | -6.102/-11.850 | 0.000 | 0.000 | BASELINE_NOT_VIABLE |
| c000002-000097 | 39 | 0.000 | 0.833 | 0.000 | -3.661/-15.967 | 0.243 | 0.000 | BASELINE_NOT_VIABLE |
| c000002-000162 | 36 | 0.000 | 0.500 | 0.000 | -3.903/-7.930 | 0.343 | 0.000 | BASELINE_NOT_VIABLE |
| c000002-000077 | 38 | 0.000 | 0.532 | 0.000 | -4.315/-8.434 | 0.324 | 0.000 | BASELINE_NOT_VIABLE |
| c000002-000067 | 39 | 0.000 | 0.556 | 0.000 | -1.513/-10.017 | 0.105 | 0.000 | BASELINE_NOT_VIABLE |
| c000002-000058 | 38 | 0.000 | 0.000 | 0.000 | -3.647/-7.449 | 0.000 | 0.000 | BASELINE_NOT_VIABLE |
| c000003-000167 | 39 | 0.000 | 0.545 | 0.000 | -3.952/-20.047 | 0.421 | 0.000 | BASELINE_NOT_VIABLE |
| c000003-000165 | 38 | 0.000 | 0.636 | 0.000 | -2.752/-11.815 | 0.378 | 0.000 | BASELINE_NOT_VIABLE |
| c000003-000100 | 38 | 0.000 | 0.364 | 0.000 | -3.661/-14.135 | 0.222 | 0.000 | BASELINE_NOT_VIABLE |
| c000003-000171 | 39 | 0.000 | 0.364 | 0.000 | -3.661/-15.749 | 0.184 | 0.000 | BASELINE_NOT_VIABLE |
| c000003-000175 | 38 | 0.000 | 0.364 | 0.000 | -3.661/-15.749 | 0.189 | 0.000 | BASELINE_NOT_VIABLE |

Most fragile local samples (percentile deltas, descriptive):

- c000002-000097 / long_entry_confirmation_bars: n=1, median Δ=-0.833, worst Δ=-0.833, pass=0.000.
- c000002-000097 / long_min_efficiency_ratio: n=1, median Δ=-0.833, worst Δ=-0.833, pass=0.000.
- c000002-000097 / short_entry_confirmation_bars: n=1, median Δ=-0.833, worst Δ=-0.833, pass=0.000.
- c000002-000097 / short_max_signal_range_atr: n=2, median Δ=-0.833, worst Δ=-0.833, pass=0.000.
- c000003-000165 / short_breakout_channel_wick_weight: n=1, median Δ=-0.636, worst Δ=-0.636, pass=0.000.

Measured pair controls with lowest residuals (negative means excess combined collapse):

- c000001-000102 / short_entry_retest_bars + long_entry_confirmation_bars: combined Δ=-0.539, independent Δ=-0.157, residual=-0.382.
- c000002-000058 / short_entry_confirmation_bars + long_stop_atr_mult: combined Δ=0.917, independent Δ=1.163, residual=-0.246.
- c000001-000170 / short_entry_retest_bars + long_entry_confirmation_bars: combined Δ=0.265, independent Δ=0.275, residual=-0.010.
- c000001-000068 / short_entry_retest_bars + long_entry_confirmation_bars: combined Δ=-0.444, independent Δ=-0.448, residual=0.003.

HOF: 29 candidates, 22 effective regions at L1 radius 2; largest share 24.1%; median pairwise distance 84.000. Nearest distances: [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 35.0, 37.0, 7.0, 6.0, 2.0, 34.0, 5.0, 5.0, 4.0, 1.0, 5.0, 37.0, 79.0, 50.0, 6.0, 37.0, 33.0, 69.0, 6.0, 61.0, 73.0, 65.0].

Rejected audits (next-stage eligibility; seed overlaps do not create independent population samples):

| Cycle | Seed | Audited/valid | Pass | Rejected pass rate (95% CI) | Estimated FN rate | Estimated recall | Promotion precision |
|---|---:|---:|---:|---|---:|---:|---:|
| 000001 | 11 | 10/10 | 0 | 0.000 (0.000,0.278) | 0.000 | 1.000 | 0.881 |
| 000001 | 29 | 10/10 | 0 | 0.000 (0.000,0.278) | 0.000 | 1.000 | 0.881 |
| 000001 | 47 | 10/10 | 1 | 0.100 (0.018,0.404) | 0.275 | 0.725 | 0.881 |
| 000002 | 11 | 10/10 | 8 | 0.800 (0.490,0.943) | 0.706 | 0.294 | 1.000 |
| 000002 | 29 | 10/10 | 6 | 0.600 (0.313,0.832) | 0.643 | 0.357 | 1.000 |
| 000002 | 47 | 10/10 | 9 | 0.900 (0.596,0.982) | 0.730 | 0.270 | 1.000 |
| 000003 | 11 | 10/10 | 8 | 0.800 (0.490,0.943) | 0.716 | 0.284 | 0.953 |
| 000003 | 29 | 10/10 | 5 | 0.500 (0.237,0.763) | 0.611 | 0.389 | 0.953 |
| 000003 | 47 | 10/10 | 8 | 0.800 (0.490,0.943) | 0.716 | 0.284 | 0.953 |

Deduplicated audit: 42/84 unique evaluations passed eligibility; 90 sampling draws. This union is descriptive, not an independent probability sample.


Center winner vs region winner:

- cycle_000001 seed 11: UNKNOWN; center c000001-000102, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000001 seed 29: UNKNOWN; center c000001-000102, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000001 seed 47: UNKNOWN; center c000001-000102, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000002 seed 11: UNKNOWN; center c000002-000097, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000002 seed 29: UNKNOWN; center c000002-000097, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000002 seed 47: UNKNOWN; center c000002-000097, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000003 seed 11: UNKNOWN; center c000003-000167, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000003 seed 29: UNKNOWN; center c000003-000167, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.
- cycle_000003 seed 47: UNKNOWN; center c000003-000167, region None, score difference UNKNOWN, region-pass-rate difference UNKNOWN, later evidence difference UNKNOWN.

Worker cost: 1238 unique evaluations; 201.404 elapsed service seconds. Original evaluation run wall time 263.836s; explicit re-analysis wall time 2.737s; new evaluations in re-analysis 0. Worker service time is not CPU time.


## Predictiveness and overlap

Discovery→Validation and Validation→Final correlations, with paired n per completed cycle, are in measurement JSON.
Final→Temporal, center→Temporal, region score/median/pass-rate→Temporal all have **0 compatible pairs** here;
correlations are withheld. No holdout results feed Discovery targets, mutation guidance or global importance.
Current/excluding-Final/overlap-adjusted ranking tables exist offline; no later Temporal comparison is identifiable yet.
See Phase 9A for exact stage overlaps; overlapping candles are never counted as independent market samples.

## Validation and interpretation

New focused correctness tests cover evidence states, non-positive censoring, valid-support normalization, economic-overlay
control, gate-audit denominators, distances, inheritance/inactive directions, canonical unique deterministic neighbors,
fingerprints, isolated storage/resume/reuse, no production mutation, sharp peaks, broad plateaus and ridge interactions.
Real serial vs multiprocessing parity: **True**, n=21 evaluations.
Repeated research runs reuse checkpoints; changed manifests reject reuse. Production source hash checks are recorded separately.
Focused result: ['Ran 150 tests in 115.199s', 'OK']. Full suite: ['Ran 710 tests in 332.061s', 'FAILED (failures=1, errors=1)']. Two independently reproduced pre-existing failures
remain (custom profile expectation and native infinity/string checkpoint equality); research does not repair unrelated behavior.
Fresh validation reproduces the same two full-suite failures without research modules. The strict all-tests-green acceptance
criterion remains unmet; this is recorded explicitly rather than treating a partial pass as complete validation.
`git diff --check` is run separately. No synthetic performance improvement claim is made.

P0: none proven. P1: real target sensitivity motivates controlled comparison, not a shipped target.
P2: local fragility/interaction measurements and HOF diversity audit; temporal predictive value remains unknown.
P3: window-independence wording/reporting. HOF diversity is parameter-space diversity, not proof of independent economic edges.
Distances depend on the strategy's dimensionality and canonical domains; MA/Pulse distance magnitudes are not directly comparable.

Recommendation: collect viable Pulse centers, rejected-region measurements and compatible Temporal/OOS pairs, then run
a full closed-loop matched Phase 9C experiment. Do not replace best_params, alter HOF or promote using region score.

## Reproduce or resume the region measurements

```powershell
python tools/history/research_phase9.pyw regions outputs/ma/optimize/2026_10_01_no_monthly_v2 --output-dir outputs/phase9/completed_ma_regions --seeds 11 29 47 --top 5 --neighbors 20 --audit-count 10 --cycle-limit 3 --workers 2 --rejected-audit-stage stress --reuse-research-dir outputs/phase9/verified_ma_regions
python tools/history/research_phase9.pyw regions outputs/p6b_complete/pulse/baseline --output-dir outputs/phase9/completed_pulse_regions --seeds 11 29 47 --top 5 --neighbors 20 --audit-count 10 --cycle-limit 3 --workers 2 --reuse-research-dir outputs/phase9/verified_pulse_regions
```
Completed checkpoints were repeated with identical observation gzip bytes and analytical summaries, zero new worker evaluations,
and unchanged source fingerprints. Verification details and resume timing are in `phase9_measurements.json`.
To create an independent research output, choose a new output directory and omit `--reuse-research-dir`.
