# Backtest Trade Engine

Candle-by-candle backtesting and parameter optimization in Python. Strategies emit trading decisions; the shared engine handles execution, position sizing, fees, margin, liquidation and reporting.

**[دفترچهٔ فارسی پروژه](docs/README_FA.md) · [راهنمای ساخت Example](docs/STRATEGY_AUTHORING.md) · [Documentation index](docs/README.md)**

## Start here

**Local Persian UI:** run `python trade_desk.py` or double-click `Trade Desk.bat`.
Choose local/downloader data, a strategy, parameter exports and backtest or
Smart/Grid optimization from one workspace. [UI guide](docs/TRADE_DESK_FA.md).

| Goal | Entry point |
|---|---|
| Compare raw 15m candles by month half, weekday and hour | [Standalone candle study](docs/CANDLE_STUDY_FA.md) |
| Write your first strategy on 1m or 15m candles | [Example authoring guide](docs/STRATEGY_AUTHORING.md) |
| Understand the strategy contract | [Plugin guide](docs/STRATEGY_PLUGIN_GUIDE_FA.md) |
| Find implementation modules | [Code map](docs/CODE_MAP.md) |
| Use the existing MA or Pulse strategies | [Project manual](docs/README_FA.md) |
| Understand validation and campaigns | [Research guide](docs/RESEARCH_GUIDE_FA.md) |

## Install and run

Use Python 3.12+ and run commands from the repository root:

```sh
python -m venv .venv
# Activate: .venv\Scripts\Activate.ps1 (PowerShell)
# Activate: source .venv/bin/activate (Linux/macOS)
python -m pip install -r requirements.txt
```

Supply your own OHLCV CSV. Required columns: `Open time`, `Close time`, `Open`, `High`, `Low`, `Close`, `Volume`. Large market files may not be included in a fresh clone. Use consistent UTC timestamps; close time convention is the next candle boundary minus one millisecond. See [data/timeframe rules](docs/TIMEFRAME_ACCURACY_FA.md).

```sh
python optimize.py --strategy example --list-profiles
python optimize.py --strategy example --mode grid --profile focused --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-04-01 --workers 1 --output-dir outputs/example/grid
```

Choose dates covered by your CSV. For 1m, supply a 1m CSV and `--timeframe 1m`; this flag validates spacing, it does not resample data. Example searches four holding periods and emits one long open/close pair.

## Execution contract

```mermaid
flowchart LR
    Data[OHLCV + warmup] --> Strategy[Indicators and decisions]
    Strategy --> Runner[BacktestRunner]
    Runner --> Engine[Execution and accounting]
    Engine --> Reports[Metrics / CSV / Excel]
    Reports --> Optimizer[Parameter search and validation]
    Optimizer --> Strategy
```

- Closed candle `i` generates a signal; standard signal orders fill at candle `i+1` open.
- Protective exits and phased strategies have separate execution rules: [architecture](docs/BACKTEST_ENGINE_ARCHITECTURE.md).
- Start is inclusive; end is exclusive. Pre-range warmup initializes indicators without trading.
- Open positions at the end are marked to the final close; realized and unrealized results remain distinct.
- Each strategy/campaign owns its output directory. Do not reuse one strategy's workspace for another.

## Strategies and outputs

| Strategy | Purpose | Optimizer identifier |
|---|---|---|
| `strategies/example/` | Copyable teaching strategy | `example` |
| `strategies/ma/` | Configurable MA research strategy | `ma` |
| `strategies/pulse/` | Pulse strategy and dedicated research workflow | `pulse` |
| `strategies/trend_pullback/` | EMA pullback continuation with RSI confirmation (15m) | `trend_pullback` |
| `strategies/bb_reversion/` | Bollinger re-entry with RSI/ADX regime checks (15m) | `bb_reversion` |
| `strategies/squeeze_breakout/` | BB/Keltner compression release and prior-range breakout (15m) | `squeeze_breakout` |

All six packages use shared indicators and a strategy-supplied chart specification for PNG, offline HTML and complete JSON. Package descriptors supply short names without editing engine aliases. Root strategy modules remain compatibility imports. See [the architecture guide](docs/STRATEGY_ARCHITECTURE_FA.md) and [the 15m strategy guide](docs/RESEARCH_STRATEGIES_15M_FA.md).

The offline chart workspace supports linked navigation, panel and line visibility, per-panel resizing and Y scales, grid layouts, normalized overlays, searchable execution events and CSV/PNG previews. See [the chart controls guide](docs/CHART_WORKSPACE_FA.md). Refresh existing bundles with `python tools/refresh_chart_views.py --directory <chart-directory>`.

Backtests use shared trade CSV, summary, monthly and Excel reporting. Optimization writes candidate results, selection metadata and parameter JSON. Inspect winner status before replaying parameters. See [outputs](docs/UNIFIED_OUTPUTS_FA.md) and [tutorial output reference](docs/STRATEGY_AUTHORING.md).

## Development

```sh
python -m unittest tests.test_example_strategy tests.test_strategy_plugins -v
python -m unittest discover -s tests -t . -v
```

| Directory | Contents |
|---|---|
| Repository root | Engine, strategy plugins and command entry points |
| `strategies/*/profiles/` | Strategy-owned JSON search profiles |
| `chart_ui/` | Offline chart template, canvas UI and pure view calculations |
| `docs/` | Current guides; historical reports in `docs/history/` and audit data in `docs/measurements/` |
| `tests/` | Unit, integration and regression tests |
| `tools/` | Reusable utilities; historical scripts in `tools/history/` and research libraries in `tools/research/` |
| `data_candle/` | Local market data |
| `outputs/` | Generated reports and checkpoints |

All strategy scripts share one backtest CLI, console log and report contract.
Use `--verbose` for trade details, `--quiet` for file-only runs and `--no-excel`
to skip Excel generation. New strategies copied from Example inherit the same
presentation without adding another parser or report writer.

Generated logs, profiling captures and temporary verification snapshots are
ignored by Git. Keep new development outputs under `outputs/verification/`,
`outputs/benchmarks/` or `outputs/audits/`; see [output layout](outputs/README.md).

Backtest reports also include an offline **temporal atlas** comparing market
movement and strategy trades by month half, weekday, hour and intraday window.
It supports standalone OHLCV studies and rebuilding from saved backtests.
See [the temporal atlas guide](docs/TEMPORAL_ATLAS_FA.md).

The project is a backtesting/research system. A live bot needs a separate exchange adapter and state reconciliation. Backtest results do not establish future performance.
