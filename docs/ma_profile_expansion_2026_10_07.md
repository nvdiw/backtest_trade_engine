# MA search ranges from the 2026-10-07 campaign

Source: `outputs/ma/optimize/2026_10_07_full_no_monthly/auto_report.xlsx`,
`Parameter Importance!A1:F211` and `Parameter Compare!A1:F211`.
The source workbook and campaign outputs are unchanged.

`ma_full.json`: expanded 84 numeric arrays; retained every original value.
All boolean arrays, execution assumptions, chart settings, and fixed singletons are unchanged.
The disabled monthly-control numeric ranges are unchanged.
Config-owned legal domains admit the new values, including their directional aliases.
Existing directional indicator choices remain legal. Other profiles and runtime defaults are unchanged.

`ma_focused.json`: 43 numeric search dimensions, selected as the first 40
active numeric parameters in the report ranking, plus any missing entry/exit score thresholds
for both directions. The four disabled monthly switches are fixed to the same `[false]`
values as full. Other switches inherit the selected base configuration.

The report ranks by learned mutation weight. Effect measures association with the objective
across 500 samples; neither weight nor effect proves a causal improvement or identifies a
best value. Existing values and the top-five reported values remain available.

The saved campaign winner has `scale_enabled=false`, `rsi_enabled=false`, both ADX entry
filters off, and both volume filters off. RSI/scale dimensions and disabled entry-filter
dependents are therefore excluded from focused, even when their reported importance is high.
Their numeric ranges are still expanded in full for experiments where they are active.
No master switch is enabled by this change. A different base may change which dimensions
are active; this focused selection is tailored to the supplied campaign.

## Focused selection

| Report rank | Parameter | Effect | Weight | Old choices | New choices | New range |
|---|---|---:|---:|---:|---:|---|
| 1 | `long_ma_distance_threshold` | 0.214949 | 0.015640 | 9 | 25 | 0.0002–0.008 |
| 3 | `long_sharp_move_lookback_candles` | 0.102535 | 0.013398 | 7 | 32 | 50–2000 |
| 5 | `long_entry_late_penalty` | 0.120568 | 0.012307 | 5 | 9 | 0–8 |
| 6 | `short_exit_score_loss_guard_2` | 0.081193 | 0.011948 | 4 | 9 | 0–8 |
| 8 | `long_post_cross_penalty_candles` | 0.128013 | 0.011651 | 5 | 44 | 0–60 |
| 11 | `short_ma_50_period` | 0.135083 | 0.010261 | 8 | 24 | 20–150 |
| 12 | `long_safe_leverage_balance_pct_low` | 0.066879 | 0.010024 | 4 | 11 | 40–90 |
| 15 | `long_ma_100_period` | 0.122434 | 0.008694 | 7 | 26 | 50–300 |
| 17 | `short_safe_leverage_high` | 0.093617 | 0.008644 | 5 | 11 | 1–12 |
| 18 | `long_period_adx` | 0.072093 | 0.008566 | 7 | 28 | 5–40 |
| 19 | `short_safe_leverage_balance_pct_high` | 0.063333 | 0.008295 | 4 | 9 | 60–100 |
| 20 | `short_max_open_trades` | 0.073254 | 0.007942 | 4 | 7 | 1–8 |
| 25 | `long_ma_200_period` | 0.050708 | 0.006377 | 7 | 24 | 100–600 |
| 26 | `short_ema_16_period` | 0.077266 | 0.006370 | 8 | 31 | 5–50 |
| 27 | `long_ema_16_period` | 0.068143 | 0.006098 | 8 | 31 | 5–50 |
| 28 | `long_trail_activate_pct` | 0.045483 | 0.005512 | 6 | 17 | 0.001–0.04 |
| 29 | `long_ma_50_period` | 0.052854 | 0.005457 | 8 | 24 | 20–150 |
| 30 | `long_adx_exit_threshold` | 0.022749 | 0.005347 | 6 | 31 | 6–36 |
| 34 | `short_entry_atr_threshold` | 0.011005 | 0.005271 | 7 | 24 | 0.3–2.25 |
| 36 | `long_late_entry_ema_pct` | 0.014703 | 0.005218 | 6 | 18 | 0.0005–0.02 |
| 38 | `long_entry_score_threshold` | 0.035217 | 0.005169 | 7 | 16 | 3–18 |
| 40 | `short_ma_200_period` | 0.020079 | 0.004992 | 7 | 24 | 100–600 |
| 41 | `short_ma_100_period` | 0.028956 | 0.004945 | 7 | 26 | 50–300 |
| 42 | `short_sharp_move_threshold_pct` | 0.041722 | 0.004934 | 7 | 25 | 2–30 |
| 43 | `short_late_entry_ema_pct` | 0.022920 | 0.004929 | 6 | 18 | 0.0005–0.02 |
| 45 | `long_candle_move_threshold` | 0.026845 | 0.004880 | 7 | 18 | 0.0005–0.025 |
| 48 | `short_trail_activate_pct` | 0.034279 | 0.004855 | 6 | 17 | 0.001–0.04 |
| 49 | `short_entry_score_ma_distance_or_candle` | 0.014612 | 0.004829 | 3 | 9 | 0–8 |
| 50 | `short_late_entry_body_ratio` | 0.020429 | 0.004802 | 5 | 16 | 0.1–1.6 |
| 52 | `short_sharp_move_lookback_candles` | 0.026431 | 0.004740 | 7 | 32 | 50–2000 |
| 53 | `long_exit_score_loss_guard_2` | 0.014943 | 0.004717 | 4 | 9 | 0–8 |
| 55 | `long_post_cross_penalty_score` | 0.016024 | 0.004699 | 6 | 11 | 0–10 |
| 56 | `short_adx_exit_threshold` | 0.020100 | 0.004692 | 6 | 31 | 6–36 |
| 57 | `long_sharp_move_threshold_pct` | 0.025864 | 0.004690 | 7 | 25 | 2–30 |
| 58 | `short_period_atr` | 0.026820 | 0.004667 | 7 | 28 | 5–40 |
| 61 | `long_exit_score_ema_slope` | 0.024149 | 0.004606 | 4 | 9 | 0–8 |
| 62 | `short_impulse_lookback` | 0.033015 | 0.004602 | 6 | 17 | 1–20 |
| 64 | `short_period_atr_ma` | 0.016524 | 0.004571 | 7 | 32 | 3–50 |
| 66 | `short_ma_distance_threshold` | 0.017488 | 0.004562 | 9 | 25 | 0.0002–0.008 |
| 68 | `long_safe_leverage_high` | 0.028152 | 0.004558 | 5 | 11 | 1–12 |
| 150 | `long_exit_score_threshold` | 0.010420 | 0.003712 | 7 | 14 | 2–15 |
| 137 | `short_entry_score_threshold` | 0.015183 | 0.003847 | 7 | 16 | 3–18 |
| 180 | `short_exit_score_threshold` | 0.004023 | 0.003262 | 7 | 14 | 2–15 |

## Run a new focused experiment

Use the saved winner as the base so omitted numeric settings and switches retain
the measured configuration. Search dimensions still use the new focused arrays.
Use a new output directory: changing the profile invalidates resume fingerprints.

```powershell
python optimize.py --strategy ma --profile focused --auto `
  --params-file outputs/ma/optimize/2026_10_07_full_no_monthly/best_params.json `
  --start 2023-09-01 --end 2026-09-01 `
  --output-dir outputs/ma/optimize/2026_10_07_focused_expanded
```

The profile name is `focused`, not `focus`. These changes expand selectable values;
they do not allow the optimizer to interpolate or extrapolate beyond JSON choices.
No full optimization/backtest has been run as part of this profile update.
