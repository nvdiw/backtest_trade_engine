> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [EMA/SMA tutorial](EMA_CROSS_TUTORIAL_FA.md). Commands and defaults below reflect the work recorded here.

# Configuration architecture refactor report

The working tree already contained the verified intelligence/temporal/adaptive
work. This refactor preserves those changes and all existing profile-file edits.

| # | Requested report item | Result |
|---|---|---|
| 1 | Pre-refactor map | [Audit table](parameter_profiles_audit.md), recorded before behavior edits, maps defaults, domains, profiles, aliases, loaders, timeframe overrides, transfer and persistence. |
| 2 | Duplicate sources | MA full/domain conflation and generated subsets; Pulse mixed JSON/Python profiles and generated 15m overrides; Example and RSI full/domain conflation. Existing MA/Pulse focused constants were JSON views, not independent literals. |
| 3 | Source-of-truth rules | Config owns legality/defaults/invariants; JSON owns search ranges; manifest owns name/timeframe resolution. |
| 4 | Strategy config contract | `CANONICAL_PARAMETER_DOMAINS`, config builder, validation/canonicalization hooks, and `OPTIMIZER_PROFILE_SOURCES`. Runtime tune compatibility remains intact. |
| 5 | JSON contract | Simple nonempty parameter objects containing nonempty scalar arrays; finite legal values; no hidden merging or domain expansion. |
| 6 | Adapter flow | Strategy manifest → timeframe source → unique-source JSON read → schema/domain validation → command cache → constrained candidate generation and strategy-owned canonicalization. |
| 7 | MA migration | All 27 names preserved, using 25 sources; focused file untouched; full/staged/directional profiles exported; shared candidate invariants/canonicalization moved out of optimizer into MA config. No nonexistent quality profile was invented. |
| 8 | Pulse migration | All 12 names preserved, using 10 sources per timeframe; existing JSON unchanged; full/staged/sizing search definitions exported; identical signal/focused and directional/full aliases share sources. |
| 9 | Example migration | Focused/full/risk share one JSON file. Config now demonstrates explicit domains plus manifest. RSI was also migrated, extracting its config into `rsi_strategy_config.py` without changing signal/execution code. |
| 10 | Timeframe resolution | Pulse quality uses existing 1m JSON and a distinct exported 15m JSON; no strategy branches in the profile loader. Other profiles remain timeframe-independent. |
| 11 | Custom grid | Explicit source replaces registered source. `--profile` selects a collection member or labels a single grid; names/values/schema still validate. File paths are resolved for persistence. |
| 12 | Resume | New source fingerprints are checked before saved-grid substitution. Same profile succeeds; modified profile fails with seed/evolve guidance. Automatic sibling-campaign expansion on resume was removed. |
| 13 | Seed campaign | New profile controls proposals, parents, mutation and all new evaluations. Changed experiments retain proposal knowledge but do not relabel old measurements as new observations. |
| 14 | Evolve | Existing explicit evolve command remains the migration mechanism, preserving source/lineage and retesting proposals in a new output folder. Legacy explicit directional preparation selects current domains without unioning old values. |
| 15 | Leverage regression | V1 `[2]` → V2 `[5]` passed through real Auto orchestration with a synthetic strategy; every new V2 evaluation used 5, and zero used 2. Added cooldown and expanded x values were explored. |
| 16 | Surrogate/mutation safety | Trained surrogate selection returns in-profile proposals; elite projection handles removed/missing keys; singleton keys cannot mutate. Narrowed/disjoint and expanded domains are tested. Added values get reserved transfer capacity. |
| 17 | Fingerprints | Auto config stores resolved source/content/name/timeframe and SHA-256 profile, canonical-domain and base fingerprints, alongside its effective grid. Standard runs write `parameter_profile.json`; staged runs pin phase fingerprints. |
| 18 | Best-params roundtrip | New test covers MA, Pulse, Example and RSI: candidate → full saved tune → load_tune → same effective config. Existing integration/parity tests retained. |
| 19 | Aliases retained | Lazy detached `FULL_PARAM_GRID`, `FOCUSED_PARAM_GRID`, `param_grid`, `PARAMETER_PROFILES`; MA legacy focused; Pulse PHASE_A/accessor and shared-domain compatibility view. |
| 20 | Aliases removed | No required public symbol removed. Removed independent literal/generated search definitions and optimizer dependence on them; aliases derive from JSON. |
| 21 | Stale duplicate audit | [Line-level classifications](parameter_profiles_stale_audit.md). No independent Python profile literal or strategy-specific profile path in generic optimizer modules remains. Historical outputs/logs were not rewritten. |
| 22 | Files changed | Listed below; pre-existing optimizer-intelligence edits were retained, not attributed to this refactor. |
| 23 | Documentation | [Developer contract and CLI examples](parameter_profiles.md), pre-refactor map, migration fingerprints, stale audit, this report; existing domain/plugin/research guides updated. |
| 24 | Tests | See final verification below. Baseline 608 tests plus 8 new tests, many with strategy/profile/domain subcases. Intentional off-grid expectations were updated; synthetic executor tests explicitly mock config validation. |
| 25 | Performance | [Read-count sample](parameter_profiles_performance.json): each distinct source read once per setup; zero profile reads during generation for all four built-ins. No surrogate/selection/sample-policy/temporal threshold retuning. |
| 26 | Remaining debt | Public compatibility aliases and legacy external-plugin discovery remain. Old checkpoints without a source fingerprint cannot prove historical source contents; they retain embedded grids and code/data checks. Exact canonical effective-space counting is not attempted. Runtime tune builders retain legacy range/coercion semantics for saved results. |
| 27 | Whitespace check | `git diff --check` passes; final confirmation recorded below. |

## Files for this refactor

- New common loader: `parameter_profiles.py`.
- Config/strategy wiring: `strategy_adapter.py`, `ma_strategy_config.py`,
  `ma_strategy.py`, `pulse_strategy_config.py`, `pulse_strategy.py`,
  `example_strategy_config.py`, `example_strategy.py`, `rsi_strategy.py`,
  new `rsi_strategy_config.py`.
- Campaign boundaries and CLI: `optimize.py`, `optimize_resume.py`,
  `optimizer_cli.py`, `optimizer_candidates.py`, `optimizer_blocks.py`,
  `campaign_transfer.py`, `campaign_search_space.py`, `directional_focus.py`,
  `directional_focus_campaign.py`.
- Profiles: 33 new JSON files under `param_grids/` (24 MA, 6 Pulse including
  quality 15m, 1 Example, 2 RSI). All seven pre-existing JSON files are untouched.
  [Migration fingerprints](parameter_profiles_migration.json) establish exact
  preservation of the 42 existing MA/Pulse/Example profiles; Pulse 15m was also
  compared to its former generated result.
- Tests: new `tests/test_parameter_profiles.py`; updated
  `test_campaign_search_space.py`, `test_directional_focus.py`, `test_optimize.py`,
  `test_pulse_search_freedom.py`, `test_research_protocol.py`.
- Tool: `tools/pulse_contract_report.py` now discovers profiles through the adapter.
- Documentation: new `parameter_profiles*.md/json`; updated `PARAMETER_DOMAINS.md`,
  `STRATEGY_PLUGIN_GUIDE_FA.md`, `RESEARCH_GUIDE_FA.md`, `PULSE_GUIDE_FA.md`,
  `RUNTIME_FOCUS_GUIDE_FA.md`.

No changes to TradeEngine, BacktestRunner, StrategyDecision, accounting, fees,
positions, liquidation or signal logic. RSI config extraction and MA candidate
hook ownership are configuration-only changes.

## Verification

- `python -m unittest discover -s tests`: **616 tests passed** in 182.772 seconds.
  Full output: `profile_architecture_final.log`.
- Targeted boundary suite: **40 tests passed**, including temporal audit,
  transfer, evolve and profile contract regressions.
- Migration comparison: **42 profiles preserved exactly**, plus exact Pulse 15m
  comparison against its former generated profile.
- `git diff --check`: **passed** (no whitespace errors).
- Engine/accounting/signal file inspection: no changes to execution or signal logic.
- New V2 evaluations in the leverage regression: **all leverage 5; zero leverage 2**.

The initial full run exposed one temporal-audit guard mismatch: temporal audits
carry frozen full configurations, not only grid deltas. The corrected guard
accepts their extra fields only when they match the campaign base. The final
full suite above includes that correction.

## Publication scope

The migration comparison records the original local working configuration.
For publication, personal MA default switches and search-range edits are excluded
from the commit, including their migrated JSON equivalents. Published MA search
profiles preserve the previously committed ranges; personal settings remain in
the working tree. The architecture changes in MA config are included.

The exact staged code was exported to an isolated directory and verified after
excluding personal settings: **616 tests passed** in 86.921 seconds. The custom
grid migration fixture uses committed legal values rather than local domain
extensions. Both staged and working-tree `git diff --check` passed.
