"""Versioned presentation contract. Never used to rank or mutate evaluations."""
import math
from numbers import Real

SCHEMA_VERSION = 1
METRICS = {
    'score': 'score', 'closed_trades': 'count',
    'total_profit': 'cash', 'total_profit_percent': 'percent',
    'maximum_drawdown': 'percent', 'win_rate': 'percent',
    'wins': 'count', 'losses': 'count', 'open_positions': 'count',
    'liquidations': 'count', 'total_fees': 'cash',
    'final_balance': 'cash', 'final_balance_without_fee': 'cash',
    'final_balance_dynamic': 'cash', 'realized_profit': 'cash',
    'unrealized_profit': 'cash', 'profit_factor': 'ratio',
    'expectancy_percent': 'percent', 'calmar_ratio': 'ratio',
    'long_trades': 'count', 'short_trades': 'count',
    'long_wins': 'count', 'short_wins': 'count',
    'long_losses': 'count', 'short_losses': 'count',
    'long_profit': 'cash', 'short_profit': 'cash',
    'long_win_rate': 'percent', 'short_win_rate': 'percent',
    'objective_score': 'score', 'monthly_reliability_score': 'score',
    'calendar_months': 'count', 'monthly_positive_months': 'count',
    'monthly_loss_months': 'count', 'monthly_flat_months': 'count',
    'monthly_full_observed_months': 'count', 'monthly_full_positive_months': 'count',
    'monthly_positive_ratio': 'ratio', 'monthly_positive_lower_bound': 'ratio',
    'monthly_history_coverage': 'ratio', 'monthly_consistency_bonus': 'score',
    'annual_equivalent_return_percent': 'percent', 'robust_monthly_return_percent': 'percent',
    'qualification_score': 'score', 'drawdown_duration_days': 'days',
    'unrecovered_drawdown_days': 'days', 'underwater_time_ratio': 'ratio',
    'mean_underwater_depth_percent': 'percent', 'drawdown_duration_penalty': 'score',
    'monthly_loss_streak': 'count', 'monthly_loss_streak_penalty': 'score',
}
CONTEXT = ('strategy_name', 'symbol', 'timeframe', 'backtest_start',
           'backtest_end_exclusive', 'chart_file', 'data_file')
SUMMARY_COLUMNS = ('output_schema_version', *CONTEXT, *METRICS, 'plugin_metrics_json')
MONTH_COLUMNS = ('candidate_id', 'month', 'return_fraction', 'net_return_percent',
                 'profit', 'evidence_scope', 'extra_json')
DIRECTION_COLUMNS = ('candidate_id', 'long_trades', 'short_trades', 'long_wins',
                     'short_wins', 'long_profit', 'short_profit')


def metric_status(key, value):
    if value is None:
        return 'UNAVAILABLE', 'Metric not supplied by this evaluation'
    if METRICS[key] == 'ratio' and isinstance(value, str) and value in ('inf', '-inf'):
        return 'UNBOUNDED', 'Ratio has no finite denominator'
    if isinstance(value, bool) or not isinstance(value, Real):
        return 'INVALID', 'Expected a numeric value'
    if not math.isfinite(value):
        # Ratios can legitimately be unbounded (e.g. no losing trades).
        if METRICS[key] == 'ratio' and not math.isnan(value):
            return 'UNBOUNDED', 'Ratio has no finite denominator'
        return 'INVALID', 'Expected a finite value'
    if METRICS[key] == 'count' and (value < 0 or int(value) != value):
        return 'INVALID', 'Expected a nonnegative integer'
    return 'AVAILABLE', ''


def metric_rows(result):
    return [dict(metric=key, value=result.get(key), unit=unit,
                 status=metric_status(key, result.get(key))[0],
                 reason=metric_status(key, result.get(key))[1])
            for key, unit in METRICS.items()]


def summary_row(result):
    from strategy_output import dumps
    known = set(CONTEXT) | set(METRICS)
    return dict(output_schema_version=SCHEMA_VERSION,
                **{key: result.get(key) for key in (*CONTEXT, *METRICS)},
                plugin_metrics_json=dumps({key: value for key, value in result.items() if key not in known}))


def normalize_months(rows):
    """Preserve units and arbitrary monthly diagnostics, without inventing returns."""
    from strategy_output import dumps
    return [{**{key: row.get(key) for key in MONTH_COLUMNS if key != 'extra_json'},
             'extra_json': dumps({key: value for key, value in row.items() if key not in MONTH_COLUMNS})}
            for row in rows]
