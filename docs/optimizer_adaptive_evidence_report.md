> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [strategy authoring guide](STRATEGY_AUTHORING.md). Commands and defaults below reflect the work recorded here.

# Adaptive evidence and Discovery efficiency

This work extends the existing optimizer. It does not change strategy signals, StrategyDecision, execution, accounting, fees, liquidation arithmetic, or financial metrics. The user's existing `ma_strategy_config.py` edit is preserved.

## 1. Current sample-gate map

See [the pre-change gate map](optimizer_sample_gate_map.md), covering Discovery, both rungs, Validation, Stress, WF, Final, temporal, nested Research and sealed holdout. Existing explicit Auto fixed/duration/day floors and the independent Research/holdout protocols remain separate and frozen.

## 2. Problems with fixed samples

Thirty trades means 10/month over three months and 3.33/month over nine. The old accumulated temporal rule could also REJECT repeatedly profitable but under-sampled candidates. Fixed Final directional counts ignored duration. Trade activity must not be equated with profitability or statistical independence.

## 3. New sample policy

New temporal campaigns use protocol version 2, `sample_mode=duration`. Required total trades = ceil(actual elapsed days × minimum/month ÷ 30.4375); minimum one. The generic reference is 30/year (2.5/month), with 15/year per enabled side. It is a modest, explicit activity floor, not a statistically calibrated confidence threshold. At nominal three/nine months the total requirements are 8/23; actual calendar days control the final rounding.

The choice follows an activity audit, not the example value of five/month: MA sampled median 7.84/month, p10 2.60; Pulse sampled median 2.12/month, p10 zero. These are selected and overlapping observations, not an unbiased calibration population. See [activity measurements](measurements/optimizer_activity_audit.json).

CandidateEvidence now reports SUFFICIENT (all requirements met), MARGINAL (at least half of every measured requirement), or INSUFFICIENT, with duration, monthly/daily activity, required/actual total and directional counts. Missing observations remain null. Final uses its own window, never summed overlapping stages. Rungs expose sparse sample evidence. Existing explicit Auto count gates are not silently replaced.

## 4. Strategy policy integration

Generic `StrategyAdapter.research_sample_policy()` accepts a strategy-owned `research_sample_policy()` hook or `RESEARCH_SAMPLE_POLICY` mapping with `minimum_per_month` and `directional_per_month`. Precedence: annual reference → strategy metadata → explicit `--sample-min-trades-per-month` / `--sample-directional-trades-per-month`. No new strategy-name branches were added. Existing result-owned research quality gates remain authoritative and may be stricter. The legacy Pulse activity default is recorded in the gate map; the new sample policy never infers frequency from timeframe.

## 5. Compatibility

Saved TemporalPolicy v1 dictionaries retain their fixed 30-window semantics and old decision rule. New campaigns use v2; `--temporal-sample-policy fixed` explicitly requests fixed counts in a new v2 campaign. `--temporal-audit-min-trades` controls the fixed policy. Saved learning, halving, fixed/duration/day policy and exploration features restore before execution; missing experimental settings restore as off. New policy semantics require a new/evolved campaign. Existing strict code/data fingerprints still require matching code or evolution; this change does not authorize mixing old execution observations with new code.

## 6. Status transition state machine

Version 2 persists previous_status, new_status, reason, cycle and audit_id; publication replay is idempotent.

| Transition | Exact condition/reason |
|---|---|
| ACCEPT → WATCH | Latest matrix not ACCEPT without hard safety: `latest_evidence_weak_or_insufficient` |
| WATCH → ACCEPT | Latest and lifetime aggregates both ACCEPT: `latest_and_lifetime_sufficient` |
| ACCEPT/WATCH → REJECT | Nonfinite observed financial result, forbidden liquidation, DD above hard maximum, extreme-frequency safety: `hard_safety_failure`; sticky within this research context |
| WATCH → REJECT | Two successive materially negative matrices with enough new windows: `repeated_material_negative_matrices` |
| Remain WATCH | Lifetime still weak: `lifetime_evidence_not_yet_sufficient` |

Material negative means median return below minus max(1%, median absolute DD), positive ratio <25%, complete results and sufficient samples. A repeated identical cached matrix cannot advance that streak. Material deterioration REJECT is recoverable; hard safety is sticky. Missing infrastructure results produce WATCH; explicitly nonfinite observed results produce hard failure. Latest and lifetime evidence remain separate. No exponential decay or parameter-region ban was introduced. Overlap remains selection evidence, never independent trials.

## 7. Temporal learning design

Experimental `--auto-temporal-learning bounded|completed`, default `off`. For observed, sample-sufficient evidence, a bounded support value combines positive/qualified ratios and latest ACCEPT status; hard safety maps to zero support. A maximum ±0.10 adjustment is applied to the existing bounded funnel label, clipped to [0,1]. Raw temporal returns never become the surrogate target. No sample-size multiplier claims increasing confidence from overlapping windows.

The adjustment is rebuilt ephemerally at selection time from exact canonical full parameters and the existing code/data/strategy/timeframe/execution/policy environment identity. Persisted history remains the original funnel target. Incompatible temporal evidence cannot be transferred through that cache. The completed arm additionally requires the full expected matrix; the tested complete matrices make the two experimental arms equivalent.

## 8. Temporal learning experiment

Each arm/seed gets 1,024 proposals, 128 fixed observations, 32 selected candidate audits ×12 windows =384 temporal evaluations, total512. Regions A/B have equal fixed labels; A is temporally robust, B unstable. Only selected audited candidates receive temporal support. Production ExtraTrees selection and exploration floor are used.

| Seed | Baseline exploitation A/B | Feedback exploitation A/B | Baseline audited ACCEPT | Feedback audited ACCEPT | Feedback random B |
|---|---|---|---:|---:|---:|
| 11 | 13/11 | 28/6 | 16 | 27 | 17 |
| 29 | 13/11 | 34/4 | 15 | 26 | 19 |
| 47 | 9/15 | 37/0 | 9 | 24 | 23 |

This demonstrates better audit prioritization and reduced exploitation of unstable B, with B still explored. Total A candidates stayed 63/59/58 respectively because other allocation channels and diversity constraints offset exploitation. Thus it does not demonstrate improved overall robust-region discovery; default remains off. See [machine-readable experiments](measurements/adaptive_evidence.json).

## 9. Missing/censored evidence

No audit → NOT_OBSERVED/null; incomplete matrix → INCOMPLETE; insufficient sample → INSUFFICIENT_SAMPLE. These leave the original label unchanged, not zero. The fixed funnel's existing survival/rank target remains unchanged. No claims that unpromoted candidates failed their unobserved downstream stages.

## 10. Discovery compute breakdown

The previous recorded campaign artifact remains [available](measurements/optimizer_campaign_measurements.json): rung1 35.11%, rung2 19.80%, Discovery 28.74%, total83.65% of summed worker elapsed service time. Its original directory has moved/is unavailable under that name, so it was not re-derived.

A fresh read-only audit of the first four complete cycles in `outputs/ma/optimize/2026_09_24_no_monthly` covers 17,225 evaluations and 8,341.551 worker service seconds. This is not CPU time or parallel wall time. No historical labels were imported into current training.

## 11. Rung promotion recall

All 404 observed finalists survived both rungs, trivially 100% observed survival. True counterfactual recall is **unknown**: discarded candidates have no downstream outcomes. The JSON reports null counterfactual recall, not 100%. Synthetic oracle recall is separately identifiable: rung1 retains60/144 robust candidates (41.67%); full Discovery retains12/144 (8.33%). These low values do not support aggressive filtering claims.

## 12. Rung precision/yield

| Stage | Evaluated | Promoted | Keep | Promoted eventually positive/eligible Final |
|---|---:|---:|---:|---:|
| Rung1 | 8,004 | 2,005 | 25.05% | 20.15% |
| Rung2 | 2,005 | 2,000 | 99.75% | 20.20% |
| Discovery | 2,000 | 2,000 | 100% | 20.20% |
| Validation | 2,000 | 1,000 | 50% | 40.40% |

The Validation-top floor effectively neutralizes rung2 filtering here. Removing it might save work, but quality retention is unobserved and no default change is justified. “Positive/eligible Final” is a limited measured proxy, not complete Research or temporal ACCEPT.

## 13. Source yield

Read-only historical source attribution below; blank downstream counts mean zero stored evaluations. Original proposal-pool rejection attribution and temporal outcomes are unavailable.

| Source | Rung1 | Rung2 | Discovery/Validation | Final |
|---|---:|---:|---:|---:|
| Transfer | 212 | 211 | 211 | 100 |
| Generator order | 1,788 | 290 | 288 | 0 |
| Reference | 4 | 4 | 4 | 4 |
| Quality | 819 | 61 | 59 | 5 |
| Direction focus | 3,994 | 1,416 | 1,415 | 295 |
| Novelty | 402 | 9 | 9 | 0 |
| Uncertainty | 402 | 4 | 4 | 0 |
| Random | 383 | 10 | 10 | 0 |

Do not infer causal source superiority: transfer/focus start with selected prior information. New per-cycle `funnel_yield.json` separates generation provenance (including mutation when supplied) from allocation provenance and adds temporal acceptance. See [historical funnel measurements](measurements/optimizer_discovery_measurements.json).

## 14. Duplicate compute

Previous audit found173 repeated stored stage/range/parameter rows, without proof of compatible fingerprints. No broad historical cache was enabled. New v2 Discovery coalesces canonical full-configuration aliases only within the same exact stage invocation/resume, with all three fingerprints present and a fixed warmup computed from the original plan. Every supplied parameter must survive canonicalization; unrecognized or invalid configurations remain in the existing validation path. The existing stage executor persists representative observations; aliases retain their candidate IDs, zero extra duration, and provenance in `*_reuse.json`. Regression verifies two equivalent candidates require one evaluation. Real-campaign savings are unmeasured; no invented speedup.

## 15. Before/after Discovery efficiency

Fixed versus duration/uncertainty experiment: same256 proposals, 432 total evaluations (336 Discovery plus96 temporal), same seeds. Controlled3/6/9-month cheap ranges. Both policies find12 robust full-Discovery survivors and4 accepted audited finalists. No quality improvement measured. Modeled duration-work units176/240/304 differ by duration; fewer service units are not a demonstrated market-data speedup. Adaptive keep fractions remain disabled; the experiment does not support choosing a more aggressive fraction.

## 16. Qualified candidates per1,000 evaluations

Historical positive/eligible Final proxy:23.45. Synthetic Discovery:27.78 (12/432). Learning experiment's oracle robust selections:123.05/115.23/113.28 for seeds11/29/47, unchanged by feedback. Definitions are intentionally distinguished; they are not interchangeable acceptance measures.

## 17. Temporal ACCEPT per1,000 evaluations

Historical: unavailable. Learning baseline31.25/29.30/17.58; feedback52.73/50.78/46.88. Discovery control9.26. All synthetic denominators include their temporal evaluations.

## 18. Compute per finalist

Historical20.65 worker service seconds per observed Final candidate. Historical temporal cost/ACCEPT unknown. Synthetic Discovery modeled units per finalist22/30/38 and per ACCEPT44/60/76 for3/6/9 months. These are modeled duration units, not seconds.

## 19. Compute on eventual rejects

Historical observed Final-reject share0%, because all404 observed finalists satisfy the weak positive/eligible proxy. Another7,600 candidates lack Final outcomes; they cannot be classified as eventual rejects. Zero is not a claim of zero wasted work. New instrumentation retains unknown outcome counts beside measured reject cost.

## 20. Search coverage

New bounded O(N×K) domain coverage uses at most eight configured dimensions and eight numeric bins per dimension; categorical values stay unordered. No pairwise clustering or basin-confidence claim. Synthetic learning baseline32 occupied region/bins for all seeds; feedback32/31/32. Discovery proposal coverage16 bins,37.04 bins/1,000 evaluations. Coarse acquisition bucket limits are retained and can offset the temporal preference; finer measurement does not silently change allocation.

## 21. Controls

Broad robust → ACCEPT. Narrow fixed spike → WATCH. Low-frequency robust (18 trades/180days) → duration ACCEPT but fixed30 WATCH. High-frequency weak (400 trades with negative economics) → WATCH, never ACCEPT. Trade frequency alone cannot qualify a loss-making strategy.

## 22. Matched budgets/reproducibility

All comparisons use seeds11/29/47 and identical proposal/evaluation budgets per arm. Sparse audit allocation is part of each arm, not free oracle labels. Discovery oracle truth is diagnostic only and never supplied to its selector. Saved policy restoration and canonical grouping do not consume or reseed the generator RNG. Wall timings are non-deterministic; selected results are deterministic. No market holdout is read by these synthetic experiments.

## 23. Default changes

P0: new v2 duration-normalized temporal/Final sample evidence; sample shortages remain distinct from losses; explicit recoverable transitions; idempotent history; fingerprint-scoped within-stage canonical reuse and yield/coverage reporting. Existing v1 policy and existing core execution remain unchanged.

## 24. Experiments left disabled

P2: temporal bounded/completed feedback and sparse-rung uncertainty promotion (20% reserved capacity when available). Adaptive keep fractions, source reallocation, decay, broad cache reuse and candle-level termination are not enabled. P3: evaluate them in prospectively labeled shadow campaigns with matched actual compute and downstream recall. No unsupported P1 market efficiency claim.

## 25. Files changed in this follow-up

Core: `optimizer_policy.py`, `optimizer_evidence.py`, `optimizer_temporal.py`, `optimizer_selection.py`, `optimizer_discovery.py`, `optimizer_experiments.py`, `optimizer_cli.py`, `optimize.py`, generic `strategy_adapter.py`.

Verification/reporting: `tests/test_adaptive_optimizer_evidence.py`, `tools/audit_optimizer_samples.py`, `tools/audit_discovery_funnel.py`, `tools/benchmark_adaptive_evidence.py`, this report, gate map, activity/funnel/experiment JSON artifacts. Prior task changes to candidates/statistics and prior reports remain in the workspace; they are not new edits in this follow-up.

## 26. Full tests

**608 tests passed in136.398seconds** (`adaptive_full_suite_final.log`), including existing MA, Pulse, Example, execution/accounting, temporal scheduling and resume regressions. This adds30 focused regressions to the578-test baseline; the focused adaptive/temporal run contains52 passing tests. The first full run exposed three unsafe duplicate-reuse assumptions in mocked legacy adapters; the representability guard fixed them, and the final full run passed. No tests were weakened or removed.

## 27. Performance impact

Constant-size sample calculations per observation; transition history grows by one small entry per audit; canonical grouping is linear in candidates and parameter count; coverage bounded to eight dimensions. Optional temporal overlay costs a compatible lookup/canonicalization per retained history row, with existing bounded tree training. The final synthetic run averaged0.094s per bounded-feedback arm versus0.051s baseline; these tiny timings, measured alongside regression tests, are not reliable live performance estimates. New quality-per-compute denominators include supplied temporal execution counts/service durations. No added mandatory backtests beyond the previously established temporal schedule.

## 28. Limitations

The generic sample rate is a transparent default, not statistical power analysis. Existing explicit Auto/strategy/Research/holdout floors may remain stricter. Historical activity and funnel samples are selection-biased. Overlapping temporal windows are not independent. Current source counts cannot prove causal yield. Synthetic evidence does not justify production learning/allocation defaults. Per-cycle yield reports describe that cycle's observed cohort; temporal evidence on older hall candidates is separately retained in audit reports. Canonical duplicate reuse trusts the strategy's canonicalization contract and is intentionally narrow.

## 29. Diff check

**`git diff --check` passed** after the final full test run. The core strategy, execution and accounting files have no diff. Existing unrelated `ma_strategy_config.py` changes were preserved.
