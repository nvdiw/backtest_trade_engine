"""Real daily OHLC and recurring day-of-month statistics from native candles."""
from collections import defaultdict
from statistics import fmean

import numpy as np
import pandas as pd


DAY_THRESHOLDS = (1., 2., 3., 5.)


def _mean(values):
    values = [value for value in values if value is not None]
    return fmean(values) if values else None


def _quantile(values, q):
    return float(np.quantile(values, q)) if values else None


def _pct(count, total):
    return count / total * 100 if total else None


def daily_profiles(daily, month_rows, config, event_columns):
    """Each sample is a calendar day, rather than one 15-minute candle."""
    complete_months = {row['key'] for row in month_rows if row['complete']}
    by_month = defaultdict(list)
    by_day = defaultdict(list)
    for row in daily:
        by_day[row['values']['day']].append(row)
        if row['complete']:
            by_month[row['values']['month']].append(row)
    for row in daily:
        reference = by_month[row['values']['month']]
        comparable = row['complete'] and row['values']['month'] in complete_months
        ranges = [day['day_range_pct'] for day in reference]
        row.update(month_reference_complete=comparable,
            month_day_rank=(1 + sum(value > row['day_range_pct'] + 1e-12 for value in ranges)) if comparable else None,
            month_reference_days=len(reference) if comparable else None,
            above_month_median=(row['day_range_pct'] > _quantile(ranges, .5) + 1e-12) if comparable else None)
    complete_ranges = [row['day_range_pct'] for row in daily if row['complete']]
    p90 = _quantile(complete_ranges, .9)
    profiles = {}
    for mode in ('complete', 'observed'):
        rows = []
        for day, observed in sorted(by_day.items()):
            selected = [row for row in observed if mode == 'observed' or row['complete']]
            n = len(selected)
            months = len({row['values']['month'] for row in selected})
            ranges = [row['day_range_pct'] for row in selected]
            references = [row for row in selected if row['month_reference_complete']]
            above = sum(row['above_month_median'] for row in references)
            wins = sum(row['month_day_rank'] == 1 for row in references)
            up = sum(row['day_return_pct'] > 0 for row in selected)
            down = sum(row['day_return_pct'] < 0 for row in selected)
            profile = dict(day=day, label=f'روز {day} ماه', observed_days=len(observed),
                complete_days=sum(row['complete'] for row in observed),
                incomplete_days=sum(not row['complete'] for row in observed),
                sample_days=n, sample_months=months,
                sufficient=n >= config.minimum_days and months >= config.minimum_months,
                mean_day_range_pct=_mean(ranges), median_day_range_pct=_quantile(ranges, .5),
                p90_day_range_pct=_quantile(ranges, .9), max_day_range_pct=max(ranges) if ranges else None,
                mean_day_body_pct=_mean([row['day_body_pct'] for row in selected]),
                mean_day_return_pct=_mean([row['day_return_pct'] for row in selected]),
                mean_open_index=100. if n else None,
                mean_high_index=_mean([row['daily_high']/row['daily_open']*100 for row in selected]),
                mean_low_index=_mean([row['daily_low']/row['daily_open']*100 for row in selected]),
                mean_close_index=_mean([row['daily_close']/row['daily_open']*100 for row in selected]),
                mean_day_body_share_pct=_mean([row['day_body_share_pct'] for row in selected]),
                mean_day_upper_wick_pct=_mean([row['day_upper_wick_pct'] for row in selected]),
                mean_day_lower_wick_pct=_mean([row['day_lower_wick_pct'] for row in selected]),
                up_days=up, down_days=down, flat_days=n-up-down, up_rate_pct=_pct(up, n),
                candles=sum(row['candles'] for row in selected),
                reference_months=len(references), above_month_median_days=above,
                above_month_median_rate_pct=_pct(above, len(references)),
                month_wins=wins, month_win_rate_pct=_pct(wins, len(references)))
            profile.update({key:sum(row[key] for row in selected) for key in event_columns})
            profile.update({f'daily_events_{int(threshold)}':sum(value >= threshold for value in ranges)
                            for threshold in DAY_THRESHOLDS})
            profile['daily_events_p90'] = sum(value > 0 and value >= p90 for value in ranges) if p90 is not None else None
            rows.append(profile)
        profiles[mode] = rows
    return dict(unit='calendar_day_ohlc', default_sample='complete', thresholds=list(DAY_THRESHOLDS),
        percentile90_range_pct=p90, complete_days=len(complete_ranges), incomplete_days=len(daily)-len(complete_ranges),
        complete_reference_months=len(complete_months), profiles=profiles,
        quality_review=dict(range_threshold_pct=100.,days=[dict(date=row['key'],range_pct=row['day_range_pct'],
            open=row['daily_open'],high=row['daily_high'],low=row['daily_low'],close=row['daily_close'])
            for row in daily if row['day_range_pct'] >= 100]))


def enrich_daily(frame, daily, month_rows, config, event_columns):
    grouped = frame.assign(stamp=frame.index).groupby('date', observed=True).agg(
        open=('open','first'), high=('high','max'), low=('low','min'), close=('close','last'),
        high_time=('high','idxmax'), low_time=('low','idxmin'), first_time=('stamp','first'), last_time=('stamp','last'))
    volume = frame.groupby('date', observed=True).volume.sum(min_count=1)
    for row in daily:
        stamp = pd.Timestamp(row['values']['date'])
        row['values'].update(day=stamp.day, weekday=int((stamp.dayofweek-5)%7),month=stamp.strftime('%Y-%m'),
            week=(stamp-pd.Timedelta(days=(stamp.dayofweek-5)%7)).strftime('%Y-%m-%d'))
        prices = grouped.loc[row['key']]
        opening, high, low, closing = map(float, (prices.open,prices.high,prices.low,prices.close))
        span = high-low
        row.update(daily_open=opening,daily_high=high,daily_low=low,daily_close=closing,
            day_range_pct=span/opening*100, day_return_pct=(closing/opening-1)*100,
            day_body_pct=abs(closing-opening)/opening*100,
            day_body_share_pct=abs(closing-opening)/span*100 if span else None,
            day_upper_wick_pct=(high-max(opening,closing))/opening*100,
            day_lower_wick_pct=(min(opening,closing)-low)/opening*100,
            day_up_excursion_pct=(high/opening-1)*100,day_down_excursion_pct=(1-low/opening)*100,
            day_close_position_pct=(closing-low)/span*100 if span else None,
            daily_volume=float(volume.loc[row['key']]) if pd.notna(volume.loc[row['key']]) else None,
            day_high_time=prices.high_time.isoformat(),day_low_time=prices.low_time.isoformat(),
            day_first_candle_time=prices.first_time.isoformat(),day_last_candle_time=prices.last_time.isoformat())
    return daily_profiles(daily, month_rows, config, event_columns)
