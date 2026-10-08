# Optimizer storage audit

The largest avoidable disk consumer was the **uncompressed analytical copy of
every stage's results**, not trade reports or rotating checkpoints. Changes are
limited to reporting/publication. Original campaign directories were inventoried
read-only; the measurements below do not claim that those directories have
already been compacted.

## Measured campaign

`outputs/ma/optimize/2026_09_16_no_monthly`: **34,164,897,437 bytes**, **27,093 files**,
925 retained cycle directories, through cycle 1,090. The initial entire `outputs/` inventory was
43,387,107,223 bytes in 48,394 files; that includes unrelated review workspaces.
Detailed extensions and largest files/directories are in
[optimizer_storage_inventory.json](measurements/optimizer_storage_inventory.json).

| Category (exclusive) | Bytes before | Classification |
| --- | ---: | --- |
| Readable stage exports | 24,406,912,683 | B: derived analytics |
| Authoritative result CSV/CSV.gz | 4,720,294,241 | A: complete observations, including rejected results |
| Walk-forward summaries | 2,221,255,277 | A: learning reconstruction uses these |
| Candidate plans | 2,141,433,674 | A: candidate identities, parameters, seen history |
| Snapshots (including their reports) | 294,308,573 | A/B: point-in-time seed/evolve evidence |
| Checkpoints | 135,043 | A: active state and deterministic continuation |
| Caches | 413,570 | A: preserve existing learning sample and labels |
| XLSX outside snapshots | 3,921,290 | B: live reports |
| Other JSON/CSV/status/provenance | 376,223,086 | A/B: preserve |
| Standalone trade logs / equity-candle files / temporal / temporary | 0 each | No retention opportunity in this campaign |

Extensions: CSV 24,491,110,000; CSV.gz 4,652,295,306; JSON 5,011,130,549;
JSON.gz 436,817; XLSX 9,903,926; MD 18,063; LOG 2,285; PS1 490; LOCK 1 bytes.
The largest file is the active cycle's Discovery rung-1 CSV (41,346,441 bytes).
The largest individual completed-cycle export directory contains 31,080,507 bytes.
`stage_evidence.json` is 19,892,244 bytes. This inventory reports logical file
lengths, not NTFS allocated blocks.

## Writers and readers audited

| Writer | Data / readers / conclusion |
| --- | --- |
| `strategy_output.export_evaluations` | Expands full result/parameter payloads to readable CSV; only its combined-export reader and indexed human/report links consume these files. Selection, resume, transfer and learning read authoritative `cycles/` data instead. |
| `optimize._run_auto_stage`, `_auto_result_row`, `_read_auto_stage_records` | Append complete evaluation rows, with all strategy fields and failure evidence. Plain and gzip resume readers already exist. Unchanged. |
| `optimize._write_candidate_plan`, `_read_candidate_plan` | Compact plans and source references, used for seen IDs, learning and resume. Unchanged. |
| `optimize._run_walk_forward_stage` | Saves aggregate records; `_load_discovery_history` reads them when reconstructing profit evidence. Retained verbatim. |
| `optimize._write_surrogate_history_cache` | Replaces the existing bounded learning cache; `_read_surrogate_history_cache` restores it. No cap, sample, or label changes. |
| `optimize._write_json`, `_save_auto_recovery_files` | Atomic state, Hall of Fame, importance and best parameters. All state and compatibility metadata retained. |
| `optimize._write_auto_reports`, `campaign_reporting.publish_campaign` | Current winner tables, summaries, stage evidence and optional workbooks. Existing live/final/on-demand behavior retained. |
| `optimize._write_auto_cycle_snapshot`, `_write_staged_ranking` | Point-in-time top-N candidates, parameters, summaries and workbooks used for seed/evolve/research. No rotation or deletion introduced. |
| `optimizer_temporal.run_periodic_audit` | Environment-scoped plans, observations, evidence, pair cache and compute state; used in selection and resume. Unchanged. |
| `ma_backtest.prepare_ma_backtest` / optimizer adapter | Optimize mode disables trade writes and charts. Full per-candidate trade/equity reports were not the measured problem. Any detail arrays returned in result payloads remain intact. |

No writer was found storing the entire accumulated evaluation history in a new
file every cycle. Readable exports were already incremental, but completed source
CSVs were compressed **after** export publication. Their changed size/mtime caused
the next publication to serialize each completed stage again. The optional
`all_evaluations.csv` full-history export is only an explicit rebuild for Auto.

Small growing aggregates (`evaluation_index.csv`, `stage_evidence.json`, state,
compute-budget/status tables) still replace their complete current contents.
That can produce quadratic cumulative write volume as cycles accumulate, but
does not retain quadratic on-disk copies. The bounded surrogate cache is also
rewritten. These remain potential I/O work; changing essential state journaling
or recovery was unnecessary for the measured 24.4 GB export problem.

## Changes and safety

- `strategy_output.atomic_csv` can atomically publish gzip CSVs, flushing the
  complete gzip trailer before replacement. Plain CSV behavior is retained.
- Auto's readable stage copies now use `.csv.gz`. The index advertises the exact
  path; the combined-export reader supports both formats. Normal-run exports and
  on-demand `all_evaluations.csv` remain plain CSV.
- The new compressed export and index are published before removing a superseded
  generated plain export. Interrupted migration can leave both copies; retry
  completes it. A locked plain export is retained with a warning.
- The existing completed-cycle cleanup now runs after the durable cycle-state
  commit and before reporting, preventing the second export caused solely by
  source archival. No new retention policy was added.

All source result fields, negative observations, parameters, learning labels,
Hall of Fame, sample/temporal evidence, RNG/continuation state, fingerprints,
lineage and snapshots remain available. No optimizer, engine, strategy, scoring,
promotion, mutation, surrogate, sample or temporal rule was changed. Legacy
checkpoints remain readable. Essential information was not compacted away;
only derived analytical files are losslessly compressed. No reports were deferred.

## Measurements and regression coverage

Copied source results from real cycles **1, 545 and 1089**, totaling **8,608
evaluations**, were exported by the saved pre-change writer and migrated by the
new writer. The 18 decompressed exports matched their predecessors byte-for-byte
by SHA-256, including arbitrary arrays, Unicode, rejected rows and source links.

| Real sample | Before | After |
| --- | ---: | ---: |
| Source results + exports + index | 73,939,187 B | 22,289,213 B |
| Readable exports | 61,599,191 B | 9,949,163 B |
| File count | 37 | 37 |
| Export wall time | 18.24 s | 20.81 s |

See [optimizer_storage_real_sample.json](measurements/optimizer_storage_real_sample.json).
These are actual copied-file measurements, not a projected whole-campaign saving.
Compression has CPU cost; no general runtime speedup is claimed.

The deterministic synthetic Auto benchmark uses seed 42, a 16-by-16 grid, eight
cycles, 16 Discovery proposals/cycle and one worker. The actual search, successive
halving, surrogate learning, walk-forward stages, persistence and reports run;
only strategy calculation/worker preload are stubbed. Comparisons include every
candidate and evaluation order, parameters, full returned results, objective and
robust scores, promotion/stage membership, sample gates, Hall of Fame, best
parameters and learning observations. Only timestamps and measured durations are
excluded. Temporal state matches; this short fixture does not schedule a periodic
temporal audit, so the focused temporal tests provide that separate coverage.

Sequential runs of the saved pre-change writer/optimizer and updated code gave:

| Eight-cycle benchmark (440 evaluations) | Before | After |
| --- | ---: | ---: |
| Final output bytes | 7,935,737 | 5,441,311 |
| Bytes per 1,000 evaluations | 18,035,766 | 12,366,616 |
| Files | 265 | 265 |
| Readable CSV export/index bytes published | 5,481,669 | 276,566 |
| Export/index publication calls | 153 | 81 |
| All atomic replacement payload bytes | 45,257,161 | 40,050,574 |
| Optimizer JSON bytes published | 38,895,431 | 38,893,846 |
| Optimizer JSON serialization/publication time | 3.50 s | 3.62 s |
| CSV export publication time | 0.67 s | 0.32 s |
| Full report-call time (overlaps serialization) | 5.25 s | 3.94 s |
| Entire campaign wall time | 9.94 s | 10.86 s |

All semantic checks match. See
[optimizer_storage_benchmark.json](measurements/optimizer_storage_benchmark.json) for category
sizes, cycle growth, measurements and comparison digest. Atomic byte counts are
the sizes actually published by successful replacements; they exclude append
writes/non-atomic reports and are not OS physical-I/O measurements. Timings are
single local observations. Small JSON size differences are timestamp/duration
serialization, not dropped evidence. The final synthetic output is dominated by
retained Hall-of-Fame/catalog/parameter-summary JSON (about 4.78 MB), followed by
readable exports (about 0.22 MB) and source results (about 0.20 MB).

Updated output grew from 0.79 MB after cycle 1 to 2.79 MB after cycle 4 and
5.44 MB after cycle 8, about 0.66 MB per additional cycle after startup. Together
with the twelve-cycle publication-count regression, this demonstrates linear
retained stage-export growth for the fixture, not repeated full-history copies.

`tests/test_optimizer_storage.py` checks twelve successive publications for one
new export per cycle (historical export mtimes remain unchanged), complete
combined export, migration interruption before index publication, failed gzip
publication, and **run -> cycle-3 checkpoint -> KeyboardInterrupt -> resume**
equivalence with an uninterrupted four-cycle advanced campaign.

Validation: 27 baseline focused tests, 107 post-change persistence/optimizer/
resume/temporal tests, four new storage tests, and **all 629 full-suite tests pass**.
`git diff --check` passes. Existing unrelated working-tree edits were preserved.

Reproduce the read-only inventory and current benchmark:

```powershell
python tools/audit_optimizer_storage.py outputs/ma/optimize/2026_09_16_no_monthly
python tools/benchmark_optimizer_storage.py outputs/storage_check
python tools/benchmark_optimizer_storage.py outputs/storage_check_resume --interrupt
python -m unittest tests.test_optimizer_storage tests.test_strategy_output
```

Remaining disk hotspots are authoritative result payloads, candidate plans,
walk-forward summaries and research snapshots. They are intentionally preserved.
Existing campaigns obtain the new export format on report publication under the updated code;
the standalone `python optimize.py report <campaign>` also rebuilds the requested
plain combined report, which can itself be large.
