"""Closed-trade attribution for reports; never a substitute for marked equity."""
import math
import re

import pandas as pd

from monthly_equity import finite_number


def directional_months(capital, trades, *, result=None):
    """Return a complete calendar only when the supplied journal reconciles.

    Profit is already net of settlement costs. It belongs to the UTC close
    month, including liquidations. LONG/SHORT are contributions from the same
    backtest, not separately compounded or independently simulated accounts.
    """
    if trades is None:
        return [], 'Closed-trade journal was not supplied; directional history is unavailable.'
    if not capital or any(not re.fullmatch(r'\d{4}-\d{2}', r['month']) for r in capital):
        return [], 'Dated monthly account observations are required for directional history.'
    totals = {r['month']: {'LONG': [], 'SHORT': []} for r in capital}
    labels = list(totals)
    if len(labels) != len(capital) or labels != sorted(labels):
        return [], 'Monthly calendar must be unique and chronological.'
    count = 0
    for trade in trades:
        if str(trade.get('type', '')).upper() == 'SUMMARY':
            continue
        side = str(trade.get('side', '')).upper()
        if side not in ('LONG', 'SHORT'):
            matched = re.match(r'^(LONG|SHORT)(?:_|$)', str(trade.get('type', '')).upper())
            side = matched[1] if matched else ''
        profit = finite_number(trade.get('profit'))
        try:
            closed = pd.Timestamp(trade.get('close_time'))
            if pd.isna(closed):
                raise ValueError('Missing close time')
            closed = closed.tz_localize('UTC') if closed.tzinfo is None else closed.tz_convert('UTC')
        except (TypeError, ValueError, OverflowError):
            return [], 'Journal contains an invalid UTC close time; directional history is unavailable.'
        month = closed.strftime('%Y-%m')
        # A terminal settlement exactly at the exclusive endpoint belongs to
        # the final observed period, rather than an invented extra month.
        end = capital[-1].get('observed_end_exclusive')
        if month not in totals and end:
            endpoint = pd.Timestamp(end)
            endpoint = endpoint.tz_localize('UTC') if endpoint.tzinfo is None else endpoint.tz_convert('UTC')
            if closed == endpoint:
                month = labels[-1]
        if side not in ('LONG', 'SHORT') or profit is None or month not in totals:
            return [], 'Journal side, profit or close month is missing or outside the report calendar.'
        period = next(r for r in capital if r['month'] == month)
        for key, lower in (('observed_start', True), ('observed_end_exclusive', False)):
            if period.get(key):
                bound = pd.Timestamp(period[key])
                bound = bound.tz_localize('UTC') if bound.tzinfo is None else bound.tz_convert('UTC')
                if (lower and closed < bound) or (not lower and closed > bound):
                    return [], 'Journal close time lies outside the observed report period.'
        totals[month][side].append(profit)
        count += 1
    all_long = math.fsum(v for m in totals.values() for v in m['LONG'])
    all_short = math.fsum(v for m in totals.values() for v in m['SHORT'])
    result = result or {}
    for field, actual in (('closed_trades', count), ('realized_profit', all_long+all_short),
                          ('long_profit', all_long), ('short_profit', all_short)):
        expected = finite_number(result.get(field))
        if expected is not None and not math.isclose(expected, actual, rel_tol=1e-8, abs_tol=1e-5):
            return [], f'Closed-trade journal does not reconcile with {field}; directional history is unavailable.'
    cumulative_long = cumulative_short = 0.0
    initial = finite_number(capital[0]['opening_equity'])
    rows = []
    for month in labels:
        long = math.fsum(totals[month]['LONG'])
        short = math.fsum(totals[month]['SHORT'])
        cumulative_long += long
        cumulative_short += short
        rows.append(dict(month=month, long_profit=long, short_profit=short, total_profit=long+short,
            long_trades=len(totals[month]['LONG']), short_trades=len(totals[month]['SHORT']),
            total_trades=len(totals[month]['LONG'])+len(totals[month]['SHORT']),
            long_cumulative_profit=cumulative_long, short_cumulative_profit=cumulative_short,
            total_cumulative_profit=cumulative_long+cumulative_short,
            total_closed_capital=initial+cumulative_long+cumulative_short if initial is not None else None,
            long_attributed_capital=initial+cumulative_long if initial is not None else None,
            short_attributed_capital=initial+cumulative_short if initial is not None else None))
    return rows, ''
