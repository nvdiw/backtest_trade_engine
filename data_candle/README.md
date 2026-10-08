# Local market data

Supply your own OHLCV CSV files here. Market data is intentionally ignored by Git.
Required columns: `Open time`, `Close time`, `Open`, `High`, `Low`, `Close`, `Volume`.
Use UTC timestamps and consistent candle intervals. A candle's inclusive close
timestamp is the next candle boundary minus one millisecond.

Select a dataset with `--data-file PATH` and validate its interval with
`--timeframe 1m` or `--timeframe 15m`. See
[data and timeframe rules](../docs/TIMEFRAME_ACCURACY_FA.md).
