"""Persist actual selection attribution and observational stage outcomes."""
import json
import statistics

from optimizer_learning import _finite_number


def bind_selection_provenance(metadata, original, final_plan, keys, transferred=(), focused=(), reference_id=None,
                              focus_source='direction_focus', source_overrides=()):
    def signature(params):
        return json.dumps([params[key] for key in keys], separators=(',', ':'))
    sources = metadata.get('selection_provenance', [])
    by_params = {signature(params): sources[i] if i < len(sources) else {'source': 'generator_order'}
                 for i, params in enumerate(original)}
    transferred = {signature(params) for params in transferred}
    focused = {signature(params) for params in focused}
    overrides = {signature(params): source for params, source in source_overrides}
    bound = []
    for row in final_plan:
        sig = signature(row['params'])
        item = ({'source': focus_source} if sig in focused else
                {'source': 'transfer'} if sig in transferred else dict(by_params.get(sig, {'source': 'unknown'})))
        if row['candidate_id'] == reference_id:
            item = {'source': 'focus_reference'}
        elif sig in overrides:
            item = {'source': overrides[sig]}
        bound.append({**item, 'candidate_id': row['candidate_id']})
    categories = ('quality_acquisition', 'uncertainty', 'diversity_novelty', 'random',
                  'fallback_quality', 'generator_order', 'transfer', 'direction_focus', 'parameter_block', 'focus_reference', 'unknown', 'horizon_transfer')
    counts = {source: sum(row['source'] == source for row in bound) for source in categories}
    metadata.update(selection_provenance=bound, actual_selection_counts=counts,
                    actual_selection_mix={source: n / len(bound) if bound else 0.0 for source, n in counts.items()},
                    selected_candidates=len(bound))


def selection_outcomes(metadata, stage_records):
    """Missing stages are not failures: halving/promotion may leave them untested."""
    groups = {}
    for row in metadata.get('selection_provenance', []):
        if row.get('candidate_id'):
            groups.setdefault(row['source'], set()).add(row['candidate_id'])
    output = {}
    for source, ids in groups.items():
        stages = {}
        for stage, records in stage_records.items():
            matched = {row['candidate_id']: row for row in records if row.get('candidate_id') in ids}
            successful = [row for row in matched.values() if not row.get('error') and row.get('result')]
            profits = [_finite_number(row['result'].get('total_profit_percent')) for row in successful]
            profits = [v for v in profits if v is not None]
            scores = [_finite_number(row.get('objective_score')) for row in successful]
            scores = [v for v in scores if v is not None]
            stages[stage] = {
                'observed_candidates': len(matched), 'not_observed': len(ids)-len(matched),
                'errors': sum(bool(row.get('error')) for row in matched.values()),
                'finite_score_candidates': len(scores),
                'mean_objective_score': statistics.fmean(scores) if scores else None,
                'profit_observations': len(profits),
                'positive_net_return_candidates': sum(v > 0 for v in profits),
                'positive_net_return_rate': sum(v > 0 for v in profits)/len(profits) if profits else None,
                'mean_net_return_percent': statistics.fmean(profits) if profits else None,
            }
        output[source] = {'selected_candidates': len(ids), 'stages': stages}
    return {'scope': 'observational attribution; selection groups are not a randomized A/B experiment',
            'by_source': output}
