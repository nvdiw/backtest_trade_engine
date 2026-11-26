"""Auto stage combination, directional evidence and candidate ranking."""
import math
import statistics
from evaluation_termination import hard_rejected
from optimizer_defaults import AUTO_STAGE_ORDER, AUTO_STAGE_WEIGHTS
from optimizer_learning import _finite_number, _record_comparable_score, _score_percentiles, monthly_stability_evidence
from optimizer_objective import robust_objective


def _record_percentiles(records, average_ties=False):
    if average_ties:
        return _score_percentiles(records)
    valid = [
        record for record in records
        if _record_comparable_score(record) is not None
    ]
    valid.sort(
        key=lambda record: _record_comparable_score(record),
        reverse=True,
    )
    denominator = max(1, len(valid) - 1)
    return {
        record["candidate_id"]: 1.0 - rank / denominator
        for rank, record in enumerate(valid)
    }

def _combine_auto_stage_records(stage_records, average_ties=False):
    """Combine stage evidence; recent campaigns exclude historical performance."""
    completed_stages = [stage for stage in AUTO_STAGE_ORDER if stage in stage_records]
    if not completed_stages:
        return []
    final_stage = completed_stages[-1]
    record_maps = {
        stage: {record["candidate_id"]: record for record in records}
        for stage, records in stage_records.items()
    }
    percentiles = {
        stage: _record_percentiles(records, average_ties) for stage, records in stage_records.items()
    }
    stage_weights = AUTO_STAGE_WEIGHTS
    recent_selection = any(r.get('selection_scope') == 'recent_chronological'
                           for rows in stage_records.values() for r in rows)
    if recent_selection:
        stage_weights = {'discovery': .35, 'validation': .40, 'stress': 0.,
                         'walk_forward': .15, 'final': .10}
    elif "walk_forward" not in completed_stages:
        # Preserve the ranking contract used by version-1 campaigns while an
        # interrupted legacy cycle is being finished.
        stage_weights = {
            "discovery": 0.40, "validation": 0.30,
            "stress": 0.20, "final": 0.10,
        }
    combined = []
    for latest in stage_records[final_stage]:
        candidate_id = latest["candidate_id"]
        if any(candidate_id not in record_maps[stage] for stage in completed_stages):
            continue
        ranks = []
        weighted_total = 0.0
        weight_total = 0.0
        stage_scores = {}
        stage_metrics = {}
        qualified = True
        for stage in completed_stages:
            record = record_maps[stage][candidate_id]
            score = _finite_number(record.get("objective_score"))
            normalized_score = _record_comparable_score(record)
            percentile = percentiles[stage].get(candidate_id)
            if recent_selection and stage == 'stress':
                # Historical performance is confidence/risk evidence only.
                stage_metrics[stage] = {**record['result'],
                    'range_start': record.get('range_start'),
                    'range_end': record.get('range_end'),
                    'range_candles': record.get('range_candles'),
                    'duration_s': record.get('duration'),
                    'time_normalized_score': normalized_score}
                stage_scores[stage] = score
                if record.get('error') or hard_rejected(record):
                    qualified = False
                continue
            if score is None or normalized_score is None or percentile is None:
                qualified = False
                break
            weight = stage_weights[stage]
            ranks.append(percentile)
            weighted_total += weight * percentile
            weight_total += weight
            stage_scores[stage] = score
            stage_metrics[stage] = {
                **record["result"],
                "time_normalized_score": normalized_score,
                "range_start": record.get("range_start"),
                "range_end": record.get("range_end"),
                "range_candles": record.get("range_candles"),
                "duration_s": record.get("duration"),
            }
        if not qualified:
            robust_score = -math.inf
        else:
            weighted_rank = weighted_total / weight_total
            dispersion = statistics.pstdev(ranks) if len(ranks) > 1 else 0.0
            transformed_quality = sum(
                stage_weights[stage]
                * math.copysign(
                    math.log1p(abs(stage_metrics[stage]["time_normalized_score"])),
                    stage_metrics[stage]["time_normalized_score"],
                )
                for stage in completed_stages
                if stage_weights[stage] > 0
            ) / weight_total
            robust_score = (
                50.0 * weighted_rank
                + 20.0 * min(ranks)
                - 10.0 * dispersion
                + 10.0 * transformed_quality
            )
        recency_stage = 'validation' if recent_selection and 'validation' in completed_stages else 'discovery'
        combined_record = {
            "candidate_id": candidate_id,
            "params": latest["params"],
            "robust_score": robust_score,
            "recency_score": (
                100.0 * percentiles.get(recency_stage, {}).get(candidate_id)
                if percentiles.get(recency_stage, {}).get(candidate_id) is not None
                else None
            ),
            "stage_consistency_score": (
                100.0 * (1.0 - statistics.pstdev(ranks)) if ranks else None
            ),
            "worst_stage_percentile": min(ranks) if ranks else None,
            "stage_scores": stage_scores,
            "stage_metrics": stage_metrics,
        }
        if recent_selection:
            combined_record['selection_scope'] = 'recent_chronological'
            recent_return = _finite_number((stage_metrics.get('validation') or {}).get('total_profit_percent'))
            if 'validation' in completed_stages and (recent_return is None or recent_return <= 0):
                combined_record['robust_score'] = -math.inf
        if latest.get('sample_policy'):
            combined_record['sample_policy'] = latest['sample_policy']
        if any(r.get('search_stability') is not None for r in (record_maps[s][candidate_id] for s in completed_stages)):
            combined_record['stability_policy_version'] = 1
        # A winner of a weak batch cannot acquire positive economic credit just
        # because percentile ranks necessarily put somebody first.
        from optimizer_targets import economic_evidence
        economic = [economic_evidence(stage_metrics[stage]) for stage in
                    ('discovery', 'validation', 'final') if stage in stage_metrics]
        measured = [item for item in economic if item['economic_observed']]
        absolute = robust_objective(
            [stage_metrics[s] for s in completed_stages if s in stage_metrics],
            [stage_weights[s] for s in completed_stages if s in stage_metrics],
        )
        combined_record['relative_robust_score'] = combined_record['robust_score']
        combined_record.update(absolute)
        if absolute['robust_objective_available']:
            # Preserve hard evaluation gates. Percentile is diagnostic only;
            # an all-losing batch cannot manufacture positive utility.
            if math.isfinite(combined_record['robust_score']):
                combined_record['robust_score'] = absolute['robust_objective_score']
        elif measured:
            deficit = max(item['economic_target_deficit'] for item in measured)
            combined_record['robust_score'] -= .5 * deficit
        prefer_monthly_stability(combined_record)
        combined_record.update(_auto_candidate_decision(combined_record))
        combined.append(combined_record)
    combined.sort(key=_auto_candidate_rank_key, reverse=True)
    return combined

def _comparison_metrics(record):
    return {s: m for s, m in (record.get('stage_metrics') or {}).items()
            if not (record.get('selection_scope') == 'recent_chronological' and s == 'stress')
            and not (record.get('comparison_scope') == 'fixed_reference' and s == 'discovery')}


def prefer_monthly_stability(record):
    if not record.get('stability_policy_version'):
        return record
    metrics = _comparison_metrics(record)
    evidence = [monthly_stability_evidence(m) for m in metrics.values()]
    penalties = [r['penalty'] for r in evidence]
    penalty = .5 * statistics.fmean(penalties) + .5 * max(penalties) if penalties else 40.
    record['monthly_stability'] = monthly_stability_evidence(metrics.get('final', {}))
    record['stability_penalty'] = penalty
    record.setdefault('pre_stability_score', record.get('robust_score'))
    if _finite_number(record.get('robust_score')) is not None:
        audit_penalty = (record.get('robustness_audit') or {}).get('penalty', 0.)
        record['robust_score'] = record['pre_stability_score'] - penalty - audit_penalty
        if 'pre_robustness_score' in record:
            record['pre_robustness_score'] = record['pre_stability_score'] - penalty
    return record


def compare_fixed_reference(records):
    """Keep Discovery evidence but compare horizons on the same fixed stages."""
    for record in records:
        record['comparison_scope'] = 'fixed_reference'
        record['discovery_funnel_score'] = record.get('robust_score')
        metrics = _comparison_metrics(record)
        absolute = robust_objective(list(metrics.values()),
                                    [AUTO_STAGE_WEIGHTS[s] for s in metrics])
        final = metrics.get('final', {})
        fallback = _finite_number(final.get('time_normalized_score'))
        record.update(absolute)
        record['robust_score'] = (absolute['robust_objective_score'] if absolute['robust_objective_available']
                                  else fallback if fallback is not None else -math.inf)
        # An ineligible Discovery observation cannot be rescued by re-ranking.
        if _finite_number(record['discovery_funnel_score']) is None:
            record['robust_score'] = -math.inf
        record['comparison_ranges'] = {s: [m.get('range_start'), m.get('range_end')] for s, m in metrics.items()}
        record['pre_stability_score'] = record['robust_score']
        prefer_monthly_stability(record)
        record.update(_auto_candidate_decision(record))
    return records


def _auto_candidate_decision(record):
    """Classify Auto evidence for research triage, never for live deployment."""
    robust = _finite_number(record.get("robust_score"))
    recency = _finite_number(record.get("recency_score"))
    consistency = _finite_number(record.get("stage_consistency_score"))
    worst = _finite_number(record.get("worst_stage_percentile"))
    stages = record.get("stage_metrics", {}) or {}
    final_metrics = stages.get("final", {}) or {}
    from optimizer_evidence import directional_evidence
    params = record.get('effective_params') or record.get('params')
    side_evidence = directional_evidence(final_metrics, params)
    sample = None
    if record.get('sample_policy'):
        from optimizer_policy import sample_evidence
        sample = sample_evidence(final_metrics, record['sample_policy'], params,
                                 final_metrics.get('range_start'), final_metrics.get('range_end'))
        if sample['directional']:
            side_evidence = sample['directional']
    final_return = _finite_number(final_metrics.get("total_profit_percent"))
    final_drawdown = _finite_number(final_metrics.get("maximum_drawdown"))
    liquidation_values = [_finite_number((metrics or {}).get('liquidations', 0)) for metrics in stages.values()]
    liquidations = sum(value for value in liquidation_values if value is not None)
    reject_reasons = []
    recent_selection = record.get('selection_scope') == 'recent_chronological'
    fixed_reference = record.get('comparison_scope') == 'fixed_reference'
    absolute = robust_objective(list(_comparison_metrics(record).values()))
    advanced = absolute['robust_objective_available']
    if recent_selection and 'validation' in stages:
        recent_return = _finite_number(stages['validation'].get('total_profit_percent'))
        if recent_return is None or recent_return <= 0:
            reject_reasons.append('non-positive or missing latest-month validation return')
    if hard_rejected(record):
        reject_reasons.append('evaluation hard-risk termination')
    if any(value is None for value in liquidation_values):
        reject_reasons.append('invalid liquidation observation')
    if any(key in final_metrics and _finite_number(final_metrics[key]) is None
           for key in ('total_profit_percent', 'maximum_drawdown', 'closed_trades')):
        reject_reasons.append('invalid final financial observation')
    if robust is None:
        reject_reasons.append("invalid robust score")
    if liquidations > 0:
        reject_reasons.append("liquidation detected")
    if final_return is not None and final_return <= 0:
        reject_reasons.append("non-positive final return")
    from optimizer_targets import DEFAULT_TARGETS, economic_evidence
    if final_drawdown is not None and abs(final_drawdown) > DEFAULT_TARGETS.maximum_drawdown_percent:
        reject_reasons.append(f"final drawdown above economic limit ({DEFAULT_TARGETS.maximum_drawdown_percent:g}%)")
    if not advanced and not fixed_reference and worst is not None and worst < 0.10:
        reject_reasons.append("worst stage below 10th percentile")
    if not advanced and not fixed_reference and recency is not None and recency < 10:
        reject_reasons.append("recent Validation below 10th percentile" if recent_selection
                              else "recent Discovery below 10th percentile")
    complete = all(stage in stages for stage in AUTO_STAGE_ORDER)
    if reject_reasons:
        decision = "REJECT"
        reasons = reject_reasons
    elif (
        complete
        and ((advanced and robust is not None and robust > 0) or (
            not advanced and not fixed_reference and worst is not None and worst >= 0.50
            and recency is not None and recency >= 60
            and consistency is not None and consistency >= 75))
        and final_return is not None and final_return > 0
    ):
        decision = "ACCEPT"
        reasons = [
            "positive absolute utility across measured stages" if advanced else "stable across every Auto stage",
            "weakest window and dispersion included" if advanced else "strong recent stage rank",
            "positive full-development return",
            "eligible for independent Research validation",
        ]
    else:
        decision = "WATCH"
        reasons = []
        if not complete:
            reasons.append("Auto funnel is not complete")
        if worst is None or worst < 0.50:
            reasons.append("worst-stage rank is below ACCEPT threshold")
        if recency is None or recency < 60:
            reasons.append("recent Validation rank is below ACCEPT threshold" if recent_selection
                           else "recent Discovery rank is below ACCEPT threshold")
        if consistency is None or consistency < 75:
            reasons.append("cross-stage consistency is below ACCEPT threshold")
        if final_return is None:
            reasons.append("full-development return is not available")
    side_reasons = []
    for side, evidence in side_evidence.items():
        if evidence['status'] == 'DISABLED':
            continue
        if evidence['status'] != 'SUFFICIENT':
            side_reasons.append(f"{side.upper()} evidence {evidence['status'].lower()}: "
                                f"{evidence['trades']} closed trades; requires {evidence['minimum_trades']} in Final")
        elif not evidence['profitable']:
            side_reasons.append(f"{side.upper()} has non-positive net profit in Final")
    if side_reasons:
        if decision == 'ACCEPT':
            decision = 'WATCH'
            reasons = [reason for reason in reasons if reason != 'eligible for independent Research validation']
        reasons += side_reasons
    if sample is not None and sample['sample_status'] != 'SUFFICIENT':
        if decision == 'ACCEPT':
            decision = 'WATCH'
        reasons.append('Final duration-normalized sample is insufficient')
    if record.get('temporal_required'):
        temporal = record.get('temporal_evidence') or {}
        if temporal.get('status') == 'REJECT':
            decision = 'REJECT'
            reasons.append('temporal safety or repeated generalization failure')
        elif temporal.get('status') != 'ACCEPT' and decision == 'ACCEPT':
            decision = 'WATCH'
            reasons.append('recent temporal evidence is missing, incomplete or mixed')
    economic = economic_evidence(final_metrics)
    stage_economic = {stage: economic_evidence(stages[stage]) for stage in
                      ('discovery', 'validation') if stage in stages and not (fixed_reference and stage == 'discovery')}
    economic_failures = ['Final economic target: ' + reason for reason in economic['economic_reasons']]
    economic_failures.extend(stage + ' economic target: ' + reason
        for stage, item in stage_economic.items() if not item['economic_target_met']
        for reason in item['economic_reasons'] if reason not in
        ('insufficient_full_months', 'insufficient_monthly_trade_support'))
    if not economic['economic_qualified'] or any(not e['economic_target_met'] for e in stage_economic.values()):
        if decision == 'ACCEPT':
            decision = 'WATCH'
            reasons = [r for r in reasons if r != 'eligible for independent Research validation']
        reasons += economic_failures
    if record.get('robustness_required'):
        audit = record.get('robustness_audit') or {}
        if audit.get('hard_failure'):
            decision = 'REJECT'
            reasons = [r for r in reasons if r != 'eligible for independent Research validation']
            reasons.append('execution cost robustness failed a financial or risk gate')
        elif audit.get('status') != 'PASS' and decision == 'ACCEPT':
            decision = 'WATCH'
            reasons = [r for r in reasons if r != 'eligible for independent Research validation']
            reasons.append('parameter or execution cost robustness is incomplete or weak')
    return {
        "decision": decision,
        "directional_evidence": side_evidence,
        "decision_scope": "Auto triage only; Research and sealed Holdout still required",
        "decision_reasons": reasons,
        "economic_evidence": economic,
        "economic_stage_evidence": stage_economic,
    }

def _auto_candidate_rank_key(record):
    """Prefer research-eligible evidence before raw score magnitude."""
    decision_priority = {"ACCEPT": 2, "WATCH": 1, "REJECT": 0}
    decision = _auto_candidate_decision(record)
    evidence = decision['directional_evidence']
    coverage = min((min(1.0, (item['trades'] or 0) / item['minimum_trades'])
                    for item in evidence.values() if item['status'] != 'DISABLED'), default=1.0)
    def score(key):
        value = _finite_number(record.get(key))
        return value if value is not None else -math.inf
    absolute = robust_objective(list(_comparison_metrics(record).values()))
    deficit = max((item['economic_target_deficit'] for item in
              [decision['economic_evidence'], *decision['economic_stage_evidence'].values()]), default=100.)
    neighbor_penalty = .5 * ((record.get('neighbor_audit') or {}).get('neighbor_penalty', 0.) or 0.)
    recency, consistency = score('recency_score'), score('stage_consistency_score')
    if record.get('comparison_scope') == 'fixed_reference':
        common = _comparison_metrics(record)
        recent = common.get('walk_forward', common.get('validation', common.get('final', {})))
        recency = _finite_number(recent.get('time_normalized_score'))
        recency = recency if recency is not None else -math.inf
        observed = [_finite_number(m.get('time_normalized_score')) for m in common.values()]
        observed = [v for v in observed if v is not None]
        consistency = -statistics.pstdev(observed) if observed else -math.inf
    return (
        decision_priority[decision['decision']],
        int(decision['economic_evidence']['economic_qualified']
            and all(e['economic_target_met'] for e in decision['economic_stage_evidence'].values())),
        (score('robust_score') - neighbor_penalty if absolute['robust_objective_available'] or record.get('comparison_scope') == 'fixed_reference'
         else -(deficit + neighbor_penalty)),
        coverage,
        ((record.get('temporal_evidence') or {}).get('qualified_window_ratio', 0)
         if record.get('temporal_required') else 0),
        score('robust_score'),
        recency,
        consistency,
    )
