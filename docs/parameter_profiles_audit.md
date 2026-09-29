> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [EMA/SMA tutorial](EMA_CROSS_TUTORIAL_FA.md). Commands and defaults below reflect the work recorded here.

# Pre-refactor configuration audit

Audit recorded before behavior edits. The working tree already contained the
optimizer intelligence, temporal and adaptive changes and modified MA domains;
those are the migration baseline, not Git HEAD. Existing JSON files are preserved.

| Source | Concept | Strategy | Duplicated elsewhere? | Runtime usage | Optimizer usage | Compatibility requirement | Proposed owner |
|---|---|---|---|---|---|---|---|
| ma_strategy_config.py dataclasses/builders | Defaults, coercion, aliases | MA | No | Builds runtime config | Freezes base | Keep tune roundtrip | Config |
| ma_strategy_config.py FULL_PARAM_GRID | Domain mixed with full search | MA | full/param_grid aliases; subsets derived | No direct signal use | Adapter domain fallback and full search | Imports in tests/tools/strategy/optimize | Split domain in config from JSON full |
| ma_strategy_config.py FOCUSED_PARAM_GRID | Search | MA | Derived JSON view, not literal duplicate | None | focused; directional derived views | Public imports | Existing ma_focused.json |
| ma_strategy_config.py LEGACY_FOCUSED_PARAM_GRID | Search | MA | Overlaps full; intentionally narrower periods | None | focused_legacy | Public optimize alias | JSON |
| ma_strategy_config.py PARAMETER_PROFILES/_grid_subset/side loops | Search subsets and direction views | MA | Derived full plus focused; not independent literal copies | None | 27 named profiles, staged groups | Preserve all names | JSON manifest; identical grids share files |
| ma_strategy.py candidate hooks | Invariants/canonicalization | MA | Shared inactive rules also in generator | No signal changes | Candidate validity/deduplication | Preserve behavior | Config/strategy-owned hook |
| pulse_strategy_config.py PulseConfig/builders | Defaults and invariants | Pulse | No | Builds runtime config | Validates candidates | Keep | Config |
| pulse_strategy_config.py SHARED_PARAM_GRID/extensions/CANONICAL_PARAMETER_DOMAINS | Legal domains with full-search template | Pulse | Domains already wider than full | Runtime accepts additional continuous values | Validates JSON; generates full | SHARED/FULL imports in tests/tools | Explicit config domains; full JSON |
| pulse_strategy_config.py FOCUSED_PARAM_GRID | Search | Pulse | Derived JSON view | None | focused | Keep derived surface | Existing pulse_focused.json |
| pulse_strategy_config.py PARAMETER_PROFILES/PHASE_A_GRID/stage loops/sizing_low | Search | Pulse | Mixed JSON and generated grids; full alias | None | 12 named profiles | Public imports | JSON manifest |
| pulse_strategy_config.py optimizer_parameter_profiles | Timeframe search builder | Pulse | Copies quality JSON then overrides 4 fields per side at 15m | None | optimize calls directly | Tests/tools call hook | Manifest quality default/15m sources |
| param_grids/pulse_quality_1m.json | Search | Pulse | Base of generated 15m view, not identical | None | quality | Preserve contents | JSON; export actual 15m result separately |
| param_grids/pulse_entries,intraday,mtf_breakout.json | Search | Pulse | Loaded, not duplicated literals | None | Named profiles | Preserve | JSON |
| example_strategy_config.py FULL_PARAM_GRID/PARAMETER_PROFILES | Domain/search mixed | Example | Three aliases of same grid | None | focused/full/risk | Example/plugin tests | Config domain + one JSON with manifest aliases |
| rsi_strategy.py FULL/FOCUSED/PARAMETER_PROFILES | Legacy domain/search mixed | RSI | Derived focused/full | Config lives in same module | Adapter fallback | Existing RSI tests | Config domains + JSON manifest |
| strategy_adapter.py discovered_profiles/load_grid_source | Discovery/loading | Generic | Separate module vs external-source branches | Tune/config bridge | Profiles and domain validation | Legacy module:attribute plugins | One registered JSON loader; explicit legacy fallback |
| optimize.py _profiles_from_args | Resolution | Generic | Pulse hook vs adapter discovery | None | Cached per args | Existing CLI | Adapter owns resolution |
| optimizer_cli.py | Source/profile selection | Generic | No values | None | Explicit grid overrides discovery | Preserve flags | CLI |
| campaign_search_space.py upgraded_grid | Legacy continuation expansion | MA-specific legacy helper | Unions old/current domains | None | Directional continuation can reintroduce old values | Legacy tests encode union behavior | Current profile authoritative; resume cannot evolve |
| campaign_transfer.py prepare_transfer | History/proposal projection | Generic | No profile literals | None | Projects old values into new grid; scores only identical config | Preserve conservative evidence reuse | Transfer, constrained by active profile |
| optimizer_candidates.py | Generation | Generic plus legacy MA rules | No profile literals | None | Singleton mutation excluded, but elites copied unprojected and continuous refinement escapes lists | Legacy refinement tests | Active-profile projection for registered contract |
| optimize.py auto config/resume | Persistence | Generic | Saves grid, no source-content fingerprint | None | Resume substitutes saved grid before comparison | Old checkpoints exist | Persist resolved profile identity; compare before saved-grid substitution |

## Migration decisions

Existing MA focused JSON is intentionally wider than the old shared full grid;
it is not safe to overwrite it from FULL_PARAM_GRID. MA will explicitly declare the existing focused indicator values in its
config-owned domains, separately from the preserved full search profile. Existing full and
staged search ranges are exported unchanged from the current working tree.
Pulse focused and quality already read JSON: retain those files byte-for-byte.
Pulse 15m differs from 1m and warrants its own file. Example's identical aliases
need only one physical file. MA has no existing quality profile; do not invent one.

The dangerous boundaries are continuous refinement, unprojected elite parents,
MA materialization appending inherited values, and saved-grid substitution on
resume. These require boundary fixes, not optimizer algorithm retuning.
