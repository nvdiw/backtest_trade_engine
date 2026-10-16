"""Strategy-neutral monthly evidence. Scores are preferences, not probabilities.

Use every calendar month in the positive ratio. Wilson's one-sided 95% lower
bound supplies a bounded history adjustment; serially dependent market months
mean it must not be interpreted as a calibrated future success probability.
"""
import math


CONSISTENCY_POLICY = 'positive-months-wilson-v1'
WILSON_Z = 1.6448536269514722
CONSISTENCY_COLUMNS = [
    'monthly_consistency_policy', 'monthly_consistency_available',
    'monthly_positive_ratio', 'monthly_full_observed_months',
    'monthly_full_positive_months', 'monthly_positive_lower_bound',
    'monthly_history_coverage', 'monthly_reliability_score',
]


def _number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def wilson_lower_bound(positive, total):
    if total <= 0:
        return 0.
    ratio = positive / total
    z2 = WILSON_Z ** 2
    return max(0., (ratio + z2 / (2 * total) - WILSON_Z * math.sqrt(
        ratio * (1 - ratio) / total + z2 / (4 * total ** 2))) / (1 + z2 / total))


def monthly_consistency(result):
    """Compute once from observations, never trust cached score fields.

    R = 100 * (positive / calendar)^2 * Wilson(full_positive, full_calendar)
        * (full_observed / calendar).
    Missing months remain failures in the denominators. Engine reports provide
    exact full-month counts; custom partial-series reports use conservative
    lower counts when the locations of the partial months are unknown.
    """
    details = dict(monthly_consistency_policy=CONSISTENCY_POLICY,
        monthly_consistency_available=False, monthly_positive_ratio=None,
        monthly_full_observed_months=0, monthly_full_positive_months=0,
        monthly_positive_lower_bound=0., monthly_history_coverage=0.,
        monthly_reliability_score=0.)
    values = result.get('monthly_returns')
    if not isinstance(values, (list, tuple)) or not values:
        return details
    months = [_number(value) for value in values]
    count = len(months)
    total = _number(result.get('calendar_months', count))
    full = _number(result.get('monthly_full_months', count))
    observed = _number(result.get('monthly_observed_months', count))
    if (any(value is None or value < -1 for value in months)
            or total is None or total < count or not total.is_integer()
            or full is None or not full.is_integer() or not 0 <= full <= total
            or observed != count):
        return details
    positive = sum(value > 0 for value in months)
    partial = total - full
    known_full = _number(result.get('monthly_full_observed_months', max(0., count - partial)))
    positive_full = _number(result.get('monthly_full_positive_months', max(0., positive - partial)))
    if (known_full is None or positive_full is None
            or not known_full.is_integer() or not positive_full.is_integer()
            or not max(0., count - partial) <= known_full <= min(full, count)
            or not max(0., positive - partial) <= positive_full <= min(positive, known_full)
            or positive - positive_full > count - known_full):
        return details
    ratio = positive / total
    lower = wilson_lower_bound(positive_full, full)
    coverage = known_full / total
    details.update(monthly_consistency_available=True, monthly_positive_ratio=ratio,
        monthly_full_observed_months=int(known_full), monthly_full_positive_months=int(positive_full),
        monthly_positive_lower_bound=lower, monthly_history_coverage=coverage,
        monthly_reliability_score=100 * ratio ** 2 * lower * coverage)
    return details
