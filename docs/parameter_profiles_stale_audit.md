> Historical audit / migration record. For current usage, see the [project manual](README_FA.md) and [EMA/SMA tutorial](EMA_CROSS_TUTORIAL_FA.md). Commands and defaults below reflect the work recorded here.

# Post-refactor stale-definition audit

The requested six symbol/path patterns were scanned across active source, tests,
tools and documentation. The table lists every matching line in that scope,
excluding this self-referential report. Ignored `outputs/` code snapshots,
generated logs, and prior audit JSON are historical artifacts, not imported
configuration; they were not rewritten.

No independent Python search-profile literal remains in built-in strategies.
`CANONICAL_PARAMETER_DOMAINS` is the authoritative domain, regardless of coincident
values in a JSON search profile. No strategy profile filenames occur in generic
optimizer modules. No unexplained stale duplicate was found.

| Source | Lines | Classification |
|---|---|---|
| `docs/optimizer_intelligence_report.md` | 68, 327 | Documentation or historical audit reference; no executable definition |
| `docs/PARAMETER_DOMAINS.md` | 15 | Documentation or historical audit reference; no executable definition |
| `docs/parameter_profiles.md` | 115, 148, 149 | Documentation or historical audit reference; no executable definition |
| `docs/parameter_profiles_audit.md` | 10, 11, 12, 13, 17, 18, 22, 23, 35 | Documentation or historical audit reference; no executable definition |
| `docs/parameter_profiles_report.md` | 26 | Documentation or historical audit reference; no executable definition |
| `docs/PULSE_GUIDE_FA.md` | 4 | Documentation or historical audit reference; no executable definition |
| `docs/README_FA.md` | 289, 498 | Documentation or historical audit reference; no executable definition |
| `docs/RUNTIME_FOCUS_GUIDE_FA.md` | 6 | Documentation or historical audit reference; no executable definition |
| `example_strategy.py` | 85 | Derived compatibility forwarding only |
| `example_strategy_config.py` | 34, 38, 40 | Authoritative profile-source manifest + derived compatibility views |
| `ma_strategy.py` | 1568 | Derived compatibility forwarding only |
| `ma_strategy_config.py` | 643, 644, 672, 676, 678 | Authoritative profile-source manifest + derived compatibility views |
| `optimize.py` | 125, 126 | Derived compatibility forwarding only |
| `pulse_strategy.py` | 229 | Derived compatibility forwarding only |
| `pulse_strategy_config.py` | 261, 263, 271, 275, 277, 279 | Authoritative profile-source manifest + derived compatibility views |
| `README.md` | 293, 521 | Documentation or historical audit reference; no executable definition |
| `rsi_strategy.py` | 35, 484 | Derived compatibility forwarding only |
| `rsi_strategy_config.py` | 40, 44, 46 | Authoritative profile-source manifest + derived compatibility views |
| `strategy_adapter.py` | 313, 316, 337 | Legacy external-plugin discovery fallback only |
| `tests/test_auto_intelligence.py` | 25, 26 | Test fixture / compatibility assertion |
| `tests/test_campaign_search_space.py` | 11, 18, 19 | Test fixture / compatibility assertion |
| `tests/test_directional_strategy.py` | 44 | Test fixture / compatibility assertion |
| `tests/test_pulse_enhancements.py` | 131, 132, 221, 222 | Test fixture / compatibility assertion |
| `tests/test_pulse_entry_execution.py` | 7, 40 | Test fixture / compatibility assertion |
| `tests/test_pulse_quality_search.py` | 154, 157, 172, 176, 180 | Test fixture / compatibility assertion |
| `tests/test_runtime_settings.py` | 106, 107, 112 | Test fixture / compatibility assertion |
| `tests/test_strategy_config_isolation.py` | 15, 16, 17, 21, 29, 32, 33, 37, 38 | Test fixture / compatibility assertion |
