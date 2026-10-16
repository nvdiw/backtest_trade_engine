"""Absolute economic search targets, distinct from relative funnel ranks.

Annual equivalents describe the observed rate; they are not forecasts. Capping
upside in the robustness check never changes reported account returns.
"""
from dataclasses import asdict, dataclass
import math
from monthly_consistency import monthly_consistency


@dataclass(frozen=True)
class EconomicTargets:
    minimum_annual_return_percent: float = 90.
    monthly_floor_percent: float = 5.
    monthly_target_percent: float = 8.
    minimum_floor_month_ratio: float = .75
    minimum_positive_month_ratio: float = 5 / 6  # 30 profitable months out of 36.
    maximum_drawdown_percent: float = 20.
    minimum_full_months: int = 4
    trades_per_month: float = 5.

    def __post_init__(self):
        if any(not math.isfinite(v) or v <= 0 for v in (
                self.minimum_annual_return_percent, self.monthly_floor_percent,
                self.monthly_target_percent, self.maximum_drawdown_percent,
                self.trades_per_month)):
            raise ValueError('Economic targets must be finite and positive')
        if (self.monthly_target_percent < self.monthly_floor_percent
                or not 0 < self.minimum_floor_month_ratio <= 1
                or not 0 < self.minimum_positive_month_ratio <= 1
                or self.minimum_full_months < 1):
            raise ValueError('Invalid monthly target or evidence thresholds')


DEFAULT_TARGETS = EconomicTargets()


def _finite(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _annual_equivalent(monthly_percent):
    if monthly_percent <= -100:
        return -100.
    try:
        value = 100 * math.expm1(12 * math.log1p(monthly_percent / 100))
        return value if math.isfinite(value) else None
    except OverflowError:
        return None  # Unrepresentable is not an invented finite observation.


def economic_evidence(result, targets=DEFAULT_TARGETS):
    required_monthly = 100 * math.expm1(math.log1p(targets.minimum_annual_return_percent / 100) / 12)
    evidence = dict(economic_policy=asdict(targets), economic_observed=False,
        economic_target_met=False, economic_evidence_sufficient=False,
        economic_qualified=False, economic_reasons=['monthly_evidence_unavailable'],
        annual_equivalent_return_percent=None, robust_monthly_return_percent=None,
        robust_annual_equivalent_return_percent=None,
        required_monthly_return_percent=required_monthly,
        monthly_floor_met_ratio=None, monthly_target_met_ratio=None,
        monthly_worst_return_percent=None, economic_growth_attainment=0.,
        economic_target_deficit=100.)
    values = result.get('monthly_returns')
    if not isinstance(values, (list, tuple)) or not values:
        return evidence
    months = [_finite(v) for v in values]
    count = len(months)
    expected = _finite(result.get('calendar_months', count))
    full = _finite(result.get('monthly_full_months', count))
    observed = _finite(result.get('monthly_observed_months', count))
    net, dd, trades, liqs = [_finite(result.get(key)) for key in (
        'total_profit_percent', 'maximum_drawdown', 'closed_trades', 'liquidations')]
    if (any(v is None or v < -1 for v in months)
            or expected is None or expected < count or not expected.is_integer()
            or full is None or not full.is_integer() or not 0 <= full <= expected
            or observed != count or any(v is None for v in (net, dd, trades, liqs))
            or trades < 0 or liqs < 0):
        evidence['economic_reasons'] = ['invalid_or_missing_economic_observation']
        return evidence
    consistency = monthly_consistency(result)
    if not consistency['monthly_consistency_available']:
        evidence['economic_reasons'] = ['invalid_monthly_consistency_observation']
        return evidence
    from strategy_scoring import monthly_net_return, score_months
    actual_monthly = monthly_net_return(result)
    # Calculate an independent robustness rate from the monthly observations.
    # A 1000% month contributes at most the 8% target; losses are never clipped.
    upside_cap = targets.monthly_target_percent / 100
    robust_monthly = (-100. if any(v == -1 for v in months) else
        100 * math.expm1(math.fsum(math.log1p(min(v, upside_cap)) for v in months)
                         / max(expected, score_months(result) or expected)))
    conservative_monthly = min(actual_monthly, robust_monthly)
    positive_ratio = consistency['monthly_positive_ratio']
    floor_ratio = sum(v * 100 >= targets.monthly_floor_percent - 1e-9 for v in months) / expected
    target_ratio = sum(v * 100 >= targets.monthly_target_percent - 1e-9 for v in months) / expected
    complete = count == expected and full == expected
    activity = min(1., math.sqrt(trades / (targets.trades_per_month * expected)))
    reasons = []
    if actual_monthly < required_monthly - 1e-9:
        reasons.append('annual_return_below_target')
    if robust_monthly < required_monthly - 1e-9:
        reasons.append('robust_growth_below_target')
    if positive_ratio < targets.minimum_positive_month_ratio - 1e-12:
        reasons.append('too_few_positive_months')
    if floor_ratio < targets.minimum_floor_month_ratio:
        reasons.append('too_few_months_above_floor')
    if abs(dd) > targets.maximum_drawdown_percent:
        reasons.append('economic_drawdown_limit')
    if liqs != 0:
        reasons.append('liquidation')
    if not complete:
        reasons.append('incomplete_full_month_coverage')
    if net <= 0:
        reasons.append('nonpositive_account_return')
    target_met = not reasons
    enough_history = full >= targets.minimum_full_months
    sufficient = enough_history and activity >= 1 and complete and trades > 0
    if not enough_history:
        reasons.append('insufficient_full_months')
    if activity < 1 or trades <= 0:
        reasons.append('insufficient_monthly_trade_support')
    drawdown_ratio = min(10., abs(dd) / targets.maximum_drawdown_percent)
    deficit = (60 * max(0., 1 - conservative_monthly / required_monthly)
        + 25 * max(0., 1 - floor_ratio / targets.minimum_floor_month_ratio)
        + 80 * max(0., 1 - positive_ratio / targets.minimum_positive_month_ratio)
        + 20 * (1 - consistency['monthly_reliability_score'] / 100)
        + 100 * max(0., drawdown_ratio - 1)
        + 20 * (1 - min(1., full / targets.minimum_full_months))
        + 20 * (1 - activity) + 20 * (1 - count / expected)
        + 20 * (1 - full / expected) + 100 * int(liqs != 0))
    evidence.update(economic_observed=True, economic_target_met=target_met,
        economic_evidence_sufficient=sufficient, economic_qualified=target_met and sufficient,
        economic_reasons=reasons, annual_equivalent_return_percent=_annual_equivalent(actual_monthly),
        robust_monthly_return_percent=robust_monthly,
        robust_annual_equivalent_return_percent=_annual_equivalent(robust_monthly),
        monthly_floor_met_ratio=floor_ratio, monthly_target_met_ratio=target_ratio,
        monthly_worst_return_percent=min(months) * 100,
        economic_growth_attainment=max(0., min(1., conservative_monthly / required_monthly)),
        economic_target_deficit=deficit)
    return evidence


def economic_score(utility, evidence):
    """Continuous exploration below zero; only economically qualified fits >0."""
    if evidence['economic_qualified']:
        target_score = 100 * math.tanh(max(0., utility) / 200)
    else:
        target_score = -1 - evidence['economic_target_deficit'] + .99 * math.tanh(utility / 200)
    return min(utility, target_score)
