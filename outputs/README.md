# Generated outputs

Backtests and campaigns belong under `outputs/<strategy>/`:

- `backtest/`: standalone replay, shared reports and chart bundles.
- `optimize/<campaign>/`: optimizer state, checkpoints, candidate evidence and reports.

Use `outputs/verification/`, `outputs/benchmarks/` or `outputs/audits/` for temporary
development runs. Their contents are generated and ignored by Git. Keep durable
test fixtures in `tests/fixtures/`; keep historical reports in `docs/history/`.

Do not delete a campaign directory while it is running or when you need its saved
parameters, evidence or resume state. Local market datasets live in `data_candle/`.
