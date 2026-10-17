"""Strategy-neutral downside preferences, separate from the financial ledger.

Returns use fractions. All averages use a fixed calendar denominator, never a
sum that increases merely because a backtest is longer. Tail means use exact
fractional empirical weights, including when alpha*n is not an integer.
"""
import math


TAIL_FRACTION = .10


def huber_shortfall(value):
    """Nonnegative, continuously differentiable loss with no downside cap."""
    value = max(0., float(value))
    return value * value if value <= 1 else 2 * value - 1


def lower_tail_mean(values, fraction=TAIL_FRACTION):
    if not values or not 0 < fraction <= 1:
        raise ValueError('Tail mean requires observations and fraction in (0, 1]')
    ordered = sorted(float(x) for x in values)
    if any(not math.isfinite(x) for x in ordered):
        raise ValueError('Tail observations must be finite')
    mass = len(ordered) * fraction
    whole = int(mass)
    remainder = mass - whole
    total = math.fsum(ordered[:whole])
    if remainder > 0:
        total += remainder * ordered[whole]
    return total / mass


def monthly_risk(months, expected, floor=.05):
    """Observed risk plus an explicit missing-calendar preference penalty.

    Unknown returns are never invented as financial observations. The floor
    shortfall includes one unit for each missing month; downside and tail risk
    are measured only on observations and are not diluted by missing months.
    """
    n = len(months)
    tail = lower_tail_mean(months)
    floor_gap = (math.fsum(huber_shortfall((floor-r) / floor) for r in months)
                 + max(0., expected-n)) / expected
    downside = math.fsum(huber_shortfall(-r / floor) for r in months) / n
    worst = max(0., -min(months))
    # A bad month approaches zero smoothly from both sides. It does not become
    # a large new reward merely by moving from -epsilon to +epsilon.
    bad_ratio = (math.fsum(min(1., max(0., (.01-r) / .02)) for r in months)
                 + max(0., expected-n)) / expected
    return dict(monthly_tail_fraction=TAIL_FRACTION,
        monthly_tail_return_percent=tail * 100,
        monthly_floor_shortfall=floor_gap,
        monthly_soft_bad_ratio=bad_ratio,
        monthly_floor_shortfall_penalty=35. * floor_gap,
        monthly_bad_ratio_penalty=30. * bad_ratio ** 2,
        monthly_tail_penalty=20. * huber_shortfall(-tail / floor),
        monthly_downside_penalty=20. * downside,
        monthly_worst_month_penalty=12. * huber_shortfall(worst / floor))
