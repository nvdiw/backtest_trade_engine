# Phase 9B.2 — clean baseline and independent OOS feasibility

Decision: **Phase 9C justified: INSUFFICIENT. Production behavior changed: NO.**

Both baseline failures were resolved on the test side. The clean baseline passed 723/723; final regression passed 735/735. Independent OOS evaluations were stopped before dispatch because no completed BTC candles exist after the credible region-selection cutoff. No earlier historical window is substituted for future evidence.

## Part A: contracts and resolutions

`test_focused_grid_loads_user_editable_values` failed with `KeyError: long_entry_score_threshold` because it expected side profiles to copy mother-profile ranges. Trace: `param_grids/*.json` → `parameter_profiles.read_profile/ProfileViews` → strategy adapter discovered profiles → strategy-owned search-space materialization/directional expansion → test. Each side profile is separately authoritative. A side-prefixed range can exist directly in the mother JSON without being duplicated in side JSON; inherited defaults/effective directions are materialized by strategy configuration. Canonical legal domains/defaults/validation remain in `strategy_config.py`; optimizer ranges remain in profile JSON. The corrected test checks each JSON independently and verifies shared threshold inheritance plus explicit directional override. This was test drift, not a production profile defect.

`test_native_ma_pulse_checkpoint_resume_and_promotion_exact` compared raw `float('inf')` with resumed `"inf"`. Trace: runtime result → `strategy_output.portable/dumps` → complete Auto CSV record → optional gzip → `result_from_row` JSON loader. Portable serialization intentionally represents +inf/-inf/nan as string tokens; strict JSON forbids nonfinite numeric payloads. Literal strings are preserved, so generic decoding would be ambiguous. Numeric consumers already parse/finite-check both forms equivalently. The test now compares canonical portable complete results, preserving actual native MA/Pulse resume, promotion and best-result assertions. Added complete checkpoint tests cover +inf, -inf, nan, None, finite floats and nested numpy in plain/gzip storage. Metadata JSON sanitation is a separate contract. No serializer/deserializer changes were necessary.

The two failures predated this phase. Neither research modules nor production execution caused them. No unexplained baseline failure remains.

## Coverage, cohort and independence

BTC: `data_candle\btc_15m_data_2018_to_2026.csv`; 303,308 candles, first open 2018-01-01 00:00, last open 2026-08-31 23:45, completed boundary **2026-09-01 00:00**. Credible Phase 9B.1 local-region evidence also ends **2026-09-01 00:00**. Its Final evidence already includes every available later candle. Data SHA256: `da0e7823496d089625ba9c159dd6ede659b7795024ba0b73976244970b66fa62`.

Frozen prospective cohort: **MA 22, Pulse 20**, 42 unique effective configurations. Reuses 42 compatible pre-OOS center/region label records; OOS evaluation reuse is **0**. Includes all credible research-valid centers rather than only winners; region groups are frozen: MA `{'BROAD_REGION': 2, 'ISOLATED_PEAK': 14, 'MIXED': 6}`, Pulse `{'BASELINE_NOT_VIABLE': 20}`. Candidate records retain source campaign/cycle/stages, effective parameters, immutable center/region/fragility metrics, selection reason/timestamp, full selection windows including warmup, cutoff and parent research identity. Cohort hash: `d3328f36aa798d9cf8145b6e16ba99e2e9d3b17618494c3a2a943b14659fa7de`.

Earlier April 15 Phase 8 snapshots have calendar room but are small integration cohorts from one seed, lack compatible pre-OOS local-region labels and do not verify full execution/config compatibility. A matching strategy module hash alone is insufficient. Index-based fixtures and uncertain snapshots are excluded. Later Phase 9 labels cannot be attached to April candidates as if known then. See machine-readable source inventory and exclusion reasons. No optimization campaign was launched.

Predeclared **prospective**, unavailable blocks:

| Block | Evaluation interval, half open | Days | Input/warmup start | Required total / active-side trades |
|---|---|---:|---|---|
| A | 2026-10-04 → 2027-01-04 | 92 | 2026-10-01 07:00 | 8 / 4 |
| B | 2027-02-01 → 2027-05-01 | 89 | 2027-01-29 07:00 | 8 / 4 |

Requirements reuse the actual duration policy: ceil(days × 2.5 / 30.4375), directional ceil(days × 1.25 / 30.4375). The saved fixed minimum 30 is preserved; duration-mode requirements apply here. Sample policy is unchanged. A 260-candle warmup is included in independence checks; blocks share no candle or warmup candle. These durations make sufficiency possible, not guaranteed. Regime return/volatility/volume descriptors are declared but unavailable without data. No candidate outcomes influenced dates or groups.

Available OOS blocks: **0**. Proposed candidate-block pairs: **84**. Actually evaluated unique pairs: **0**. MA sufficient independent pairs: **0**; Pulse: **0**. All 84 proposed pairs are currently `UNUSABLE_FOR_INDEPENDENT_TEST`; no `NONOVERLAPPING_HISTORICAL` proxy enters strict future analysis.

## Predictive results

| Comparison | MA rho / paired n | Pulse rho / paired n |
|---|---|---|
| Center score / center percentile → OOS rank | Not computed / 0 | Not computed / 0 |
| Region robustness / pass rate / median percentile → OOS rank | Not computed / 0 | Not computed / 0 |
| Fragility → OOS rank | Not computed / 0 | Not computed / 0 |
| Quality only / robustness only → OOS rank | Not computed / 0 | Not computed / 0 |
| Quality × robustness / geometric / harmonic → OOS rank | Not computed / 0 | Not computed / 0 |

All results are **DESCRIPTIVE feasibility findings**, with no significance claim or confidence interval for nonexistent pairs. Equal-weight product/geometric/harmonic comparisons are predeclared; no OOS weight tuning is permitted. Per-block correlations require at least 20 sufficient nonconstant pairs. Pooled analysis uses one median OOS percentile per unique configuration rather than inflating sample size by counting the same candidate repeatedly across blocks. Cross-block consistency is **NOT MEASURABLE**.

Isolated/mixed/broad OOS returns, positive fractions, drawdowns, hard-risk rates, sufficiency and median ranks are **NOT MEASURED**. Earlier MA broad-but-weak results are not independent outcomes. Pulse's prior 20 valid centers had zero profitable across both required selection windows; independent Pulse economic viability remains **UNKNOWN**, not a newly observed failure or success. No Pulse region-aware conclusion is supported.

## Isolation, compute, storage and verification

New evaluations **0**; requested **0**; OOS reused **0**; worker service seconds **0**; initial feasibility wall time **11.254s**. Service seconds per sufficient pair is undefined (zero denominator). Initial inventory attempts also launched no worker evaluations. Stopping at feasibility avoids thousands of incompatible observations.

Research v3 manifests are separate from campaigns. Frozen environment pins data, execution/repository/research code, cohort, blocks and policy; parent region identities carry prior strategy/profile/search-space evidence. Unexpected changes refuse reuse. Completed candidate-block records use immutable gzip JSON; only compact analytical fields are saved. Future evaluator support is tested with correctness fixtures; it has not been run on unavailable real OOS data.

Repeated real feasibility run executed **0** evaluations, reproduced the exact summary, and preserved bytes **and mtimes** of all six existing completed manifests/measurements. Immutable completed-pair reuse and incompatible identity rejection also pass focused tests.

2,462 archived production root source/result/state files were unchanged during Part B. Live campaigns are excluded from the frozen source set; an unrelated live MA run advanced externally during the first inventory check. It was neither stopped nor written to. No research feedback enters surrogate history, importance, mutation, promotion, HOF, best parameters or Temporal state.

Root execution hash remains `92ccbe766a67e167cd63520d600ddf1bd9013242919204630867b214c641525e`. The repository-wide campaign fingerprint includes tests, so authorized Part A test corrections changed it from `11afe5af5ab6ae27fb031fd183061549e73ce92e1947950dfe839e747e529941` to `12a8613b730651b9fa0dc1dd14121f00e62f906ba45564cd1c6eacd0a1c92e16`. This is disclosed; hashing safety was not weakened, old campaigns were not migrated, and the whole-repository hash stayed unchanged throughout Part B. Existing user edits in strategy config and MA JSON profiles were preserved.

Validation: clean baseline **723/723**; new tests **12/12**; focused optimizer/analytics/Temporal/resume/storage/research/contracts **199/199**; full suite **735/735** (298.933s). Full suite includes standard discovery plus all explicit Phase 9A/B/B.1/B.2 `.pyw` research tests. `git diff --check` passes. No retained known failures.

The temporary focused runner initially lacked the Windows multiprocessing entry-point guard; that runner was corrected and repeated successfully (199/199). Its diagnostic logs are retained. New deterministic research tests repeated successfully (12/12). No production code was altered to address the temporary runner error.

## Findings and decision

**P0:** none proven. **P1:** no adequately measured optimizer-quality effect. **P2:** strict independent evidence is unavailable; guarded frozen research prevents leakage and wasted work. **P3:** stale profile/checkpoint test expectations corrected and deterministic persistence contracts covered.

**Phase 9C: INSUFFICIENT.** No optimizer, strategy, accounting, scoring, ranking, policy, profile, threshold or transfer behavior changed. No new optimizer intelligence was introduced.

Needed next: actual completed BTC data for independent future windows, then at least 20 sufficient unique candidates across at least two independent blocks with frozen labels and compatible code/data. Evaluate center quality, local robustness and predeclared combinations per block; require material, consistent effects before proposing Phase 9C. If Pulse remains economically weak, retain diagnostics without forcing region predictiveness. Coverage changes require an explicit compatibility review/new data identity before evaluating; no historical-cache reinterpretation is allowed.

## Files

Inspected: profile JSONs, `parameter_profiles.py`, `strategy_adapter.py`, `strategy_config.py`, `ma_strategy_config.py`, `strategy_output.py`, optimizer complete-checkpoint/persistence loaders, `optimizer_policy.py`, `optimizer_temporal.py`, `optimizer_learning.py`, `surrogate_diagnostics.py`, `market_data_audit.py`, prior Phase 9 region manifests/observations, archived campaign states and BTC coverage.

Changed: `tests/test_runtime_settings.py`, `tests/test_runtime_hotpaths.py`, `tests/test_strategy_output.py`; added `tools/research/phase9b2_research/protocol.pyw`, `tools/history/research_phase9b2.pyw`, `tools/history/report_phase9b2.pyw`, `tests/test_phase9b2_research.pyw`, this report and `docs/history/phase_9b2_measurements.json`. Existing prior-phase untracked files are not B.2 changes.

Reproduce: `python tools/history/research_phase9b2.pyw` (frozen feasibility, no workers), `python tools/history/report_phase9b2.pyw` (publish validated evidence). Evidence directory: `outputs/phase9b2_v3`; validation logs: `outputs/phase9b2_*`.
