"""Generic ranking policy. Never mutates financial observations or raw scores."""
import math


def frequency_quality(result, policy):
    days = float(result.get('backtest_days', 0) or 0)
    trades = int(result.get('closed_trades', 0) or 0)
    if not math.isfinite(days) or days <= 0:
        return {'reasons': ['missing_evaluation_duration'], 'penalty': 1., 'minimum_trades': 1}
    rate = trades / days
    minimum = max(1, math.ceil(days * policy['minimum_per_day']))
    lower, upper = policy['preferred_min'], policy['preferred_max']
    extreme = policy['extreme_max']
    reasons = []
    if trades < minimum:
        reasons.append('insufficient_trade_frequency')
    # One closed trade must remain possible in sub-threshold screening windows.
    # It is weak evidence, but a tiny denominator alone is not overtrading proof.
    if rate >= extreme and trades >= 2:
        reasons.append('extreme_trade_frequency')
    if float(result.get('total_profit_percent', 0) or 0) <= 0:
        reasons.append('nonpositive_return')
    drawdown = result.get('maximum_drawdown')
    if drawdown is None or not math.isfinite(float(drawdown)) or abs(float(drawdown)) > policy['max_drawdown']:
        reasons.append('excessive_drawdown')
    if result.get('liquidations', 0):
        reasons.append('liquidation')
    penalty = ((lower - rate) / lower if rate < lower else
               (rate - upper) / (extreme - upper) if rate > upper else 0.)
    return dict(reasons=reasons, penalty=min(1., max(0., penalty)),
                minimum_trades=minimum, trades_per_day=rate)


def quality_score(result, score):
    policy = result.get('research_quality_policy')
    if not policy:
        return score
    evidence = frequency_quality(result, policy)
    if evidence['reasons']:
        return -math.inf
    # Subtraction penalizes negative scores too; multiplying would reward them.
    return score - max(1., abs(score)) * evidence['penalty']
