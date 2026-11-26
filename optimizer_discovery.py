"""Bounded Discovery observation reuse and promotion diagnostics."""
import math
from optimizer_evidence import finite
from optimizer_policy import sample_evidence


def canonical_groups(candidates, adapter, base):
    from optimizer_temporal import digest
    groups = {}
    for candidate in candidates:
        key = ('unproven', candidate['candidate_id'])
        try:
            effective = adapter.canonicalize_candidate(adapter.default_values({**base, **candidate['params']}),
                                                         adapter.default_values(base))
            supplied = {**base, **candidate['params']}
            representable = set(supplied).issubset(effective)
            if representable and adapter.validate_candidate(effective):
                key = digest(effective)
        except (TypeError, ValueError, KeyError):
            pass  # Invalid configurations stay in their existing validation path.
        groups.setdefault(key, []).append(candidate)
    return list(groups.values())


def annotate_rung(records, policy, start, end, base, max_drawdown=40):
    """Sparse valid observations may compete for reserved uncertainty promotion."""
    for row in records:
        from evaluation_termination import hard_rejected
        result = row.get('result') or {}
        sample = sample_evidence(result, policy, {**base, **row.get('params', {})}, start, end)
        row['sample_quality'] = sample
        safe = not row.get('error') and all(finite(result.get(k), None) is not None for k in
            ('score', 'closed_trades', 'total_profit_percent', 'maximum_drawdown', 'liquidations'))
        safe = safe and not hard_rejected(row) and finite(result.get('liquidations')) == 0 and abs(finite(result.get('maximum_drawdown'))) <= max_drawdown
        from research_quality import frequency_quality
        quality = result.get('research_quality_policy')
        if safe and quality and any(r not in ('insufficient_trade_frequency', 'nonpositive_return')
                           for r in frequency_quality(result, quality)['reasons']):
            safe = False
        row['sample_uncertain'] = safe and sample['sample_status'] != 'SUFFICIENT'
    return records


def promote_with_uncertainty(records, count):
    from evaluation_termination import hard_rejected
    from optimizer_learning import _record_comparable_score
    records = [r for r in records if not r.get('error') and not hard_rejected(r)]
    uncertain = sorted((r for r in records if r.get('sample_uncertain')), key=lambda r: str(r['candidate_id']))
    valid = sorted((r for r in records if not r.get('sample_uncertain') and _record_comparable_score(r) is not None),
                   key=_record_comparable_score, reverse=True)
    reserve = min(len(uncertain), max(1, math.ceil(count * .2))) if uncertain else 0
    selected = valid[:max(0, count-reserve)] + uncertain[:reserve]
    selected += (valid[max(0, count-reserve):] + uncertain[reserve:])[:max(0, count-len(selected))]
    return [dict(candidate_id=r['candidate_id'], params=r['params']) for r in selected]


def funnel_metrics(stage_records, temporal_accepted=(), qualified_ids=None, temporal_compute=None):
    """Observed intersections, explicitly not counterfactual recall."""
    stages = list(stage_records)
    ids = {s: {r['candidate_id'] for r in rows} for s, rows in stage_records.items()}
    final = ids.get('final', set())
    qualified = set(qualified_ids) if qualified_ids is not None else {
        r['candidate_id'] for r in stage_records.get('final', [])
        if finite(r.get('objective_score'), None) is not None and finite((r.get('result') or {}).get('total_profit_percent')) > 0}
    accepted = set(temporal_accepted)
    total = sum(not r.get('observation_reused_from') for rows in stage_records.values() for r in rows)
    cost = sum(finite(r.get('duration')) for rows in stage_records.values() for r in rows)
    temporal_compute = temporal_compute or {}
    total += temporal_compute.get('evaluations_executed', 0)
    cost += temporal_compute.get('evaluation_service_seconds', 0.)
    result = {}
    for index, stage in enumerate(stages):
        evaluated = ids[stage]
        promoted = evaluated & ids[stages[index+1]] if index+1 < len(stages) else set()
        result[stage] = dict(evaluated=len(evaluated), promoted=len(promoted),
            keep_ratio=len(promoted)/len(evaluated) if evaluated else None,
            later_qualified=len(evaluated & qualified), later_finalist=len(evaluated & final),
            temporal_accepted=len(evaluated & accepted),
            promotion_precision=len(promoted & qualified)/len(promoted) if promoted else None,
            observed_finalist_survival=len(evaluated & final)/len(final) if final else None,
            counterfactual_recall=None, reason='Unpromoted candidates have no downstream labels')
    rejected = {r['candidate_id'] for r in stage_records.get('final', []) if r['candidate_id'] not in qualified}
    reject_cost = sum(finite(r.get('duration')) for rows in stage_records.values() for r in rows if r['candidate_id'] in rejected)
    return dict(stages=result, evaluations=total, evaluation_service_seconds=cost,
        temporal_evaluations=temporal_compute.get('evaluations_executed', 0),
        compute_scope='Observed stage execution plus supplied temporal work; no inferred CPU cost',
        qualified_per_1000=1000*len(qualified)/total if total else None,
        accepted_per_1000=1000*len(accepted)/total if total else None,
        service_seconds_per_finalist=cost/len(final) if final else None,
        service_seconds_per_qualified=cost/len(qualified) if qualified else None,
        service_seconds_per_accept=cost/len(accepted) if accepted else None,
        observed_final_reject_compute_percent=100*reject_cost/cost if cost else None,
        unknown_outcomes=len(set().union(*ids.values())-final) if ids else 0)


def source_yield(provenance, stage_records, accepted=()):
    """Source attribution is separate from generation counts and model trust."""
    output = {}
    accepted = set(accepted)
    for row in provenance:
        name, cid = row.get('source', 'unattributed'), row.get('candidate_id')
        values = output.setdefault(name, dict(proposed=0, temporal_accepted=0))
        values['proposed'] += 1
        values['temporal_accepted'] += cid in accepted
    source = {r.get('candidate_id'): r.get('source', 'unattributed') for r in provenance}
    for stage, rows in stage_records.items():
        for row in rows:
            values = output.setdefault(source.get(row['candidate_id'], 'unattributed'), dict(proposed=None, temporal_accepted=0))
            values[stage] = values.get(stage, 0)+1
    return output


def bounded_coverage(candidates, grid, bins=8):
    """O(N*K), at most eight configured dimensions; categories stay unordered."""
    from research_statistics import grid_ordinal_position
    keys = sorted(grid)[:8]
    regions = set()
    for candidate in candidates:
        params = candidate.get('params', candidate)
        bucket=[]
        for key in keys:
            values=grid[key]
            numeric=all(isinstance(v, (int,float)) and not isinstance(v,bool) for v in values)
            pos=grid_ordinal_position(values, params.get(key)) if numeric else None
            bucket.append(min(bins-1, int(pos*bins/max(1,len(values)))) if pos is not None else repr(params.get(key)))
        regions.add(tuple(bucket))
    return dict(effective_regions=len(regions), dimensions=keys, bins=bins,
                scope='Configured-domain coverage proxy, not verified robust basins')
