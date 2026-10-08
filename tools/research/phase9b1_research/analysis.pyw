"""Default-off evidence accumulation; no production policy or file writes."""
from collections import Counter, defaultdict
from datetime import datetime
import math
import random

from optimizer_experiments import signature
from optimizer_learning import _finite_number, _score_percentiles
from phase9_research.evidence import classify_stage, OBSERVED, wilson
from surrogate_diagnostics import rank_correlation
from evaluation_termination import hard_rejected

POLICY = 'phase9b1-frozen-nonoverlap-v1'
ORDER = ('discovery', 'validation', 'stress', 'walk_forward', 'final')


def next_stage(stage, walk_forward=True):
    order = ORDER if walk_forward else tuple(s for s in ORDER if s != 'walk_forward')
    if stage not in order or stage == order[-1]:
        return None
    return order[order.index(stage)+1]


def status(row):
    if row is None:
        return dict(valid=False, reason='NOT_EVALUATED', profitable=False)
    category = classify_stage(row)
    valid = (category in OBSERVED and not hard_rejected(row)
             and (_finite_number((row.get('result') or {}).get('liquidations')) or 0)==0
             and _finite_number(row.get('objective_score')) is not None
             and row.get('eligible') is not False)
    result = row.get('result') or {}
    reason = category if category not in OBSERVED else 'HARD_RISK_OR_GATE' if not valid else 'VALID'
    return dict(valid=valid, reason=reason, profitable=valid and (_finite_number(result.get('total_profit_percent')) or 0)>0,
                category=category, sample=row.get('sample_evidence'),
                directional=row.get('insufficient_directions', []),
                drawdown=_finite_number(result.get('maximum_drawdown')),
                liquidations=_finite_number(result.get('liquidations')),
                closed_trades=_finite_number(result.get('closed_trades')))


def viable(validation, final):
    a, b = status(validation), status(final)
    return dict(viable=a['valid'] and b['valid'], validation=a, final=b,
                combined_profit_pass=a['profitable'] and b['profitable'],
                reason='VALID_EVIDENCE' if a['valid'] and b['valid'] else 'REQUIRED_STAGE_INVALID')


def rejection_reason(row, risk_limit=None):
    if row.get('error'):
        return 'execution_failed'
    if row.get('evaluation_censored') or (row.get('result') or {}).get('evaluation_censored'):
        return 'censored'
    if hard_rejected(row) or (_finite_number((row.get('result') or {}).get('liquidations')) or 0)>0:
        return 'hard_risk'
    drawdown = _finite_number((row.get('result') or {}).get('maximum_drawdown'))
    if risk_limit is not None and drawdown is not None and abs(drawdown)>risk_limit:
        return 'risk_rejection'
    if row.get('insufficient_directions'):
        return 'directional_insufficiency'
    category = classify_stage(row)
    if category == 'INSUFFICIENT_SAMPLE':
        return 'insufficient_sample'
    if not status(row)['valid']:
        return 'nonfinite_or_invalid'
    return 'ordinary_rank_cutoff'


def stratified_sample(rows, count, seed):
    """Proportional deterministic strata; canonical dedup before sampling."""
    unique = {}
    excluded = Counter()
    for row in sorted(rows, key=lambda r:(r['cycle'], r['candidate_id'])):
        if row['reason'] != 'ordinary_rank_cutoff':
            excluded[row['reason']] += 1
            continue
        key = signature(row['params'])
        if key in unique:
            excluded['canonical_duplicate'] += 1
            continue
        unique[key] = row
    groups = defaultdict(list)
    for row in unique.values():
        groups[(row['cycle'], row['natural_stage'], row['rank_band'])].append(row)
    total = len(unique); budget = min(count, total)
    allocation = {k:math.floor(budget*len(v)/total) for k,v in groups.items()} if total else {}
    remainder = sorted(groups, key=lambda k:(-(budget*len(groups[k])/total-allocation[k]), k))
    for key in remainder[:budget-sum(allocation.values())]:
        allocation[key] += 1
    selected = []
    strata = []
    for key, pool in sorted(groups.items()):
        ordered = sorted(pool, key=lambda r:r['candidate_id'])
        rng = random.Random(signature(dict(seed=seed,stratum=key)))
        chosen = rng.sample(ordered, allocation[key])
        name = '|'.join(key)
        selected.extend(dict(r,stratum=name,sampling_seed=seed) for r in chosen)
        strata.append(dict(stratum=name,population=len(pool),sample=len(chosen)))
    return selected, dict(ordinary_unique_population=total,excluded=dict(excluded),strata=strata)


def compatible_window(window, evidence_windows, data_bounds):
    def parsed(value):
        return datetime.fromisoformat(str(value))
    start, end = map(parsed, window)
    lower, upper = map(parsed, data_bounds)
    if start >= end or start < lower or end > upper:
        return False
    return all(end <= parsed(a) or start >= parsed(b) for a,b in evidence_windows)


def pair_identity(params, environment, frozen_selection, window):
    if not compatible_window(window, frozen_selection['evidence_windows'], frozen_selection['data_bounds']):
        raise ValueError('Later audit overlaps selection evidence or exceeds completed data')
    return signature(dict(params=params,environment=environment,selection=frozen_selection,window=window,policy=POLICY))


def diagnostic(rows):
    counts = Counter()
    for row in rows:
        for stage in ('validation','final'):
            item = row['viability'][stage]
            if not item['valid']:
                counts[stage+'_failure'] += 1
            if item.get('category') == 'INSUFFICIENT_SAMPLE':
                counts['sample_insufficiency'] += 1
            if item.get('directional'):
                counts['directional_insufficiency'] += 1
            if item.get('reason') == 'HARD_RISK_OR_GATE':
                counts['risk_or_gate_failure'] += 1
            if (item.get('liquidations') or 0)>0:
                counts['liquidation'] += 1
            if item.get('closed_trades') == 0:
                counts['zero_activity'] += 1
        if row['viability']['validation'].get('profitable') != row['viability']['final'].get('profitable'):
            counts['profit_stage_disagreement'] += 1
        if not row['viability']['combined_profit_pass']:
            counts['not_positive_in_both_windows'] += 1
    return dict(candidates=len(rows), counts=dict(counts),
                percentages={k:100*v/len(rows) if rows else None for k,v in counts.items()},
                denominator_note='Stage failures overlap; sample/directional/risk counts are stage observations and may exceed candidate count.')


def paired_correlations(rows, minimum=20):
    output = {}
    for key in ('center_score','center_percentile','region_robustness_score','region_pass_rate',
                'region_median_percentile','region_fragility_score','current_learning','observed_only_learning'):
        usable = [row for row in rows if not key.endswith('_learning') or row.get('learning_code_compatible',False)]
        pairs = [(a,b) for row in usable for a,b in [(_finite_number(row.get(key)),_finite_number(row.get('later_percentile')))]
                 if a is not None and b is not None]
        constant = not pairs or len({a for a,b in pairs})<2 or len({b for a,b in pairs})<2
        output[key] = dict(paired_n=len(pairs),minimum=minimum,rho=rank_correlation(*zip(*pairs))
            if len(pairs)>=minimum and not constant else None,
            reason='insufficient_pairs' if len(pairs)<minimum else 'constant_rank' if constant else None)
    return output


def later_ranks(rows):
    eligible = [row for row in rows if row['later_sample_status']=='SUFFICIENT'
                and row['later_economic_status'] not in ('UNKNOWN','CENSORED','EXECUTION_FAILED')]
    percentiles = _score_percentiles(eligible, score_getter=lambda r:_finite_number(r['later_total_profit_percent']))
    for row in rows:
        row['later_percentile'] = percentiles.get(row['candidate_id'])
    return rows


def distributions(rows, field):
    import statistics
    output = {}
    for value in sorted({row.get(field,'UNKNOWN') for row in rows}):
        group = [r for r in rows if r.get(field,'UNKNOWN')==value]
        def median(key):
            values = [_finite_number(r.get(key)) for r in group]
            return statistics.median(v for v in values if v is not None) if any(v is not None for v in values) else None
        profits = [r for r in group if _finite_number(r.get('later_total_profit_percent')) is not None]
        output[value] = dict(n=len(group),median_return=median('later_total_profit_percent'),
            positive_rate=sum(r['later_total_profit_percent']>0 for r in profits)/len(profits) if profits else None,
            median_drawdown=median('later_max_drawdown'),median_later_rank=median('later_percentile'),
            hard_risk_failures=sum(r['later_risk_status']=='FAILED' for r in group),
            sample_sufficient=sum(r['later_sample_status']=='SUFFICIENT' for r in group))
    return output
