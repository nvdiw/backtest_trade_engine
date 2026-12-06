# Backtest Trade Engine

**A Python research platform for candle-by-candle backtesting, parameter optimization and trade analysis.**

Build strategies against a shared execution engine, compare parameter sets, and inspect results through trade ledgers, Excel reports and offline interactive charts. Run experiments from the command line or the local Persian Trade Desk UI.

[Persian manual](docs/README_FA.md) · [Documentation index](docs/README.md) · [Write a strategy](docs/STRATEGY_AUTHORING.md) · [Execution architecture](docs/BACKTEST_ENGINE_ARCHITECTURE.md)

## Engineering highlights

| Area | Implementation |
|---|---|
| Strategy plugins | Strategy decisions flow through a common runner and settlement layer. New packages reuse execution, CLI options and reporting. [Strategy contract](docs/STRATEGY_AUTHORING.md) |
| Parallel search | Worker processes evaluate candidate configurations. Smart search learns from completed trials and validates saved checkpoints before resuming. [Optimization guide](docs/OPTIMIZE_QUICKSTART_FA.md) |
| Walk-forward evaluation | Each round selects and records parameters using earlier candles, then evaluates the locked parameters on the following month. Evaluation results go into a separate report. [Monthly evaluation](docs/MONTHLY_EVALUATION_FA.md) |
| Market data provenance | The loader checks the SHA-256 in a CSV's source metadata and rejects data marked as mixed. Trade Desk shows market identity and retains it in run history. [Market data guide](docs/DATA_MARKET_TRUST_FA.md) |
| Local job interface | Trade Desk uses a loopback HTTP API to start and monitor CLI jobs, inspect their inputs and compare saved results. [Trade Desk guide](docs/TRADE_DESK_FA.md) |

## What you can do

- **Backtest with shared accounting:** position sizing, fees, margin, liquidation and realized/unrealized results use one execution layer.
- **Search parameters:** Grid, Smart and walk-forward workflows, multiprocessing, resumable campaigns and exported parameter JSON.
- **Review individual trades:** offline charts, execution events, signal explanations and CSV/PNG previews.
- **Compare results over time:** monthly reports and a temporal atlas covering month halves, weekdays, hours and intraday windows.
- **Add strategies:** implement signal rules through the strategy contract and reuse the CLI, execution and reporting pipeline.
- **Study market data independently:** standalone OHLCV candle studies without running a trading strategy.

## Quick start

Requires **Python 3.12+**. Run all commands from the repository root. Runtime dependencies are pinned in [requirements.txt](requirements.txt); tests use the standard-library `unittest` framework.

### 1. Install

On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On Linux/macOS, activate with `source .venv/bin/activate` instead. If PowerShell blocks activation, use `.\.venv\Scripts\python.exe` in place of `python` in subsequent commands.

### 2. Choose your interface

For the **local Persian UI**:

```powershell
python trade_desk.py
```

You can also double-click `Trade Desk.bat`. Select a local CSV or downloader data, choose a strategy and parameters, then launch a backtest or a Grid, Smart, Auto or walk-forward optimization job. See the [Trade Desk guide](docs/TRADE_DESK_FA.md).

For the **CLI**, inspect the teaching strategy first; these commands do not require market data:

```powershell
python -m strategies.example --help
python -m strategies.example --list-params
python optimize.py --strategy example --list-profiles
```

### 3. Prepare market data

Supply your own OHLCV CSV under `data_candle/`. Large market files may be absent from a fresh clone.

| Required columns | Convention |
|---|---|
| `Open time`, `Close time` | Consistent UTC timestamps; close time is the next candle boundary minus one millisecond |
| `Open`, `High`, `Low`, `Close`, `Volume` | OHLC prices and traded volume |

Set `$candles` to a 15-minute CSV from one market that covers January through March 2025. Adjust the example dates to match your data.

```powershell
$candles = 'data_candle/BTCUSDT-futures-15m.csv'
```

`--timeframe 15m` checks the input candle interval. For 1m studies, use a 1m CSV and `--timeframe 1m`. If your CSV has a `.source.json` sidecar, keep it alongside the CSV so the engine can verify its declared market and file hash. The legacy `btc_15m_data_2018_to_2026.csv` is marked as mixed and is rejected for new runs. See the [timeframe rules](docs/TIMEFRAME_ACCURACY_FA.md) and [market provenance guide](docs/DATA_MARKET_TRUST_FA.md).

### 4. Run a backtest

```powershell
python -m strategies.example --data-file $candles --timeframe 15m --start 2025-01-01 --end 2025-04-01 --no-show-chart --output-dir outputs/example/first_backtest
```

Example is a teaching template: it emits one long entry and one exit after a configurable holding period. It demonstrates the execution contract rather than a researched trading edge.

Inspect reports in `outputs/example/first_backtest/`. `--no-show-chart` saves charts without opening a window; `--no-chart` disables automatic chart generation. Use `--no-excel` to skip Excel, `--verbose` for trade details or `--quiet` for file-only runs.

### 5. Compare parameter sets

```powershell
python optimize.py --strategy example --mode grid --profile focused --data-file $candles --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-04-01 --workers 1 --excel-top 0 --output-dir outputs/example/first_grid
```

This small search compares four holding periods. Review candidate results and selection metadata before replaying exported parameters. Larger searches can use more worker processes; see the [optimization quick start](docs/OPTIMIZE_QUICKSTART_FA.md) and [research guide](docs/RESEARCH_GUIDE_FA.md).

## How execution works

```mermaid
flowchart TD
    Data["OHLCV and indicator warmup"] --> Strategy["Strategy decisions"]
    Strategy --> Runner["BacktestRunner"]
    Runner --> Execution["Shared execution and accounting"]
    Execution --> Reports["Metrics, ledgers and charts"]
    Reports --> Search["Parameter search and validation"]
    Search --> Strategy
```

- A closed candle `i` generates a signal; standard signal orders fill at candle `i+1` open.
- Protective exits and phased strategies follow their own [documented execution rules](docs/BACKTEST_ENGINE_ARCHITECTURE.md).
- Start is inclusive and end is exclusive. Pre-range warmup initializes indicators without trading.
- Positions still open at the end are marked to the final close. Realized and unrealized results remain distinct.

Strategies own signal rules; the engine owns financial arithmetic. See the [strategy contract](docs/STRATEGY_PLUGIN_GUIDE_FA.md) and [code map](docs/CODE_MAP.md) for implementation details.

## Included strategies

| CLI identifier | Purpose | Source / guide |
|---|---|---|
| `example` | Minimal, copyable teaching strategy | [Authoring guide](docs/STRATEGY_AUTHORING.md) |
| `ma` | Configurable moving-average research strategy | [Source](strategies/ma/) |
| `pulse` | Pulse strategy with a dedicated research workflow | [Guide](docs/PULSE_GUIDE_FA.md) |
| `trend_pullback` | EMA pullback continuation with RSI confirmation, 15m | [Source](strategies/trend_pullback/) |
| `bb_reversion` | Bollinger re-entry with RSI/ADX regime checks, 15m | [Source](strategies/bb_reversion/) |
| `squeeze_breakout` | BB/Keltner compression release and prior-range breakout, 15m | [Source](strategies/squeeze_breakout/) |
| `daily_channel` | Daily BTC spot breakout with 15m execution and ATR risk sizing | [Guide](strategies/daily_channel/README_FA.md) |
| `btc_score` | BTC trend breakout with entry/exit scores and Smart Walk Forward, 15m | [Guide](strategies/btc_score/README_FA.md) |

Package descriptors enable short-name discovery without editing engine aliases. Root strategy modules remain compatibility imports. To add a strategy, start with [Example](docs/STRATEGY_AUTHORING.md) and the [package architecture guide](docs/STRATEGY_ARCHITECTURE_FA.md).

## Reports and research outputs

Backtests share trade CSV, summary, monthly and Excel reporting. Charts use a shared pipeline for PNG, offline HTML and complete JSON. The offline workspace supports linked navigation, panel visibility and resizing, Y scales, grid layouts, normalized overlays and searchable execution events.

Optimization produces candidate results, selection metadata and parameter JSON. Available artifacts depend on the workflow and reporting flags; see the [output reference](docs/UNIFIED_OUTPUTS_FA.md).

| Location | Use |
|---|---|
| `outputs/<strategy>/<campaign>/` | Backtests, optimization studies, reports and checkpoints |
| `outputs/verification/` | Development checks and test logs |
| `outputs/benchmarks/`, `outputs/audits/` | Performance measurements and audits |
| `best/` | Parameter exports, separate from experiment bundles |

Keep each strategy/campaign in its own output directory. See [output layout](outputs/README.md), [chart controls](docs/CHART_WORKSPACE_FA.md) and the [temporal atlas guide](docs/TEMPORAL_ATLAS_FA.md). Existing chart bundles can be refreshed with `python tools/refresh_chart_views.py --directory <chart-directory>`.

## Development

| Location | Contents |
|---|---|
| Repository root | Execution engine, accounting, optimization and CLI entry points |
| `strategies/` | Strategy packages, configuration and strategy-owned search profiles |
| `engine_ui/` | Local Trade Desk application modules |
| `chart_ui/`, `candle_ui/`, `temporal_ui/` | Chart and research interfaces |
| `tests/` | Unit, integration and regression tests |
| `tools/` | Utilities; historical scripts in `tools/history/`, research libraries in `tools/research/` |
| `docs/` | Guides and architecture references |
| `data_candle/` | Local input market data |

For Windows verification, use a short process-local temporary directory and save logs under `outputs/verification/`:

```powershell
New-Item -ItemType Directory -Force outputs/_tmp, outputs/verification | Out-Null
$env:TEMP = (Resolve-Path outputs/_tmp).Path
$env:TMP = $env:TEMP
python -m unittest tests.test_example_strategy tests.test_strategy_plugins -v *> outputs/verification/smoke-tests.log
```

For the full Python suite:

```powershell
python -m unittest discover -s tests -t . -v *> outputs/verification/unittest.log
```

## Further reading

| Goal | Guide |
|---|---|
| Use the project in Persian | [Project manual](docs/README_FA.md) |
| Write a new strategy | [Strategy authoring](docs/STRATEGY_AUTHORING.md) |
| Study raw candles | [Standalone candle study](docs/CANDLE_STUDY_FA.md) |
| Understand the 15m research strategies | [Research strategies](docs/RESEARCH_STRATEGIES_15M_FA.md) |
| Plan validation and holdout studies | [Research guide](docs/RESEARCH_GUIDE_FA.md) |
| Browse all documentation | [Documentation index](docs/README.md) |

This is a backtesting and research system. Live trading requires a separate exchange adapter and state reconciliation. Historical results do not establish future performance.

## Author

[Navid Nouraei](https://github.com/nvdiw) builds Python backend tools and trading software. His related Django project, [Magnal](https://www.magnal.ir), manages exchange accounts, execution state and reporting.
