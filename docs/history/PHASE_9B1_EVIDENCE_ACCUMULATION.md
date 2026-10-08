# Phase 9B.1 — Evidence Accumulation

**Decision: INSUFFICIENT. Production behavior did not change.**

This is a bounded retrospective evidence-accumulation experiment, not a new optimizer campaign. Thirty-two ordinary non-promoted centers per strategy were sampled proportionally by cycle, natural stage and rank band. Hard-invalid, sample/directional failures and canonical duplicates were separately inventoried. Naturally promoted comparison cohorts and each sampled natural/next stage were evaluated with the same frozen current code. At most five eligible, positive-return audit centers above the promoted-reference median received neighborhoods.

## Known baseline failures

The exact production-only baseline signature was frozen before new evaluations. It matches the previous pre-9B.1 run. No timestamped pre-9A execution archive is claimed; Phase 9 made no production file changes. Both failures reproduce without loading research modules. Neither was automatically fixed.

- `tests.test_runtime_settings.RuntimeTests.test_focused_grid_loads_user_editable_values` — `tests/test_runtime_settings.py:112`: KeyError: long_entry_score_threshold. Edited mother focused JSON contains a side key absent from separately authoritative side profiles. Production relevance: Profile authority expectation; not caused by research. Do not synthesize side JSON from mother JSON. Expected: Each explicit profile remains authoritative; test should compare against the actual side-profile source.
- `tests.test_runtime_hotpaths.RuntimeHotPathTests.test_native_ma_pulse_checkpoint_resume_and_promotion_exact` — `tests/test_runtime_hotpaths.py:85`: semantic baseline/resume result inequality. Numeric infinity becomes string inf in stored result JSON (profit_factor/payoff fields). Production relevance: Actual numeric-type round-trip defect, independently reproduced; no Phase 9 causality. Expected: Resume preserves semantic numeric result types including non-finite values.

## Identity, viability, and independence

Manifests pin execution/data/strategy/profile/search fingerprints, source snapshot, seeds, policy versions, center and neighbor selection, and window protocol. Every observation carries its experiment identity. The public runner refuses outputs inside production campaigns. Existing compatible Phase 9 observations are reused; historical production and Temporal records with different code fingerprints are excluded from execution-result reuse.

Research-valid centers require complete, sufficient Validation and Final evidence, no execution/censor/risk failure, and the existing gates. Positive net return in both windows is separately reported. Existing region pass/broad criteria were not relaxed: a valid losing center remains BASELINE_NOT_VIABLE under the original economic region interpretation.

A raw exploratory BROAD_REGION shape label is not a viability verdict. The published stable-region count additionally requires valid center evidence. MA has three raw broad-labelled rejected centers with Final liquidations; they are excluded from valid stable-region counts and pairing. Raw labels remain preserved for traceability.

BTC data ends at 2026-09-01. The main campaign Final windows end there too, so genuinely later OOS is unavailable. Historical audits use nine calendar months ending before the earliest selection window **including its indicator warmup**. These are non-overlapping historical pairs, not forward Temporal evidence or independent market replicates. Seeds 11/29/47 govern neighborhood perturbations; they are not independent optimizer campaign replications. Earlier center score uses the current compatible Final normalized objective. Region-percentile calibration retains the explicit frozen Phase 9 reference; original Phase 9 region labels are retained separately. Learning snapshots have different saved code fingerprints, so learning-to-later correlations are withheld.

## Pulse source inventory

1103 potential source records, 192 valid records, 44 distinct valid effective configurations; 0 positive in both windows. No new optimization campaign was generated.
Required-stage status counts: {'validation': {'VALID': 1030, 'INSUFFICIENT_SAMPLE': 73}, 'final': {'VALID': 192, 'NOT_EVALUATED': 911}}. NOT_EVALUATED is missing evidence, not an economic failure.
Diagnostic counts/percentages (record denominator; source records may repeat effective candidates): {'candidates': 1103, 'counts': {'not_positive_in_both_windows': 1103, 'final_failure': 911, 'validation_failure': 73, 'sample_insufficiency': 73, 'directional_insufficiency': 73, 'profit_stage_disagreement': 42}, 'percentages': {'not_positive_in_both_windows': 100.0, 'final_failure': 82.59292837715321, 'validation_failure': 6.618313689936537, 'sample_insufficiency': 6.618313689936537, 'directional_insufficiency': 6.618313689936537, 'profit_stage_disagreement': 3.8077969174977335}, 'denominator_note': 'Stage failures overlap; sample/directional/risk counts are stage observations and may exceed candidate count.'}.

## MA

- Rejected audit: 32/32 next-stage eligibility passes; 0 selected natural-stage samples invalid under current code.
- Rejected regions: 5 measured, 2 research-valid, 2 broad/stable under unchanged criteria. Sample bounds: [0.0625, 0.90625].
- All measured centers: 22 research-valid; 22 valid and positive in both required windows. Region classifications: {'ISOLATED_PEAK': 14, 'MIXED': 6, 'CENTER_NOT_RESEARCH_VIABLE': 3, 'BROAD_REGION': 2}.
- Compatible independent-window candidates: 22; sufficient economic rank pairs: 0; truly later pairs: 0. Window: 2022-08-01 00:00:00 → 2023-05-01 00:00:00 (NONOVERLAPPING_HISTORICAL).
- Cycle counts: {'cycle_000002': 10, 'cycle_000003': 7, 'cycle_000001': 5}; seed counts: {11: 9, 29: 7, 47: 6}.
- Cost: 2856 new evaluations, 624 prior compatible results reused; 728.848 new service seconds, 3634.660s execution-loop wall. 158.18 retained evaluations per paired candidate.
- Resume: 0 new evaluations; exact analytical summary and source hash checks passed.

| Earlier measure | Spearman rho | Paired n | Withholding reason |
|---|---:|---:|---|
| center_score | None | 0 | insufficient_pairs |
| center_percentile | None | 0 | insufficient_pairs |
| region_robustness_score | None | 0 | insufficient_pairs |
| region_pass_rate | None | 0 | insufficient_pairs |
| region_median_percentile | None | 0 | insufficient_pairs |
| region_fragility_score | None | 0 | insufficient_pairs |
| current_learning | None | 0 | insufficient_pairs |
| observed_only_learning | None | 0 | insufficient_pairs |

Original Phase 9 hypothesis labels — historical audit distributions:

| Type | n | Median return % | Positive rate | Median DD % | Median rank | Risk failures | Sufficient sample |
|---|---:|---:|---:|---:|---:|---:|---:|
| ISOLATED_PEAK | 7 | -40.566171 | 0.0 | -42.182405 | None | 7 | 0 |
| MIXED | 8 | -40.566171 | 0.0 | -42.182405 | None | 8 | 0 |
| UNMEASURED | 7 | -40.566171 | 0.0 | -42.182405 | None | 7 | 0 |

Current region-type historical distributions:

| Type | n | Median return % | Positive rate | Median DD % | Sufficient sample |
|---|---:|---:|---:|---:|---:|
| BROAD_REGION | 2 | -46.566222499999995 | 0.0 | -48.019292 | 0 |
| ISOLATED_PEAK | 14 | -40.566171 | 0.0 | -42.182405 | 0 |
| MIXED | 6 | -40.566171 | 0.0 | -42.182405 | 0 |

Broad-region failure components (overlapping): {'center_not_profit_viable': 0, 'neighbor_pass_rate': 0, 'median_collapse': 18, 'fragility': 20, 'sample_insufficiency': 0, 'drawdown_deterioration': 25}.
Valid broad rejected regions: [{'candidate_id': 'c000003-000547', 'cycle': 'cycle_000003', 'region_pass_rate': 0.95, 'region_median_percentile': 0.015151515151515152, 'region_robustness_score': 0.013674242424242422}, {'candidate_id': 'c000003-001223', 'cycle': 'cycle_000003', 'region_pass_rate': 0.9, 'region_median_percentile': 0.0, 'region_robustness_score': 0.0}]. Broad describes local survival, not global quality. Low reference percentiles and low decomposed robustness scores must not be presented as missed top regions.
Predeclared-quartile group historical distributions: {'high_center_high_region': {'n': 3, 'median_return': -42.272443, 'positive_rate': 0.0, 'median_drawdown': -43.842276, 'median_later_rank': None, 'hard_risk_failures': 3, 'sample_sufficient': 0}, 'high_center_low_region': {'n': 6, 'median_return': -40.566171, 'positive_rate': 0.0, 'median_drawdown': -42.182405, 'median_later_rank': None, 'hard_risk_failures': 6, 'sample_sufficient': 0}, 'moderate_center_high_region': {'n': 5, 'median_return': -40.566171, 'positive_rate': 0.0, 'median_drawdown': -42.182405, 'median_later_rank': None, 'hard_risk_failures': 5, 'sample_sufficient': 0}, 'moderate_center_low_region': {'n': 6, 'median_return': -40.566171, 'positive_rate': 0.0, 'median_drawdown': -42.182405, 'median_later_rank': None, 'hard_risk_failures': 6, 'sample_sufficient': 0}, 'rejected_audit_good': {'n': 2, 'median_return': -46.566222499999995, 'positive_rate': 0.0, 'median_drawdown': -48.019292, 'median_later_rank': None, 'hard_risk_failures': 2, 'sample_sufficient': 0}}.
Center diagnosis: {'candidates': 25, 'counts': {'final_failure': 3, 'risk_or_gate_failure': 3, 'liquidation': 3, 'profit_stage_disagreement': 3, 'not_positive_in_both_windows': 3}, 'percentages': {'final_failure': 12.0, 'risk_or_gate_failure': 12.0, 'liquidation': 12.0, 'profit_stage_disagreement': 12.0, 'not_positive_in_both_windows': 12.0}, 'denominator_note': 'Stage failures overlap; sample/directional/risk counts are stage observations and may exceed candidate count.'}.
Profitable and combined_profit_pass require valid evidence plus positive return. Profit-stage disagreement is disagreement in qualifying positive evidence, not necessarily raw profit sign. Raw economics remain in compact observation stores.
Final overlap retained unchanged: {'discovery': {'overlap_candles': 87744, 'overlap_days': 914.0, 'final_overlap_ratio': 0.833941605839416, 'other_overlap_ratio': 1.0, 'intervals': [[215564, 303308]]}, 'validation': {'overlap_candles': 17472, 'overlap_days': 182.0, 'final_overlap_ratio': 0.16605839416058393, 'other_overlap_ratio': 1.0, 'intervals': [[198092, 215564]]}, 'stress': {'overlap_candles': 0, 'overlap_days': 0.0, 'final_overlap_ratio': 0.0, 'other_overlap_ratio': 0.0, 'intervals': [[189260, 198092]]}, 'walk_forward': {'overlap_candles': 17472, 'overlap_days': 182.0, 'final_overlap_ratio': 0.16605839416058393, 'other_overlap_ratio': 1.0, 'intervals': [[198092, 203916], [203916, 209740], [209740, 215564]]}}.

Overall candidate population FNR is UNKNOWN. Canonical deduplication changes the unit from repeated stage opportunities to effective candidates; some strata have no samples. Per-stratum eligibility rates and Wilson intervals are in JSON. The raw observed-strata calculation is explicitly conditional, not a population claim. Population region FNR and top-region miss rate are UNKNOWN: top-five surprising regions are outcome-selected. Reported region bounds apply only to the sampled centers.

## PULSE

- Rejected audit: 31/32 next-stage eligibility passes; 0 selected natural-stage samples invalid under current code.
- Rejected regions: 0 measured, 0 research-valid, 0 broad/stable under unchanged criteria. Sample bounds: [0.0, 1.0].
- All measured centers: 20 research-valid; 0 valid and positive in both required windows. Region classifications: {'BASELINE_NOT_VIABLE': 20}.
- Compatible independent-window candidates: 20; sufficient economic rank pairs: 20; truly later pairs: 0. Window: 2024-08-01 00:00:00 → 2025-05-01 00:00:00 (NONOVERLAPPING_HISTORICAL).
- Cycle counts: {'cycle_000002': 6, 'cycle_000003': 9, 'cycle_000001': 5}; seed counts: {11: 7, 29: 7, 47: 6}.
- Cost: 558 new evaluations, 627 prior compatible results reused; 69.636 new service seconds, 320.578s execution-loop wall. 59.25 retained evaluations per paired candidate.
- Resume: 0 new evaluations; exact analytical summary and source hash checks passed.

| Earlier measure | Spearman rho | Paired n | Withholding reason |
|---|---:|---:|---|
| center_score | 0.31443769426858786 | 20 | None |
| center_percentile | 0.015843079210913893 | 20 | None |
| region_robustness_score | None | 20 | constant_rank |
| region_pass_rate | None | 20 | constant_rank |
| region_median_percentile | 0.0844327236760983 | 20 | None |
| region_fragility_score | -0.045611487148753925 | 20 | None |
| current_learning | None | 0 | insufficient_pairs |
| observed_only_learning | None | 0 | insufficient_pairs |

Original Phase 9 hypothesis labels — historical audit distributions:

| Type | n | Median return % | Positive rate | Median DD % | Median rank | Risk failures | Sufficient sample |
|---|---:|---:|---:|---:|---:|---:|---:|
| BASELINE_NOT_VIABLE | 15 | -5.242299 | 0.0 | -5.452633 | 0.5263157894736842 | 0 | 15 |
| UNMEASURED | 5 | -5.268066 | 0.0 | -5.371167 | 0.47368421052631576 | 0 | 5 |

Current region-type historical distributions:

| Type | n | Median return % | Positive rate | Median DD % | Sufficient sample |
|---|---:|---:|---:|---:|---:|
| BASELINE_NOT_VIABLE | 20 | -5.2551825 | 0.0 | -5.411899999999999 | 20 |

Broad-region failure components (overlapping): {'center_not_profit_viable': 20, 'neighbor_pass_rate': 20, 'median_collapse': 3, 'fragility': 10, 'sample_insufficiency': 0, 'drawdown_deterioration': 20}.
Valid broad rejected regions: []. Broad describes local survival, not global quality. Low reference percentiles and low decomposed robustness scores must not be presented as missed top regions.
Predeclared-quartile group historical distributions: {'high_center_low_region': {'n': 5, 'median_return': -3.964128, 'positive_rate': 0.0, 'median_drawdown': -4.626048, 'median_later_rank': 0.7894736842105263, 'hard_risk_failures': 0, 'sample_sufficient': 5}, 'moderate_center_low_region': {'n': 15, 'median_return': -5.670186, 'positive_rate': 0.0, 'median_drawdown': -6.45075, 'median_later_rank': 0.3157894736842105, 'hard_risk_failures': 0, 'sample_sufficient': 15}}.
Center diagnosis: {'candidates': 20, 'counts': {'not_positive_in_both_windows': 20}, 'percentages': {'not_positive_in_both_windows': 100.0}, 'denominator_note': 'Stage failures overlap; sample/directional/risk counts are stage observations and may exceed candidate count.'}.
Profitable and combined_profit_pass require valid evidence plus positive return. Profit-stage disagreement is disagreement in qualifying positive evidence, not necessarily raw profit sign. Raw economics remain in compact observation stores.
Final overlap retained unchanged: {'discovery': {'overlap_candles': 26304, 'overlap_days': 274.0, 'final_overlap_ratio': 0.7506849315068493, 'other_overlap_ratio': 1.0, 'intervals': [[277004, 303308]]}, 'validation': {'overlap_candles': 8736, 'overlap_days': 91.0, 'final_overlap_ratio': 0.2493150684931507, 'other_overlap_ratio': 1.0, 'intervals': [[268268, 277004]]}, 'stress': {'overlap_candles': 0, 'overlap_days': 0.0, 'final_overlap_ratio': 0.0, 'other_overlap_ratio': 0.0, 'intervals': [[259436, 268268]]}, 'walk_forward': {'overlap_candles': 8736, 'overlap_days': 91.0, 'final_overlap_ratio': 0.2493150684931507, 'other_overlap_ratio': 1.0, 'intervals': [[268268, 271180], [271180, 274092], [274092, 277004]]}}.

Overall candidate population FNR is UNKNOWN. Canonical deduplication changes the unit from repeated stage opportunities to effective candidates; some strata have no samples. Per-stratum eligibility rates and Wilson intervals are in JSON. The raw observed-strata calculation is explicitly conditional, not a population claim. Population region FNR and top-region miss rate are UNKNOWN: top-five surprising regions are outcome-selected. Reported region bounds apply only to the sampled centers.

## Storage

`outputs/phase9b1/{ma,pulse}/` contains immutable experiment/selection manifests, `rejected_audits.json.gz`, `regions.json.gz`, `paired_observations.json.gz`, compact observation CSV gzip, and resume verification. Production trade/result payloads are not copied in full. Source campaign hashes are checked before and after evaluation.

## Validation and decision

Focused: ['Ran 162 tests in 123.614s', 'OK']. Full: ['Ran 722 tests in 350.326s', 'FAILED (failures=1, errors=1)']. The exact two known baseline failures remain; no new failure is reported. `git diff --check` is run separately. Production source snapshots, HOF/best/cache bytes and fingerprints stayed unchanged. Reverification ran zero new evaluations.

P0: no production research invalidation proven. P1: no adequate Phase 9C trigger established. P2: current-code rejected/region observations and independent-window historical pairs. P3: explicit baseline, compatibility and denominator reporting.

**Phase 9C justified? INSUFFICIENT.** Need at least 20 compatible forward/OOS observations with variation in region quality and multiple independent regimes/cycles for the relevant strategy, current-code learning labels, and a probability sample of rejected regions before claiming population region false negatives. Historical correlations here do not establish forward validity; Pulse losing-but-valid centers do not establish profitable robust regions.

## Reproduce

```powershell
python tools/history/run_phase9b1.pyw inventory
python tools/history/run_phase9b1.pyw run
python tests/test_phase9b1_research.pyw -q
python tools/history/report_phase9b1.pyw
```
