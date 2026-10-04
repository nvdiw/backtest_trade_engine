"""Offline evidence interpretations. Never imported by production selection.

Classification is derived from stage records/plans and existing gate metadata;
it is not a second persisted eligibility authority. Unknown labels stay None.
"""
from collections import Counter
import copy
import math
import random

from evaluation_termination import hard_rejected
from optimizer_defaults import AUTO_STAGE_WEIGHTS
from optimizer_learning import _finite_number, _score_percentiles, _apply_funnel_learning_scores
from optimizer_evidence import apply_profit_learning
from surrogate_diagnostics import rank_correlation

OBSERVED = frozenset(('OBSERVED_GOOD', 'OBSERVED_BAD', 'OBSERVED_NEUTRAL'))


def classify_stage(record, *, planned=None, stage_complete=False, minimum_trades=None):
    if record is None:
        if planned is False and stage_complete:
            return 'NOT_PROMOTED'
        return 'NOT_EVALUATED'
    result = record.get('result') or {}
    if record.get('error') == 'candidate failed one or more walk-forward folds':
        folds=record.get('research_fold_evidence')
        if not folds:
            return 'NOT_EVALUATED'  # aggregate error text does not identify cause
        for category in ('EXECUTION_FAILED','CENSORED','NOT_EVALUATED','INSUFFICIENT_SAMPLE','OBSERVED_BAD'):
            if category in folds:
                return category
        return 'OBSERVED_BAD'  # sufficient observed folds failed economic gates
    if record.get('error'):
        return 'EXECUTION_FAILED'
    if record.get('evaluation_censored') or result.get('evaluation_censored'):
        return 'CENSORED'
    if hard_rejected(record):
        return 'OBSERVED_BAD'  # completed hard-risk rejection, not a partial run
    sample = record.get('sample_evidence') or record.get('sample_quality') or {}
    required = minimum_trades
    if required is None:
        required = record.get('required_trades')
    count = _finite_number(result.get('closed_trades'))
    if (sample.get('sample_status') in ('INSUFFICIENT', 'MARGINAL')
            or record.get('insufficient_directions')
            or str(record.get('learning_source', '')).startswith('insufficient_')
            or (required is not None and (count is None or count < required))
            or count is None or count == 0):
        return 'INSUFFICIENT_SAMPLE'
    profit = _finite_number(result.get('total_profit_percent'))
    if profit is None:
        return 'NOT_EVALUATED'  # no recoverable economic observation
    return 'OBSERVED_GOOD' if profit > 0 else 'OBSERVED_BAD' if profit < 0 else 'OBSERVED_NEUTRAL'


def target_comparison(stages, plans=None, completed=(), profit_overlay=False):
    """A exact legacy; B valid observed stages; C quality plus separate survival.

    C is deliberately multi-output: no unmeasured blend of quality/survival.
    Partial hard-risk runs supply a zero policy label, explicitly censored.
    Insufficient samples and infrastructure errors cannot supply B quality.
    """
    plans = plans or {}
    legacy = copy.deepcopy(stages.get('discovery', []))
    _apply_funnel_learning_scores(legacy, stages)
    raw_legacy = {r['candidate_id']: r.get('learning_score') for r in legacy}
    if profit_overlay:
        apply_profit_learning(legacy, stages, AUTO_STAGE_WEIGHTS)
    legacy_map = {r['candidate_id']: r.get('learning_score') for r in legacy}
    percentiles = {s: _score_percentiles(rows) for s, rows in stages.items()
                   if s in AUTO_STAGE_WEIGHTS and rows}
    maps = {s: {r['candidate_id']: r for r in rows} for s, rows in stages.items()}
    output = []
    for row in stages.get('discovery', []):
        cid = row['candidate_id']
        evidence, quality, survival = {}, [], {}
        for stage in stages:
            if stage not in AUTO_STAGE_WEIGHTS:
                continue
            record = maps[stage].get(cid)
            planned = cid in plans[stage] if stage in plans else None
            category = classify_stage(record, planned=planned, stage_complete=stage in completed)
            percentile = percentiles.get(stage, {}).get(cid)
            policy_label = 0.0 if category == 'CENSORED' else None
            if category in OBSERVED and percentile is not None and not hard_rejected(record):
                quality.append((AUTO_STAGE_WEIGHTS[stage], percentile))
            elif policy_label is not None or (category == 'OBSERVED_BAD' and hard_rejected(record)):
                quality.append((AUTO_STAGE_WEIGHTS[stage], 0.0))
            evidence[stage] = dict(category=category, percentile=percentile, policy_label=policy_label)
            if stage != 'discovery':
                survival[stage] = (int(planned) if planned is not None else None)
        weight = sum(w for w, _ in quality)
        observed = sum(w*v for w, v in quality)/weight if weight else None
        if hard_rejected(row) or row.get('error'):
            observed=None  # preserve Discovery exclusion under existing policy
        output.append(dict(candidate_id=cid, params=row['params'], current=legacy_map[cid],
                           current_funnel=raw_legacy[cid],observed_funnel=observed,
                           observed_only=observed, observed_weight=weight,
                           promotion_aware=dict(observed_quality=observed, survival=survival),
                           evidence=evidence))
    if profit_overlay:
        # Hold the campaign's economic overlay constant across A/B. Replace
        # only its rank input and eligible observation support, never remove
        # profit learning from one arm while retaining it in the other.
        by_id={r['candidate_id']:r for r in output}
        observed_history=[]
        for row in copy.deepcopy(stages.get('discovery',[])):
            quality=by_id[row['candidate_id']]['observed_funnel']
            if quality is not None:
                row['learning_score']=quality
                observed_history.append(row)
        quality_stages={s:[r for r in records if classify_stage(r) in OBSERVED or classify_stage(r)=='CENSORED']
                        for s,records in stages.items()}
        apply_profit_learning(observed_history,quality_stages,AUTO_STAGE_WEIGHTS)
        for row in observed_history:
            by_id[row['candidate_id']]['observed_only']=row['learning_score']
    return output


def evidence_summary(rows):
    stages = sorted({stage for row in rows for stage in row['evidence'] if stage != 'discovery'})
    affected = [row for row in rows if any(row['evidence'].get(s, {}).get('percentile') is None for s in stages)]
    counts = Counter(item['category'] for row in rows for s,item in row['evidence'].items() if s != 'discovery')
    paired = [(r['current'], r['observed_only']) for r in rows
              if _finite_number(r['current']) is not None and r['observed_only'] is not None]
    training=[r for r in rows if _finite_number(r.get('current')) is not None]
    affected_training=[r for r in affected if _finite_number(r.get('current')) is not None]
    return dict(discovery_rows=len(rows), affected_rows=len(affected),
                affected_rate=len(affected)/len(rows) if rows else None,
                training_rows=len(training),affected_training_rows=len(affected_training),
                affected_training_rate=len(affected_training)/len(training) if training else None,
                downstream_categories=dict(counts), label_pairs=len(paired),
                label_spearman=rank_correlation(*zip(*paired)) if len(paired) >= 8 else None)


def rejected_sample(candidates, promoted_ids, count, seed):
    """Uniform deterministic sample without replacement; never promotion input."""
    pool = sorted((copy.deepcopy(r) for r in candidates if r['candidate_id'] not in set(promoted_ids)),
                  key=lambda r: r['candidate_id'])
    return random.Random(seed).sample(pool, min(max(0, count), len(pool)))


def wilson(successes, count):
    if not count:
        return None
    z = 1.959963984540054
    p = successes/count
    denominator = 1+z*z/count
    center = (p+z*z/(2*count))/denominator
    half = z*math.sqrt(p*(1-p)/count+z*z/(4*count*count))/denominator
    return [max(0, center-half), min(1, center+half)]


def rejected_audit_metrics(observations, rejected_population, promoted_observations):
    def known(r):
        # The audit estimand is *eligibility*, so insufficient samples and
        # hard-risk censoring are observed gate failures, while their economic
        # quality remains unknown. Dropping them would inflate pass estimates.
        return (classify_stage(r) in OBSERVED | {'INSUFFICIENT_SAMPLE','CENSORED'}
                and bool(r.get('result')) and r.get('eligible') is not None)
    valid = [r for r in observations if known(r)]
    passed = sum(bool(r['eligible']) for r in valid)
    promoted = [r for r in promoted_observations if known(r)]
    true_positive = sum(bool(r['eligible']) for r in promoted)
    estimated_missed = rejected_population*passed/len(valid) if valid else None
    denominator = true_positive+estimated_missed if estimated_missed is not None else None
    return dict(audited_rejected_count=len(observations), audited_valid_count=len(valid),
        audited_rejected_later_stage_pass_count=passed, rejected_population=rejected_population,
        rejected_pass_rate=passed/len(valid) if valid else None, rejected_pass_rate_ci95=wilson(passed,len(valid)),
        estimated_missed_pass_count=estimated_missed,
        estimated_false_negative_rate=estimated_missed/denominator if denominator else None,
        estimated_counterfactual_recall=true_positive/denominator if denominator else None,
        promotion_precision=true_positive/len(promoted) if promoted else None,
        missed_top_region_rate=None,
        limitation='Stage eligibility, not temporal acceptance. Sample/risk failures retain their actual gate outcome; missing/error rows excluded and nonresponse can bias estimates. Region recall requires rejected region measurements.')


def paired_correlation(rows, x, y, minimum=8):
    pairs = [(a,b) for r in rows for a,b in [(_finite_number(r.get(x)), _finite_number(r.get(y)))]
             if a is not None and b is not None]
    return dict(pairs=len(pairs), minimum_pairs=minimum,
                spearman=rank_correlation(*zip(*pairs)) if len(pairs) >= minimum else None)
