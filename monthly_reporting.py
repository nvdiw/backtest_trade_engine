"""Calendar-aware monthly target reporting, independent of trading controls."""
import math
import pandas as pd
from monthly_consistency import CONSISTENCY_COLUMNS, monthly_consistency

_CALENDAR_COLUMNS = [
    'backtest_days', 'backtest_months_30d', 'calendar_months',
    'monthly_observed_months', 'monthly_full_months', 'monthly_partial_months',
    'monthly_positive_months', 'monthly_loss_months', 'monthly_flat_months',
    'monthly_profit_target_percent', 'monthly_target_met_months',
    'monthly_target_missed_months', 'monthly_target_unknown_months',
    'monthly_target_success_percent',
    'monthly_profit_stop_months',
]
MONTHLY_COLUMNS = _CALENDAR_COLUMNS + CONSISTENCY_COLUMNS


def monthly_report(start, end, returns, target=8.0, month_labels=None):
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if start.tzinfo:
        start = start.tz_convert('UTC').tz_localize(None)
    if end.tzinfo:
        end = end.tz_convert('UTC').tz_localize(None)
    target = float(target)
    if not math.isfinite(target) or target < 0 or end < start:
        raise ValueError('Invalid monthly reporting target or date bounds')
    # End is exclusive, as returned by the market loader.
    months = pd.period_range(start, end - pd.Timedelta(nanoseconds=1), freq='M') if end > start else []
    values = list(returns) if returns is not None else []
    labels = list(month_labels) if month_labels is not None else [str(month) for month in months]
    if month_labels is not None:
        labels = [str(label) for label in labels]
        if len(labels) != len(values):
            raise ValueError('Monthly labels and returns must have the same length')
        if len(set(labels)) != len(labels):
            raise ValueError('Monthly labels must be unique; duplicate observations are ambiguous')
    mapped = dict(zip(labels, values))
    rows = []
    for month in months:
        left, right = month.start_time, (month + 1).start_time
        observed_start, observed_end = max(start, left), min(end, right)
        raw = mapped.get(str(month))
        value = float(raw) * 100 if raw is not None and math.isfinite(float(raw)) else None
        rows.append({'month': str(month), 'observed_start': str(observed_start),
                     'observed_end_exclusive': str(observed_end),
                     'observed_days': (observed_end - observed_start).total_seconds() / 86400,
                     'partial_month': observed_start > left or observed_end < right,
                     'net_return_percent': value, 'target_percent': target,
                     'target_status': 'UNKNOWN' if value is None else 'MET' if value >= target else 'MISSED'})
    known = [row for row in rows if row['net_return_percent'] is not None]
    met = sum(row['target_status'] == 'MET' for row in rows)
    days = (end - start).total_seconds() / 86400
    summary = dict(zip(_CALENDAR_COLUMNS, [
        days, days / 30, len(rows), len(known),
        sum(not row['partial_month'] for row in rows), sum(row['partial_month'] for row in rows),
        sum(row['net_return_percent'] > 0 for row in known),
        sum(row['net_return_percent'] < 0 for row in known),
        sum(row['net_return_percent'] == 0 for row in known), target, met,
        len(known) - met, len(rows) - len(known), met * 100 / len(known) if known else None, None,
    ]))
    full_known = [row for row in known if not row['partial_month']]
    summary.update(monthly_full_observed_months=len(full_known),
                   monthly_full_positive_months=sum(row['net_return_percent'] > 0 for row in full_known))
    summary.update(monthly_consistency(dict(summary,
        monthly_returns=[row['net_return_percent'] / 100 for row in known])))
    return summary, rows
