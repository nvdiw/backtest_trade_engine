"""Presentation-only monthly account values, shared by every strategy report."""
import math

EQUITY_COLUMNS = ('month', 'observed_start', 'observed_end_exclusive', 'partial_month',
                  'opening_equity', 'closing_equity', 'net_profit', 'net_return_percent',
                  'cumulative_profit', 'cumulative_return_percent', 'outcome',
                  'capital_status', 'equity_basis')
EQUITY_BASIS = 'net_account_equity_including_open_positions'


def finite_number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def capital_from_months(months, initial_balance=None, final_balance=None):
    """Compound recorded account returns; never fill a missing month with zero.

    Cash amounts require a known starting account value. A contradictory ending
    balance invalidates the reconstructed cash series, while retaining the
    original monthly returns for inspection.
    """
    origin = previous = finite_number(initial_balance)
    rows = []
    for source in months:
        percent = finite_number(source.get('net_return_percent'))
        if percent is None and source.get('net_return_percent') is None:
            fraction = finite_number(source.get('return_fraction'))
            percent = fraction * 100 if fraction is not None else None
        opening = previous
        closing = finite_number(opening * (1 + percent / 100)) if opening is not None and percent is not None else None
        profit = finite_number(closing - opening) if closing is not None else None
        cumulative = finite_number(closing - origin) if closing is not None and origin is not None else None
        cumulative_percent = finite_number((closing / origin - 1) * 100) if closing is not None and origin else None
        rows.append(dict(month=str(source.get('month', '')), observed_start=source.get('observed_start'),
            observed_end_exclusive=source.get('observed_end_exclusive'), partial_month=source.get('partial_month'),
            opening_equity=opening, closing_equity=closing, net_profit=profit, net_return_percent=percent,
            cumulative_profit=cumulative, cumulative_return_percent=cumulative_percent,
            outcome='UNKNOWN' if percent is None else 'PROFIT' if percent > 0 else 'LOSS' if percent < 0 else 'FLAT',
            capital_status='AVAILABLE' if closing is not None else 'UNKNOWN', equity_basis=EQUITY_BASIS))
        previous = closing
    ending = finite_number(final_balance)
    if rows and previous is not None and ending is not None and not math.isclose(previous, ending, rel_tol=1e-8, abs_tol=1e-5):
        # Do not display an invented account curve when a plugin supplies
        # inconsistent monthly returns and final capital.
        for row in rows:
            for key in ('opening_equity', 'closing_equity', 'net_profit', 'cumulative_profit', 'cumulative_return_percent'):
                row[key] = None
            row['capital_status'] = 'UNRECONCILED'
    return rows


def result_months(result):
    """Normalize dated, sparse, partial, and undated plugin observations."""
    supplied = result.get('monthly_results')
    if isinstance(supplied, list):
        rows = [dict(row) for row in supplied if isinstance(row, dict)]
        for index, row in enumerate(rows):
            row.setdefault('month', f'Observed month {index+1}')
        return rows
    values = result.get('monthly_returns')
    if not isinstance(values, (list, tuple)):
        return []
    labels = result.get('monthly_return_months')
    start = result.get('backtest_start') or result.get('range_start')
    end = result.get('backtest_end_exclusive') or result.get('range_end')
    if start and end:
        from monthly_reporting import monthly_report
        return monthly_report(start, end, values, month_labels=labels)[1]
    if start:
        import pandas as pd
        labels = labels if labels is not None else [str(pd.Period(start, freq='M') + i) for i in range(len(values))]
    return [dict(month=labels[i] if labels is not None and i < len(labels) else f'Observed month {i+1}',
                 return_fraction=value) for i, value in enumerate(values)]


def result_monthly_equity(result, parameters=None):
    parameters = parameters or {}
    initial = next((value for value in (finite_number(result.get('initial_balance')),
                   finite_number(result.get('starting_balance')), finite_number(parameters.get('balance')))
                   if value is not None), None)
    return capital_from_months(result_months(result), initial, result.get('final_balance'))
