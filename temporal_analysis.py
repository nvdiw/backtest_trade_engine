"""Descriptive calendar research, independent of signals and execution policy.

All market statistics use complete, equal-duration OHLCV windows. Trade P/L
is attributed as a whole to entry or exit cohorts, never split or compounded.
"""
from dataclasses import asdict, dataclass
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from temporal_research import (enrich_candles, extended_market_metrics, extended_trade_metrics,
    threshold_evidence, distributions, period_profiles, trade_events_and_conditions, extremes)


WEEKDAYS = {5: 'شنبه', 6: 'یکشنبه', 0: 'دوشنبه', 1: 'سه‌شنبه',
            2: 'چهارشنبه', 3: 'پنجشنبه', 4: 'جمعه'}


class TemporalDataUnavailable(ValueError):
    """A valid run is too short to contain complete reporting windows."""


@dataclass(frozen=True)
class TemporalConfig:
    timezone: str = 'UTC'
    interval_minutes: int = 15
    sharp_percentile: float = 90.
    relative_multiple: float = 1.5
    atr_period: int = 20
    minimum_candles: int = 30
    minimum_days: int = 5
    minimum_months: int = 3
    minimum_trades: int = 10

    def __post_init__(self):
        ZoneInfo(self.timezone)
        for name in ('interval_minutes', 'atr_period', 'minimum_candles', 'minimum_days', 'minimum_months', 'minimum_trades'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f'{name} must be a positive integer')
        if self.interval_minutes > 1440 or 1440 % self.interval_minutes:
            raise ValueError('interval_minutes must divide one day')
        if not math.isfinite(self.sharp_percentile) or not 0 < self.sharp_percentile < 100:
            raise ValueError('sharp_percentile must lie between 0 and 100')
        if not math.isfinite(self.relative_multiple) or self.relative_multiple <= 0:
            raise ValueError('relative_multiple must be positive and finite')


@dataclass(frozen=True)
class CalendarDimension:
    key: str
    title: str
    columns: tuple


# New calendar cuts register here; accounting and strategy code stay untouched.
DIMENSIONS = (
    CalendarDimension('half', 'نیمهٔ ماه', ('half',)),
    CalendarDimension('weekday', 'روز هفته', ('weekday',)),
    CalendarDimension('hour', 'ساعت روز', ('hour',)),
    CalendarDimension('slot', 'بازهٔ زمانی روز', ('slot',)),
    CalendarDimension('month_half', 'نیمه‌ها در تک‌تک ماه‌ها', ('month', 'half')),
    CalendarDimension('month', 'ماه‌به‌ماه', ('month',)),
    CalendarDimension('month_of_year', 'ماه سال', ('month_of_year',)),
    CalendarDimension('day', 'روز ماه', ('day',)),
    CalendarDimension('year', 'سال', ('year',)),
    CalendarDimension('half_weekday', 'نیمهٔ ماه × روز هفته', ('half', 'weekday')),
    CalendarDimension('half_slot', 'نیمهٔ ماه × بازهٔ زمانی', ('half', 'slot')),
    CalendarDimension('weekday_slot', 'روز هفته × بازهٔ زمانی', ('weekday', 'slot')),
    CalendarDimension('week', 'هفته‌به‌هفته؛ شروع شنبه', ('week',)),
    CalendarDimension('week_of_month', 'هفتهٔ ماه؛ بازه‌های هفت‌روزه', ('week_of_month',)),
    CalendarDimension('session', 'بخش‌های شش‌ساعتهٔ روز', ('session',)),
    CalendarDimension('month_weekday', 'روزهای هفته در تک‌تک ماه‌ها', ('month', 'weekday')),
)


def utc_timestamp(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp):
        raise ValueError('timestamp cannot be missing')
    return stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')


def _local_boundary(value, timezone):
    """First valid instant of a local date, including midnight DST transitions."""
    return pd.Timestamp(value).tz_localize(timezone, nonexistent='shift_forward', ambiguous=True)


def _calendar(frame, timestamps, minutes):
    local = pd.DatetimeIndex(timestamps)
    frame['date'] = local.strftime('%Y-%m-%d')
    frame['month'] = local.strftime('%Y-%m')
    frame['year'] = local.year.astype(int)
    frame['month_of_year'] = local.month.astype(int)
    frame['day'] = local.day.astype(int)
    frame['half'] = np.where(local.day <= 15, 1, 2)
    # Saturday-first ordering is explicit and independent of the OS locale.
    frame['weekday'] = ((local.dayofweek - 5) % 7).astype(int)
    naive_dates = local.tz_localize(None).normalize()
    frame['week'] = (naive_dates - pd.to_timedelta(frame['weekday'].to_numpy(), unit='D')).strftime('%Y-%m-%d')
    frame['week_of_month'] = ((local.day - 1) // 7 + 1).astype(int)
    frame['session'] = (local.hour // 6).astype(int)
    frame['hour'] = local.hour.astype(int)
    frame['slot'] = ((local.hour * 60 + local.minute) // minutes * minutes).astype(int)
    return frame


def _native_interval(market, opened):
    declared = market.get('timeframe')
    if declared and str(declared).lower() not in ('auto', 'infer'):
        interval = pd.Timedelta(declared)
    elif len(opened) > 1:
        interval = pd.Series(opened[1:] - opened[:-1]).mode().iloc[0]
    else:
        raise TemporalDataUnavailable('A timeframe is required for a one-candle temporal analysis')
    if interval <= pd.Timedelta(0) or interval.value % pd.Timedelta(minutes=1).value:
        raise ValueError('Temporal analysis requires candles of at least one whole minute')
    return interval


def prepare_market(market, config, *, start=None, end=None):
    """Exclude warmup/future data and incomplete resampling bins, without imputation."""
    opened = pd.DatetimeIndex(pd.to_datetime(market['open_times'], utc=True, format='mixed', errors='raise'))
    if opened.empty or opened.hasnans or not opened.is_monotonic_increasing or opened.has_duplicates:
        raise ValueError('Temporal market timestamps must be nonempty, ordered and unique')
    interval = _native_interval(market, opened)
    # Pandas 3 datetime indexes can use microseconds; normalize explicitly.
    ns = opened.as_unit('ns').asi8
    delta = np.diff(ns)
    if np.any(delta % interval.value):
        raise ValueError('Market gaps must be whole multiples of the native candle interval')
    lower = utc_timestamp(start) if start is not None else opened[0]
    upper = utc_timestamp(end) if end is not None else opened[-1] + interval
    if upper <= lower:
        raise ValueError('Temporal end must be after start')
    selected = (opened >= lower) & (opened + interval <= upper)
    mapping = {'open': 'open_prices', 'high': 'high_prices', 'low': 'low_prices',
               'close': 'close_prices', 'volume': 'volume_prices'}
    volume_available = 'volume_prices' in market
    frame = pd.DataFrame({name: np.asarray(market[key], dtype=float)
                          for name, key in mapping.items() if key in market}, index=opened)
    if not volume_available:
        frame['volume'] = np.nan
    frame = frame.loc[selected].copy()
    if frame.empty:
        raise TemporalDataUnavailable('No complete market candles in the temporal analysis window')
    values = frame[['open', 'high', 'low', 'close']].to_numpy()
    valid = (np.isfinite(values).all(axis=1) & (frame[['open', 'high', 'low', 'close']] > 0).all(axis=1)
             & (frame.high >= frame[['open', 'close', 'low']].max(axis=1))
             & (frame.low <= frame[['open', 'close', 'high']].min(axis=1)))
    if volume_available:
        valid &= np.isfinite(frame.volume) & (frame.volume >= 0)
    if not valid.all():
        raise ValueError(f'Invalid OHLCV for temporal analysis at {frame.index[~valid][0]}')
    native_count = len(frame)
    native_minutes = int(interval.total_seconds() // 60)
    minutes = max(native_minutes, config.interval_minutes)
    if minutes % native_minutes or 1440 % minutes:
        raise ValueError('Analysis interval must be a whole multiple of native candles and divide one day')
    missing = int(np.sum(np.diff(frame.index.as_unit('ns').asi8) // interval.value - 1))
    frame.index = frame.index.tz_convert(config.timezone)
    clock = frame.index
    if np.any((clock.hour * 60 + clock.minute) % native_minutes) or np.any(clock.second) or np.any(clock.microsecond) or np.any(clock.nanosecond):
        raise TemporalDataUnavailable('Native candle boundaries do not align with this timezone; '
                                      'use finer source candles or a compatible timezone')
    origin = _local_boundary(frame.index[0].date(), config.timezone)
    resampled = frame.resample(f'{minutes}min', origin=origin, closed='left', label='left')
    bars = resampled.agg(dict(open='first', high='max', low='min', close='last', volume='sum'))
    counts = resampled['open'].count()
    expected = minutes // native_minutes
    complete = counts.eq(expected)
    dropped = int(((counts > 0) & ~complete).sum())
    bars = bars.loc[complete].copy()
    if not volume_available:
        bars['volume'] = np.nan
    if bars.empty:
        raise TemporalDataUnavailable('No complete analysis windows; use a smaller analysis interval or a longer range')
    if np.any((bars.index.hour * 60 + bars.index.minute) % minutes):
        raise TemporalDataUnavailable('Analysis windows do not align with the local clock after a timezone transition; '
                                      'use a finer interval or UTC')
    # Gaps reset the causal ATR reference; no interpolated or future observations.
    contiguous = bars.index.to_series().diff().eq(pd.Timedelta(minutes=minutes))
    previous = bars.close.shift().where(contiguous)
    tr = pd.concat([bars.high - bars.low, (bars.high - previous).abs(),
                    (bars.low - previous).abs()], axis=1).max(axis=1)
    segments = (~contiguous).cumsum()
    prior_atr = tr.groupby(segments).transform(lambda x: x.ewm(
        alpha=1 / config.atr_period, adjust=False, min_periods=config.atr_period).mean().shift())
    bars['range_pct'] = (bars.high - bars.low) / bars.open * 100
    bars['body_pct'] = (bars.close - bars.open).abs() / bars.open * 100
    bars['return_pct'] = (bars.close / bars.open - 1) * 100
    bars['true_range_pct'] = tr / bars.open * 100
    bars['efficiency_pct'] = ((bars.close - bars.open).abs() / (bars.high - bars.low).replace(0, np.nan) * 100)
    bars['relative_range'] = tr / prior_atr.replace(0, np.nan)
    threshold = float(bars.range_pct.quantile(config.sharp_percentile / 100))
    bars['sharp'] = (bars.range_pct >= threshold) & (bars.range_pct > 0)
    bars['relative_sharp'] = (bars.relative_range >= config.relative_multiple).where(bars.relative_range.notna())
    bars = enrich_candles(bars, minutes)
    bars = _calendar(bars, bars.index, minutes)
    metadata = dict(native_candles=native_count, native_interval_minutes=native_minutes,
        analysis_candles=len(bars), analysis_interval_minutes=minutes, missing_native_candles=missing,
        incomplete_analysis_windows=dropped, sharp_threshold_pct=threshold, volume_available=volume_available,
        requested_start_utc=lower.isoformat(), requested_end_exclusive_utc=upper.isoformat(),
        start_utc=bars.index[0].tz_convert('UTC').isoformat(),
        end_exclusive_utc=(bars.index[-1] + pd.Timedelta(minutes=minutes)).tz_convert('UTC').isoformat(),
        start_local=bars.index[0].isoformat(),
        end_exclusive_local=(bars.index[-1] + pd.Timedelta(minutes=minutes)).isoformat())
    return bars, metadata


def _number(value):
    return float(value) if pd.notna(value) and math.isfinite(float(value)) else None


def _wilson(successes, total):
    if not total:
        return None, None
    z = 1.959963984540054
    p, z2 = successes / total, z * z
    center = (p + z2 / (2 * total)) / (1 + z2 / total)
    radius = z * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total)) / (1 + z2 / total)
    return max(0., center - radius) * 100, min(1., center + radius) * 100


def market_metrics(frame, config):
    n = len(frame)
    if not n:
        return dict(candles=0, days=0, months=0, sufficient=False)
    daily = frame.groupby('date', observed=True).range_pct.mean()
    relative = frame.relative_sharp.dropna()
    lo, hi = _wilson(int(frame.sharp.sum()), n)
    days, months = int(frame.date.nunique()), int(frame.month.nunique())
    metrics = dict(candles=n, days=days, months=months,
        sufficient=n >= config.minimum_candles and days >= config.minimum_days and months >= config.minimum_months,
        mean_range_pct=float(frame.range_pct.mean()), median_range_pct=float(frame.range_pct.median()),
        p90_range_pct=float(frame.range_pct.quantile(.90)), p95_range_pct=float(frame.range_pct.quantile(.95)),
        max_range_pct=float(frame.range_pct.max()), mean_body_pct=float(frame.body_pct.mean()),
        mean_true_range_pct=float(frame.true_range_pct.mean()), mean_return_pct=float(frame.return_pct.mean()),
        mean_efficiency_pct=_number(frame.efficiency_pct.mean()),
        mean_relative_range=_number(frame.relative_range.mean()),
        sharp_count=int(frame.sharp.sum()), sharp_rate_pct=float(frame.sharp.mean() * 100),
        sharp_wilson_low_pct=lo, sharp_wilson_high_pct=hi,
        relative_samples=len(relative), relative_sharp_rate_pct=_number(relative.mean() * 100),
        up_rate_pct=float((frame.return_pct > 0).mean() * 100),
        down_rate_pct=float((frame.return_pct < 0).mean() * 100),
        mean_volume=_number(frame.volume.mean()), total_volume=_number(frame.volume.sum(min_count=1)),
        daily_balanced_range_pct=float(daily.mean()))
    metrics.update(extended_market_metrics(frame))
    return metrics


def prepare_trades(rows, config, minutes, result=None):
    columns = ['open_time', 'close_time', 'profit', 'fee_paid', 'amount', 'side']
    trades = pd.DataFrame(list(rows) if rows is not None else [], columns=None)
    supplied = len(trades)
    summaries = 0
    if 'type' in trades:
        summary = trades['type'].astype(str).str.upper().eq('SUMMARY')
        summaries = int(summary.sum())
        trades = trades.loc[~summary].copy()
    if not trades.empty:
        for column in columns:
            if column not in trades:
                trades[column] = np.nan
        for column in ('open_time', 'close_time'):
            trades[column] = pd.to_datetime(trades[column], utc=True, format='mixed', errors='coerce')
        for column in ('profit', 'fee_paid', 'amount'):
            trades[column] = pd.to_numeric(trades[column], errors='coerce')
        trades['fee_paid'] = trades.fee_paid.where(np.isfinite(trades.fee_paid))
        trades['amount'] = trades.amount.where(np.isfinite(trades.amount) & (trades.amount > 0))
        trades['side'] = trades.side.astype(str).str.lower()
        valid = (trades.open_time.notna() & trades.close_time.notna() & (trades.close_time >= trades.open_time)
                 & np.isfinite(trades.profit) & trades.side.isin(('long', 'short')))
        trades = trades.loc[valid].copy()
    else:
        trades = pd.DataFrame(columns=columns)
    profit = float(trades.profit.sum()) if len(trades) else 0.
    expected_count = (result or {}).get('closed_trades')
    expected_profit = (result or {}).get('realized_profit')
    matches = ((expected_count is None or expected_count == len(trades))
               and (expected_profit is None or math.isclose(float(expected_profit), profit, abs_tol=1e-5, rel_tol=1e-6)))
    status = 'unavailable' if rows is None else 'complete' if matches and supplied - summaries == len(trades) else 'partial'
    metadata = dict(status=status, supplied=supplied, ignored_summary_rows=summaries,
        valid=len(trades), rejected=supplied - summaries - len(trades),
        net_profit=profit, expected_closed_trades=expected_count, expected_realized_profit=expected_profit,
        unknown_fee_rows=int(trades.fee_paid.isna().sum()), unknown_margin_rows=int(trades.amount.isna().sum()),
        open_positions=(result or {}).get('open_positions'),
        unrealized_profit=(result or {}).get('unrealized_profit'))
    cohorts = {}
    for basis, timestamp in (('entry', 'open_time'), ('exit', 'close_time')):
        frame = trades.copy()
        local = pd.DatetimeIndex(frame[timestamp]).tz_convert(config.timezone) if len(frame) else pd.DatetimeIndex([], tz=config.timezone)
        cohorts[basis] = _calendar(frame, local, minutes)
    return cohorts, metadata


def trade_metrics(frame):
    n = len(frame)
    if not n:
        return dict(trades=0, net_profit=0., wins=0, losses=0, breakeven=0,
                    win_rate_pct=None, mean_profit=None, median_profit=None, profit_factor=None,
                    total_fees=0., mean_margin_return_pct=None, profitable_months=0, active_months=0)
    profits = frame.profit
    gains, losses = float(profits.clip(lower=0).sum()), float(-profits.clip(upper=0).sum())
    fees = frame.fee_paid
    returns = profits / frame.amount.where(frame.amount > 0) * 100
    monthly = frame.groupby('month', observed=True).profit.sum()
    metrics = dict(trades=n, net_profit=float(profits.sum()), wins=int((profits > 0).sum()),
        losses=int((profits < 0).sum()), breakeven=int((profits == 0).sum()),
        win_rate_pct=float((profits > 0).mean() * 100), mean_profit=float(profits.mean()),
        median_profit=float(profits.median()), profit_factor=gains / losses if losses else 'inf' if gains else None,
        total_fees=float(fees.sum()) if np.isfinite(fees).all() else None,
        mean_margin_return_pct=_number(returns.mean()) if returns.notna().any() else None,
        profitable_months=int((monthly > 0).sum()),
        active_months=len(monthly))
    metrics.update(extended_trade_metrics(frame))
    return metrics


def _key(value):
    return value if isinstance(value, tuple) else (value,)


def _groups(frame, columns):
    return {_key(key): group for key, group in frame.groupby(list(columns), observed=True, sort=True, dropna=False)}


def _label(columns, key, minutes):
    labels = []
    for column, value in zip(columns, key):
        if column == 'half':
            labels.append('روز ۱ تا ۱۵' if value == 1 else 'روز ۱۶ تا پایان ماه')
        elif column == 'weekday':
            labels.append(list(WEEKDAYS.values())[int(value)])
        elif column == 'slot':
            end = int(value) + minutes
            labels.append(f'{int(value)//60:02d}:{int(value)%60:02d}–{end//60:02d}:{end%60:02d}')
        elif column == 'hour':
            labels.append(f'{int(value):02d}:00')
        elif column == 'session':
            labels.append(f'{int(value)*6:02d}:00–{(int(value)+1)*6:02d}:00')
        elif column == 'week':
            labels.append(f'هفتهٔ {value}')
        elif column == 'week_of_month':
            labels.append(f'روز {(int(value)-1)*7+1} تا {min(int(value)*7,31)} ماه')
        else:
            labels.append(str(value))
    return ' · '.join(labels)


def aggregate_dimension(bars, cohorts, config, dimension):
    groups = _groups(bars, dimension.columns)
    trade_groups = {basis: _groups(frame, dimension.columns) for basis, frame in cohorts.items()}
    keys = set(groups)
    for values in trade_groups.values():
        keys.update(values)
    rows = []
    empty_market = bars.iloc[:0]
    month_baseline = bars.groupby('month', observed=True).range_pct.mean()
    overall_range = float(bars.range_pct.mean())
    for key in sorted(keys):
        frame = groups.get(key, empty_market)
        metrics = market_metrics(frame, config)
        monthly = frame.groupby('month', observed=True).range_pct.mean()
        baseline = month_baseline.reindex(monthly.index)
        lift = (monthly / baseline.replace(0, np.nan) - 1) * 100
        metrics.update(months_above_baseline=int((monthly > baseline).sum()),
                       months_compared=len(monthly), median_monthly_lift_pct=_number(lift.median()) if lift.notna().any() else None,
                       range_lift_pct=(metrics['mean_range_pct'] / overall_range - 1) * 100
                       if len(frame) and overall_range > 0 else None)
        trades = {}
        for basis, values in trade_groups.items():
            group = values.get(key, cohorts[basis].iloc[:0])
            trades[basis] = {side: trade_metrics(group if side == 'all' else group[group.side == side])
                             for side in ('all', 'long', 'short')}
        values = {name: int(value) if isinstance(value, np.integer) else value
                  for name, value in zip(dimension.columns, key)}
        rows.append(dict(key='|'.join(map(str, key)), label=_label(dimension.columns, key,
            int(bars.attrs['minutes'])), values=values, market=metrics, trades=trades))
    return rows


def monthly_comparisons(bars, cohorts, config, metadata):
    """Paired, complete calendar months prevent partial-half comparisons."""
    dimension = CalendarDimension('month_half', 'ماه و نیمه', ('month', 'half'))
    rows = aggregate_dimension(bars, cohorts, config, dimension)
    minutes = metadata['analysis_interval_minutes']
    first = bars.index[0]
    last = bars.index[-1] + pd.Timedelta(minutes=minutes)
    for row in rows:
        naive = pd.Timestamp(row['values']['month'] + '-01')
        month = _local_boundary(naive, config.timezone)
        middle = _local_boundary(naive + pd.DateOffset(days=15), config.timezone)
        ending = _local_boundary(naive + pd.offsets.MonthBegin(1), config.timezone)
        start, end = (month, middle) if row['values']['half'] == 1 else (middle, ending)
        expected = int((end - start).total_seconds() / (minutes * 60))
        row['expected_candles'] = expected
        row['coverage_pct'] = row['market']['candles'] / expected * 100
        row['complete'] = bool(first <= start and last >= end and row['market']['candles'] == expected)
    by_month = {}
    for row in rows:
        by_month.setdefault(row['values']['month'], {})[row['values']['half']] = row
    paired = []
    for month, halves in by_month.items():
        if all(h in halves and halves[h]['complete'] for h in (1, 2)):
            a, b = halves[1], halves[2]
            paired.append(dict(month=month,
                range_difference_pct=a['market']['mean_range_pct'] - b['market']['mean_range_pct'],
                sharp_rate_difference_pp=a['market']['sharp_rate_pct'] - b['market']['sharp_rate_pct'],
                entry_profit_first=a['trades']['entry']['all']['net_profit'],
                entry_profit_second=b['trades']['entry']['all']['net_profit']))
    return rows, dict(complete_pairs=len(paired),
        first_sharper_months=sum(r['range_difference_pct'] > 1e-12 for r in paired),
        second_sharper_months=sum(r['range_difference_pct'] < -1e-12 for r in paired),
        tied_months=sum(abs(r['range_difference_pct']) <= 1e-12 for r in paired),
        mean_range_difference_pct=_number(np.mean([r['range_difference_pct'] for r in paired])) if paired else None,
        observations=paired)


def _period_market(bars, rows, column):
    groups = _groups(bars, (column,))
    for row in rows:
        group = groups.get((row['values'][column],))
        if group is None or group.empty:
            continue
        opening, close = float(group.open.iloc[0]), float(group.close.iloc[-1])
        high, low = float(group.high.max()), float(group.low.min())
        row['market'].update(period_open=opening, period_close=close, period_high=high, period_low=low,
            period_return_pct=(close / opening - 1) * 100,
            period_range_pct=(high - low) / opening * 100,
            period_efficiency_pct=abs(close - opening) / (high - low) * 100 if high > low else None)


def analyze_temporal(market, trade_rows=None, *, result=None, config=None, start=None, end=None):
    config = config or TemporalConfig()
    bars, metadata = prepare_market(market, config, start=start, end=end)
    bars.attrs['minutes'] = metadata['analysis_interval_minutes']
    cohorts, journal = prepare_trades(trade_rows, config, bars.attrs['minutes'], result)
    lower = bars.index[0]
    upper = bars.index[-1] + pd.Timedelta(minutes=bars.attrs['minutes'])
    for basis, timestamp in (('entry', 'open_time'), ('exit', 'close_time')):
        times = cohorts[basis][timestamp]
        journal[f'{basis}_outside_market_windows'] = int(((times < lower) | (times > upper)
            | ((times == upper) if basis == 'entry' else False)).sum()) if len(times) else 0
    dimensions = {d.key: dict(title=d.title, columns=list(d.columns),
        rows=aggregate_dimension(bars, cohorts, config, d)) for d in DIMENSIONS}
    halves, paired = monthly_comparisons(bars, cohorts, config, metadata)
    dimensions['month_half']['rows'] = halves
    daily_dimension = CalendarDimension('date', 'روزانه', ('date',))
    daily = aggregate_dimension(bars, cohorts, config, daily_dimension)
    for row in daily:
        naive = pd.Timestamp(row['values']['date'])
        day = _local_boundary(naive, config.timezone)
        ending = _local_boundary(naive + pd.DateOffset(days=1), config.timezone)
        expected = int((ending - day).total_seconds() / (bars.attrs['minutes'] * 60))
        row['expected_candles'] = expected
        row['coverage_pct'] = row['market']['candles'] / expected * 100
        row['complete'] = row['market']['candles'] == expected
        row['values'].update(week=(naive - pd.Timedelta(days=(naive.dayofweek - 5) % 7)).strftime('%Y-%m-%d'),
            weekday=int((naive.dayofweek - 5) % 7), month=naive.strftime('%Y-%m'), half=1 if naive.day <= 15 else 2)
    _period_market(bars, daily, 'date')
    weeks = dimensions['week']['rows']
    _period_market(bars, weeks, 'week')
    for row in weeks:
        naive = pd.Timestamp(row['values']['week'])
        first = _local_boundary(naive, config.timezone)
        ending = _local_boundary(naive + pd.DateOffset(days=7), config.timezone)
        expected = int((ending - first).total_seconds() / (bars.attrs['minutes'] * 60))
        row.update(expected_candles=expected, coverage_pct=row['market']['candles'] / expected * 100,
                   complete=row['market']['candles'] == expected)
    associations = {}
    for basis in ('entry', 'exit'):
        associations[basis] = {}
        for side in ('all', 'long', 'short'):
            active = [row for row in daily if row['market']['candles']
                      and row['trades'][basis][side]['trades'] > 0 and row['complete']]
            ranges = pd.Series([row['market']['mean_range_pct'] for row in active], dtype=float)
            profits = pd.Series([row['trades'][basis][side]['net_profit'] for row in active], dtype=float)
            usable = len(active) >= 3 and ranges.nunique() > 1 and profits.nunique() > 1
            associations[basis][side] = dict(complete_active_days=len(active),
                pearson=_number(ranges.corr(profits)) if usable else None,
                rank_correlation=_number(ranges.rank().corr(profits.rank())) if usable else None)
    overall = market_metrics(bars, config)
    overall_trades = {basis: {side: trade_metrics(frame if side == 'all' else frame[frame.side == side])
                             for side in ('all', 'long', 'short')} for basis, frame in cohorts.items()}
    events, conditions = trade_events_and_conditions(bars, cohorts['entry'], config, trade_metrics, cohorts['exit'])
    research = dict(thresholds=threshold_evidence(bars, config), distribution=distributions(bars),
        period_profiles=period_profiles(bars, cohorts, DIMENSIONS), extremes=extremes(bars),
        trade_events=events, trade_conditions=conditions)
    return dict(schema_version=2, kind='descriptive_temporal_analysis', calendar='gregorian',
        config=asdict(config), market_metadata=metadata, journal=journal,
        context={key: (result or {}).get(key, market.get(key))
                 for key in ('strategy_name', 'symbol', 'data_file', 'timeframe')},
        overall=dict(market=overall, trades=overall_trades), dimensions=dimensions,
        daily=daily, paired_halves=paired, associations=associations, research=research)
