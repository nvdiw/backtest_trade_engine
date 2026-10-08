# Phase 10A — search intelligence audit

**Decision D — insufficient evidence for a production intelligence change. Production behavior changed: NO.** Phase 10B was not started. Phase 9 frozen cohort/windows were not modified or used as future outcomes.

Audited 36,777 selected candidates from 21 completed-cycle snapshots: nine from an MA campaign with 1,089 completed cycles, nine from an MA campaign with 179, and all three cycles of the completed Pulse baseline. Interrupted MA campaigns contribute only completed cycles; live campaigns are excluded. Snapshot sampling is predeclared early/middle/late, not outcome-selected. The independent campaign-generation seed is 42; replay seeds are 101, 211, 307. Related campaigns are not independent market replications.

## Actual production data flow and taxonomy

`optimize.py` reads saved config/profile ranges, continuation/HOF parents, seen configurations and prior surrogate history. It materializes effective strategy-owned parameters, constructs `SmartCandidateGenerator`, optionally generates block/directional-focused proposals, and creates an enlarged generated pool. Pool size is (Discovery budget minus focused count) times the configured multiplier when advanced/surrogate-ready; otherwise the multiplier is one. This changes proposal opportunities, not worker Discovery budget. Saved source config and per-cycle counts are in the machine report.

Generator sources: baseline, random, neighbor, mutation, wide_mutation, crossover. Without elites it uses baseline/local/random selection; with elites `generate_auto` branches nominally 25% random, 15% crossover, 25% wide mutation, then queue-neighbor/mutation branches. Acceptance rates differ, so these are attempt probabilities, not guaranteed accepted allocation. Parents are rank-weighted; crossover can choose the same parent. Neighbors are deterministic one-step canonical perturbations. Mutation weights/guidance come from earlier history; strategy-declared bundles occasionally couple parameters. Strict registered profiles disable continuous refinement even when the caller requests it; legacy/refinement paths remain distinct.

Each proposal is canonicalized, projected, checked against seen signatures, and validated; only valid unseen configurations are accepted. The first accepted generator source is stored by signature. The surrogate separately selects quality acquisition, uncertainty, diversity/novelty and random reserve. Quality acquisition is 0.82 mean-rank + 0.18 uncertainty-rank; diversity acquisition is 0.65 acquisition + 0.35 bucket novelty. Consequently neither label means a pure source of intelligence. Bucket limits and optional exploration floor alter actual allocation; actual counts override nominal fractions. When disabled/small-pool/insufficient-history, generator order is used.

Transfer proposals replace selected slots for retest; focused/block proposals prepend protected configurations and directional focus can add a reference. `bind_selection_provenance` joins by parameters, then candidate IDs are assigned and retained in plans/results. `candidate_generation.json` records generation origins separately from `surrogate_search.json` selection origins. Resume reads saved plans rather than inventing provenance; worker result/promotion/HOF joins use candidate ID and campaign context. Older missing labels remain UNKNOWN. Both block and directional flags together have ambiguous overwrite/attribution in the code path; neither audited source enables both, so no measured result relies on that combination.

Primary research origin is the persisted selection reason; generator origin is separate ancestry metadata. HOF parents do not imply every descendant is a HOF seed, and the cycle training anchor is not proof of the actual mutation parent. No candidate ID or production schema was changed. New offline instrumentation records raw/canonical attempts and actual selected parents when available, without changing random draws or candidate outputs; queued-neighbor parentage is explicitly unrecorded.

## Source contribution

### MA observed source contribution

| Selection source | Selected/evaluated | Discovery eligible | Validation reached | Stress reached | Final reached | HOF retained | Archived service s |
|---|---:|---:|---:|---:|---:|---:|---:|
| block_search | 10800/10800 | 3394 | 3394 | 1561 | 470 | 21 | 10957.1 |
| diversity | 2371/2371 | 234 | 234 | 133 | 82 | 0 | 1575.9 |
| focused_direction | 11940/11940 | 3934 | 3934 | 2089 | 794 | 0 | 10932.8 |
| focused_reference | 9/9 | 9 | 9 | 9 | 9 | 0 | 26.5 |
| generator_order | 956/956 | 0 | 0 | 0 | 0 | 0 | 475.6 |
| random_reserve | 4336/4336 | 463 | 463 | 160 | 83 | 0 | 2752.9 |
| surrogate_exploitation | 2798/2798 | 602 | 602 | 349 | 238 | 0 | 2825.7 |
| surrogate_uncertainty | 2377/2377 | 105 | 105 | 5 | 1 | 0 | 1331.6 |
| transfer_seed | 422/422 | 259 | 259 | 194 | 128 | 0 | 1023.6 |

### PULSE observed source contribution

| Selection source | Selected/evaluated | Discovery eligible | Validation reached | Stress reached | Final reached | HOF retained | Archived service s |
|---|---:|---:|---:|---:|---:|---:|---:|
| diversity | 102/102 | 91 | 29 | 17 | 7 | 7 | 29.5 |
| generator_order | 256/256 | 59 | 59 | 32 | 10 | 10 | 70.6 |
| random_reserve | 125/125 | 74 | 20 | 6 | 2 | 2 | 34.1 |
| surrogate_exploitation | 183/183 | 173 | 56 | 32 | 9 | 9 | 54.2 |
| surrogate_uncertainty | 102/102 | 43 | 23 | 9 | 1 | 1 | 26.2 |


These are observational census counts within sampled cycles. Rates use selected candidates as denominator; service seconds per finalist and normalized promotion/HOF rates are in JSON. HOF means membership retained in the saved root snapshot, not all-time entry. Redundant stage plans removed by completed-cycle cleanup are reconstructed from observed stage-result IDs. Missing later evidence is never classified as an economic failure. Raw generator attempts cannot be assigned to surrogate selection sources before selection; generated/unique values for those source rows are UNKNOWN, with separate generator attempted/accepted tables in JSON.

Uncertainty reached only 1 MA finalist among 2,377 selected candidates, versus 238 among 2,798 quality-acquisition candidates; Pulse uncertainty reached 1/102, versus quality 9/183 and diversity 7/102. These measured differences do not prove that removing uncertainty preserves future information, exploration or finalist recall. No uncertainty policy was changed.

## Duplication, novelty and campaign trajectory

Exact proposal duplicate rate: **UNKNOWN**. Canonical proposal duplicate rate: **UNKNOWN**. Cross-source duplicates and canonical-collapse rates: **UNKNOWN**. Raw rejected proposals were not stored. `previously_seen` combines previously evaluated history with within-pool seen signatures; `canonicalized` counts changed dictionaries, not duplicates. Neither counter is re-labelled as an exact duplicate rate. Generator attempted/accepted and aggregate rejection fractions are still measurable where telemetry exists. Older telemetry absence is UNKNOWN rather than zero.

Distance reuses Phase 9 effective canonical ordinal L1, including categorical differences, inactive parameters and fixed axes. Every selected candidate has distances to a deterministic maximum-64 reference sample of its current population, sampled earlier history, previous sampled finalists and retained past HOF, plus the baseline. Self-reference is excluded; near-duplicate means distance ≤2. Distances are exact to these bounded references, not full-history nearest-neighbor claims. New-region and exploration definitions are descriptive distance/source rules, not proven robust regions. The first sampled cycle lacks past references and is UNKNOWN.

| Strategy / campaign length | Cycle | Selected | Exploration | Exploitation | Hybrid | Unknown | Region-bin proxies | Near-duplicate fraction | Attempt rejection fraction |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| ma / 1089 | 166 | 2001 | 0.0% | 0.0% | 0.0% | 100.0% | 1375 | 0.420 | UNKNOWN |
| ma / 1089 | 167 | 2001 | 18.5% | 0.0% | 81.5% | 0.0% | 1428 | 0.381 | UNKNOWN |
| ma / 1089 | 168 | 2001 | 19.3% | 35.0% | 45.7% | 0.0% | 1497 | 0.365 | UNKNOWN |
| ma / 1089 | 474 | 2001 | 21.7% | 0.0% | 78.3% | 0.0% | 1726 | 0.207 | UNKNOWN |
| ma / 1089 | 628 | 2001 | 22.2% | 0.0% | 77.8% | 0.0% | 1653 | 0.259 | UNKNOWN |
| ma / 1089 | 782 | 2001 | 25.3% | 10.5% | 64.1% | 0.0% | 1707 | 0.167 | UNKNOWN |
| ma / 1089 | 1087 | 2001 | 32.9% | 13.3% | 53.8% | 0.0% | 1729 | 0.172 | UNKNOWN |
| ma / 1089 | 1088 | 2001 | 33.0% | 15.1% | 51.9% | 0.0% | 1751 | 0.169 | UNKNOWN |
| ma / 1089 | 1089 | 2001 | 33.0% | 16.0% | 50.9% | 0.0% | 1724 | 0.183 | UNKNOWN |
| ma / 179 | 1 | 2000 | 0.0% | 0.0% | 0.0% | 100.0% | 1935 | 0.122 | 0.9512224864337541 |
| ma / 179 | 2 | 2000 | 33.5% | 0.0% | 66.5% | 0.0% | 1953 | 0.130 | 0.3932499051952977 |
| ma / 179 | 3 | 2000 | 32.3% | 0.1% | 67.7% | 0.0% | 1934 | 0.119 | 0.38732529197779053 |
| ma / 179 | 60 | 2000 | 34.9% | 0.0% | 65.2% | 0.0% | 1794 | 0.150 | 0.39537080774681155 |
| ma / 179 | 90 | 2000 | 36.7% | 0.0% | 63.3% | 0.0% | 1954 | 0.023 | 0.3973634651600753 |
| ma / 179 | 120 | 2000 | 37.6% | 0.0% | 62.4% | 0.0% | 1966 | 0.037 | 0.39656798038845936 |
| ma / 179 | 177 | 2000 | 38.0% | 0.0% | 62.0% | 0.0% | 1997 | 0.101 | 0.39956843981611784 |
| ma / 179 | 178 | 2000 | 37.0% | 0.0% | 63.0% | 0.0% | 1973 | 0.152 | 0.40114157387480115 |
| ma / 179 | 179 | 2000 | 37.6% | 1.1% | 61.3% | 0.0% | 1991 | 0.128 | 0.40046838407494145 |
| pulse / 3 | 1 | 256 | 0.0% | 0.0% | 0.0% | 100.0% | 256 | 0.000 | 0.0 |
| pulse / 3 | 2 | 256 | 89.1% | 0.0% | 10.9% | 0.0% | 256 | 0.066 | 0.000975609756097561 |
| pulse / 3 | 3 | 256 | 77.7% | 2.3% | 19.9% | 0.0% | 256 | 0.105 | 0.000975609756097561 |

High-dimensional region-bin counts can remain high even for local changes; they do not establish healthy robust-region coverage. Sparse snapshots/bounded references do not establish absence of premature collapse. Parameter entropy, nearest/median distances and concentration are reported per cycle. Training-anchor concentration is separately reported; true parent/ancestry concentration is UNKNOWN.

The earliest reusable snapshot of the older MA archive is cycle 166; unavailable earlier plans are not reconstructed or counted as empty cycles. Its bounded-reference near-duplicate fraction declines from 0.420 to 0.183 at cycle 1089, while the 179-cycle campaign is 0.122 initially and 0.128 at its final sampled cycle. These are descriptive snapshot trends, not proof against population collapse.

## Surrogate usefulness and uncertainty

Saved predicted means/stds precede candidate evaluation. Correlations below use only predictions joined to real observed outcomes, with n≥20; downstream correlations are conditional on natural promotion. Early/middle/late thirds are defined by each campaign's completed cycle count. Model held-back search-label diagnostics are reported separately and are not market OOS or same-pool worker outcomes. No large pooled history correlation conceals maturity differences.

| Strategy | Maturity | Stage | Valid cycle correlations | Median rho | Median top-decile gain over uniform random | Median top-decile precision |
|---|---|---|---:|---:|---:|---:|
| ma | early | initial_discovery | 4 | 0.13916445470170202 | 0.02292296304027089 | 0.12690409783308304 |
| ma | early | discovery | 3 | 0.14159297454670053 | -0.008681374128057029 | 0.21428571428571427 |
| ma | early | validation | 3 | 0.3543574624029262 | 0.056481351761273335 | 0.05263157894736842 |
| ma | early | final | 2 | -0.061993992691274674 | -0.005894218228184062 | 0.17142857142857143 |
| ma | middle | initial_discovery | 4 | 0.30837887825775867 | 0.13042999115525944 | 0.20252100840336135 |
| ma | middle | discovery | 4 | 0.37613234930917505 | 0.03899916740794124 | 0.0 |
| ma | middle | validation | 4 | 0.31886795534948575 | -0.0031348852280188716 | 0.0 |
| ma | middle | final | 2 | 0.03606528751984761 | -0.0055328282828282505 | 0.15 |
| ma | late | initial_discovery | 8 | 0.2537716208940498 | 0.19709429689220265 | 0.242742551566081 |
| ma | late | discovery | 8 | 0.518004263348278 | 0.030018926552124542 | 0.16666666666666666 |
| ma | late | validation | 8 | 0.15187522297068612 | 0.0037612020577952737 | 0.0625 |
| ma | late | final | 1 | -0.07983458683282534 | -0.11375456694605635 | 0.2 |
| pulse | early | initial_discovery | 0 | None | None | None |
| pulse | early | discovery | 0 | None | None | None |
| pulse | early | validation | 0 | None | None | None |
| pulse | early | final | 0 | None | None | None |
| pulse | middle | initial_discovery | 1 | 0.02056192419936477 | 0.08193717277486912 | 0.0 |
| pulse | middle | discovery | 1 | 0.02056192419936477 | 0.08193717277486912 | 0.0 |
| pulse | middle | validation | 1 | 0.24922161172161172 | 0.20521541950113387 | 0.14285714285714285 |
| pulse | middle | final | 0 | None | None | None |
| pulse | late | initial_discovery | 1 | 0.07955597820786317 | 0.1671332586786114 | 0.2631578947368421 |
| pulse | late | discovery | 1 | 0.07955597820786317 | 0.1671332586786114 | 0.2631578947368421 |
| pulse | late | validation | 1 | -0.07326167165269243 | 0.0011904761904761862 | 0.0 |
| pulse | late | final | 0 | None | None | None |

Per-cycle paired counts, top-decile recall and predicted-quantile calibration are in JSON. Top-selection gain uses the repository's tie-fair exact random expectation, so constant predictions receive zero fake credit. Prediction calibration describes selected-subset search ranks, not calibrated economic probabilities. Predeclared high-score/low-uncertainty, high-score/high-uncertainty, medium-score/high-uncertainty and recorded-random groups use 75th/25th predicted quantiles; their observed promotion, finalist and novelty summaries are in JSON. Selection bias prevents claiming that uncertainty causally improves knowledge from these records alone.

Positive initial-Discovery ranking does not demonstrate Final predictiveness: MA median conditional Final rho is -0.062 / +0.036 / -0.080 for early/middle/late, with only 2/2/1 eligible cycle correlations. Pulse Final correlations are withheld (too few paired observations). This is another reason not to promote the selected-subset Discovery gains into an optimizer improvement claim.

## Fixed-budget partial replay

The full original generated pool, rejected proposals and their outcomes were not retained. Exact original production replay is impossible. Comparisons therefore use the SAME finite-scored, canonically unique, observed initial-rung pool, budget floor(pool/4), SAME frozen rung window, and three deterministic selection seeds. Current policy is a **partial reconstruction of recorded source mix**, not exact production pool/model reconstruction. No unknown later outcome is invented. Mutation ablation is refused when generator origins are unknown or too few remaining candidates exist; no arm silently receives a smaller budget.

| Strategy | Partial policy | Replay seed | Comparable cycles | Median selected percentile | Median retained-known-finalist recall |
|---|---|---:|---:|---:|---:|
| ma | current_mix_partial | 101 | 16 | 0.2960401663386655 | 0.23431372549019608 |
| ma | current_mix_partial | 211 | 16 | 0.29857578840284843 | 0.2075268817204301 |
| ma | current_mix_partial | 307 | 16 | 0.30405167915445375 | 0.21764705882352942 |
| ma | random_only | 101 | 16 | 0.2817642211686595 | 0.21402425074353695 |
| ma | random_only | 211 | 16 | 0.3002885354094184 | 0.22202127659574467 |
| ma | random_only | 307 | 16 | 0.2835210966419017 | 0.24381720430107529 |
| ma | surrogate_only | 101 | 16 | 0.48054083753447385 | 0.49118279569892476 |
| ma | surrogate_only | 211 | 16 | 0.48054083753447385 | 0.47505376344086025 |
| ma | surrogate_only | 307 | 16 | 0.48225251439444483 | 0.49118279569892476 |
| ma | surrogate_plus_random | 101 | 16 | 0.3992404999036575 | 0.3916666666666667 |
| ma | surrogate_plus_random | 211 | 16 | 0.40172935534659326 | 0.32893617021276594 |
| ma | surrogate_plus_random | 307 | 16 | 0.39674918538729853 | 0.395 |
| ma | minus_mutation | 101 | 0 | None | None |
| ma | minus_mutation | 211 | 0 | None | None |
| ma | minus_mutation | 307 | 0 | None | None |
| ma | minus_diversity | 101 | 16 | 0.3270847549827061 | 0.2559101654846336 |
| ma | minus_diversity | 211 | 16 | 0.30963981506376936 | 0.2111111111111111 |
| ma | minus_diversity | 307 | 16 | 0.33265513733468977 | 0.27143304130162704 |
| ma | minus_uncertainty | 101 | 16 | 0.3173722098308948 | 0.30457446808510635 |
| ma | minus_uncertainty | 211 | 16 | 0.3105056379558533 | 0.2638888888888889 |
| ma | minus_uncertainty | 307 | 16 | 0.32157773611732965 | 0.3157020872865275 |
| ma | balanced_source_allocation | 101 | 16 | 0.30241595699775825 | 0.2170212765957447 |
| ma | balanced_source_allocation | 211 | 16 | 0.3014149844989892 | 0.22535460992907802 |
| ma | balanced_source_allocation | 307 | 16 | 0.29174483228598724 | 0.1588235294117647 |
| pulse | current_mix_partial | 101 | 2 | 0.5301047120418848 | 0.26785714285714285 |
| pulse | current_mix_partial | 211 | 2 | 0.5117383312910773 | 0.30952380952380953 |
| pulse | current_mix_partial | 307 | 2 | 0.4976328394786677 | 0.08333333333333333 |
| pulse | random_only | 101 | 2 | 0.4821209758271138 | 0.22619047619047616 |
| pulse | random_only | 211 | 2 | 0.518700568118525 | 0.26785714285714285 |
| pulse | random_only | 307 | 2 | 0.46677620585941854 | 0.30952380952380953 |
| pulse | surrogate_only | 101 | 2 | 0.5672969811741115 | 0.21428571428571427 |
| pulse | surrogate_only | 211 | 2 | 0.5672969811741115 | 0.21428571428571427 |
| pulse | surrogate_only | 307 | 2 | 0.5672969811741115 | 0.21428571428571427 |
| pulse | surrogate_plus_random | 101 | 2 | 0.5303135791467082 | 0.2857142857142857 |
| pulse | surrogate_plus_random | 211 | 2 | 0.5447254093795254 | 0.3392857142857143 |
| pulse | surrogate_plus_random | 307 | 2 | 0.5208588615350339 | 0.39880952380952384 |
| pulse | minus_mutation | 101 | 0 | None | None |
| pulse | minus_mutation | 211 | 0 | None | None |
| pulse | minus_mutation | 307 | 0 | None | None |
| pulse | minus_diversity | 101 | 2 | 0.5293806394118303 | 0.3392857142857143 |
| pulse | minus_diversity | 211 | 2 | 0.5033557981508299 | 0.22619047619047616 |
| pulse | minus_diversity | 307 | 2 | 0.5366909880806505 | 0.07142857142857142 |
| pulse | minus_uncertainty | 101 | 2 | 0.5423025509635736 | 0.35119047619047616 |
| pulse | minus_uncertainty | 211 | 2 | 0.43842597749805057 | 0.14285714285714285 |
| pulse | minus_uncertainty | 307 | 2 | 0.5214854628495043 | 0.19642857142857142 |
| pulse | balanced_source_allocation | 101 | 2 | 0.5798429319371727 | 0.2976190476190476 |
| pulse | balanced_source_allocation | 211 | 2 | 0.5367327615016153 | 0.3392857142857143 |
| pulse | balanced_source_allocation | 307 | 2 | 0.4976328394786677 | 0.26785714285714285 |

Discovery top-decile recall, Validation/Final/HOF known-positive overlap, best rank, proxy coverage and archived selected service time are included per arm in JSON. Naturally unpromoted candidates have UNKNOWN counterfactual later performance. Equal initial evaluations do not imply equal counterfactual full-funnel service time; none is claimed. Lower quarter-budget recall is not compared directly with the full production budget's 95% acceptance target. Three replay seeds are not three independent generation seeds. There is **no best production policy demonstrated**.

Finite-outcome filtering is retrospective. An online selector could not know which proposals will produce valid evidence before evaluating them. These outcome-conditioned replays test diagnostic ranking/allocation mechanics, not prospective fixed-budget superiority; no production Discovery budget was reduced.

## Importance, mutation, transfer, interactions and coverage

Retrospective importance reuses existing grouped/binned analytics on frozen initial-rung and stage observations. Mean/variance, sample support and adjacent-cycle/stage rank correlations are reported. Historical smoothed importance and guidance snapshots were overwritten, so their actual stability across cycles/seeds is UNKNOWN; only one campaign generation seed is present. These associations cannot distinguish causality, correlated parameters or sampling concentration.

Actual parent-child mutation improvement, guided-vs-opposite gain, mutation duplicate rate and parent ancestry concentration are **UNKNOWN** for archived campaigns. Controlled outcomes for opposite/neutral/random neighbors are absent. No parent is guessed from the training anchor. Synthetic mechanics cover monotonic guidance, local optimum, flat/noise outcomes and an interaction ridge using the existing declared coupling hook; they provide no real-data improvement evidence. No new interaction-aware, adaptive-allocation or uncertainty policy was added.

Inherited transfer retests have observed source contribution above. A retained inherited-versus-fresh cohort, mutated ancestry and exact overtaking time are not reconstructable from all historical plans; no transfer benefit or exploration loss is inferred causally.

Per-parameter available/raw/effective values, unseen profile values, entropy and bounded joint coverage of the four most important parameters are in JSON. Unseen is classified as unexplored within sampled snapshots, not structurally unreachable or consistently poor. Multiple raw values collapsing to an effective constant are descriptive canonical redundancy; no range is removed. Pairwise grid coverage is a coarse profile proxy, not enumeration of every legal joint configuration.

Prior Phase 9 local interactions are reused only as selection-window landscape evidence: strongest parameter pairs/residuals and exact-configuration region matches are in JSON. No future OOS outcome is read. These interactions cannot be attributed causally to surrogate error or mutation success without lineage/control observations. Membership in a previously measured mixed/broad/isolated region does not prove that the source first discovered it. First-discovery source attribution remains UNKNOWN.

## Compute, persistence, isolation and validation

Reused stage observations: **61394**, plus **20789** later-stage analytical rereads; rereads are not extra independent observations. New evaluations: **0**. New worker service seconds: **0**. Primary compatible raw audit wall time: **260.009s**; corrected fingerprinted partial replay wall time: **9.838s**. Provisional passes are retained separately; an earlier provisional audit spent 102.043s. Archived source service times are reused costs, not compute spent by this phase. Historical generation/fit/selection timing and memory were not saved and remain UNKNOWN. No expensive worker run was necessary for these conditional measurements.

Separate compact storage: `outputs/research/phase10_v6`, frozen manifest, gzip provenance CSV and analytical JSON. Manifest pins production/research code, source snapshots, canonical distance, replay seeds/budget, and reused raw analytical file hashes. Completed compatible raw geometry is reused instead of recomputed; mutation ablation with missing labels is explicitly rejected. Reverification executed zero evaluations and preserved all completed manifest/table/measurement sizes and mtimes; input and completion SHA256 hashes are checked. Resume does not rewrite original campaigns.

Production and Phase 9 frozen source hashes stayed unchanged. No production cache, proposal plan, promotion, HOF, best parameters or Temporal state was updated. `.pyw` research files retain the existing production fingerprint contract and have independent research fingerprints. Native strategy/accounting/scoring/default policy files were not edited. Existing user changes and Phase 9 work were preserved.

Full suite: **754/754**; final research tests **19/19**, including spawn multiprocessing provenance consistency. Existing optimizer/analytics/Temporal/resume/storage and all Phase 9 tests are included in `python tools/history/verify_phase10.pyw`. `git diff --check` passes. Synthetic useful/constant/misleading surrogate checks demonstrate that the benchmark can distinguish informative, useless and harmful rankings; mechanics are not production evidence.

## Findings and decision

P0: none proven in measured evidence. P1: no matched full-pool, multi-generation-seed optimizer improvement established. P2: low observed uncertainty finalist yield, generator rejection and missing full-pool/lineage telemetry merit measurement; causality and safe ablation remain unresolved. P3: deterministic taxonomy, reporting and resume support.

**Decision D: insufficient evidence. No Phase 10B improvement or Phase 10C production experiment is recommended now.** Current intelligence is not proved adequate or inadequate by selected-subset replay. Require separately frozen full raw proposal pools, pre-selection predictions, rejected attempts, actual parent links and pre-cycle guidance across ≥3 independent generation seeds, with equal worker budgets and complete matched later-stage outcomes. Only then test one change and require finalist/top-region recall ≥95%, no material coverage loss and cross-seed target-quality gain. Do not remove uncertainty/diversity/mutation based on these conditional results.

## Files and reproduction

Inspected: `optimize.py`, `optimizer_candidates.py`, `optimizer_learning.py`, `optimizer_selection.py`, `optimizer_blocks.py`, `directional_focus.py`, `surrogate_history.py`, `surrogate_diagnostics.py`, `surrogate_reporting.py`, `optimizer_policy.py`, strategy/profile materialization, transfer/evolve paths, completed candidate plans/results, provenance/diagnostics/HOF snapshots and Phase 9 region analytics.

Added: `tools/research/phase10_research/analysis.pyw`, `tools/history/research_phase10.pyw`, `tools/history/report_phase10.pyw`, `tools/history/verify_phase10.pyw`, `tests/test_phase10_research.pyw`, this report and `docs/history/phase_10_measurements.json`. No tracked production source was changed.

Reproduce: `python tools/history/research_phase10.pyw` (strict compatible resume, zero workers); `python tests/test_phase10_research.pyw`; `python tools/history/verify_phase10.pyw`; `python tools/history/report_phase10.pyw`. Source-level tables, per-cycle denominators, replay selections and uncertainty/coverage diagnostics remain in the frozen analytical store. Publisher identity separately pins its code and prior region inputs.
