# Generated outputs

Backtests and campaigns belong under `outputs/<strategy>/`:

- `backtest/`: standalone replay, shared reports and chart bundles.
- `optimize/<campaign>/`: optimizer state, checkpoints, candidate evidence and reports.
- `ma/important/`: existing MA important studies.
- `ma/final test/`: existing MA final studies, including the leverage-five and
  important-versus-final comparisons. The former repository-root `final test/`
  directory was moved here.

All new experiment outputs, including ad hoc research scripts and run logs,
must stay beneath this directory. Do not create campaign folders or generated
test logs at the repository root. Parameter exports in `best/` are separate
from experiment output.

Use `outputs/verification/`, `outputs/benchmarks/` or `outputs/audits/` for temporary
development runs. Their contents are generated and ignored by Git. Keep durable
test fixtures in `tests/fixtures/`; keep historical reports in `docs/history/`.
Development test logs belong in `outputs/verification/test_logs/`.

Do not delete a campaign directory while it is running or when you need its saved
parameters, evidence or resume state. Local market datasets live in `data_candle/`.
