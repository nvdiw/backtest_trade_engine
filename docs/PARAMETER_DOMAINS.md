# Parameter profiles and canonical domains

Strategy Python configuration owns allowed profile values. Profiles may narrow
those domains; they cannot extend them. Invalid values raise an error naming the
profile, parameter, unsupported values, and allowed values. Nothing is filtered.

The flow is: canonical domains -> JSON/module or built-in profile loading ->
domain validation -> selected directional search grid -> candidate generation.
An explicit profile supplies its search grid rather than merging with `full`.
Shared Pulse aliases and long/short overrides are checked independently.

`StrategyAdapter.validate_profile()` uses the strategy's existing
`validate_parameter_grid()` hook when supplied, otherwise its `param_grid`
(`PARAM_GRID`/`FULL_PARAM_GRID` fallback). Strategy hooks own schema checks and
must enforce their canonical domains. `validate_profile_domains()` provides the
shared subset check. Standalone `load_grid_source()` callers should supply
`strategy_adapter=` for domain validation; without strategy context it only
parses/normalizes. Optimizer loading, direct run grids, and restored Auto
checkpoint grids validate before creating candidate sources.

Pulse declares `CANONICAL_PARAMETER_DOMAINS` in `pulse_strategy_config.py`.
`SHARED_PARAM_GRID` supplies the base domains; explicit Python extensions retain
established entry, intraday, and 15-minute signal values. These extensions do not
widen `FULL_PARAM_GRID`, which remains a search preset. Leverage and allocation
have no extensions: both shared and directional profile keys must use their
current `SHARED_PARAM_GRID` values. Built-in JSON profiles also validate when
loaded, and timeframe-specific overrides validate after specialization.

To add an allowed profile value, first change the Python domain deliberately,
then update the desired profile. Existing JSON files and resumed campaigns with
removed values now fail fast. Runtime strategy configuration and continuous
candidate refinement retain their existing validation and behavior; this
contract governs the input search grids, not individual backtest parameter files.
