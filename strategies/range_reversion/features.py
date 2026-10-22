"""Causal price-box features; no sizing, financial arithmetic or exports."""
import numpy as np
import pandas as pd

from indicators import rolling_extreme, adx_wilder, stochastic_oscillator, choppiness_index


def prepare_oscillator_features(market, cfg):
    """Align reusable indicators to the run; restart all windows at data gaps."""
    times = market['history_open_time_ns']
    arrays = [np.asarray(market['history_'+key+'_prices'], dtype=float)
              for key in ('high', 'low', 'close')]
    edges = np.r_[0, np.flatnonzero(np.diff(times) != 900_000_000_000)+1, len(times)]
    output = {key: np.full(len(times), np.nan) for key in ('stoch_k', 'stoch_d', 'choppiness')}
    for start, end in zip(edges[:-1], edges[1:]):
        high, low, close = [values[start:end] for values in arrays]
        output['stoch_k'][start:end], output['stoch_d'][start:end] = stochastic_oscillator(
            high, low, close, cfg.stoch_period, cfg.stoch_smooth, cfg.stoch_signal_period)
        output['choppiness'][start:end] = choppiness_index(high, low, close, cfg.chop_period)
    return {key: values[market['warmup_offset']:] for key, values in output.items()}


def prepare_box_features(market, period):
    times = market['history_open_time_ns']
    high, low, close = (np.asarray(market['history_'+key+'_prices'], dtype=float)
                        for key in ('high', 'low', 'close'))
    # Restart the rolling window at a missing candle, just as shared indicators do.
    interval = pd.Timedelta(minutes=15).value
    edges = np.r_[0, np.flatnonzero(np.diff(times) != interval)+1, len(times)]
    output = {key: np.full(len(times), np.nan) for key in
              ('range_upper', 'range_lower', 'range_middle', 'range_efficiency')}
    for start, end in zip(edges[:-1], edges[1:]):
        upper = rolling_extreme(high[start:end], period)
        lower = rolling_extreme(low[start:end], period, maximum=False)
        prices = pd.Series(close[start:end])
        distance = prices.shift(1).diff(period).abs()
        path = prices.diff().abs().shift(1).rolling(period).sum()
        efficiency = (distance/path.replace(0, np.nan)).mask(path == 0, 0.).to_numpy()
        for key, values in dict(range_upper=upper, range_lower=lower,
                                range_middle=(upper+lower)/2, range_efficiency=efficiency).items():
            output[key][start:end] = values
    return {key: values[market['warmup_offset']:] for key, values in output.items()}


def prepare_daily_regime_features(market, adx_period=14, efficiency_period=20):
    """Map yesterday's completed daily regime to today's intraday candles."""
    times = pd.to_datetime(market['history_open_time_ns'], unit='ns')
    frame = pd.DataFrame({key: market['history_'+key+'_prices'] for key in ('high', 'low', 'close')}, index=times)
    daily = frame.resample('1D').agg({'high': 'max', 'low': 'min', 'close': 'last'})
    valid = frame.close.resample('1D').count().to_numpy() == 96
    edges = np.flatnonzero(np.diff(np.r_[False, valid, False]))
    adx, efficiency = np.full(len(daily), np.nan), np.full(len(daily), np.nan)
    for start, end in zip(edges[::2], edges[1::2]):
        chunk = daily.iloc[start:end]
        if len(chunk) < 2:
            continue
        adx[start:end] = adx_wilder(chunk.high.to_numpy(), chunk.low.to_numpy(), chunk.close.to_numpy(), adx_period)
        prices = chunk.close.reset_index(drop=True)
        path = prices.diff().abs().rolling(efficiency_period).sum()
        efficiency[start:end] = (prices.diff(efficiency_period).abs()/path.replace(0, np.nan)).mask(path == 0, 0.)
    output = {}
    for name, values in (('daily_adx', adx), ('daily_efficiency', efficiency)):
        previous_day = pd.Series(values, index=daily.index).shift(1)
        output[name] = previous_day.reindex(times.normalize()).to_numpy()[market['warmup_offset']:]
    return output
