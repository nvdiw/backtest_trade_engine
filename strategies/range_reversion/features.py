"""Causal price-box features; no sizing, financial arithmetic or exports."""
import numpy as np
import pandas as pd

from indicators import (rolling_extreme, adx_wilder, stochastic_oscillator,
                        choppiness_index, bollinger, efficiency_ratio, rsi_wilder)


def prepare_rejection_features(market, cfg):
    """Prior-candle bands/regime, closed-candle RSI; reset at every data gap.

    Reuse indicators.py. Mask the efficiency helper's zero-filled warmup so an
    incomplete or newly restarted history cannot be mistaken for a flat range.
    """
    times = market['history_open_time_ns']
    close = np.asarray(market['history_close_prices'], dtype=float)
    edges = np.r_[0, np.flatnonzero(np.diff(times) != 900_000_000_000)+1, len(times)]
    names = ('rejection_mean', 'rejection_upper', 'rejection_lower',
             'rejection_efficiency', 'rejection_rsi', 'rejection_mean_change')
    output = {name: np.full(len(times), np.nan) for name in names}
    if cfg.use_rejection_structure:
        output.update({name: np.full(len(times), np.nan) for name in
                       ('rejection_structure_low', 'rejection_structure_high', 'rejection_width_growth')})
    for start, end in zip(edges[:-1], edges[1:]):
        prices = close[start:end]
        middle, upper, lower = bollinger(prices, cfg.bb_period, cfg.bb_std_mult)
        prior = lambda values: np.r_[np.nan, values[:-1]] if len(values) else values
        middle, upper, lower = map(prior, (middle, upper, lower))
        efficiency = efficiency_ratio(prices, cfg.rejection_efficiency_period)
        efficiency[:cfg.rejection_efficiency_period] = np.nan
        efficiency = prior(efficiency)
        change = pd.Series(middle).diff(cfg.slope_lookback).to_numpy()
        for key, values in dict(rejection_mean=middle, rejection_upper=upper,
            rejection_lower=lower, rejection_efficiency=efficiency,
            rejection_rsi=rsi_wilder(prices, cfg.rejection_rsi_period),
            rejection_mean_change=change).items():
            output[key][start:end] = values
        if cfg.use_rejection_structure:
            output['rejection_structure_low'][start:end] = rolling_extreme(
                market['history_low_prices'][start:end], cfg.rejection_structure_lookback,
                maximum=False, prior=False)
            output['rejection_structure_high'][start:end] = rolling_extreme(
                market['history_high_prices'][start:end], cfg.rejection_structure_lookback,
                prior=False)
            width = upper-lower
            previous_width = pd.Series(width).shift(cfg.slope_lookback).to_numpy()
            output['rejection_width_growth'][start:end] = np.divide(width, previous_width,
                out=np.full(len(width), np.nan), where=previous_width > 0)
    return {key: values[market['warmup_offset']:] for key, values in output.items()}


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
