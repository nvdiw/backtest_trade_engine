# Strategy authoring

The supported built-in/reference strategies are **MA**, **Pulse**, **Example**,
**Trend Pullback**, **BB Reversion**, and **Squeeze Breakout**. The three research
plugins use 15m data; see [their guide](RESEARCH_STRATEGIES_15M_FA.md).
Example is the canonical teaching template: one long OPEN at candle 5, one CLOSE
after `period` candles, and HOLD otherwise. Indices start at zero in the selected
window. The runner fills at the next open; a terminal signal cannot force a fill.

## Copy the three files

1. Copy `strategies/example/strategy.py` to `my_strategy.py`.
2. Copy `strategies/example/config.py` to `my_strategy_config.py`, and change the
   config import in the strategy module.
3. Copy `strategies/example/profiles/example_focused.json` to `param_grids/my_focused.json`, and
   update the profile paths in your config.

The root `example_strategy.py` is a compatibility import, not the template.
For a folder package with automatic short-name discovery, follow the
[package architecture guide](STRATEGY_ARCHITECTURE_FA.md).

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

## Shared standalone CLI and presentation

The template also runs directly with `python my_strategy.py`. Its `main` delegates
to `strategies._shared.cli`, the same CLI used by MA, Pulse and the research
strategies. Do not copy a strategy-specific parser or build another logger/report
renderer. A package can use this entry point in its `__main__.py`:

```python
from strategies._shared.cli import main
main('strategies.my_strategy.strategy:run')
```

All entry points use the same start/parameters/execution/reports/completion log,
metric summary, colors, JSONL event types and `ReportJob` artifacts. Normal mode
prints a short run log; `--verbose` includes trade details; `--quiet` suppresses
console logs. Common controls include `--params-file`, `--params-source`, `--set`,
`--list-params`, `--no-chart`, `--no-show-chart`, `--no-excel`, `--no-trade-log`,
`--print-result`, `--result-json`, `--runtime-events` and `--color`.
Charts are shown and saved by default; `--no-show-chart` saves without opening.
Keep the template's `BacktestJob`: it publishes the same reports after chart
finalization, respects Excel controls, and avoids report writes in optimizer mode.

Optional `CLI_DEFAULTS` supplies strategy-specific date defaults. Extra input
capabilities can use `add_cli_arguments(parser)`, `prepare_cli(args, tune)` and
`finish_cli(args, result, state, console)`; they must keep shared presentation and
reporting. Pulse uses these hooks for campaign replay. A new strategy does not
need these hooks or a change to the shared CLI.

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

Trade Desk launches the shared CLI using the entrypoint in `strategy.json`.
The same entrypoint can be run with `python -m strategies._shared.cli NAME`.
A package can add `__main__.py` for the convenience of running its module directly.

```text
StrategyDecision → BacktestRunner → BacktestExecution → TradeEngine → financial_accounting
```

Strategy code owns signal rules. Shared execution owns balances, sizing, fills,
fees, funding, liquidation, PnL, equity and exports. Preparation selects data and
execution settings; it does not implement financial arithmetic. Use the generic
runner result rather than calculating an independent score or report.

For next-open, ATR-sized 15-minute strategies, `ResearchStrategy` and
`prepare_research_backtest` provide this lifecycle and publication. The strategy
can return a `decision` in its entry or exit checks with `scored_decision` from
`chart_contract`. The shared chart has the signal explanation and the engine's
settled trade figures. The same ledger supplies trade CSV and summary exports.

Implement only what your strategy needs. Example has no staged, directional,
continuation, inheritance, migration, custom reporting or CSV hooks. Add candidate
validation or canonicalization only for semantics that require them; its one
integer parameter is checked during config construction. Add indicator warmup
only when your replacement signal needs it.

Normal Auto, resume, evolve and transfer use the generic platform. The synthetic
`tests/fixtures/author_strategy.py` regression separately covers optional config
hooks, changed profiles and public campaign commands; it is test scaffolding.
See [output contract](STRATEGY_OUTPUTS.md) and [profile contract](parameter_profiles.md).
