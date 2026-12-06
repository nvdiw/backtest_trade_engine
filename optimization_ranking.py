"""Research-only ranking. These scores never feed optimizer selection or signals."""
from dataclasses import dataclass
import math
from evaluation_termination import hard_rejected


@dataclass(frozen=True)
class AnalysisConfig:
    minimum_trades: int = 30
    target_trades: int = 100
    maximum_drawdown: float = 35.0
    minimum_return: float = 0.0
    maximum_opposite_loss_ratio: float = 0.5
    return_weight: float = 0.7
    profit_factor_weight: float = 0.3
    drawdown_weight: float = 0.5
    minimum_region_samples: int = 20
    minimum_positive_rate: float = 0.6
    minimum_eligible_rate: float = 0.5
    bins: int = 8
    top_rows: int = 100
    activity_warning_fraction: float = 0.5

    def __post_init__(self):
        if not 0 < self.minimum_trades <= self.target_trades:
            raise ValueError('Require 0 < minimum_trades <= target_trades')
        if self.maximum_drawdown <= 0 or self.minimum_region_samples < 2 or self.bins < 2 or self.top_rows < 1:
            raise ValueError('Invalid analysis limits')
        if not 0 <= self.minimum_positive_rate <= 1 or not 0 <= self.minimum_eligible_rate <= 1 or self.maximum_opposite_loss_ratio < 0 or not 0 <= self.activity_warning_fraction <= 1:
            raise ValueError('Invalid analysis rates')
        if min(self.return_weight, self.profit_factor_weight, self.drawdown_weight) < 0:
            raise ValueError('Score weights must be nonnegative')


def number(value, default=None):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def enabled(value, default=True):
    if value is None or str(value).lower() in ('', 'nan', 'none'):
        return default
    return str(value).lower() not in ('false', '0', '0.0')


def rejection_reasons(row, config):
    """Recover measurable failed gates; eligibility itself stays authoritative.

    Historical rows may lack thresholds: callers label reconstruction explicitly.
    Errors are infrastructure observations, not economic failures.
    """
    if hard_rejected(row):
        return ['EVALUATION_HARD_RISK_TERMINATION']
    if row.get('error'):
        return ['EVALUATION_ERROR']
    trades = number(row.get('closed_trades'), 0)
    minimum = number(row.get('required_trades'), config.get('minimum_trades', 0))
    reasons = []
    if trades == 0:
        reasons.append('NO_TRADES')
    if trades < (minimum or 0):
        reasons.append('INSUFFICIENT_TRADES')
    directional = number(row.get('required_directional_trades'), 0)
    if directional and any(enabled(row.get('enable_' + side)) and
                           number(row.get(side + '_trades'), 0) < directional
                           for side in ('long', 'short')):
        reasons.append('INSUFFICIENT_DIRECTIONAL_TRADES')
    limit = number(row.get('maximum_allowed_drawdown'), number(config.get('maximum_allowed_drawdown')))
    dd = number(row.get('maximum_drawdown'))
    if limit is not None and (dd is None or abs(dd) > limit):
        reasons.append('MISSING_DRAWDOWN' if dd is None else 'EXCESSIVE_DRAWDOWN')
    if row.get('research_quality_policy'):
        from research_quality import frequency_quality
        reasons.extend(reason.upper() for reason in frequency_quality(row, row['research_quality_policy'])['reasons']
                       if reason.upper() not in reasons)
    if number(row.get('objective_score')) is None and not reasons:
        reasons.append('OTHER')
    return reasons


def research_metrics(row, config=AnalysisConfig()):
    """Bounded heuristic, not a probability or an OOS validation claim.

    confidence = min(1, n/target). Positive evidence is shrunk; negative
    evidence is never improved by low sample size. score = 100 *
    [w_return*tanh(return/max(1,abs(DD))) + w_pf*tanh(log(PF)) -
    w_dd*min(1,abs(DD)/DD_limit)], shrinking each positive term only.
    Missing return/DD => no score; infinite PF remains in raw data but is
    excluded from scoring. Minimum samples are a research shortlist guard only.
    """
    count = number(row.get('closed_trades'), 0)
    confidence = min(1.0, max(0.0, count) / config.target_trades)
    ret = number(row.get('total_profit_percent'))
    dd = number(row.get('maximum_drawdown'))
    pf = number(row.get('profit_factor'))
    score = None
    if ret is not None and dd is not None and count > 0 and not hard_rejected(row) and not row.get('error'):
        terms = [(config.return_weight, math.tanh(ret / max(1, abs(dd))))]
        if pf is not None and pf >= 0:
            terms.append((config.profit_factor_weight, math.tanh(math.log(max(pf, 1e-12)))))
        score = 100 * (sum(weight * term * (confidence if term > 0 else 1)
                           for weight, term in terms)
                       - config.drawdown_weight * min(1.0, abs(dd) / config.maximum_drawdown))
    safe = (score is not None and count >= config.minimum_trades
            and ret > config.minimum_return and abs(dd) <= config.maximum_drawdown
            and number(row.get('liquidations'), 0) == 0 and not row.get('error'))
    return dict(sample_confidence=confidence, research_robust_score=score,
                research_safe=safe, confidence_kind='sample_coverage_heuristic_v1')


def directional_safety(row, side, config=AnalysisConfig()):
    other = 'short' if side == 'long' else 'long'
    reasons = []
    if not row.get('research_safe'):
        reasons.append('UNSAFE_OVERALL_RESULT')
    profit = number(row.get(side + '_profit'))
    opposite = number(row.get(other + '_profit'))
    if not enabled(row.get('enable_' + side)):
        reasons.append('DISABLED_DIRECTION')
    if number(row.get(side + '_trades'), 0) < config.minimum_trades:
        reasons.append('INSUFFICIENT_SIDE_TRADES')
    if profit is None or profit <= 0:
        reasons.append('NO_POSITIVE_SIDE_PROFIT')
    if enabled(row.get('enable_' + other)) and opposite is None:
        reasons.append('MISSING_OPPOSITE_RESULT')
    if profit is not None and profit > 0 and opposite is not None:
        if max(0, -opposite) / profit > config.maximum_opposite_loss_ratio:
            reasons.append('EXCESSIVE_OPPOSITE_LOSS')
    return reasons
