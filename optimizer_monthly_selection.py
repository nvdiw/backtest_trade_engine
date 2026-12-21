"""Score monthly stability using observations inside the training window."""
import math
import statistics

from evaluation_termination import hard_rejected
from monthly_equity import finite_number

POLICY = 'independent-training-months-v1'
WEIGHTS = {'worst_quarter': 50, 'positive_ratio': 30, 'median': 20}
STABILITY_POLICY = 'ma-training-monthly-stability-v2'
ROLLING_POLICY = 'rolling-quarter-stability-v1'
STABILITY_WEIGHTS = {'worst_quarter': 40, 'positive_ratio': 30, 'median': 20,
                     'without_best_month': 10}
RETURN_SCALE = 5.0  # Percentage points, fixed before any reporting month.


def selection_budget(budget, months, *, policy=POLICY):
    if policy not in (POLICY, STABILITY_POLICY):
        raise ValueError(f'Unknown walk-forward selection policy: {policy}')
    finalists = min(8, budget // (months + 1))
    # Keep small diagnostics usable when the budget cannot compare two sets.
    finalists = finalists if finalists >= 2 else 0
    return dict(policy=policy, search_tests=budget - finalists * months,
                finalist_limit=finalists, replay_months=months,
                weights=dict(STABILITY_WEIGHTS if policy == STABILITY_POLICY else WEIGHTS),
                return_scale_percent=RETURN_SCALE)


def _return_evidence(returns, policy):
    if not returns:
        raise ValueError('Monthly selection requires observed training months')
    ordered = sorted(returns)
    positive = sum(value > 0 for value in returns)
    median = statistics.median(ordered)
    tail = statistics.mean(ordered[:math.ceil(len(returns) / 4)])
    growth = 100 * (math.prod(1 + value / 100 for value in returns) - 1)
    weights = STABILITY_WEIGHTS if policy == STABILITY_POLICY else WEIGHTS
    score = (weights['worst_quarter'] * (1 + math.tanh(tail / RETURN_SCALE)) / 2
             + weights['positive_ratio'] * positive / len(returns)
             + weights['median'] * (1 + math.tanh(median / RETURN_SCALE)) / 2)
    evidence = dict(score=score, total_profit_percent=growth, positive_months=positive,
                    calendar_months=len(returns), worst_month_return_percent=ordered[0],
                    weak_months_mean_percent=tail, median_month_return_percent=median)
    if policy == STABILITY_POLICY:
        # Compare histories of different lengths on a monthly scale.
        remainder = ordered[:-1]
        factor = math.prod(1 + value / 100 for value in remainder)
        typical = 100 * (factor ** (1 / len(remainder)) - 1) if remainder else 0.
        evidence.update(policy=policy,
                        return_without_best_month_percent=100 * (factor - 1) if remainder else None,
                        score=score + weights['without_best_month'] * (1 + math.tanh(typical / RETURN_SCALE)) / 2)
    return evidence


def training_monthly_evidence(result, months, *, min_trades, max_drawdown, policy=STABILITY_POLICY):
    """Use the same return score on one continuous, past-only Smart trial."""
    if policy not in (STABILITY_POLICY, ROLLING_POLICY):
        raise ValueError(f'Unknown training selection policy: {policy}')
    if not months or not result or hard_rejected(result):
        return None
    trades = finite_number(result.get('closed_trades'))
    drawdown = finite_number(result.get('maximum_drawdown'))
    reported_return = finite_number(result.get('total_profit_percent'))
    if (reported_return is None
            or trades is None or not trades.is_integer() or trades <= 0 or trades < min_trades
            or drawdown is None or (max_drawdown is not None and abs(drawdown) > max_drawdown)
            or finite_number(result.get('liquidations', 0)) != 0):
        return None
    returns = result.get('monthly_returns')
    labels = result.get('monthly_return_months')
    if (not isinstance(labels, (list, tuple)) or list(labels) != months
            or not isinstance(returns, (list, tuple)) or len(returns) != len(months)
            or result.get('monthly_full_observed_months') != len(months)
            or result.get('monthly_partial_months') != 0):
        return None
    fractions = [finite_number(value) for value in returns]
    if any(value is None or value < -1 for value in fractions):
        return None
    evidence = _return_evidence([100 * value for value in fractions], STABILITY_POLICY)
    if not math.isclose(evidence['total_profit_percent'], reported_return, abs_tol=1e-6, rel_tol=1e-9):
        return None
    if policy == ROLLING_POLICY:
        # A sorted distribution of months cannot distinguish an extended slump
        # from isolated losses. Keep the calendar order for every 3-month start.
        if len(fractions) < 12 or reported_return <= 0:
            return None
        windows = [100 * ((1 + a) * (1 + b) * (1 + c) - 1)
                   for a, b, c in zip(fractions, fractions[1:], fractions[2:])]
        positive = sum(value > 0 for value in windows)
        tail = statistics.mean(sorted(windows)[:math.ceil(len(windows) / 4)])
        # Overlapping windows are a stress metric, not independent samples.
        score = (.50 * evidence['score'] + 20 * positive / len(windows)
                 + 10 * (1 + math.tanh(tail / 10)) + 10 * math.exp(-abs(drawdown) / 20))
        evidence.update(policy=policy, monthly_score=evidence['score'], score=score,
                        rolling_quarters=len(windows), positive_rolling_quarters=positive,
                        weak_quarters_mean_percent=tail, worst_rolling_quarter_percent=min(windows),
                        maximum_drawdown_percent=abs(drawdown))
    return evidence


def paired_training_winners(rows, months, *, min_trades, max_drawdown, recent_instead_of_rolling=False):
    """Compare selectors on one shared, eligible candidate pool before evaluation."""
    import json
    winners = {}
    for row in rows:
        if row.get('error'):
            continue
        result = json.loads(row['result_json'])
        evidence = training_monthly_evidence(result, months, min_trades=min_trades,
                                             max_drawdown=max_drawdown, policy=ROLLING_POLICY)
        if evidence is None:
            continue
        index = int(row['test_index'])
        third = ('rolling', evidence['score'])
        if recent_instead_of_rolling:
            recent = _return_evidence([100 * v for v in result['monthly_returns'][-6:]], STABILITY_POLICY)
            third = ('recent', .5 * evidence['monthly_score'] + .5 * recent['score'])
        for label, score in (('profit', result['total_profit_percent']),
                             ('monthly', evidence['monthly_score']), third):
            prior = winners.get(label)
            if not prior or (score, -index) > (prior['score'], -prior['index']):
                winners[label] = dict(index=index, score=score, params=json.loads(row['parameters_json']))
    return winners


def monthly_evidence(results, *, min_trades, max_drawdown, policy=POLICY):
    evidence = _return_evidence([row['total_profit_percent'] for row in results], policy)
    drawdown = max(abs(row['maximum_drawdown']) for row in results)
    trades = sum(row['closed_trades'] for row in results)
    risk_ok = max_drawdown is None or drawdown <= max_drawdown
    qualified = (evidence['total_profit_percent'] > 0 and trades >= min_trades and trades > 0 and risk_ok
                 and not any(row.get('liquidations', 0) for row in results))
    return dict(evidence, qualified=qualified, closed_trades=trades, worst_month_drawdown_percent=drawdown)
