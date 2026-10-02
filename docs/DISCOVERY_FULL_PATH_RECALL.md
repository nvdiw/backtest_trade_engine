# Phase 6B: bounded full-path recall validation

The Phase 6A tool now has a `fullpath` command. Production optimizer files,
strategy/config/profile files, execution and accounting are unchanged.

## Frozen protocol

Before any evaluations, each experiment writes an immutable manifest containing
source/data hashes, exact arguments, criteria, policies and hard resource limits.
Criteria: finalist recall >= 95%, robust-region recall >= 95%, top-five robust
region miss rate <= 5%, and full-path worker-time saving >= 15%. Every measured
cycle must pass; good averages cannot conceal a failing cycle. Unknown/empty
robust denominators cannot pass. Both strategies and resume equivalence are
required before considering adoption. No stricter existing recall convention was
found. Timing remains machine-load sensitive.

Each strategy uses three native Auto cycles, seed 42 (generation seeds 42–44),
the current production strategy-owned defaults, and BTC 15m candles from
`data_candle/btc_15m_data_2018_to_2026.csv`. Fixed common boundaries are Stress
2025-06-01 through 2025-09-01, Validation 2025-09-01 through 2025-12-01,
Discovery 2025-12-01 through 2026-09-01, and Final 2025-09-01 through 2026-09-01.
Native expanding-rung boundaries use candle indices, not substituted calendar
fractions. Every policy receives the exact baseline-generated initial pools and
provenance, including local neighborhoods and reference candidates. Future
policy-dependent learning is outside this fixed-pool experiment's inference.

Final matched runs use MA `full`, 64 requested candidates per cycle, and Pulse
`quality`, 256 requested candidates per cycle. Pulse's strategy-owned defaults
already disable halving; omission/replacement are explicit no-ops there. They
must never invent a rung to manufacture savings. Pilot runs used 64 candidates
and MA `focused`; they exposed this topology difference and are reported
separately. Pilot outcomes do not train the policies or change recall thresholds.
This overlap is not independent out-of-sample validation.

```powershell
python tools/benchmark_discovery.py fullpath --strategy ma --profile full --timeframe 15m --data-file data_candle/btc_15m_data_2018_to_2026.csv --output-dir outputs/p6b_complete/ma --cycles 3 --count 64
python tools/benchmark_discovery.py fullpath --strategy pulse --profile quality --timeframe 15m --data-file data_candle/btc_15m_data_2018_to_2026.csv --output-dir outputs/p6b_complete/pulse --cycles 3 --count 256
```

Workers are one in every matched arm. The per-strategy hard limit is 4,000 new
evaluations and 3,600 worker seconds. A hard limit or interruption preserves native
checkpoints and stops rather than publishing an incomplete run as a success.

## The three policies

* **A, cap80:** Use the saved rung-one evidence to select 80% of the next
  Discovery admission budget. If native rungs are disabled, use the initial pool
  before full Discovery; unavailable quality/uncertainty stays unknown. Selection
  uses the Phase 6A mixed selector with at least 20% seeded random exploration,
  observed uncertainty and generic region novelty. Required reference candidates
  remain present. The cap never creates evaluations when the baseline budget is
  zero and never caps an already capped plan again on resume.
* **B1, omission:** Remove the second existing rung while preserving the first
  rung's original boundary. All subsequent promotions/rankings execute anew.
* **B2, cheaper replacement:** Evaluate the complementary middle third of the
  Discovery interval instead of the original recent two-thirds rung. Native
  scores, duration/sample rules and execution semantics remain unchanged.
* **C, adaptive:** Start at the full baseline budget. Trigger the same 80% rule
  only when the existing eight-dimensional region proxy has unique-region ratio
  below 10%. Use only initial-pool/rung-one information. Parameters never depend
  on finalists, and the maximum budget cannot exceed baseline.

Each arm is bounded to three cycles; no additional cycles are requested after a
failure. A non-triggering adaptive policy is ineffective; its scope is not expanded
after seeing outcomes. Absent-rung arms reuse the baseline as proven no-ops.
The seeded random selector reserve draws from the fixed input pool. It does not
guarantee newly generated global provenance: later baseline pools already contain
less than 20% fresh random candidates. This is reported separately and prevents
any claim that active adaptive selection's global-exploration floor was proven.

## Full-path outcomes and compute

The tool calls the current `optimize.main` orchestrator and its native stage
executor. Validation, Stress, walk-forward and Final promotions/ranks are genuinely
recomputed. Exact whole-stage reuse requires identical ordered candidates,
canonical execution configuration, bounds, warmup, scoring/sample configuration,
and frozen fingerprints. Completed native CSV cohorts are restored through the
native CSV checkpoint reader; partial cohorts are never shared.
Finalist recombination includes the native saved walk-forward aggregate and the
native direction-focus tie treatment. Earlier diagnostic runs that omitted these
are excluded from recall conclusions; their physical compute is still charged.

Every matched cycle's actual finalists are resolved with the native periodic audit
at its unchanged default cycle-25 boundary: 12 shared seeded 3–9-month windows
inside the eligible recent 36-month horizon. Native candidate eligibility remains
intact. A finalist already rejected by upstream rules is known ineligible for this
audit; it is not falsely given a temporal REJECT label. Eligible candidates with
missing/incomplete windows remain unknown. First-matrix ACCEPT/WATCH/REJECT labels
are native labels, not an invented robustness test or independent probabilities.

Logical evaluation counts and worker seconds include all required downstream and
temporal-resolution work for each arm, even when its exact observations are shared.
Physical new evaluations/service seconds and wall time are also reported. Temporal
resolution is not an uncharged oracle. Pilot compute is reported separately from
final-arm costs. Latent outcomes for candidates never admitted by either full
pipeline remain unmeasured and are not called failures.

## Region and decision definitions

Exact recall compares canonical full-configuration signatures. Robust-region
recall compares native temporal-accepted eligible finalists using the existing
`optimizer_temporal.parameter_distance`: maximum normalized domain ordinal
distance across every variable dimension; categorical mismatch is one. A neighbor
must be strictly within 0.125. Baseline anchors are greedily ordered by native
robust rank, with no transitive chaining. The best five anchors define top-region
miss rate. Only an accepted experimental neighbor can recover an accepted region.
This is sampled neighborhood coverage, not proof of the entire continuous basin.

Any observed threshold failure yields REJECT. Nonempty fully observed passing
criteria are required for ADOPT. Promising savings with incomplete robust evidence
yield KEEP_EXPERIMENTAL. The final decision also requires both strategies and
determinism; the tool does not change production defaults automatically.

Native interruption/resume tests compare stage identities, financial/score
outcomes, finalist identities and robust labels, excluding timing. Fingerprint or
criteria mismatches fail before execution. The final measurements accompany this
guide in `discovery_fullpath_measurements.json`.

## Evidence limits and verification

The completed matched baselines produced no temporal ACCEPT: MA had seven WATCH
labels across cycles two/three; Pulse had no temporally eligible finalists. The
eligible matrices were evaluated completely. Accepted-region recall consequently
has an empty denominator and remains unknown; it must not be reported as 100%.
Unadmitted regions remain unmeasured. These bounded runs cannot close that part of
Phase 6B's uncertainty, and cannot justify any production adoption.

Real first-cycle MA and Pulse probes interrupted after two fresh evaluations and
resumed with identical stage/candidate signatures, financial/score outcomes,
finalists and temporal labels. Timing fields were excluded. The focused 216 tests
and full 664-test suite passed, including deterministic strategy parity tests.
Completed Pulse campaign re-entry separately hit its existing stale walk-forward
evidence guard; no validation bypass or production resume change was introduced.
Additional active-cap probes passed for both strategies. A two-cycle MA probe
interrupted inside its temporal matrix and recovered the same nonempty WATCH
labels; active MA cap also recovered its temporal REJECT label. These probes add
98 evaluations/41.52 worker seconds, explicitly included in measurement overhead.

An MA diagnostic interrupted on a transient Windows atomic-file replacement
lock. Its one already executed, not yet checkpointed observation remains charged
and was re-evaluated after recovery. Native code fingerprints include ignored
diagnostic Python files: a changed collector correctly prevented resume. Restoring
its exact checkpoint version restored the original hash before pending arms
continued. Optimizer/strategy/scoring source and the frozen experiment manifest
remained unchanged. Earlier failed/aborted runs and resume-probe compute are kept
separate from matched logical arm costs rather than concealed.

## Decision on these bounded runs

All four arms are **REJECT** under the frozen per-cycle criteria. Aggregate
MA/Pulse finalist recall for cap80 is 46.7%/79.3%, with worker savings
13.6%/24.2%. Omission preserves exact finalists but MA saves 13.6% overall
(individual cycles 25.0%, 8.4%, 6.5%); Pulse has no second rung and saves zero.
Replacement yields 86.7% MA finalist recall and 8.4% worker savings; it is another
Pulse no-op. Adaptive never triggers and saves zero. No production default changes.
These are bounded-run decisions, not universal claims about larger budgets.
The next recall experiment needs naturally nonempty temporal-accepted MA/Pulse
baselines and a verified exploration floor before any adoption discussion.
