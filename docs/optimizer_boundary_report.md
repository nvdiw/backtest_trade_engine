> Historical architecture audit. Current strategy surface and authoring: [MA, Pulse, Example](STRATEGY_AUTHORING.md).

# Optimizer boundary audit

This report covers Phase 3 only. Earlier storage/sample-policy work and existing
profile/temporal edits in the working tree are not new changes from this phase.

## Production leaks and ownership

| Original consumer | Leak | Contract now consumed |
| --- | --- | --- |
| `optimizer_candidates.SmartCandidateGenerator`, `is_valid_candidate` | MA defaults/validation/canonicalization; inferred side inheritance | Adapter candidate defaults, validation and canonicalization; explicit compatibility wrappers for no-adapter callers |
| `directional_focus.side_keys`, `auto_search_space`, `plan_focus` | MA name checks, materialization and parameter relationships | Adapter directional keys and search-space hooks owned by MA config |
| `campaign_search_space.upgraded_grid`, `directional_focus_campaign.prepare` | Direct MA materialization and MA-only dispatch | Adapter materialization and directional capability |
| `optimizer_blocks.parameter_blocks`, `scope_search` | MA phases and RSI/side parameter interpretation | Declared phases and strategy-owned scope hook |
| `campaign_transfer.prepare_transfer`, `optimize._staged_seed_data` | Implicit side-parent parameter relationship | Adapter inherited-parameter hook; existing representability checks retained |
| `optimize._strategy_staged_phases`, `_load_execution_scenarios`, staged bootstrap and directional CLI | Named strategy defaults/dispatch | Declared phases, scenarios and capabilities |
| `optimize._gate_auto_records`, continuation dispatch and resume migration; `optimizer_policy.required_directional_trades` | Pulse-name dispatch | Strategy-declared sample/continuation/migration capabilities; existing sample evidence unchanged |
| `StrategyAdapter` profile checks and preload fallback | Built-in-name profile requirements and redundant MA preload | Declared profile requirement; existing data/preload contract |

MA-specific algorithms moved to `ma_strategy_config.py`. Shared side-inheritance
utilities in `strategy_search_space.py` are explicitly opted into by strategy
config hooks; the adapter does not infer these relationships for new plugins.

## Compatibility retained

`optimizer_compat.py` isolates historical MA-default helpers, lazy public exports,
and saved-state defaults. Resolver aliases and the old callable patch point remain.
Legacy fixed-policy checkpoints retain their saved sample semantics. Current
campaigns continue consuming duration-aware evidence. Historical RSI/scale result
columns and workbook labels remain to preserve report/storage schemas.

Strategy-name references in deterministic parity fixtures are test/reference code.
No engine, accounting, signal, score, ranking, threshold, budget, mutation or
surrogate algorithm was changed by this phase.

## Files changed in this phase

- `optimize.py`, `optimizer_candidates.py`, `optimizer_policy.py`, `optimizer_blocks.py`
- `campaign_search_space.py`, `campaign_transfer.py`, `directional_focus.py`, `directional_focus_campaign.py`
- `strategy_adapter.py`, new `optimizer_compat.py`, new `strategy_search_space.py`
- `ma_strategy.py`, `ma_strategy_config.py`, `pulse_strategy.py`, `pulse_strategy_config.py`
- `example_strategy.py`, `example_strategy_config.py`
- `tests/test_optimizer_boundary.py`, `tests/test_campaign_search_space.py`, `tests/test_campaign_transfer.py`
- `tools/check_optimizer_boundary.py`, this report

## Validation evidence

- Synthetic plugin regression exercises profile resolution, candidate creation,
  config validation/canonicalization, native evaluation preparation, result export,
  best-parameter roundtrip and no-op resume.
- AST guard rejects named-strategy imports/comparisons in cleaned generic modules,
  excluding the explicit public resolver compatibility boundary.
- Deterministic MA/Pulse two-cycle campaign fixtures match their captured pre-edit
  grids, candidate trace, canonical values, scores/results, Hall of Fame,
  best-parameter outputs and no-op resume. Evaluation outputs are stubbed; this is
  optimizer parity evidence, not a new financial/backtest equivalence claim.
- Independent old/new generator comparisons match baselines, 16 ordered candidates
  and signatures for each of MA/Pulse focused/full profiles (64 candidates total).
- Captured comparison artifacts and test logs are in ignored
  `outputs/boundary_audit/`.
- Focused adapter/profile/search/evidence/evolution/optimizer run: 107 passed.
  Follow-up plugin/temporal/transfer regressions: 27 passed. The first full run
  exposed missing hooks in lightweight fixtures; neutral candidate defaults and
  explicit fixture inheritance resolved them.
- Final full suite: 637 passed in 198.245 seconds. `git diff --check` passed.
