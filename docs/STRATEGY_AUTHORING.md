# Adding an ordinary strategy

Phase 4 audit: the existing Phase 3 adapter is already sufficient. No production
contract or algorithm was changed. This guide separates the minimum authoring
surface from Example's optional features; the new regression exercises the gaps
in previous coverage (on-disk import, public Auto CLI, export, advancing resume,
and evolution).

## Concrete file recipe

To add strategy X with native backtest preparation and one built-in search profile,
create exactly these three files:

1. `x_strategy_config.py`: define `build_strategy_config(tune=None)` with defaults,
   `CANONICAL_PARAMETER_DOMAINS`, and `OPTIMIZER_PROFILE_SOURCES` pointing to the
   JSON below. Add `is_valid_candidate(params)` only for relationships the domains
   cannot express; add `canonicalize_candidate(params, baseline)` only when
   equivalent configurations need the same identity.
2. `x_strategy.py`: import/re-export those config declarations, implement your
   strategy object and `create_strategy(config)`, implement
   `prepare_backtest(config, start=0, end='latest', **options)` returning a job with
   `run(strategy)`, and expose `run(tune=None, start=0, end='latest', **options)`.
   The public run function builds config, prepares the job and runs the strategy.
3. `param_grids/x_focused.json`: a nonempty mapping from parameter names to lists
   of values allowed by the config domains. Resolve its path relative to the
   config's `__file__`, not the caller's working directory.

For one shared search profile, both `focused` and `full` source names can point
to that same JSON; this also supplies the conventional `evolve` default profile.

No registry entry, resolver alias or generic production edit is needed. Keep the
module importable in the Python environment used by workers and invoke
`--strategy x_strategy:run`. Supply market data with `--data-file` and
`--timeframe`, or declare `DATA_FILE`/`TIMEFRAME`. Auto's research preflight requires
an auditable data file even for a stub evaluator. Select explicit date ranges or
provide suitable data coverage; do not copy another strategy's date defaults.

The tested example is `tests/fixtures/author_strategy.py` and `author_config.py`,
with `author_focused.json` and `author_full.json` beside them. It has **four** files
because the evolution test intentionally chooses a second, different profile.
Its public path is `tests.fixtures.author_strategy:run`.

For real native execution, use `BacktestJob`/`BacktestRunner` and
`BacktestExecution`, as shown in `example_backtest.py`; preparation can remain in
`x_strategy.py` or be split into an optional author-owned backtest module. Strategy
objects follow `strategy_contract.py`, emitting intents rather than calculating
fills or changing the account ledger. The audit fixture stubs the job's results;
it is not a sample trading model or proof of financial correctness.

## Required core and ownership

The resolver's hard minimum is one importable callable accepting `tune`, `start`
and `end`, returning a portable mapping. The callable execution path remains
supported. Native execution adds the **pair** `prepare_backtest` and
`create_strategy`; without both, evaluation uses the callable. Both paths must
accept the optimizer's `optimize` mode (in tune for callable execution; as a
preparation option for native execution).

For the three-file native recipe, implement four operations: config building,
strategy construction, job preparation, and the public run wrapper. No
`build_runtime_config` alias is needed when `build_strategy_config` already
constructs the runtime config. The adapter discovers hooks on the strategy module;
it does not automatically import a sibling config module. Explicit re-exports
are the small required wiring step.

Defaults/domains/validation/canonicalization belong to the author-owned config.
Search profiles are subsets, not another defaults or domain authority. Export
`OPTIMIZER_PROFILE_SOURCES` for built-in profiles. Alternatively, supply a JSON
`--param-grid` externally; without either source, the CLI fails with
`no registered profiles; provide --param-grid`. Do not use legacy `param_grid`
or `PARAMETER_PROFILES` fallbacks for new code.

Results must include the metrics the chosen optimizer mode consumes: at minimum
`score` and `closed_trades`, and for meaningful Auto eligibility/profit evidence,
the normal profit, drawdown and duration metrics. Missing evidence is not a way
to bypass policy. Use real runner output and the result contract in
`STRATEGY_OUTPUTS.md`; custom portable metrics survive generic exports.

## Optional hooks: omit them when unused

| Hook/declaration | Behavior when absent |
| --- | --- |
| `build_strategy_config` | Tune dictionary only; no implicit strategy defaults |
| `is_valid_candidate` | Accept candidates; declare it if cross-field rules exist |
| `canonicalize_candidate` | Identity copy; declare it for conditional equivalence |
| `build_runtime_config` | Use the config builder above |
| `load_strategy_tune` / `load_tune` | Load the ordinary parameter JSON with workspace checks |
| `validate_parameter_grid` | Validate profile values against declared domains |
| `validate_saved_result` | No additional strategy-specific saved-result check |
| `required_indicator_warmup` | Zero warmup |
| `maximum_optimizer_warmup` | Generic bound from declared warmup; zero without it |
| `preload_optimizer_data` | Load declared/selected market source; otherwise no preload |
| `optimizer_candidate_defaults` | Config defaults |
| `optimizer_materialize_search_space` | Grid unchanged; build default config from tune |
| `optimizer_auto_search_space` | Grid/tune unchanged, no special auto space |
| `optimizer_inherited_parameter` | No inferred relationship, even for `long_*` names |
| `optimizer_directional_keys`, `optimizer_scope_search` | No directional/scope support; an explicit request fails actionably |
| `STAGED_PHASES` | Ordinary Auto works; requesting staged mode requires a schedule |
| `OPTIMIZER_PARAMETER_GROUPS` | Generic grouping of remaining mutable parameters |
| `OPTIMIZER_MUTATION_BUNDLES`, `search_parameter_bounds` | No declared bundles/custom bounds; existing generic proposal behavior |
| `EXECUTION_SCENARIOS` | Base scenario |
| `research_sample_policy` / `RESEARCH_SAMPLE_POLICY` | Existing shared sample policy |
| `OPTIMIZER_CAPABILITIES` | Special directional, continuation, bootstrap and migration features are off |
| `OPTIMIZER_DEFAULTS`, `AUTO_DATE_DEFAULTS` | Existing CLI/platform defaults |
| `REQUIRES_PROFILE_SOURCES` | No extra built-in manifest requirement |

Do not copy MA/Pulse migration or continuation capabilities into a new strategy.
Do not implement no-op warmup, inheritance, scope or staged hooks. A custom
validation/canonicalization hook is optional to the platform but necessary when
your parameter semantics require it. Do not reuse `optimizer_compat` in new code.

Missing entrypoints fail at resolution, invalid profiles fail before candidate
generation, unsupported explicit direction/scope/staged requests fail at their
capability checks, and nonportable result values fail at evaluation. These checks
do not constitute a full plugin type checker: authors remain responsible for
call signatures and a valid native job. No new Protocol/framework is needed.

## Audit actions and before/after metrics

Before this phase an author already could define a callable/config/profile,
re-export config hooks, choose market data/dates, and run through the adapter.
Example additionally shows a separate backtest module, zero-valued warmup hooks,
legacy aliases/exports, staged declarations and side-scope hooks. Those are not
the minimum plugin contract. We did not delete them from Example because it has
existing compatibility and feature coverage.

| Metric | Before | After |
| --- | --- | --- |
| New native strategy with one profile | 2 Python files + 1 JSON sufficient, poorly distinguished from Example extras | Same, documented explicitly |
| Generic production files edited per ordinary new strategy | 0 | 0 (tested) |
| Mandatory resolver entrypoints | 1 callable | Same |
| Operations in the native/defaults recipe | 4 | Same |
| Optional hooks needed for a simple strategy | 0 | 0 |
| Registration | Importable module + `module:function` | Same, exercised from disk |
| Minimal fixture author-owned Python | Approximately 50 lines including stub/config and two optional semantic hooks | Same contract; runnable reference now provided |
| Boilerplate beyond logic/config/stub | Roughly 15 lines of imports, profile paths and public wrapper | Same; no redundant aliases/no-op hooks recommended |
| Normal preparation / Auto / resume / evolve | Available, incomplete combined regression | Covered in one public-path regression |

The simplification is a concrete recipe and missing coverage, not a new abstraction
or an invented reduction in mandatory APIs. The fixture deliberately implements
validation and canonicalization to demonstrate ownership, but implements no
directional/staged/inheritance/preload/warmup hooks. The test checks CSV and Excel,
best-parameter loading, no-op and advancing resume, real proposal transfer into a
changed profile, retesting, and byte-for-byte source-campaign preservation.

The fixture does not prove every custom strategy will work without design work:
real strategies still need correct signals, data/features, native execution
wiring, portable output, and appropriate validation/canonicalization.

## Validation results

- Focused adapter/plugin/profile/candidate/transfer/evolution/resume tests:
  87 passed; the additional missing-entrypoint/capability regression also passed.
- Full suite after both new regressions: 639 passed in 226.359 seconds.
- Deterministic MA/Pulse Auto captures match the pre-Phase-4 capture exactly,
  including grids, defaults, canonical candidate trace, results, Hall of Fame,
  best parameters and no-op resume. Evaluations in this parity fixture are stubbed.
- `git diff --check` passed. Logs and comparison output are in ignored
  `outputs/authoring_audit/`.
- Phase 4 changes only this guide, its link in `STRATEGY_PLUGIN_GUIDE_FA.md`,
  the four author fixture files and `tests/test_strategy_authoring.py`.
  Pre-existing personal changes in `ma_strategy_config.py` were not modified.
