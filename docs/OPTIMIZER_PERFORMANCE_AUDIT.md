> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [strategy authoring guide](STRATEGY_AUTHORING.md). Commands and defaults below reflect the work recorded here.

# Optimizer performance regression investigation

## Finding

The financial audit's MA candle-equity correction introduced repeated funding
accrual into the hot loop. Funding already used `pandas.to_datetime(..., utc=True)`
twice per calculation. Applying that general array/format-inference parser to
every open-position mark made it the dominant cost. This is a demonstrated
regression from the accounting change, not a guess based on file modification
times. No accounting correction was rolled back.

The production fix only changes scalar timestamp construction inside
`TradeEngine._funding_cost`: use `pd.Timestamp`, then explicitly normalize to UTC.
Nanosecond precision, naive-as-UTC interpretation, offsets, elapsed-time arithmetic,
funding intervals, invalid-date handling and the zero-cost shortcut are preserved.
No new cache, mutable shared candidate state, altered fees, changed signals,
changed protective ordering, or changed worker count was introduced.

## Actual overnight run

User command:

```
python .\optimize.py ma --auto --seed-campaign .\outputs\ma\optimize\2026_09_16_no_monthly\ --output-dir outputs\ma\optimize\2026_09_24_no_monthly --performance power-saving
```

The saved state says **4 completed cycles**, interrupted in discovery of cycle 5
after 284 evaluations in that stage, **20,011 total backtests**. UTC timestamps:
2026-09-23 22:46:32 through 2026-09-24 10:42:48, about 11 h 56 min. The terminal
had been closed before investigation; no optimizer process remained. The campaign
and its source seed were read, never resumed, reset, or modified by this audit.

| Cycle | Evaluations | First-to-last evaluation span | Sum of stage spans | Inter-stage gap |
|---|---:|---:|---:|---:|
| 1 | 4307 | 7734.88 s | 7720.13 s | 14.75 s |
| 2 | 4306 | 9517.12 s | 9500.35 s | 16.77 s |
| 3 | 4306 | 9410.33 s | 9395.44 s | 14.89 s |
| 4 | 4306 | 9419.76 s | 9404.67 s | 15.09 s |
| 5, interrupted | 2786 | 6677.88 s | 6673.73 s | 4.15 s |

These spans omit preparation before the first evaluation and cleanup after the
last. They show that hours were spent evaluating candidates, not between stages.
Across the entire saved run, stage spans account for **42,694.33 of 42,976 s
(99.34%)**; all remaining preparation, reporting, startup and gaps combined fit
within 281.67 s.
The last complete cycle took about **157 minutes**. This explains the observed
"about five cycles" without attributing elapsed time to an optimizer hang.

### Stage costs: saved historical evidence

Seconds/backtest, previous campaign cycle 1089 versus new campaign cycle 4:

| Stage | Evaluations, new | Previous | New |
|---|---:|---:|---:|
| Discovery rung 1 | 2001 | 0.316 | 6.321 |
| Discovery rung 2 | 501 | 0.562 | 14.275 |
| Full discovery | 500 | 0.920 | 23.360 |
| Validation | 500 | 0.169 | 4.147 |
| Stress | 250 | 0.076 | 1.732 |
| Walk-forward fold 1 | 151 | 0.043 | 1.441 |
| Walk-forward fold 2 | 151 | 0.041 | 1.230 |
| Walk-forward fold 3 | 151 | 0.056 | 1.683 |
| Final | 101 | 1.150 | 27.778 |

These historical candidates differ, so this table is corroboration, not the
controlled causal benchmark. The old campaign's interrupted cycle 1090 already
shows the transition: rung 1 averaged 0.319 s, rung 2 13.215 s, and full discovery
29.458 s. Each stage starts a fresh worker pool and imports code anew; the slowdown
therefore appeared before the reset, consistent with new code being loaded at a
stage boundary. Source versions were not stamped per worker, so the exact import
moment cannot be reconstructed from timestamps alone.

## Controlled benchmark

`optimizer_performance_audit.py` replays two saved candidates through the actual
`_run_auto_stage` machinery for two cycles: nine stages/cycle, 4000 candles/stage,
one worker, **36 evaluations**. It exercises CSV persistence and checkpoints in a
new audit directory. It is a bounded stage replay, not 36 distinct newly searched
configurations or two full-size production search cycles. Saved fixture loading
is included in total wall time; backtest and stage timings are also separated.

Same workload, machine and candidates:

| Metric | Before fix | After fix | Improvement |
|---|---:|---:|---:|
| Total wall time | 27.1968 s | 6.3153 s | 4.31x |
| Seconds/evaluation, end-to-end | 0.75547 | 0.17542 | 4.31x |
| Seconds/bounded cycle | 13.5984 | 3.1576 | 4.31x |
| Evaluations/minute | 79.42 | 342.03 | 4.31x |
| Sum of backtest times | 22.6919 s | 1.7788 s | 12.76x |
| Sum of stage times | 25.2126 s | 4.3084 s | 5.85x |
| Process CPU time | 26.9844 s | 6.1719 s | CPU-bound before fix |

All **36 complete result dictionaries are exactly equal** before/after.
These timings must not be extrapolated as the exact duration of the next full
production cycle: candidate lifetimes, indicator periods and stage ranges vary.

### Pre-audit comparison without changing files

The same benchmark loads committed `HEAD` MA and TradeEngine source using `git
show` into an isolated Python process. Current frozen parameters and data are
held fixed. No checkout/reset or working-tree overwrite occurs. `HEAD` predates
the uncommitted audit and other recent uncommitted work; it is not claimed to be
an archived byte-for-byte copy of every pre-audit file.

Committed-code benchmark: **6.1374 s**, 0.17048 s/evaluation. Before-fix current
code was **4.43x slower** end-to-end; corrected current code is within 3% of that
reference for this workload while retaining accounting corrections.

An additional 29,248-candle MA replay isolates a warmed candidate. The pre-fix
parser is reinstated in memory using its exact previous implementation:

| Version | Cold first evaluation | Warm mean, next two |
|---|---:|---:|
| Current accounting, pre-fix parser | 6.5926 s | 5.6435 s |
| Current accounting, fixed parser | 1.1713 s | 0.2260 s |
| Committed pre-audit MA/engine | 1.1475 s | 0.2150 s |

Warm slowdown versus committed reference was about **26.2x**; the fix improves
that candidate about **25.0x**. All three current-accounting results before/after
the parser replacement are exactly equal.

Same candle interval with current defaults (not identical trading workloads):
Pulse cold/warm mean 0.2273/0.2084 s; RSI 0.1330/0.0322 s. These are per-strategy
measurements, not evidence that the strategies perform equivalent work.

## Profiling evidence

Cold MA candidate, 29,248 candles: 30,441,654 calls / **15.249 s** under cProfile.
Funding consumed **13.459 s (88.3%)**; 22,918 `to_datetime` calls consumed 13.326 s.
Profiling overhead is substantial, so use the unprofiled table for throughput.

Top 20 by cumulative time (parent/child times overlap and must not be summed):

| Function | Calls | Own seconds | Cumulative seconds |
|---|---:|---:|---:|
| `_evaluate_candidate` | 1 | 0.000 | 15.249 |
| `StrategyAdapter.evaluate` | 1 | 0.000 | 15.249 |
| optimize MA wrapper | 1 | 0.000 | 15.248 |
| output-session wrapper | 1 | 0.001 | 15.248 |
| `ma_strategy` | 1 | 0.422 | 15.247 |
| `_funding_cost` | 11458 | 0.127 | 13.459 |
| `accrued_position_costs` | 11368 | 0.017 | 13.371 |
| pandas `to_datetime` | 22918 | 0.152 | 13.326 |
| `_convert_listlike_datetimes` | 22918 | 0.136 | 12.711 |
| `_guess_datetime_format_for_array` | 22916 | 3.044 | 9.580 |
| regex `search` | 3849888 | 1.270 | 3.710 |
| `_array_strptime_with_fallback` | 22916 | 0.187 | 2.739 |
| dateutil `_parse` | 22916 | 0.215 | 2.428 |
| pandas Index `__new__` | 22921 | 0.141 | 2.345 |
| regex `_compile` | 3964473 | 1.204 | 1.771 |
| `sanitize_array` | 22977 | 0.111 | 1.626 |
| datetime array `_from_sequence` | 22916 | 0.023 | 1.349 |
| `_from_sequence_not_strict` | 22922 | 0.131 | 1.326 |
| dateutil `split` | 22916 | 0.096 | 1.307 |
| dateutil iterator `__next__` | 274992 | 0.090 | 1.163 |

After fixing: **2,731,043 calls / 1.690 s**, funding **0.112 s** for the same
11,458 accrual/settlement calls. Cold indicator creation then dominates (1.052 s);
the warm replay demonstrates existing indicator reuse. The before/after profile
artifacts also list the top 20 by **own time** and **call count**.

## Other suspected costs checked

- Financial validation: `positive` 1001 calls / 0.000643 s cumulative; `rate`
  276 / 0.000208 s; position validation 90 / 0.00115 s in the slow profile.
  Checks were not removed or moved speculatively.
- Configuration: MA config construction once per backtest / 0.00117 s. Profile
  domain validation is at loading boundaries; no call in the profiled backtest.
- Shadow ledger: 90 shared settlements / 0.000704 s; 11,549 gross-PnL calls /
  0.00686 s. It does not run a second strategy/backtest. No shadow semantics changed.
- Indicators: worker-local bounded caches key market range/warmup and relevant
  periods. EMA/MA/ATR/ADX/RSI/volume reuse remains; Pulse feature and RSI caches
  already exist. New periods/ranges legitimately miss. No new cache was added.
- Copying: no `deepcopy` call appears in this backtest profile. Some indicator
  slicing and small config/dictionary allocation remain, but neither explains
  the regression. No sharing of mutable candidates was introduced.
- Market I/O: one profiled CSV read, 0.146 s, on the cold path. The warm replay
  drops to 0.226 s total. No per-candle JSON/CSV read was found.
- CSV persistence flushes each evaluated candidate. Production `log_every=10`
  gives periodic checkpoint/state writes every ten results, plus new-best and
  stage-end checkpoints. Each checkpoint writes three small JSON files. This
  policy did not change in the audit. It scans the current stage's records for a
  best candidate; this bounded repeated scan is not the dominant regression.
- Small benchmark: 36 checkpoint calls / 108 JSON writes over two cycles;
  checkpoint time before/after 0.193/0.203 s, JSON time 0.148/0.148 s (nested times,
  not additive). Stage-record loads were under 0.001 s after; warmup selection
  0.381 s. There were no charts or per-candidate Excel reports.
- Campaign files were bounded: state about 100 KB, compressed surrogate cache
  about 90 KB, latest hall about 8 MB. Completed cycle results are compressed.
  Full histories are not reread per candle or candidate. Historical stage timing
  leaves only ~15 s between stages per cycle for pool startup, ranking, planning
  and other control work; report cleanup outside that span is not counted there.

Separate control-plane measurements using the current saved history (2000 rows)
and a deterministic reconstructed 4000-candidate pool, selecting 2001:

| Operation | Unprofiled seconds |
|---|---:|
| Load compressed surrogate history | 0.0515 |
| Load saved candidate plan | 0.0506 |
| Generate 2000 candidates, including validation/mutation/deduplication | 6.7192 |
| Generate 4000 candidates | 14.4065 |
| Surrogate selection, including validation probes | 33.7293 |
| Model fits within that selection | 32.9891 |
| Predictions within that selection | 0.4759 |
| Rank 2000 history rows | 0.00067 |
| Save compressed history to audit directory | 0.4214 |
| Load campaign state | 0.00078 |
| Save campaign state to audit directory | 0.00516 |

The surrogate profile took 72.275 s versus 33.729 s without profiling, with
70.672 profiled seconds in model fits. It confirms that model training is real
CPU work, but this unchanged once-per-cycle work cannot explain the hours per
cycle. The reconstructed pool is a controlled probe, not an exact replay of the
historical 5384-candidate pool / 1500-training-row diagnostic from cycle 4.
No surrogate optimization was made without evidence of a new regression.

## Search size and parallelism

Both saved campaigns define **209 parameter keys** and request **2000 discovery
candidates/cycle**. Successive halving and reevaluation expand that to about
4306 backtests/cycle: 2001 + 501 + 500 + 500 + 250 + 3*151 + 101. The extra
candidates include retained/reference candidates; 2000 is not the total number
of backtests in a cycle. Cycle 1 has one extra rung-2 evaluation.

The new raw Cartesian domain product is approximately **6.86234e126**, versus
**2.35886e130** before: the domain product shrank about **3437x**. Constraints and
continuous refinement mean this raw product is not a count of valid evaluated
candidates. Every parameter's value count and the exact integers are recorded in
`history_new/history.json` and `history_old/history.json`. Actual stage budgets
stayed comparable. No configuration was changed for this performance fix.

Hardware reports 16 logical CPUs. `power-saving` intentionally selects four
workers and below-normal Windows priority. The old campaign also used four.
Saved sums of worker durations divided by stage elapsed spans are around
3.9-4.0 concurrent workers, not a silent single-process fallback. An explicit
current four-worker probe observed four distinct PIDs (10792, 13984, 32452,
32656); four backtests completed in 2.691 s including pool startup. No process
priority or worker-count change is needed to fix this regression.

## Validation, artifacts and limitations

- Full unittest suite: **518 passed, 0 failed** (515 baseline + 3 new tests).
- Focused funding/accounting/engine/finalization/RSI suite: **61 passed**.
- Three regressions test parser equivalence at nanosecond and microsecond
  eight-hour boundaries, UTC/offset/naive/numeric timestamps, legacy invalid-date
  and zero-cost behavior, and absence of the generic array parser in the hot path.
- No accounting, strategy-output, execution-order, search-budget or ranking
  behavior changed. All 36 stage-replay result dictionaries match exactly.
- `git diff --check` passed; only Git's LF/CRLF conversion notices were emitted.

Artifacts under `outputs/performance_audit/` include before/after profiles,
timings, exact results, stage summaries, historical summaries, worker evidence,
subsystem measurements and test logs. `before_ma_profile.txt` and
`after_profile/top20.txt` include all three top-20 sorts. `subsystems.json` and
`surrogate_top20.txt` contain separate control-plane measurements.

Reproduce in fresh output directories (the tool refuses existing ones):

```
python optimizer_performance_audit.py --campaign outputs/ma/optimize/2026_09_24_no_monthly --output outputs/performance_audit/recheck_before --mode benchmark --pre-fix-parser
python optimizer_performance_audit.py --campaign outputs/ma/optimize/2026_09_24_no_monthly --output outputs/performance_audit/recheck_after --mode benchmark
python optimizer_performance_audit.py --campaign outputs/ma/optimize/2026_09_24_no_monthly --output outputs/performance_audit/recheck_head --mode benchmark --legacy-head
```

The benchmark does not automatically restart the user's interrupted campaign.
Source edits already present before this investigation are retained. The only
production file changed for performance is `trade_engine.py`; the other new
files are this report, the measurement tool and regression tests.
