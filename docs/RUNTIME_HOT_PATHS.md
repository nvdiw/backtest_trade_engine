# Phase 7C: exact runtime parity

The only production change is `Indicator.get_ATR_MA`. Each window still uses
Python's ordered `sum`, the same division, and six-decimal rounding. No prefix
sums, rolling accumulators, indicator approximations, or financial changes were
introduced.

Complete windows use slices instead of indexed append loops. The last `None`
index determines whether a window needs filtering. Non-sliceable sequences retain
indexed access. Only homogeneous native `numpy.float64` inputs use a batch of
NumPy's elementwise rounding operation. Python floats, float32, and mixed inputs
retain scalar `round`. Output remains a list with identical scalar types and
warmup `None` values. Intermediate arrays are evaluation-local and proportional
to the existing window length; there is no persistent cache added.

Exact tests compare IEEE-754 bytes and scalar types, including signed zero, NaN
payloads, cancellation, mixed scalar types, raw random float64 bit patterns,
non-sliceable inputs, and the complete 303,308-row BTC dataset. Existing frozen MA
and Pulse tests retain their trades, prices, quantities, fees, funding,
liquidations, balances, drawdown, annotations, and result payloads.

Preparation ownership was audited:

| Work | Dependency | Existing reuse | Decision |
| --- | --- | --- | --- |
| OHLCV and normalized clock | Dataset/timeframe/window | Worker-local four-window cache | Retain |
| Funding timestamp lookup | Market window | Existing prepared clock | Retain |
| MA indicator arrays | Window/history prefix/indicator periods | 64 entries per indicator kind | Retain |
| Pulse features | Window/timeframe/signal and quality parameters | Eight entries, two for multiframe | Retain |
| Signal/account/context state | Candidate and current bar | Evaluation-owned | Do not share |

No new immutable-preparation cache was justified. Config construction, window
slicing, and IPC were below the dominant cold ATR and runner costs. The runner
already skips empty protection/opening work; it performs one regular mark per
bar. Marks caused by fills/protective settlement observe changed state and cannot
be reused as unchanged marks.

A benchmark-only prototype bound runner callbacks after `on_start`. It produced
no meaningful MA improvement and would freeze subsequent callback replacement.
It was rejected; the production runner and accounting code are unchanged.

Matched workloads use the existing Phase 6B seed-42 initial pools: MA/full and
Pulse/quality, BTC 15m, 2025-12-01 inclusive to 2026-09-01 exclusive. The first 32
candidates retain their original ordering; warmup is the maximum across the
entire pool. Each evaluation processes 26,304 candles. Risk termination is off.
Market loading is measured separately. Cold-feature and repeated warm-feature
passes are reported separately; no warm-cache gain is attributed to ATR when no
ATR preparation occurs.

The paired study uses baseline/optimized/optimized/baseline/baseline/optimized
order, with identical resident market state and explicitly cleared feature
caches. Separate fresh-process profiles and two-worker spawned optimizer tasks
cross-check the results. cProfile times include profiling overhead and use its
elapsed timer; unprofiled worker service time, process CPU time, and wall time
provide throughput measurements. Parent wall time is not worker-seconds.

Reproduce using the existing benchmark tool and saved initial pools:

```text
python tools/benchmark_runtime.py --paired-throughput --count 32 --output outputs/phase7c/paired.json
python tools/benchmark_runtime.py --throughput --reference-atr --output outputs/phase7c/before.json
python tools/benchmark_runtime.py --throughput --output outputs/phase7c/after.json
python tools/benchmark_runtime.py --worker-throughput --reference-atr --output outputs/phase7c/workers_before.json
python tools/benchmark_runtime.py --worker-throughput --output outputs/phase7c/workers_after.json
```

The reference implementation is benchmark-only. It is never imported by the
optimizer's production path. All current policies, schemas, seeds, profile
domains, code-fingerprint checks, resume rules, and early-termination defaults
are unchanged.

Results and validation are recorded in `runtime_hot_path_measurements.json`.

| Matched workload | Baseline | Optimized | Reduction |
| --- | ---: | ---: | ---: |
| MA, cold-feature pass, 32 evaluations, median worker seconds | 20.948 | 15.299 | 26.97% |
| MA, one cold + one warm pass, 64 evaluations, median worker seconds | 29.465 | 24.309 | 17.50% |
| MA, two workers, 64 evaluations, median worker seconds | 34.526 | 26.896 | 22.10% |
| MA, two workers, wall seconds including startup | 19.242 | 15.290 | 20.54% |

The 17.50% aggregate is the median of each complete cold-plus-warm workload,
not the sum of separately selected stage medians. Warm MA and Pulse control
measurements overlap across repeats; no speedup is claimed for either. Cold
preparation benefits do not imply a 17.50% reduction in every long, already
cached campaign.

ATR_MA microbenchmarks on 26,304 real BTC ATR values use twelve alternating
runs per implementation. Median speedups for periods 7/21/35 are
5.476x/3.232x/3.616x. The eight-candidate cold profile makes 13 ATR_MA calls:
cumulative time decreases from 4.144s to 0.944s. Preparation falls from 8.655s
to 5.240s, while runner time remains approximately 2.8s. These are overlapping
profile totals, not additive worker timings.

Transient traced ATR_MA allocation peak increases from 0.852 MB to 1.912 MB;
retained output memory remains 0.851 MB. Fresh variant driver peaks are
249.56/249.72 MB after MA and 264.27/264.72 MB after Pulse (baseline/optimized).
The latter includes preceding MA preparation. Isolated two-worker peaks are:

| Strategy | Peak per worker, before/after | Combined two-worker peaks, before/after |
| --- | ---: | ---: |
| MA | 230.67 / 234.53 MB | 457.47 / 460.52 MB |
| Pulse | 151.51 / 151.54 MB | 302.75 / 302.85 MB |

Native result/account/signature hashes agree for all 32 candidates per strategy
and both passes. Spawned runs also agree on scores, promoted candidate identities,
and results across both repeats and serial cross-checks. New native MA/Pulse tests
interrupt after two real evaluations, discard preparation caches, and resume;
only the remaining evaluation executes, with identical metrics, scores, and
promotion decisions. Existing HOF/best-params, temporal, fingerprint, and resume
tests remain green. No new selection, ranking, HOF, or temporal logic is added.

Validation: 228 focused tests and 688 full-suite tests pass. `git diff --check`
and a separate whitespace check for untracked phase files pass. Frozen MA/Pulse
oracles and financial tests remain exact. Production policies and early-risk
defaults are unchanged. No runner, execution, accounting, strategy, config, or
optimizer production file was edited in this phase.

Phase 7 performance work can close for this scope. Further work should use
independent held-out workloads and explicitly warm-cache throughput. Remaining
MA cold costs include ATR/EMA/RSI preparation; Pulse still spends most time in
phased orchestration, decisions, and necessary account marks. Bigger changes
require separate parity evidence, rather than financial rewrites or new caches.
