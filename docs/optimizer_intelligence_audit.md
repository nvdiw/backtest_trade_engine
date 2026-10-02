> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [strategy authoring guide](STRATEGY_AUTHORING.md). Commands and defaults below reflect the work recorded here.

# Optimizer intelligence audit — baseline

Recorded before behavior changes. Scope: optimizer/research only. Existing user edits to
`ma_strategy_config.py` are excluded.

```mermaid
flowchart TD
 G[SmartCandidateGenerator: random, neighbors, mutation, crossover, transferred seeds]
 G --> C[Canonicalize via generator and StrategyAdapter; validate; seen-set]
 C --> S[Optional ExtraTrees pool selection: quality, uncertainty, novelty, random]
 S --> H[Optional expanding Discovery halving: objective score]
 H --> D[Discovery: objective and duration/directional gates]
 D --> V[Validation: cumulative stage ranks]
 V --> T[Stress: cumulative stage ranks]
 T --> W[Walk-forward: all folds required; median/mean/worst/dispersion]
 W --> F[Final: cumulative evidence promotion]
 F --> E[Combine stage percentiles and normalized score; ACCEPT/WATCH/REJECT]
 E --> O[Hall of Fame: canonical parameter signature; bounded retention]
 E --> L[Funnel labels; optional absolute profit evidence]
 L --> M[ExtraTrees, mutation direction/step, predictive importance]
 M --> G
 O --> R[Snapshots: plateau adjustment; staged-only random audit]
```

| Step | Input → output | Selection / rejection | Cost; used / ignored evidence |
|---|---|---|---|
| Generation | grid, baseline, elites, seed → proposals | adaptive source probabilities, strategy validity | O(proposals × parameters); mutation bundles used, no outcome for unseen points |
| Canonicalization | proposal → effective grid coordinates | inactive settings collapsed; seen-set rejects repeats | cheap; adapter hooks plus legacy MA-specific rules |
| Surrogate | proposals + bounded history → Discovery plan | held-cycle trust, acquisition, uncertainty, novelty, random | batch tree fit; no future market evidence; actual selection counts persisted |
| Halving | candidates → short-window survivors | finite objective score, top count | full execution per short rung; no later-stage evidence |
| Discovery | plan → raw rows + gated objectives | trades, configured DD, strategy research policy, directional gates | one backtest per candidate; raw observations preserved |
| Validation | cumulative rows → smaller plan | robust combination, finite robust score | one backtest per survivor; prior stages used; hard decision REJECT not explicitly filtered |
| Stress | cumulative rows → smaller plan | same cumulative combination | one backtest per survivor; no WF/final information |
| WF | survivors → fold aggregate | all folds need finite scores; .50 median + .25 mean + .25 worst − dispersion penalty | folds × survivors; failed fold invalidates aggregate |
| Final | cumulative rows → full-development results | combined-stage ranking | long backtest per survivor; overlaps earlier ranges, not independent validation |
| Combination | completed rows → evidence/rank/decision | weighted percentiles, weakest rank, dispersion, log normalized quality | cheap; relative ranks can punish acceptable economics; directional support can demote ACCEPT |
| Hall | finalists + old hall → bounded archive | rank decision before score; signature merge retains higher robust score | bounded sort; no mandatory temporal support |
| Learning | observed funnel → bounded labels | rank target by default; optional profit-evidence target | once per batch; absent later stages currently contribute zero rank (censored survival target, not measured failure) |
| Next cycle | hall/history/importance → proposals | per-cycle deterministic seed, frozen plans | no per-candidate tree training; directional mutation confidence currently correlation-only after eight samples |
| Legacy random audit | staged top candidates → shared window matrix | percentile consistency; positive *absolute* profit | top × windows; candle-count month approximation, 70% recent quota; no checkpoint/cache |

## Priorities and evidence

* **P0 — temporal acceptance missing:** `optimizer_selection._auto_candidate_decision`
  accepts complete fixed-funnel evidence without random windows. `optimize._run_random_window_audit`
  is staged-only and unconditionally writes its highest-ranked candidate.
* **P0 — invalid financial evidence:** `_objective_score` checks `abs(float(dd)) > limit`;
  NaN is unordered and passes. It does not independently reject non-finite reported return.
* **P0 — holdout semantics:** `_rolling_date_protocol` sets Auto development end to latest
  data, while separately naming an earlier research/holdout boundary. Repeated audit must
  use the minimum frozen research/holdout boundary. Historical Auto observations in those
  dates cannot retroactively be called untouched holdout evidence.
* **P1 — rejection before expensive promotion:** cumulative selection filters finite
  robust score, not the decision's hard safety rejection. Avoid carrying explicit REJECTs.
* **P1 — periodic audit persistence:** no per-pair random-audit checkpoint, compatible cache,
  calendar-duration guarantee, qualified-window ratio, or periodic Auto scheduling.
* **P1 — actual exploration floor:** surrogate random fill enforces bucket caps, then
  falls back to quality without caps. Configured random fraction is not a guaranteed
  actual floor when many candidates share a bucket.
* **P2 — mutation support:** eight correlated samples can receive 3× directional steps;
  correlation is predictive, never causal. Benchmark before changing production defaults.
* **P2 — plateau and finalist diversity:** existing plateau helper is quadratic and
  treats ordered category positions as distances. Keep analysis bounded and use categorical
  mismatch, not numeric adjacency, when extending it. Staged seeds deduplicate exact grid
  projections but do not enforce region coverage.
* **P2 — statistics:** nested Research already computes block bootstrap, PSR/DSR, PBO and
  plateau. Auto does not use these as universal gates. Search trial correlation and
  overlapping windows limit claims of independence; do not retrofit fictitious probabilities.

## Existing strengths and boundaries

`optimizer_learning` provides bounded history, tie-aware learning ranks, uncertainty trees,
importance floors and smoothed weights. `optimizer_candidates` supports coupled mutation
bundles and canonical hooks. `campaign_transfer` requires data/code fingerprints AND exact
configuration/feature compatibility for labels; incompatible history becomes proposals.
`optimize_resume` restores strategy/data/grid/settings; candidate plans and flushed CSVs
preserve interrupted work. `optimization_persistence` retains raw rows and evaluation
identities. `optimization_analytics` supplies offline Pareto fronts and clearly labels
marginal regions. `research_quality` is an explicit selection policy, independent of engine
accounting. `campaign_evolution` starts a separate experiment; `campaign_search_space` has
legacy MA-specific expansion logic. No accounting or signal refactor is justified.

No mathematically safe trade-count upper bound is exposed by the Strategy Contract.
Therefore candle-level early stopping is deferred; completed-result rejection is safe.
Regime classification, automatic parameter deletion, a new global scoring model, and
production target replacement are not justified by this audit alone.

Measured campaign costs, experiment results, changes and remaining limitations are in
the companion final report and machine-readable benchmark artifacts.
