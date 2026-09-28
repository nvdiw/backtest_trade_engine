# Parameter profiles and canonical domains

The current contract and CLI examples are in [parameter_profiles.md](parameter_profiles.md).

- `*_strategy_config.py` owns defaults, `CANONICAL_PARAMETER_DOMAINS`, validation and invariants.
- `param_grids/*.json` owns named search ranges; full is not a legal-domain declaration.
- The strategy's `OPTIMIZER_PROFILE_SOURCES` maps names/timeframes to JSON sources.
- StrategyAdapter loads all built-ins through that manifest and validates values before generation.
- JSON arrays constrain every new candidate, including refinement and transferred parents.
- Resume pins the profile fingerprint. Seed/evolve can select a new profile in a new experiment.
- Runtime best-params loading retains the strategy config builder's established range/coercion rules.

`validate_parameter_grid` is the optional config-owned schema/domain hook;
otherwise the adapter validates against `CANONICAL_PARAMETER_DOMAINS` directly.
Legacy `param_grid`/`FULL_PARAM_GRID` discovery exists only for older external
plugins. Built-in compatibility names are detached JSON views, never domain sources.
