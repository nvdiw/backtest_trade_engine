# Backtest Trade Engine

Candle-by-candle backtesting and parameter optimization in Python. Strategies emit trading decisions; the shared engine handles execution, position sizing, fees, margin, liquidation and reporting.

**[دفترچهٔ فارسی پروژه](docs/README_FA.md) · [آموزش EMA 14 / SMA 50 و Optimize](docs/EMA_CROSS_TUTORIAL_FA.md) · [Documentation index](docs/README.md)**

## Start here

| Goal | Entry point |
|---|---|
| Write your first strategy on 1m or 15m candles | [Executable EMA/SMA tutorial](docs/EMA_CROSS_TUTORIAL_FA.md) |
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
python ema_cross_strategy.py --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --start 2025-01-01 --end 2025-04-01 --output-dir outputs/ema_cross/demo
python optimize.py --strategy ema_cross_strategy:ema_cross_strategy --list-profiles
python optimize.py --strategy ema_cross_strategy:ema_cross_strategy --mode grid --profile focused --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-04-01 --workers 1 --output-dir outputs/ema_cross/grid
```

Choose dates covered by your CSV. For 1m, supply a 1m CSV and `--timeframe 1m`; this flag validates spacing, it does not resample data. The tutorial grid evaluates nine period combinations. The EMA example is long-only, with no scale-ins or signal stop-loss; it is an educational starting point, not a profitability claim.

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
| `ema_cross_strategy.py` | Small EMA 14 / SMA 50 learning example | `ema_cross_strategy:ema_cross_strategy` |
| `example_strategy.py` | Deterministic candle-index contract fixture | `example_strategy:example_strategy` |
| `ma_strategy.py` | Configurable MA research strategy | `ma` |
| `pulse_strategy.py` | Pulse strategy and dedicated research workflow | `pulse` |
| `rsi_strategy.py` | RSI plugin | See its public API and [plugin guide](docs/STRATEGY_PLUGIN_GUIDE_FA.md) |

Backtests use shared trade CSV, summary, monthly and Excel reporting. The EMA CLI also saves `result.json`; it does not open an interactive price chart. Optimization writes candidate results, selection metadata and parameter JSON. Inspect winner status before replaying parameters. See [outputs](docs/UNIFIED_OUTPUTS_FA.md) and [tutorial output reference](docs/EMA_CROSS_TUTORIAL_FA.md#خواندن-خروجی).

## Development

```sh
python -m unittest tests.test_ema_cross_strategy tests.test_example_strategy tests.test_strategy_plugins -v
python -m unittest discover -s tests -t . -v
```

| Directory | Contents |
|---|---|
| Repository root | Engine, strategy plugins and command entry points |
| `param_grids/` | JSON search profiles |
| `docs/` | Current guides and explicitly identified historical reports |
| `tests/` | Unit, integration and regression tests |
| `tools/` | Audit and benchmark utilities |
| `data_candle/` | Local market data |
| `outputs/` | Generated reports and checkpoints |

The project is a backtesting/research system. A live bot needs a separate exchange adapter and state reconciliation. Backtest results do not establish future performance.
