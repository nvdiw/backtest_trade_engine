"""Shared, explainable monthly objective for TradeEngine and all search modes.

Financial results and the strategy's raw score are never rewritten. These are
bounded search preferences, not estimates of future profitability.
"""
import math

from research_quality import quality_score
from economic_targets import DEFAULT_TARGETS, economic_evidence, economic_score
from monthly_consistency import CONSISTENCY_COLUMNS, monthly_consistency, wilson_lower_bound


OBJECTIVE_POLICY = 'monthly-targets-v6'
MONTHLY_POSITIVE_RATIO_WEIGHT = 120.
MONTHLY_ALL_POSITIVE_WEIGHT = 40.
MONTHLY_PROFIT_MAGNITUDE_WEIGHT = 120.
MONTHLY_PROFIT_SCALE = .10  # Fractional return: 10% earns half the magnitude cap.
OBJECTIVE_COLUMNS = [
    'objective_policy', 'objective_score_unit', 'objective_raw_base_score',
    'objective_normalization_months', 'objective_base_score',
    'monthly_net_return_percent', 'monthly_positive_ratio',
    'monthly_evidence_support', 'monthly_consistency_bonus',
    'monthly_profit_magnitude', 'monthly_magnitude_support',
    'monthly_magnitude_bonus', 'monthly_total_bonus',
    'annual_equivalent_return_percent', 'robust_monthly_return_percent',
    'monthly_floor_met_ratio', 'monthly_target_met_ratio', 'economic_qualified',
    'objective_raw_contribution', 'monthly_target_bonus', 'monthly_worst_profit_bonus',
    'absolute_drawdown_penalty', 'economic_score_penalty',
    'monthly_downside_penalty', 'monthly_worst_month_penalty',
    'monthly_concentration_penalty', 'nonpositive_return_penalty',
    'qualification_score', 'objective_search_signal', 'monthly_soft_floor_ratio',
    'monthly_soft_target_ratio', 'drawdown_duration_penalty', 'monthly_loss_streak',
    'monthly_loss_streak_penalty',
    'monthly_search_reliability', 'search_target_deficit',
    *[key for key in CONSISTENCY_COLUMNS if key != 'monthly_positive_ratio'],
    'objective_breakdown_json',
]


def _finite(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def score_months(result):
    """Exposure-independent duration divisor; never amplify sub-month runs.

    Complete calendar months take precedence over a 30.4375-day approximation.
    Flat/inactive months still count. Custom strategies can supply elapsed days
    or a monthly series; without either, no duration can be inferred here.
    """
    calendar = _finite(result.get('calendar_months'))
    full = _finite(result.get('monthly_full_months'))
    if calendar is not None and calendar >= 1 and calendar == full:
        return calendar
    days = _finite(result.get('backtest_days'))
    if days is not None and days > 0:
        return max(1., days / (365.25 / 12.))
    if calendar is not None and calendar >= 1:
        return calendar
    values = result.get('monthly_returns')
    if isinstance(values, (list, tuple)) and values:
        return float(len(values))
    return None


def monthly_net_return(result):
    """Equivalent compounded monthly return in percentage points, not CAGR."""
    net = _finite(result.get('total_profit_percent'))
    if net is None:
        return None
    months = score_months(result)
    if months is None:
        return net  # Compatibility for plug-ins lacking time metadata.
    if net <= -100.:
        return -100.
    return 100. * math.expm1(math.log1p(net / 100.) / months)


def objective_breakdown(result, raw_score):
    """Return a JSON-safe decomposition; monthly returns use fractions.

    Absolute return targets dominate bounded raw-score credit. Small profits
    get cubic attenuation, independent of a deceptively small drawdown. Scores
    rank exploration continuously; qualification_score and economic_qualified
    separately enforce return, stability, risk and sample targets. Average
    activity is a support heuristic, not evidence of activity in every month.
    """
    raw_base = quality_score(result, raw_score)
    duration = score_months(result)
    base = raw_base / duration if duration is not None else raw_base
    details = dict(
        objective_policy=OBJECTIVE_POLICY,
        objective_score_unit='per_month' if duration is not None else 'duration_unavailable',
        objective_raw_base_score=raw_base if math.isfinite(raw_base) else None,
        objective_normalization_months=duration,
        objective_base_score=base if math.isfinite(base) else None,
        objective_raw_contribution=0., monthly_target_bonus=0., monthly_worst_profit_bonus=0.,
        absolute_drawdown_penalty=0., economic_score_penalty=0.,
        monthly_net_return_percent=monthly_net_return(result),
        monthly_status='unavailable', monthly_count=0, monthly_positive_months=0,
        monthly_positive_ratio=None, monthly_evidence_support=0.,
        monthly_profit_strength=0., monthly_all_positive=False,
        monthly_ratio_bonus=0., monthly_all_positive_bonus=0.,
        monthly_consistency_bonus=0., monthly_profit_magnitude=0.,
        monthly_magnitude_support=0., monthly_magnitude_bonus=0.,
        monthly_total_bonus=0., monthly_downside_penalty=0.,
        monthly_worst_month_penalty=0., monthly_concentration_penalty=0.,
        nonpositive_return_penalty=0., objective_score=None,
        qualification_score=None, objective_search_signal=None,
        monthly_soft_floor_ratio=None, monthly_soft_target_ratio=None,
        drawdown_duration_penalty=0., monthly_loss_streak=0,
        monthly_loss_streak_penalty=0.,
        monthly_search_reliability=0., search_target_deficit=None,
    )
    details.update(monthly_consistency(result))
    economic = economic_evidence(result)
    details.update(economic)
    if economic['economic_observed']:
        details['objective_score_unit'] = 'continuous_monthly_search'
    if not math.isfinite(base):
        details['monthly_status'] = 'failed_quality_gate'
        return details
    values = result.get('monthly_returns')
    if values is None or isinstance(values, (list, tuple)) and not values:
        trades_hint = _finite(result.get('closed_trades'))
        if trades_hint is not None and trades_hint <= 0:
            inactive_score = min(base, -4000.)
            details.update(monthly_status='no_closed_trades',
                nonpositive_return_penalty=-inactive_score, objective_score=inactive_score)
            return details
        details['objective_score'] = base
        return details
    if not isinstance(values, (list, tuple)):
        details['monthly_status'] = 'invalid_monthly_returns'
        return details
    months = [_finite(value) for value in values]
    if any(value is None or value < -1 for value in months):
        details['monthly_status'] = 'invalid_monthly_returns'
        return details
    count = len(months)
    # Calendar coverage comes from the engine, not from the count of nonzero
    # returns. A custom strategy without calendar metadata owns its series.
    expected = _finite(result.get('calendar_months', count))
    full = _finite(result.get('monthly_full_months', count))
    observed = _finite(result.get('monthly_observed_months', count))
    if (expected is None or full is None or observed is None
            or expected < count or expected < 1 or not expected.is_integer()
            or full < 0 or full > expected or not full.is_integer()
            or observed != count):
        details['monthly_status'] = 'invalid_monthly_coverage'
        return details
    net = _finite(result.get('total_profit_percent'))
    details.update(monthly_count=count, monthly_expected_months=int(expected),
        monthly_full_months=int(full), monthly_positive_months=sum(value > 0 for value in months))
    drawdown = _finite(result.get('maximum_drawdown'))
    trades = _finite(result.get('closed_trades'))
    liquidations = _finite(result.get('liquidations', 0))
    if (net is None or drawdown is None or trades is None or liquidations is None
            or not economic['economic_observed']):
        details['monthly_status'] = 'missing_economic_metrics'
        return details
    if trades <= 0:
        # A zero score would beat every sub-target negative score and train the
        # search to avoid trading. Keep inactivity below exploration candidates.
        inactive_score = min(base, -4000.)
        details.update(monthly_status='no_closed_trades', monthly_count=count,
                       monthly_expected_months=int(expected), monthly_full_months=int(full),
                       nonpositive_return_penalty=-inactive_score, objective_score=inactive_score)
        return details
    # Absolute downside thresholds: a larger DD must never dilute a penalty.
    risk_scale = DEFAULT_TARGETS.monthly_floor_percent
    positive = sum(value > 0 for value in months)
    ratio = positive / expected
    complete = count == expected
    activity = min(1., math.sqrt(trades / (5. * expected)))
    support = min(1., max(0., full - 1.) / 3.) * activity * (count / expected)
    risk_quality = 1 / (1 + (min(abs(drawdown), 1e6) / 10) ** 2)
    strength = economic['economic_growth_attainment'] ** 3 * risk_quality if liquidations == 0 else 0.
    all_positive = complete and full == expected and positive == expected
    soft_positive = math.fsum(min(1., max(0., r) / .01) for r in months) / expected
    search_reliability = (100 * soft_positive ** 2 * wilson_lower_bound(soft_positive * full, full)
                          * details['monthly_history_coverage'])
    ratio_bonus = (MONTHLY_POSITIVE_RATIO_WEIGHT * search_reliability / 100
                   * support * strength)
    # Full positive-month status is reported, without a discontinuous reward.
    perfect_bonus = 0.
    # Average, never sum, bounded rewards over ALL calendar months. Flat and
    # losing months contribute zero. The concave curve favors distributed gains
    # and still distinguishes 10%, 12%, 20%, etc., without an exploitable cliff.
    magnitude = math.fsum(max(0., value) / (max(0., value) + MONTHLY_PROFIT_SCALE)
                          for value in months) / expected
    magnitude_support = min(1., full / 4.) * activity * (count / expected)
    magnitude_bonus = (MONTHLY_PROFIT_MAGNITUDE_WEIGHT * magnitude * magnitude_support * strength
                       if complete else 0.)
    # Fractional returns are converted to percentage points only here.
    downside = math.hypot(*(min(0., value) * 100 for value in months)) / math.sqrt(count)
    worst = abs(min(0., min(months))) * 100
    downside_penalty = 40. * math.tanh(downside / risk_scale)
    worst_penalty = 40. * math.tanh(worst / risk_scale)
    gains = [max(0., value) for value in months]
    max_gain = max(gains)
    concentration = 0.
    if count > 1 and max_gain > 0:
        # Zero for equal gains; one when a single month supplies all gains.
        gain_sum_scaled = math.fsum(value / max_gain for value in gains)
        concentration = max(0., (1. / gain_sum_scaled - 1. / count) / (1. - 1. / count))
    concentration_penalty = 30. * concentration * math.tanh(max_gain * 100 / DEFAULT_TARGETS.monthly_target_percent)
    bonus = ratio_bonus + perfect_bonus if complete else 0.
    soft_floor = math.fsum(max(0., r) / (max(0., r) + DEFAULT_TARGETS.monthly_floor_percent / 100)
                          for r in months) / expected
    soft_target = math.fsum(max(0., r) / (max(0., r) + DEFAULT_TARGETS.monthly_target_percent / 100)
                           for r in months) / expected
    target_bonus = ((80. * soft_floor + 120. * soft_target)
                    * support * strength if complete else 0.)
    worst_profit_bonus = (80 * min(1., max(0., min(months) * 100) / DEFAULT_TARGETS.monthly_floor_percent)
                          * support * strength if complete else 0.)
    total_bonus = bonus + magnitude_bonus + target_bonus + worst_profit_bonus
    raw_contribution = 10 * math.tanh(base / 50) * strength
    absolute_drawdown_penalty = 30 * min(10., abs(drawdown) / DEFAULT_TARGETS.maximum_drawdown_percent) ** 2
    adjusted = (raw_contribution + total_bonus - downside_penalty - worst_penalty
                - concentration_penalty - absolute_drawdown_penalty)
    # A losing account cannot acquire a positive objective from the raw
    # win-rate/profit-factor score or a high number of small winning months.
    return_penalty = max(0., adjusted) if net <= 0 else 0.
    before_target = adjusted - return_penalty
    target_penalty = before_target - economic_score(before_target, economic)
    streak = current = 0
    for r in months:
        current = current + 1 if r < 0 else 0
        streak = max(streak, current)
    streak_penalty = 15 * (streak / expected) ** 2
    duration_penalty = 0.
    if result.get('equity_path_observed'):
        days = _finite(result.get('drawdown_duration_days'))
        coverage = _finite(result.get('underwater_time_ratio'))
        depth = _finite(result.get('mean_underwater_depth_percent'))
        if days is not None and coverage is not None and depth is not None:
            duration_penalty = 20 * math.tanh(max(0., days) / 90) * min(1., max(0., coverage)) \
                * math.tanh(max(0., depth) / 2)
    conservative = min(details['monthly_net_return_percent'], economic['robust_monthly_return_percent'])
    growth_margin = conservative / economic['required_monthly_return_percent'] - 1
    floor_progress = math.fsum(min(1., max(0., r) / (DEFAULT_TARGETS.monthly_floor_percent / 100))
                               for r in months) / expected
    search_deficit = (economic['economic_target_deficit']
        - 25 * max(0., 1 - economic['monthly_floor_met_ratio'] / DEFAULT_TARGETS.minimum_floor_month_ratio)
        + 25 * max(0., 1 - floor_progress / DEFAULT_TARGETS.minimum_floor_month_ratio)
        - 80 * max(0., 1 - ratio / DEFAULT_TARGETS.minimum_positive_month_ratio)
        + 80 * max(0., 1 - soft_positive / DEFAULT_TARGETS.minimum_positive_month_ratio)
        + 20 * (details['monthly_reliability_score'] - search_reliability) / 100)
    signal = (120 * math.tanh(2 * growth_margin) + .15 * before_target
              - .5 * search_deficit - duration_penalty - streak_penalty)
    search_score = 100 * math.tanh(signal / 100)
    details.update(
        monthly_status='complete' if complete else 'missing_months',
        monthly_count=count, monthly_expected_months=int(expected),
        monthly_full_months=int(full), monthly_positive_months=positive,
        monthly_positive_ratio=ratio, monthly_evidence_support=support,
        monthly_profit_strength=strength, monthly_all_positive=all_positive,
        monthly_ratio_bonus=ratio_bonus if complete else 0.,
        monthly_all_positive_bonus=perfect_bonus if complete else 0.,
        monthly_consistency_bonus=bonus, monthly_profit_magnitude=magnitude,
        monthly_magnitude_support=magnitude_support, monthly_magnitude_bonus=magnitude_bonus,
        monthly_total_bonus=total_bonus, monthly_downside_penalty=downside_penalty,
        objective_raw_contribution=raw_contribution, monthly_target_bonus=target_bonus,
        monthly_worst_profit_bonus=worst_profit_bonus, absolute_drawdown_penalty=absolute_drawdown_penalty,
        economic_score_penalty=target_penalty,
        monthly_worst_month_penalty=worst_penalty,
        monthly_concentration_penalty=concentration_penalty,
        nonpositive_return_penalty=return_penalty,
        qualification_score=before_target - target_penalty,
        objective_search_signal=signal, objective_score=search_score,
        monthly_soft_floor_ratio=soft_floor, monthly_soft_target_ratio=soft_target,
        drawdown_duration_penalty=duration_penalty, monthly_loss_streak=streak,
        monthly_loss_streak_penalty=streak_penalty,
        monthly_search_reliability=search_reliability, search_target_deficit=search_deficit,
    )
    return details


def objective_score(result, raw_score):
    value = objective_breakdown(result, raw_score)['objective_score']
    return value if value is not None else -math.inf


def objective_columns(result, raw_score):
    """Reporting fields describe this objective before caller-specific gates."""
    from strategy_output import dumps
    details = objective_breakdown(result, raw_score)
    return {**{key: details[key] for key in OBJECTIVE_COLUMNS[:-1]},
            'objective_breakdown_json': dumps(details)}


def assert_objective_policy(config):
    if config.get('objective_policy') != OBJECTIVE_POLICY:
        raise ValueError(
            f'Optimizer scoring changed ({OBJECTIVE_POLICY}). Old scores '
            'cannot be mixed with this objective. Use a NEW --output-dir; '
            'reuse parameters with --base-source file --base-params PATH.'
        )
