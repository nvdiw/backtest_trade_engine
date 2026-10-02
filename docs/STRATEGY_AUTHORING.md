# Strategy authoring

The supported built-in/reference strategies are **MA**, **Pulse**, and **Example**.
Example is the canonical teaching template: one long OPEN at candle 5, one CLOSE
after `period` candles, and HOLD otherwise. Indices start at zero in the selected
window. The runner fills at the next open; a terminal signal cannot force a fill.

## Copy the three files

1. Copy `example_strategy.py` to `my_strategy.py`.
2. Copy `example_strategy_config.py` to `my_strategy_config.py`, and change the
   config import in the strategy module.
3. Copy `param_grids/example_focused.json` to `param_grids/my_focused.json`, and
   update the profile paths in your config.

Replace the signal rules in `on_candle`; change defaults, canonical domains and
the JSON search values. The `period` domain is `[2, 3, 4, 5]`, with default 3.
The execution-mode field `optimize` is platform wiring, not a tunable parameter.
`focused` and `full` share one tiny JSON file because generic evolve defaults to
`full`. Profiles are subsets of domains; they do not define defaults.

```powershell
python optimize.py --strategy my_strategy:run --list-profiles
python optimize.py --strategy my_strategy:run --mode grid --profile focused --data-file data_candle/my.csv --timeframe 1m --date-policy fixed --start 0 --end 100 --workers 1 --excel-top 0 --output-dir outputs/my_strategy/grid
```

No registry, alias or generic production file edit is required: **zero** generic
edits per ordinary strategy. The module must be importable by worker processes.
The template derives its workspace identifier from its module name, so renaming
it also gives it a separate output identity.

## Minimum native contract

The config constructs defaults and exports `CANONICAL_PARAMETER_DOMAINS` and
`OPTIMIZER_PROFILE_SOURCES`. Re-export these and `build_strategy_config` from the
strategy module so the adapter can discover them.

The strategy implements `on_start(features)`, `on_candle(context)` and
`on_finish()`. It receives read-only account/position snapshots and emits
`StrategyDecision` or HOLD. Close by the snapshot's `trade_id`.

`create_strategy(config)` constructs that object. `prepare_backtest(config, ...)`
loads market data and returns a `BacktestJob`. The public `run(tune, start, end,
**options)` builds config and runs the same job the adapter uses.

```text
StrategyDecision → BacktestRunner → BacktestExecution → TradeEngine → financial_accounting
```

Strategy code owns signal rules. Shared execution owns balances, sizing, fills,
fees, funding, liquidation, PnL, equity and exports. Preparation selects data and
execution settings; it does not implement financial arithmetic. Use the generic
runner result rather than calculating an independent score or report.

Implement only what your strategy needs. Example has no staged, directional,
continuation, inheritance, migration, custom reporting or CSV hooks. Add candidate
validation or canonicalization only for semantics that require them; its one
integer parameter is checked during config construction. Add indicator warmup
only when your replacement signal needs it.

Normal Auto, resume, evolve and transfer use the generic platform. The synthetic
`tests/fixtures/author_strategy.py` regression separately covers optional config
hooks, changed profiles and public campaign commands; it is test scaffolding.
See [output contract](STRATEGY_OUTPUTS.md) and [profile contract](parameter_profiles.md).
