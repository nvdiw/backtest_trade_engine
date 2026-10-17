# Parameter configuration and optimizer profiles

**`*_strategy_config.py` defines what is legal. `param_grids/*.json` defines
what this experiment searches.** A full profile is a research preset, not a
declaration of every legal value.

## Owners

| Concept | Authoritative owner |
|---|---|
| Runtime defaults, configuration building, tune loading | Strategy config |
| Discrete optimizer domains (`CANONICAL_PARAMETER_DOMAINS`) | Strategy config |
| Runtime ranges, cross-parameter invariants, conditional activation | Strategy config or strategy-owned hook |
| Effective candidate canonicalization | Strategy-owned hook |
| Named search ranges | JSON in `param_grids/` |
| Name/timeframe → source mapping | Strategy config's `OPTIMIZER_PROFILE_SOURCES` |
| Loading, schema validation, discovery | `StrategyAdapter` / `parameter_profiles.py` |

Runtime configuration builders retain their existing range/coercion behavior and
best-params compatibility. The canonical discrete domains constrain optimizer
profiles; loading a saved runtime tune does not force it into a current research
preset. A strategy can implement `validate_parameter_grid` for explicit range
validation, but that does not turn JSON arrays into continuous search intervals.

MA, Pulse and Example use the same adapter path. MA retains its focused,
focused_legacy, full, staged and directional profiles. It does not currently
declare a quality profile. Pulse declares focused, full, quality and its existing
specialized/staged profiles. Names have no global optimizer meaning. Example's
focused/full names share one file, as do identical full/directional Pulse
profiles. There are no Python copies of search ranges.

## Profile files and resolution

```json
{
  "long_leverage": [5],
  "long_breakout_lookback_bars": [15, 20, 30]
}
```

Registered files contain nonempty objects of nonempty scalar arrays. Every key
must be recognized and every value must pass config-owned domain validation.
Invalid JSON, unknown names, unknown keys, missing files and unsupported values
fail before generation; there is no filtering or fallback to another preset.
Cross-parameter invariants reject invalid candidate combinations.

Resolution is: explicit `--param-grid` → otherwise the strategy's manifest →
generic loader → config validation → cached run grid → strategy canonicalization
during generation. Manifest paths are module-relative, independent of cwd.

`--param-grid custom.json` replaces the registered source completely. A single
grid is labeled by `--profile` (or focused if omitted). For a collection such as
`{"small": {"long_leverage": [5]}}`, `--profile small` selects that member;
unknown members fail. The legacy `module:attribute` custom source remains
supported, with the same domain checks.

`[5]` is fixed at 5. Multi-valued arrays enumerate allowed search values;
refinement cannot interpolate or extrapolate outside them. Parameters absent
from the profile stay at the experiment's base configuration and are not
mutation dimensions. Legal values are never automatically imported into a
profile. Grid, Smart, Auto and walk-forward search materialize inherited trading
parameters into independent long/short dimensions before candidate generation.
For example, `fast_ema_period: [20, 30]` in Trend Pullback searches all four
long/short combinations; an explicit `short_fast_ema_period` range takes priority.
Materialization freezes the effective base values for both directions, so a
shared default cannot silently override a side in the exported winner.
Direction scoping can explicitly freeze a direction; it never appends a
historical off-grid value. Portfolio capital, costs and shared execution settings
retain their strategy-defined scope. The teaching Example strategy trades long
only and therefore has no short search dimensions.

Inactive parameters may collapse to a representative value through the strategy
hook. Candidate projection preserves representability in the active profile.
`--list-params` prints the active values; `--list-profiles` prints source,
resolved timeframe, mutable/singleton counts, raw Cartesian size and fingerprint.
The Cartesian count is not an exact count after invariant rejection or
conditional canonicalization.

The final root `best_params.json` contains the complete selected configuration,
including long/short overrides. Magnal loads it through the selected plugin's
own config validator. Copy that file, select the same strategy and use its path
as the parameter source in Magnal; `config` selects defaults instead. A relative
path is resolved from the Magnal project root. The strategy package version and
market/timeframe must match the backtest to reproduce its decisions. Older
winners remain readable, but a search that formerly coupled the directions
needs a new output directory to explore the additional combinations.

`python -m unittest tests.test_magnal_parameter_portability -v` compares complete
configs and execution ledgers in separate processes for all six built-in
strategies and loads existing root winner files. Magnal is discovered as a
sibling project, or through `MAGNAL_PROJECT_ROOT`; the test skips when it is
absent. It uses synthetic candles and does not connect to an exchange or a
database.

## Timeframes

Pulse's quality entry maps default/1m to `pulse_quality_1m.json` and 15m to
`pulse_quality_15m.json`. Only their actual differing ranges were split. Other
Pulse profiles and all MA/Example profiles have a single source independent of
timeframe. The adapter uses the configured/detected candle timeframe.

## Resume, seed and evolve

| Operation | Meaning | Profile change |
|---|---|---|
| `resume` / `--resume` | Continue the same experiment | Rejected if fingerprint changes |
| `--seed-campaign` in a new output directory | New experiment informed by old proposals/evidence | Allowed; new profile wins |
| `evolve SOURCE` | Explicit new experiment, inheriting source dates/base and lineage | Allowed, including direction changes |

New Auto checkpoints store profile name, resolved source, raw resolved profile,
SHA-256 fingerprint, effective campaign grid, domain fingerprint, base fingerprint
and timeframe. Standard runs also write `parameter_profile.json`; staged runs
pin the phase profile fingerprints. Whitespace/key-order changes do not change
the semantic fingerprint; array ordering is preserved as search semantics.
Source contents are checked before substituting the saved grid on resume.
New checkpoints require their source to remain available. Legacy checkpoints
without source fingerprints retain their embedded grid and existing code/data
safety checks; they cannot retrospectively prove the original source contents.
Automatic resume-to-an-expanded-sibling campaign has been removed. Use evolve.

For example, V1 searches leverage `[2]` and x `[1, 2]`; its winner is leverage 2,
x 2. V2 searches leverage `[5]`, x `[1, 2, 3]`, cooldown `[5, 10]`. Transferred
proposals can retain x 2, but must use leverage 5 and a V2 cooldown. New and
expanded dimensions get explicit transfer variants and ordinary exploration.
Removed dimensions remain at the V2 base. Singleton/removed dimensions are
excluded from transferred mutation guidance and importance.

Transfer records report direct representability, partial reuse or proposal-only
reuse. Projected parameters are **not** relabeled with old measured scores. The
existing conservative same-environment/configuration test controls score reuse;
changed experiments reuse projected proposals, importance and guidance, then
retest them. Out-of-profile history is not fed to the surrogate as if it were
measured in V2. The surrogate algorithm itself is unchanged. Every Auto-stage
candidate is checked against the persisted effective profile before evaluation.

```sh
python optimize.py --auto --strategy pulse --profile focused --output-dir outputs/pulse/v1
python optimize.py --auto --strategy pulse --profile focused --seed-campaign outputs/pulse/v1 --output-dir outputs/pulse/v2
python optimize.py --auto --strategy pulse --profile focused --param-grid strategies/pulse/profiles/pulse_focused_custom.json --output-dir outputs/pulse/custom
python optimize.py --resume outputs/pulse/v2
python optimize.py evolve outputs/pulse/v1 --profile full --output-dir outputs/pulse/v3
python optimize.py --strategy pulse --profile quality --timeframe 15m --list-params
python optimize.py --strategy pulse --list-profiles
```

## Adding a strategy

Copy the Example strategy's structure: `my_strategy.py`,
`my_strategy_config.py`, and `param_grids/my_strategy_focused.json` (plus other
distinct profiles as needed). In the config:

```python
from pathlib import Path

CANONICAL_PARAMETER_DOMAINS = {"leverage": [1, 2, 3, 5]}
OPTIMIZER_PROFILE_SOURCES = {
    "focused": Path(__file__).parent / "param_grids/my_strategy_focused.json",
    "full": Path(__file__).parent / "param_grids/my_strategy_full.json",
    # Optional: "quality": {"default": path_1m, "15m": path_15m},
}

def build_strategy_config(tune=None): ...  # defaults + runtime validation
def is_valid_candidate(params): ...       # cross-parameter invariants
def canonicalize_candidate(params, baseline): ...  # optional
```

Re-export these hooks/manifest/domains from the strategy module alongside its
runtime adapter hooks. Use `--strategy my_strategy:my_strategy`; no optimize.py
edit is required for named profiles, seed, resume or evolve. Optional
`OPTIMIZER_PARAMETER_GROUPS` contains names only, never search values.

Legacy `FULL_PARAM_GRID`, `FOCUSED_PARAM_GRID`, MA's
`LEGACY_FOCUSED_PARAM_GRID`, `param_grid` and `PARAMETER_PROFILES` are detached,
lazy JSON compatibility views. Modifying a returned dict cannot modify a profile
or the canonical domain. Pulse's `SHARED_PARAM_GRID` is a compatibility domain
view, and `optimizer_parameter_profiles(timeframe)` delegates to the manifest.
New code should use the adapter, not these compatibility names. Files are read
at command setup, not in candidate-generation loops.
