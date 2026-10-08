# Phase 9A — Evidence / Learning Correctness

Decision: **Outcome D — insufficient predictive/counterfactual evidence. No production change.**
These are real BTC 15m campaign measurements. Synthetic fixtures validate correctness only.

## Exact production path

| Step | Inputs/presence/missingness | Effect on future learning |
|---|---|---|
| Discovery rungs → full Discovery | Rung survivors enter full Discovery; earlier rung rejections never enter this full-Discovery target. Frozen plans preserve IDs. | Only full-Discovery rows enter this history. This audit does not measure rejected rung counterfactuals. |
| Normalization | `_score_percentiles` ranks finite time-normalized score, falling back to objective; midpoint ties; singleton = 1. Hard rejection/nonfinite sample-gated scores have no percentile. | Initial valid rows get `normalized_discovery_rank`; gate-created sample zero labels can remain trainable. |
| Later stages | Validation, Stress, walk-forward and Final contain promoted subsets. Execution errors, gates, interruption and hard-risk termination can also remove a percentile. Completed storage retires downstream plans; results recover completed membership. | No downstream result is not a measured bad outcome. Ranking percentiles are relative to each selected cohort. |
| Funnel target | Every candidate with a valid Discovery percentile gets sum(w_stage × percentile-or-zero), over present nonempty weighted stages. Weights: Discovery .35, Validation .15, Stress .10, WF .30, Final .10. There is no per-candidate renormalization. | Zero intentionally measures failure to survive the funnel, but also conflates absent/invalid quality with bottom percentile. Stages absent globally contribute nothing. |
| Optional economic overlay | `profit-evidence` blends .35 funnel rank + .65 economic quality; quality = .7 observed weighted mean + .3 weakest observed economic evidence. Errors/no result are skipped; disqualified economic rows may get zero. | MA source uses rank; Pulse source uses overlay. The B comparison holds the overlay constant, filtering unqualified quality evidence explicitly. |
| Cache → representative history | Merge by candidate ID; latest label wins. Compact v2 cache retains ID, label, source and search params, not stage metadata. Balanced retention: hash/recent/elite plus low anchor, capped at 10,000. | Survival-biased labels affect retention and tree targets. Cache loading is unchanged. v1 migration and bounded bootstrap remain existing behavior. Rank-mode cache reconstruction from source uses Discovery ranks; profit-mode reconstruction can recover later evidence only where available plans/summary survive. No cache was rewritten or migrated. |
| ExtraTrees → selection | Finite labels, representative rows, numeric/boolean/category features. Existing held-back probes determine trust, then quality, uncertainty, novelty/diversity and random allocations select proposals. | Target changes can alter model trust and which future proposals receive evaluations. Current probes test search labels, not independent market outcomes. |
| Importance/guidance → next proposals | Importance is learned from current Discovery before later-stage feedback and smoothed. Numeric mutation guidance is refreshed after Discovery and again from funnel history at cycle end. | Global importance usually reflects Discovery; end-of-cycle numeric guidance and next-cycle surrogate selection inherit funnel feedback. No research/holdout labels feed either. |

## Semantics and affected rows

This is intentional **survival-conditioned supervision**, not harmless finalist-only labeling.
The same numeric zero conflates `NOT_PROMOTED`, execution failure, absent quality, sample failure and observed bottom rank.
Nonpromotion is real selection evidence; its unobserved downstream economics are an unknown counterfactual.
Neither promoting B's Discovery-only quality to a full-stage claim nor treating nonpromotion as economic loss is justified.
There is no demonstrated P0 invalidation of the survival objective itself.

Large interrupted MA source: **89,500** rows across 179 completed cycles;
**71,600 (80.0%)** lack downstream percentile(s).
Retained cache: 10,000 total rows, 9,500 matched completed rows;
5,853 affected (61.6% of matched rows; 58.53% of all cache rows).
The other 500 rows are interim Discovery labels from the interrupted next cycle; they are not counted as completed funnel labels.
Completed downstream classifications: {"INSUFFICIENT_SAMPLE": 9762, "NOT_PROMOTED": 179000, "OBSERVED_BAD": 599, "OBSERVED_GOOD": 168639}.

Pulse: 768 rows, 739 affected
(96.22%); classifications:
{"INSUFFICIENT_SAMPLE": 63, "NOT_PROMOTED": 2688, "OBSERVED_BAD": 305, "OBSERVED_GOOD": 16}.
Historical walk-forward “error” text also describes qualification failure. The corrected classifier reads the actual
folds to separate sample/economic/risk failures from execution errors; error text alone is not treated as infrastructure evidence.

## Counterfactual target comparison

A is exact current behavior. B uses valid observed stage weights / available weight, retaining explicit non-positive censored risk-policy evidence and preserving hard-rejected Discovery exclusion.
C exposes B quality and a separate per-stage reached/not-reached label; **no combined C formula is invented**.
C quality-only replay intentionally equals B. Stored classifications retain all eight requested evidence categories.
The Pulse economic overlay remains present in both arms. Weak samples are distinguished from economic losses.

Target Spearman: MA all completed rows 0.735, n=86,265;
MA first three cycles 0.821, n=1388;
Pulse 0.950, n=440.
Labels change materially in MA; that is not proof of improved downstream selection.
Candidate selections change too: A/B selected-set retention ranges from 0.0% to 100.0%.
This measures actual selection disagreement, not a claimed full-pool prediction-rank correlation.

Matched chronological replay uses the same recorded next-cycle full-Discovery pool, frozen strategy/profile/windows,
seed, ExtraTrees policy and selection count within each comparison (MA 100; Pulse 16, the saved Final count).
No production candidate/stage/promotion budget is changed. This is a **restricted retrospective ranking replay**,
not three fresh closed-loop campaigns. It cannot establish future Discovery proposal recall or full-pool robust-region recall.
Oracle recall below is conditional on actually observed later survivors; it must not be compared to the 95% acceptance target.

| Strategy | Cycle | Seed | A finalist recall | B finalist recall | B model enabled |
|---|---|---|---|---|---|
| MA | 000002 | 11 | 0.190 | 0.190 | True |
| MA | 000002 | 29 | 0.180 | 0.170 | True |
| MA | 000002 | 47 | 0.200 | 0.150 | True |
| MA | 000003 | 11 | 0.170 | 0.170 | True |
| MA | 000003 | 29 | 0.190 | 0.220 | True |
| MA | 000003 | 47 | 0.210 | 0.200 | True |
| PULSE | 000002 | 11 | 0.143 | 0.000 | False |
| PULSE | 000002 | 29 | 0.429 | 0.000 | False |
| PULSE | 000002 | 47 | 0.143 | 0.000 | False |
| PULSE | 000003 | 11 | 0.000 | 0.000 | True |
| PULSE | 000003 | 29 | 0.000 | 0.000 | True |
| PULSE | 000003 | 47 | 0.000 | 0.000 | True |

MA results are mixed; Pulse does not improve. Pulse B sometimes has too few valid rows for the unchanged surrogate warmup,
so the unchanged helper uses the first budget-sized slice of the frozen candidate pool. Every arm still selects its full
matched budget; zero finalist recall means it missed the observed survivors. A disabled model has no fabricated correlation.
All selection counts, coverage,
probe correlations, measured replay wall time and paired downstream counts are in the measurement JSON.
Replay performs zero new worker evaluations; it reuses recorded observations for comparisons.

## Rejected-candidate audit and overlap

Three seeds sample 10 nonpromoted candidates per completed cycle, independently of current promotions.
MA samples the Validation→Stress cutoff (all full Discovery candidates reach Validation); Pulse samples Discovery→Validation.
Audits are isolated, deterministically sampled without replacement within a seed, stored separately,
and never touch HOF, best_params, current ranking or surrogate history. Seeds may overlap; unique sample counts must be deduplicated.
Reports estimate false-negative rate / counterfactual **eligibility** recall using population expansion of the sampled pass rate,
with Wilson intervals. Sample/risk gate failures count as observed eligibility outcomes; their economics are not called negative.
Execution failures are nonresponse. Top-region miss rate remains UNKNOWN until rejected regions are measured.
Per-cycle/seed counts and estimates are reported in Phase 9B and JSON; these small samples do not prove robust-finalist recall.

Final fully includes Validation and Discovery, and walk-forward partitions the Validation slice.
MA Final covers 1,096 days; Pulse Final covers 365 days.

| Strategy | Other stage | Shared days | Shared candles | Share of Final | Share of other stage |
|---|---|---:|---:|---:|---:|
| MA | discovery | 914 | 87,744 | 83.39% | 100% |
| MA | validation | 182 | 17,472 | 16.61% | 100% |
| MA | stress | 0 | 0 | 0.00% | 0% |
| MA | walk_forward | 182 | 17,472 | 16.61% | 100% |
| PULSE | discovery | 274 | 26,304 | 75.07% | 100% |
| PULSE | validation | 91 | 8,736 | 24.93% | 100% |
| PULSE | stress | 0 | 0 | 0.00% | 0% |
| PULSE | walk_forward | 91 | 8,736 | 24.93% | 100% |

Exact days/candles and directional overlap ratios are in JSON. Current ranking, ranking excluding Final and a stated
half-duplicate-exposure discount variant are stored in `ranking_variants.json.gz`. The discount is exploratory.
**Later Temporal predictiveness cannot be compared: compatible paired observations = 0.** No date protocol changes.

## Findings and next contract

- P0: none proven.
- P1: measured target sensitivity and conflation of survival/quality/failure justify a controlled learning experiment,
  but neither measured arm establishes a production improvement.
- P2: explicit evidence states, isolated rejected audits, bounded region measurements and overlap reporting.
- P3: production's “non-overlapping” stage-combination docstring overstates window independence.
- Pre-existing verification issues: focused side-profile lookup expectation under edited JSON; numeric infinity restored as string in native MA checkpoints.
  Both fail independently without loading research modules. They are not repaired by this measurement phase.

Future changes require each measured cycle to meet finalist recall ≥95%, robust-region recall ≥95%, top-region miss ≤5%;
compute-saving claims additionally require service seconds per robust finalist ≤85% of baseline.
Collect rejected-region and compatible temporal observations before a Phase 9C closed-loop production-candidate experiment.
**Production learning should not change now.**
The eight evidence categories are derived from existing records and termination/sample metadata; production schemas are unchanged.
Candidate-level observed/unknown/failure counts are in JSON separately from stage-observation counts, with explicit overlapping denominators.

Inspected: `optimize.py`, `optimizer_learning.py`, `optimizer_evidence.py`, `surrogate_history.py`,
`surrogate_diagnostics.py`, `optimizer_candidates.py`, `optimizer_selection.py`, `optimization_analytics.py`,
`optimization_ranking.py`, `research_quality.py`, `research_statistics.py`, evidence/termination policy,
campaign persistence/resume, strategy adapter/domain hooks, and real campaign stage/cache/HOF/window records.

## Reproduce the bounded measurements

Run from the repository root. Research is opt-in through this standalone CLI; no production learning mode was added.
Existing campaign snapshots and their windows/configuration are the authority. Reuse pins the same manifest and costs zero workers on completed runs.

```powershell
python tools/history/research_phase9.pyw audit outputs/ma/optimize/2026_10_01_no_monthly_v2 --output-dir outputs/phase9/new_ma_audit --seeds 11 29 47 --cycle-limit 3
python tools/history/research_phase9.pyw audit outputs/p6b_complete/pulse/baseline --output-dir outputs/phase9/new_pulse_audit --seeds 11 29 47 --cycle-limit 3
python tests/test_phase9_research.pyw -q
python tools/history/report_phase9.pyw
```
The first command inventories all completed MA cycles but bounds chronological replay to three; use `--inventory-cycle-limit 3` to bound both.
