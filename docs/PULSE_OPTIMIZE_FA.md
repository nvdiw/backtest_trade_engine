# Pulse optimization

All optimization runs through `optimize.py`.

```powershell
python optimize.py pulse --timeframe 1m --cycles 300 --output-dir outputs/pulse/optimize/pulse_expanded_1m
python optimize.py pulse --timeframe 15m --data-file data_candle/btc_15m_data_2018_to_2026.csv --cycles 300 --output-dir outputs/pulse/optimize/pulse_expanded_15m
python optimize.py pulse --list-profiles
python optimize.py pulse --profile full --list-params
python optimize.py pulse --dry-run
```

`quality` is the default Auto profile. Both `quality` and `full` expose 30 independent decisions per side (60 total), plus `enable_long` and `enable_short`. For example, `long_leverage` and `short_leverage` each search 1, 2, 3, 5, 8, 10, 20, 30, 50, 75 and 100. Risk, margin allocation and exposure are independent per side too. Actual position size can be constrained by risk or exposure even when leverage changes.

New independent entry settings:

- `long_min_close_location` / `short_min_close_location`: minimum close location toward the favorable end of the signal candle, 0..1.
- `long_min_body_ratio` / `short_min_body_ratio`: minimum directional body divided by candle range, 0..1. A positive threshold also requires a candle body in the trade direction.
- `long_max_breakout_distance_atr` / `short_max_breakout_distance_atr`: reject a close too far beyond the breakout boundary, measured in ATR; 0 disables.
- `long_breakout_channel_wick_weight` / `short_breakout_channel_wick_weight`: 1 uses prior candle extremes, 0 uses prior closes, and intermediate values blend each prior close toward its extreme before constructing the channel.

New independent exit settings:

- `long_take_profit_r` / `short_take_profit_r`: close-confirmed profit target in initial stop-distance units R; 0 disables.
- `long_profit_protect_activation_r` / `short_profit_protect_activation_r`: best close-price progress required before profit protection activates.
- `long_profit_giveback_r` / `short_profit_giveback_r`: exit when close-price gain falls this many R below its best observed close-price gain after activation; 0 disables.

Targets and profit protection generate next-open market exits. They do not assume an intrabar target fill or guaranteed profit. Protective stops and liquidation retain execution priority. Existing trailing, breakeven, failed-breakout and stagnation exits remain available. Shared names remain accepted in parameter files as fallbacks when the directional override is null. New filters and exits default off to preserve older parameter-file behavior.

New 1m Auto campaigns require an average of 10 closed trades per day across both directions in each selection stage. Set `--auto-min-trades-per-day 20` for 20, or `0` to disable. This is a selection constraint, not a quota, cap, or guarantee of daily activity. The 15m default is 0. Drawdown, costs and directional evidence requirements remain active.

Pulse continuous refinement is enabled. Every Auto proposal batch with parents includes global exploration, crossover, coordinated broad mutations and local refinement. Signal/filter/exit ranges can expand progressively within explicit domain limits; singleton values stay fixed and sizing ranges are not expanded.

Use a fresh output directory to adopt the expanded profiles. Resume preserves the saved grid and frequency policy:

```powershell
python optimize.py resume outputs/pulse/optimize/pulse_expanded_1m --cycles 20
```

More search options and more trades do not establish better out-of-sample returns. The earlier one-week smoke comparison increased trade frequency but lost money after costs; no profitable parameter set is asserted here.
