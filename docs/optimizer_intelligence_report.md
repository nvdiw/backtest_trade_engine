> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [strategy authoring guide](STRATEGY_AUTHORING.md). Commands and defaults below reflect the work recorded here.

# Optimizer intelligence: audit and verified upgrade

The implementation adds a mandatory periodic temporal gate to Auto acceptance,
preserves raw backtest observations, and retains the existing search architecture.
This is evidence for research selection, not a claim of trading profitability.

## 1. Current optimizer system design

The pre-change flow and step-by-step input/output/ranking/cost map were recorded
before changing behavior in [optimizer_intelligence_audit.md](optimizer_intelligence_audit.md).
Smart generation, ExtraTrees, mutation, parameter importance, staged search,
Research statistics, transfer, resume and accounting were retained.

## 2. Candidate lifecycle

Auto now follows generation → canonicalization → optional halving → Discovery →
Validation → Stress → optional internal WF → Final → accumulated evidence →
periodic temporal audit → ACCEPT/WATCH/REJECT. Before sufficient temporal evidence,
an otherwise acceptable candidate remains WATCH. REJECT does not permanently ban
the surrounding parameter region. Small legacy funnels without WF still cannot
satisfy the strongest existing full-funnel acceptance rule.

## 3. Existing strengths

Stage-relative learning, held-cycle surrogate trust diagnostics, uncertainty and
novelty sources, diversity buckets, mutation bundles, importance floors, immutable
candidate plans, flushed result CSVs, frozen dates and fingerprint-qualified transfer
already address important search risks. WF already invalidates candidates with a
failed fold. The new implementation extends these components.

## 4. Weaknesses found

| Priority | Location | Consequence / disposition |
|---|---|---|
| P0 | `_auto_candidate_decision` | Fixed-window success could become ACCEPT without temporal support; gated for new and migrated Auto records |
| P0 | `_objective_score` | NaN drawdown/financial observations could survive comparisons; finite checks added without rewriting observations |
| P0 | rolling date protocol | Auto can consume dates described separately as holdout; new temporal windows strictly exclude the frozen research/holdout boundary, but historical leakage cannot be undone |
| P0 | legacy random-audit publication | Relative winner could be labelled final despite weak absolute evidence; legacy output explicitly labelled research, modern staged campaigns use the periodic path |
| P1 | surrogate bucket fallback | Actual random allocation could fall to zero; measured fix enabled for new campaigns, legacy feature settings preserved |
| P1 | random-audit execution | No resumable per-pair evidence reuse; uses existing stage CSV executor and fingerprint-scoped cache now |
| P1 | acceptance/report paths | Added temporal status and evidence to hall, catalog, summaries and root/staged manifests |
| P2 | mutation guidance | Eight samples and correlation can drive large directional steps; benchmark gives mixed gains, so defaults retained |
| P2 | plateau helper | Category ordering created artificial distance; changed to categorical mismatch, with permutation-invariance test |
| P2 | general evaluation reuse | Historical campaign has repeated parameter/range rows; broad cross-campaign cache remains deferred because compatibility cannot be proven from all old records |

## 5. Promotion rules

Halving still ranks finite gated objectives within the same observed short window.
Discovery→Validation→Stress→WF→Final uses cumulative completed-stage evidence, not
future results. Internal WF uses .50 median + .25 mean + .25 worst minus its
configured dispersion penalty, and every fold must qualify. No speculative global
score replacement was made. A finite cumulative score may still correspond to a
WATCH/REJECT triage record; redesigning percentile-based intermediate rejection is
deferred rather than treating a low relative rank as an immutable economic failure.

## 6. Learning system

ExtraTrees continues learning the existing rank or optional profit-evidence target.
Missing later-stage rank contributions are a censored funnel-survival heuristic,
not measured later-stage losses. Mutation/importance remain predictive associations,
not causal effects. Compatible transfer still requires fingerprints and matching
experiment settings; incompatible sources provide proposals only. Temporal results
are persisted and affect selection, but do not yet change surrogate labels. The
benchmark is insufficient to justify replacing the production target.

## 7. Measured compute budget

Read-only scan: `outputs/optimize/ma_focused_new`, 19 completed cycles plus partial
cycle 20, 84,288 recorded evaluations. Full measurement and source outcomes are in
[optimizer_campaign_measurements.json](measurements/optimizer_campaign_measurements.json).

| Stage | Evaluations | Summed worker seconds | Share |
|---|---:|---:|---:|
| Discovery rung 1 | 40,020 | 14,476.35 | 35.11% |
| Discovery rung 2 | 10,020 | 8,164.48 | 19.80% |
| Discovery | 9,548 | 11,852.26 | 28.74% |
| Validation | 9,500 | 1,905.91 | 4.62% |
| Stress | 4,750 | 598.30 | 1.45% |
| WF, three folds combined | 8,550 | 735.18 | 1.78% |
| Final | 1,900 | 3,503.85 | 8.50% |

All scanned rows had finite stored eligibility scores. This does not establish
profitability or current-policy qualification. Worker elapsed times overlap under
multiprocessing; these are neither campaign wall time nor CPU time. New
`compute_budget.json` reports observed per-stage wall time, evaluations, eligible /
rejected counts, promotion counts where observable, and service cost per promotion.
CPU time remains explicitly unavailable. Timing of already-completed historical
stages cannot be reconstructed exactly from CSVs.

## 8. Diversity and source yield

Historical selected-source totals: quality 5,427; uncertainty 2,497; novelty 2,497;
random 2,080; directional focus 25,499; reference 19. The measurement artifact retains
per-cycle configured/actual mix and available per-stage source outcomes. New
`candidate_generation.json` records raw proposal attempts, canonical unique count,
seen/invalid exclusions, canonicalized proposals, generator sources, selected focused /
transferred counts and domain-bin coverage. Domain-bin counts are coverage proxies,
not proof of distinct robust regions. Source outcomes reuse `selection_outcomes`.

## 9. Duplicate and canonicalization audit

The scan found 173 repeated stored stage/range/parameter identities. This is not
proof that every repeat had compatible code/execution settings. Generation continues
using StrategyAdapter canonicalization and the canonical seen-set. The temporal
cache keys canonical **full** parameters, date bounds, code/data fingerprints,
strategy/timeframe, execution/sample assumptions and fixed warmup. Same pair is
counted once; changed warmup or fingerprints cannot silently reuse it.

## 10. Parameter stability

Reused existing plateau/domain helpers. Numeric distances use configured grid
coordinates; categorical mismatch is unordered. Tests distinguish a broad plateau
from an isolated peak and prove category ordering cannot change the result. Temporal
Top-N performs a bounded greedy region pass, then fills remaining slots by evidence.
It does not cluster an unbounded history or freeze low-confidence dimensions.

## 11. Overfitting protection

Nested Research still provides bootstrap, PSR/DSR, PBO, OOS folds and plateau
diagnostics. These were not copied into another scoring subsystem. Auto stages and
random windows overlap, are repeatedly selected on, and do not supply independent
validation probabilities. Existing DSR/PBO trial populations do not comprehensively
represent every adaptive search decision. Sealed holdout discipline remains required.

## 12. Implemented changes

Periodic scheduling; calendar-month sampling; shared recent-window matrix; frozen
holdout exclusion; canonical diverse finalist selection; explicit temporal policy;
positive versus qualified windows; safe resume and evidence reuse; accumulated raw
observations; ACCEPT/WATCH/REJECT integration; CandidateEvidence projection; compute /
generation telemetry; non-finite rejection; exploration floor; categorical plateau
correction; deterministic synthetic benchmarks and targeted regression tests.

## 13. Deliberately not implemented

No accounting, execution, signal, strategy-parameter or profile changes. No new
surrogate, PBO, Pareto or mutation subsystem. No unproven candle-level early stop:
the strategy contract supplies no safe bound on future trades or recoverable return.
No automatic parameter removal, causal importance claim, exhaustive pair interactions,
new regime classifier, or guessed learning-target replacement. Mutation step changes
and a general historical evaluation cache need stronger evidence.

## 14. Budget-matched experiments

Seeds 11, 29, 47; 128 unique candidate evaluations per arm. Each synthetic candidate
receives one fixed-window and 12 temporal observations: 1,664 synthetic backtests per
arm/seed. Results in [optimizer_intelligence_benchmark.json](measurements/optimizer_intelligence_benchmark.json).

| Method | Qualified, seed 11 / 29 / 47 | Mean |
|---|---|---:|
| Random | 31 / 24 / 29 | 28.00 |
| Current smart generator | 57 / 58 / 57 | 57.33 |
| Single-stage surrogate | 59 / 57 / 57 | 57.67 |
| Two-stage surrogate option | 59 / 57 / 57 | 57.67 |
| Smart + mutation guidance | 52 / 60 / 58 | 56.67 |

The two-stage option falls back when classifier support is insufficient; equal
results are not evidence of a distinct model benefit. Mutation guidance is mixed.
The actual production before/after exploration setting is also compared with identical
seeds and 12 evaluations: old random count 0, new 10; qualified 12 in both; finer
within-bucket coverage 3 versus 7/8/7. This justifies preserving exploration, not a
claim of better market returns. Broader search policy defaults are unchanged.

## 15. Intelligence benchmark

All methods found the known broad temporal region. First qualified candidate occurred
at evaluation 3, 6 or 5 by seed (shared initial exploration). All arms had a 100%
effective-unique ratio. Full report includes coverage, finalist regions, qualified
yield per 1,000 synthetic backtests, normalized best evidence and elapsed time.
The test is deliberately small and deterministic. It does not replace market-data
experiments or establish optimal temporal thresholds.

## 16. Test results

Final full suite: **578 tests passed in 176.896 seconds**, recorded in
`optimizer_intelligence_full_suite_final.log`. The 22 temporal tests cover scheduling,
shared matrices, calendar bounds, holdout exclusion, cache compatibility, interruption,
missing evidence, no fabricated ACCEPT, diversity, plateau, failed folds and controls.
Existing tests are retained, including legacy search-fallback compatibility.

## 17. Performance impact

Default temporal ceiling is 20 × 12 = 240 evaluations every 25 cycles, equivalent
to 9.6 additional evaluations per cycle when the matrix is full. Actual counts can
be lower with fewer eligible finalists or reused pairs. This is a count estimate,
not a wall-time estimate: windows are 3–9 calendar months. No new multiprocessing
architecture or pandas operations were introduced in candidate hot loops. Hashing
occurs at run startup, not per candidate; missing fingerprints block acceptance.

## 18. Cross-strategy compatibility

New temporal and evidence code uses StrategyAdapter and existing execution/policy
paths; no new MA/Pulse branches. Existing directional gate and search-space helpers
contain legacy strategy-specific logic, documented in the audit. MA, Pulse and Example
integration remain part of the full verification suite.

## 19. Files changed

`optimize.py`, `optimizer_candidates.py`, `optimizer_cli.py`, `optimizer_evidence.py`,
`optimizer_selection.py`, `optimizer_experiments.py`, `research_statistics.py`; new
`optimizer_temporal.py`, `tests/test_optimizer_temporal.py`, two audit/benchmark tools,
and these documentation/measurement artifacts. The pre-existing user change to
`ma_strategy_config.py` is preserved and excluded from this work.

## 20. Remaining technical debt

Historical holdout contamination cannot be repaired by a new gate. Temporal thresholds
need real-market sensitivity analysis. Wide histories can grow the persisted temporal
pair index; retention/compaction should preserve evidence IDs. Worker CPU accounting,
complete source attribution for focused generators, eventual-reject cost attribution,
causal interaction studies, and temporal learning-target experiments remain separate
work. Exact reuse across independent transferred campaigns is conservative: proposals
are retested rather than importing unverified temporal acceptance.

## 21. Recommended next research step

Run the existing campaign comparison tooling on a genuinely untouched future research
segment across multiple market datasets, seeds and identical total evaluation budgets.
Compare qualified yield and temporal evidence, including several threshold choices,
while reserving a separate sealed holdout. Do not tune the gate on that holdout.

## 22. Whitespace verification

`git diff --check` passed with exit code 0 and no whitespace errors. Windows
line-ending notices do not constitute whitespace errors.

## 23. Periodic temporal design

Default cycles 25/50/75…; the checkpoint's completed-cycle sequence governs scheduling.
Staged phases pass a global cycle offset and accumulated archive to the same auditor,
so ten-cycle phase boundaries do not reset the 25-cycle schedule. The old block audit
is skipped for modern temporal-required records. Completed audit reports are reused;
partial matrices resume through existing CSV checkpoints.

## 24. Random window policy

Uniform discrete feasible durations 3–9 calendar months; uniformly sampled whole-day
start offsets within the eligible pool. Month shifts preserve valid calendar days.
Duplicate bounds are excluded. Pairwise Jaccard overlap above .9 is rejected with a
bounded attempt budget. An undersized matrix is reported and cannot confer ACCEPT.
All candidates receive the same saved matrix. Seed derives from campaign seed, global
cycle number and protocol version.

## 25. Recent-history policy

Sample only the latest 36 calendar months ending at the minimum of available data end,
frozen research end and sealed holdout start. An older Final range cannot override an
explicitly newer eligible research boundary; Final end is the fallback when no such
boundary was saved. Clip the beginning to available
history and report that limitation; never fall back to older years. The legacy 70%
recent quota remains available only for legacy staged callers, not this new protocol.

## 26. Holdout leakage protection

Window end is exclusive and cannot exceed the frozen research/holdout boundary. Saved
plans are rechecked before execution. Data/code changes invalidate compatibility; an
established campaign with changed fingerprints fails and directs the user to a new
evolution experiment. Tests simulate resume, data extension and transferred frozen
boundaries. This protects random windows, not already-leaked fixed-window history.

## 27. Scheduling tests

Cycle 24 performs no temporal execution; cycle 25 executes; rerunning completed 25
executes nothing; cycle 50 creates a different deterministic matrix. Interrupted
window execution resumes without repeating flushed pairs. Saved nondefault policy
is restored on resume.

## 28. Top-20 selection

Require finite combined evidence, a measured non-rejected Final result, valid canonical
full parameters and no duplicate effective configuration. Rank with existing evidence,
then select representatives at least .125 apart in maximum normalized domain coordinate
distance, filling spare slots afterward. Categories use mismatch distance 0/1. This is
a transparent bounded diversity heuristic, not an inferred causal region model.

## 29. Acceptance policy

Default: 12 complete observations, at least .70 positive and .70 qualified windows,
minimum 30 closed trades per window (plus existing duration/activity requirements),
drawdown at most 40%, and zero liquidations. Existing strategy research gates also apply.
All settings are exposed as `--temporal-audit-*` flags. Risk violations reject; mixed /
incomplete matrices watch; repeated very weak accumulated evidence rejects. Full Auto
ACCEPT additionally requires the existing normal-funnel acceptance criteria. The latest
matrix must pass too, so accumulated old success cannot hide recent deterioration.

## 30. Temporal compute reporting

Every audit reports executed/reused pairs and wall time; campaign compute reports
include temporal totals and percentage of measured stage+audit wall time. Raw per-window
CSV results and the saved matrix remain available. CPU time is not fabricated. Simulated
tests measure orchestration correctness, not real-market temporal runtime.

## 31. Cache and evidence reuse

Cache namespace binds actual data/code fingerprints, the strategy module's own source
fingerprint (including modules outside the repository), and execution/sample policy.
Full canonical parameters, exact date bounds and fixed warmup identify pairs. Search
grid/budget changes alone do not redefine an otherwise identical full-parameter
observation. Audits retain a deduplicated pair index and candidate summaries. A historical
worker failure remains reported as missing evidence; sufficient complete fresh evidence
can establish acceptance later instead of poisoning the candidate forever. Missing
fingerprints prevent execution/acceptance. Repeated completed audits do not add evidence.

## 32. Before/after date dependency

The synthetic fixed-window spike returns +450% on its constructed Final range, but
only 6/12 temporal windows are positive; it remains WATCH. The moderate control passes
temporal policy. Both are observed under the same synthetic evaluation budget. This
demonstrates the gate behavior, not a natural financial performance result.

## 33. Temporal positive control

Broad region: accepted by the temporal policy and found by all arms/seeds. Narrow
date-specific spike: not accepted. Negative control: no accepted winner. The test also
checks that high mean WF performance cannot hide one failed fold.

## 34. Naturally rejected Final winner

No natural real-market Final-winner rejection is claimed. The supplied campaign has
not been run through a new 240-backtest temporal matrix merely to manufacture an
example. The date-specific rejection case above is explicitly synthetic.

### Reproduction

```powershell
python tools/benchmark_optimizer_intelligence.py --output-dir outputs/optimizer_intelligence_benchmark/new_run
python tools/audit_optimizer_campaign.py outputs/optimize/ma_focused_new --output outputs/optimizer_campaign_measurements.json
python -m unittest tests.test_optimizer_temporal -v
python -m unittest discover -s tests -t . -q
git diff --check
```

Existing Auto commands use the new policy by default. For example, append
`--temporal-audit-cycle-interval 25 --temporal-audit-top 20 --temporal-audit-windows 12`
to make the default budget explicit. Saved campaign policy remains authoritative on resume.
