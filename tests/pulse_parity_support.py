"""Deterministic inputs for the frozen, pre-migration Pulse oracle."""
import numpy as np
import pandas as pd


CASES = {
    'base': {},
    'short': {'enable_long': False},
    'long': {'enable_short': False},
    'trailing': {'trailing_stop_atr_mult': 1.5, 'trailing_activation_r': .5},
    'breakeven': {'breakeven_activation_r': .5},
    'failure': {'failed_breakout_bars': 6},
    'stagnation': {'stagnation_exit_bars': 5, 'stagnation_min_progress_r': 1},
    'trend': {'trend_ma_bars': 20, 'trend_exit_confirm_bars': 2},
    'target': {'take_profit_r': 1, 'profit_giveback_r': .5},
    'retest': {'entry_confirmation_bars': 2, 'entry_retest_bars': 6},
    'daily': {'daily_loss_limit_percent': .2, 'max_entries_per_day': 3},
    'sizing': {'leverage': 5, 'trade_amount_percent': .2, 'risk_per_trade': .01,
               'max_gross_exposure': 3, 'quantity_step': .001, 'funding_rate_per_8h': .001},
    'liquidation': {'leverage': 10, 'trade_amount_percent': .2},
    'mtf': {'signal_timeframe_minutes': 5, 'signal_ema_period': 30,
            'max_hold_minutes': 60, 'take_profit_r': 1.5},
}


def write_candles(path):
    rng = np.random.default_rng(91823)
    n = 5000
    close = 100 * np.exp(np.cumsum(rng.normal(0, .002, n)))
    opening = np.r_[close[0], close[:-1]]
    opening[1000] *= .75
    opening[3000] *= 1.25
    times = pd.date_range('2025-01-30 12:00', periods=n, freq='min').to_numpy()
    times[2500:] += np.timedelta64(3, 'm')
    frame = pd.DataFrame({'Open time': times, 'Close time': times + np.timedelta64(59999, 'ms'),
        'Open': opening, 'Close': close,
        'High': np.maximum(opening, close) + rng.uniform(.01, .12, n),
        'Low': np.minimum(opening, close) - rng.uniform(.01, .12, n),
        'Volume': rng.uniform(.2, 3, n)})
    frame.to_csv(path, index=False)


def run_case(function, path, tune):
    return function(dict(optimize=True, breakout_lookback_bars=15, max_hold_bars=20,
                         **tune), start=0, end=5000, data_file=path, trace=True)


def run_protection_case(function, path, side, scenario):
    from tests.test_pulse_strategy import candles
    from market_data import clear_market_data_cache
    from trade_engine import TradeEngine
    frame = candles()
    if scenario == 'gap_liquidation':
        frame.loc[23:, ['Open', 'High', 'Low', 'Close']] = [50., 51., 49., 50.]
    elif scenario == 'gap_stop':
        frame.loc[23, ['Open', 'High', 'Low', 'Close']] = [100., 111., 50., 110.]
    else:
        frame.loc[22, 'Low'] = 50.
    if side == 'short':
        before = frame.copy()
        frame['Open'], frame['Close'] = 200-before.Open, 200-before.Close
        frame['High'], frame['Low'] = 200-before.Low, 200-before.High
    frame.to_csv(path, index=False)
    clear_market_data_cache()
    TradeEngine.load_market_data.cache_clear()
    return function(dict(optimize=True, leverage=3., breakout_lookback_bars=20,
                         max_hold_bars=3), 0, len(frame), data_file=path, trace=True)
