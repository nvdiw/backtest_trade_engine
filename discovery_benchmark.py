"""Read-only Discovery diagnostics and counterfactual cohort replay.

Nothing in the optimizer imports this module. Policies here are offline experiments,
not promotion rules. Historical labels never enter current candidate learning.
"""
from collections import Counter
from dataclasses import dataclass, asdict
from datetime import datetime
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
import statistics

from optimization_persistence import source_files
from optimizer_discovery import bounded_coverage
from optimizer_evidence import finite


def signature(params):
    return hashlib.sha256(json.dumps(params, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode()).hexdigest()


def distribution(values):
    values = sorted(v for v in values if v is not None and math.isfinite(v))
    def percentile(p):
        if not values:
            return None
        index = (len(values) - 1) * p
        lo, hi = math.floor(index), math.ceil(index)
        return values[lo] + (values[hi] - values[lo]) * (index - lo)
    return dict(observed=len(values), minimum=values[0] if values else None,
                median=percentile(.5), p90=percentile(.9), p99=percentile(.99),
                maximum=values[-1] if values else None)


def rank_correlation(pairs):
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if len(pairs) < 3:
        return None
    def ranks(values):
        counts = Counter(values)
        offset, lookup = 0, {}
        for value in sorted(counts):
            lookup[value] = offset + (counts[value] - 1) / 2
            offset += counts[value]
        return [lookup[v] for v in values]
    left, right = (ranks([p[i] for p in pairs]) for i in (0, 1))
    a, b = statistics.mean(left), statistics.mean(right)
    numerator = sum((x-a)*(y-b) for x, y in zip(left, right))
    denominator = math.sqrt(sum((x-a)**2 for x in left) * sum((y-b)**2 for y in right))
    return numerator / denominator if denominator else None


def read_json(path, default=None):
    return json.loads(Path(path).read_text(encoding='utf-8-sig')) if Path(path).is_file() else default


def stage_order(name):
    return (0, name) if name.startswith('discovery_rung') else (
        {'discovery': 1, 'validation': 2, 'stress': 3, 'walk_forward': 4, 'final': 5}.get(
            name.split('_fold')[0], 6), name)


def load_campaign(directory, cycles=4):
    """Use immutable completed cycles only, without re-canonicalizing old configs.

    Old code/defaults may differ from today's adapter. Stored parameter identities
    and recorded reuse groups are evidence; current canonicalization is not.
    """
    directory = Path(directory)
    state = read_json(directory / 'auto_state.json', {})
    config = state.get('config', {})
    completed = int(state.get('cycles_completed', 0))
    paths = [p for p in source_files(directory)
             if int(p.parent.name.split('_')[-1]) <= completed]
    selected = sorted({p.parent.name for p in paths})[:cycles]
    catalog = read_json(directory / 'candidate_catalog.json', [])
    catalog = catalog if isinstance(catalog, list) else []
    temporal = {r['candidate_id']: (r.get('temporal_evidence') or {}).get('status')
                for r in catalog if (r.get('temporal_evidence') or {}).get('status')}
    result = []
    for cycle in selected:
        folder = directory / 'cycles' / cycle
        provenance = read_json(folder / 'surrogate_search.json', {})
        origins = {r['candidate_id']: r for r in provenance.get('selection_provenance', [])}
        stages, identities = {}, {}
        for path in sorted((p for p in paths if p.parent.name == cycle), key=lambda p: stage_order(p.name)):
            stage = path.name.split('_results')[0]
            reuse = read_json(folder / f'{stage}_reuse.json', {})
            aliases = {alias: owner for owner, group in reuse.get('aliases', {}).items() for alias in group}
            rows = []
            opener = gzip.open if path.suffix == '.gz' else open
            with opener(path, 'rt', encoding='utf-8-sig', newline='') as stream:
                for raw in csv.DictReader(stream):
                    cid = raw['candidate_id']
                    params = {**config.get('base_tune', {})}
                    if raw.get('parameters_json'):
                        params.update(json.loads(raw['parameters_json']))
                    else:
                        params.update({k: json.loads(raw[k]) for k in config.get('parameter_grid', {})
                                       if raw.get(k) not in ('', None)})
                    sig = signature(params)
                    if cid in identities and identities[cid] != sig:
                        raise ValueError(f'Candidate identity changed within cycle: {cid}')
                    identities[cid] = sig
                    payload = json.loads(raw.get('result_json') or '{}')
                    extra = json.loads(raw.get('extra_metrics_json') or '{}')
                    origin = origins.get(cid, {})
                    rows.append(dict(candidate_id=cid, signature=sig, params=params,
                        source=origin.get('source', 'unattributed'),
                        parent=origin.get('parent_id') or origin.get('family_id'),
                        score=finite(raw.get('objective_score'), None),
                        duration=finite(raw.get('duration_s'), None),
                        error=raw.get('error') or extra.get('error'),
                        reused_from=aliases.get(cid) or extra.get('observation_reused_from'),
                        start=raw.get('range_start'), end=raw.get('range_end'),
                        started_at=raw.get('evaluation_started_at'), finished_at=raw.get('evaluation_finished_at'),
                        uncertainty=finite(origin.get('uncertainty'), None),
                        novelty=finite(origin.get('novelty'), None),
                        temporal_status=temporal.get(cid),
                        result={key: payload.get(key, finite(raw.get(key), None)) for key in (
                            'score', 'total_profit_percent', 'maximum_drawdown', 'closed_trades',
                            'long_trades', 'short_trades', 'liquidations')},
                        sample_status=(payload.get('sample_quality') or extra.get('sample_quality') or {}).get('sample_status')))
            stages[stage] = rows
        number = int(cycle.split('_')[-1])
        result.append(dict(cycle=cycle, stages=stages, grid=config.get('parameter_grid', {}),
            metadata={k: config.get(k) for k in ('strategy', 'profile', 'timeframe')},
            compute={s: (state.get('compute_budget') or {}).get(f'{number}:{s}', {}) for s in stages},
            provenance=provenance, temporal_labels_available=bool(temporal),
            signature_scope='Stored full overrides + historical base; canonical identity unknown unless reuse was recorded'))
    return result


def wall_span(rows):
    try:
        starts = [datetime.fromisoformat(r['started_at']) for r in rows if r.get('started_at')]
        ends = [datetime.fromisoformat(r['finished_at']) for r in rows if r.get('finished_at')]
        return (max(ends)-min(starts)).total_seconds() if len(starts) == len(rows) == len(ends) else None
    except (ValueError, TypeError):
        return None


def cohort_metrics(rows, next_rows=None, wall_seconds=None):
    ids = {r['signature'] for r in rows}
    next_ids = {r['signature'] for r in next_rows} if next_rows is not None else None
    eligible_ids = {r['signature'] for r in rows if r['score'] is not None and not r.get('error')}
    promoted = ids & next_ids if next_ids is not None else None
    observed = [r for r in rows if not r.get('reused_from')]
    repeats = len(observed) - len({r['signature'] for r in observed})
    reuse = len(rows)-len(observed)
    cost = sum(r.get('duration') or 0 for r in observed)
    return dict(entering=len(rows), canonical_unique=None, stored_unique=len(ids),
        duplicate_reused=reuse, evaluations=len(observed), completed=len(rows),
        eligible=len(eligible_ids), promoted=len(promoted) if promoted is not None else None,
        not_promoted=len(ids-promoted) if promoted is not None else None,
        rejected_or_ineligible=len(ids-eligible_ids), worker_seconds=cost,
        wall_seconds=wall_seconds, timestamp_span_seconds=wall_span(observed),
        duration_seconds=distribution([r.get('duration') for r in observed]),
        promotion_ratio=len(promoted)/len(ids) if ids and promoted is not None else None,
        selection_pressure=1-len(promoted & eligible_ids)/len(eligible_ids)
            if eligible_ids and promoted is not None else None,
        duplicate_reuse_ratio=reuse/len(rows) if rows else None,
        exact_stored_repeat_evaluations=repeats,
        estimated_avoidable_evaluations=None,
        waste_note='Stored duplicates need matching execution fingerprints/results; nonpromotion alone is not waste',
        score=distribution([r['score'] for r in rows]),
        uncertainty=distribution([r.get('uncertainty') for r in rows]),
        diversity=distribution([r.get('novelty') for r in rows]))


def source_productivity(stages, provenance=None):
    names = {r['source'] for rows in stages.values() for r in rows}
    output = {}
    final = {r['signature'] for r in stages.get('final', [])}
    robust = {r['signature'] for rows in stages.values() for r in rows if r.get('temporal_status') == 'ACCEPT'}
    labelled = any(r.get('temporal_status') for rows in stages.values() for r in rows)
    order = sorted(stages, key=stage_order)
    for name in sorted(names):
        rows = [r for stage in order for r in stages[stage] if r['source'] == name]
        initial = [r for r in stages[order[0]] if r['source'] == name] if order else []
        ids = {r['signature'] for r in initial}
        work = [r for r in rows if not r.get('reused_from')]
        seconds = sum(r.get('duration') or 0 for r in work)
        labelled_ids = {r['signature'] for r in rows if r.get('temporal_status')}
        output[name] = dict(generated=None, entering=len(initial), unique=len(ids),
            evaluated=len(work), promoted=len(ids & {r['signature'] for r in stages[order[1]]}) if len(order)>1 else None,
            validation=len(ids & {r['signature'] for r in stages.get('validation', [])}),
            finalists=len(ids & final), robust_accepted=len(ids & robust) if labelled else None,
            temporal_labelled=len(ids & labelled_ids), temporal_unknown=len(ids-labelled_ids),
            robust_yield_scope='Observed accepted labels only; missing labels are unknown',
            worker_seconds=seconds, finalists_per_1000=1000*len(ids & final)/len(work) if work else None,
            robust_per_worker_hour=3600*len(ids & robust)/seconds if labelled and seconds else None)
    return output


def region(params, grid, dimensions=8, bins=8):
    from research_statistics import grid_ordinal_position
    values = []
    for key in [k for k in sorted(grid) if len(grid[k]) > 1][:dimensions]:
        domain = grid[key]
        pos = grid_ordinal_position(domain, params.get(key)) if numeric_domain(domain) else None
        values.append(min(bins-1, int(pos*bins/max(1,len(domain)))) if pos is not None else repr(params.get(key)))
    return tuple(values)


def numeric_domain(domain):
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in domain)


def near_duplicates(rows, grid, sample=128, threshold=.1, seed=42):
    """Bounded analytics only: sample then encode once; never merge candidates."""
    from research_statistics import grid_ordinal_position
    selected = random.Random(seed).sample(sorted(rows, key=lambda r: r['candidate_id']), min(sample, len(rows)))
    keys = [k for k in sorted(grid) if len(grid[k]) > 1]
    vectors = []
    for row in selected:
        vector = []
        for key in keys:
            domain = grid[key]
            pos = grid_ordinal_position(domain, row['params'].get(key)) if numeric_domain(domain) else None
            vector.append(pos/max(1,len(domain)-1) if pos is not None else row['params'].get(key))
        vectors.append(vector)
    distances, score_pairs, near_score, changed, differing_outcomes, comparable_outcomes = [], [], [], Counter(), 0, 0
    near = 0
    for i, left in enumerate(selected):
        for j in range(i):
            right = selected[j]
            components = [abs(a-b) if isinstance(a,(int,float)) and isinstance(b,(int,float))
                          and not isinstance(a,bool) and not isinstance(b,bool) else float(a != b)
                          for a,b in zip(vectors[i],vectors[j])]
            distance = max(components, default=0.)
            distances.append(distance)
            delta = abs(left['score']-right['score']) if left['score'] is not None and right['score'] is not None else None
            score_pairs.append((distance, delta))
            if 0 < distance <= threshold:
                near += 1
                near_score.append(delta)
                changed.update(k for k in keys if left['params'].get(k) != right['params'].get(k))
                if left.get('temporal_status') and right.get('temporal_status'):
                    comparable_outcomes += 1
                    differing_outcomes += left['temporal_status'] != right['temporal_status']
    return dict(sampled_candidates=len(selected), sampled_pairs=len(distances), threshold=threshold,
        distance_metric='Maximum normalized domain ordinal distance; categorical mismatch = 1',
        parameter_distance=distribution(distances), near_pairs=near,
        near_pair_fraction=near/len(distances) if distances else None,
        distance_score_delta_spearman=rank_correlation(score_pairs), near_score_delta=distribution(near_score),
        parameter_differences=changed.most_common(10),
        labelled_robust_pairs=comparable_outcomes, robust_disagreement=differing_outcomes/comparable_outcomes if comparable_outcomes else None)


def select_experiment(rows, count, grid, seed=42, exploration_floor=.2):
    """Offline mixed selection: explicit random floor plus novelty/uncertainty/quality.

    No downstream labels are read. Unknown uncertainty is not synthesized from score.
    """
    if not 0 < exploration_floor <= 1 or count < 0:
        raise ValueError('An explicit positive exploration floor and nonnegative budget are required')
    count = min(count, len(rows))
    selected, seen = [], set()
    def add(row):
        if row['candidate_id'] not in seen and len(selected) < count:
            selected.append(row)
            seen.add(row['candidate_id'])
            return True
        return False
    shuffled = sorted(rows, key=lambda r: r['candidate_id'])
    random.Random(seed).shuffle(shuffled)
    reserve = min(count, math.ceil(count*exploration_floor))
    for row in shuffled[:reserve]:
        add(row)
    quality = sorted(rows, key=lambda r: (-(r['score'] if r['score'] is not None else -math.inf), r['candidate_id']))
    uncertain = sorted((r for r in rows if r.get('uncertainty') is not None),
                       key=lambda r: (-r['uncertainty'], r['candidate_id']))
    for row in uncertain[:math.floor(count*.2)]:
        add(row)
    buckets = set(region(r['params'], grid) for r in selected)
    novelty_count = 0
    for row in quality:
        bucket = region(row['params'], grid)
        if bucket not in buckets and novelty_count < math.ceil(count*.2):
            if add(row):
                buckets.add(bucket)
                novelty_count += 1
    for row in quality:
        add(row)
    return selected, dict(seed=seed, exploration_floor=exploration_floor, random_reserved=reserve,
                         novelty_reserved=novelty_count, uncertainty_observed=len(uncertain))


def replay(cycle, keep_fraction=1., seed=42, skip_stage=None, adaptive=False):
    """Conditional saved-cohort survival, not a re-run of later ranking/learning.

    Missing outcomes stay unknown. Stage removal can change gates, percentiles,
    learning and future pools; retained labels alone cannot establish safe adoption.
    """
    if not 0 < keep_fraction <= 1:
        raise ValueError('keep_fraction must be in (0, 1]')
    stages = cycle['stages']
    order = sorted(stages, key=stage_order)
    screen = next((s for s in order if s.startswith('discovery_rung')), 'discovery')
    if screen not in stages:
        raise ValueError('No Discovery observations')
    later = [s for s in order if s.startswith('discovery') and s != screen]
    target = later[0] if later else screen
    pool = stages[screen]
    # Adaptive proxy only: reduce further if sampled stored-identity novelty is low.
    # The signal uses only the screen cohort, never downstream labels.
    novelty = len({region(r['params'], cycle['grid']) for r in pool}) / max(1,len(pool))
    fraction = min(keep_fraction, .8) if adaptive and novelty < .1 else keep_fraction
    count = len(pool) if fraction == 1 else max(1, math.ceil(len(stages[target])*fraction))
    selected, selection = select_experiment(pool, count, cycle['grid'], seed) if fraction < 1 else (pool, {})
    signatures = {r['signature'] for r in selected}
    base_cost = sum(r.get('duration') or 0 for s in order if s.startswith('discovery')
                    for r in stages[s] if not r.get('reused_from'))
    exp_rows = [r for s in order if s.startswith('discovery') and s != skip_stage for r in stages[s]
                if s == screen or r['signature'] in signatures]
    cost = sum(r.get('duration') or 0 for r in exp_rows if not r.get('reused_from'))
    base_evaluations = sum(not r.get('reused_from') for s in order if s.startswith('discovery') for r in stages[s])
    evaluations = sum(not r.get('reused_from') for r in exp_rows)
    labels = {s: {r['signature'] for r in rows} for s, rows in stages.items()
              if not s.startswith('discovery')}
    def overlap(ids):
        return len(ids & signatures)/len(ids) if ids else None
    robust_rows = [r for rows in stages.values() for r in rows if r.get('temporal_status')]
    robust = {r['signature'] for r in robust_rows if r['temporal_status'] == 'ACCEPT'}
    final_scores = {r['signature']: r['score'] for r in stages.get('final', [])}
    top = {sig for sig, score in sorted(final_scores.items(), key=lambda p: (-(p[1] if p[1] is not None else -math.inf),p[0]))[:20]}
    known = set(final_scores)
    selected_regions = {region(r['params'],cycle['grid']) for r in selected}
    robust_regions = {region(r['params'],cycle['grid']) for r in robust_rows if r['signature'] in robust}
    next_known = {r['signature'] for r in stages.get(target, [])}
    return dict(policy='skip_stage' if skip_stage else 'adaptive_proxy' if adaptive else 'mixed_cap',
        keep_fraction=keep_fraction, actual_fraction=fraction, skipped=skip_stage,
        baseline_evaluations=base_evaluations, experiment_observed_evaluations=evaluations,
        observed_evaluation_reduction_percent=100*(1-evaluations/base_evaluations) if base_evaluations else None,
        baseline_worker_seconds=base_cost, experiment_observed_worker_seconds=cost,
        observed_worker_reduction_percent=100*(1-cost/base_cost) if base_cost else None,
        retained_stage_labels={s:dict(observed=len(ids), retained=len(ids & signatures),
                                      recall=overlap(ids)) for s,ids in labels.items()},
        validation_recall=overlap(labels.get('validation',set())),
        finalist_recall=overlap(labels.get('final',set())),
        robust_candidate_recall=overlap(robust) if robust_rows else None,
        robust_region_recall=len(robust_regions & selected_regions)/len(robust_regions) if robust_regions else None,
        robust_regions_scope='8-dimensional configured proxy, not verified robust basins',
        top20_overlap=overlap(top), rank_correlation=None,
        unknown_outcome_fraction=len(signatures-known)/len(signatures) if signatures else None,
        unknown_next_stage_fraction=len(signatures-next_known)/len(signatures) if signatures else None,
        total_experiment_worker_seconds=cost if signatures <= next_known or fraction == 1 else None,
        total_worker_reduction_percent=100*(1-cost/base_cost)
            if base_cost and (signatures <= next_known or fraction == 1) else None,
        unknown_compute_note='Reported cost covers saved observations only; unknown survivor evaluations are unpriced',
        worker_seconds_per_retained_robust=cost/len(robust & signatures) if robust & signatures else None,
        evaluations_per_retained_robust=evaluations/len(robust & signatures) if robust & signatures else None,
        regions_baseline=len({region(r['params'],cycle['grid']) for r in pool}),
        regions_selected=len(selected_regions), selection=selection,
        selected_sources=dict(Counter(r['source'] for r in selected)),
        scope='Replay-estimated survival of observed identities, conditional on unchanged downstream promotions; no safety tolerance adopted',
        production_enabled=False)


def saturation(cycle):
    stages = cycle['stages']
    rows = stages[min(stages, key=stage_order)] if stages else []
    regions = Counter(region(r['params'], cycle['grid']) for r in rows)
    parents = Counter(r['parent'] for r in rows if r.get('parent'))
    return dict(region_unique_ratio=len(regions)/len(rows) if rows else None,
        largest_region_fraction=max(regions.values())/len(rows) if rows else None,
        largest_parent_fraction=max(parents.values())/len(rows) if parents else None,
        parent_observations=sum(parents.values()),
        global_search_fraction=None,
        global_search_note='Acquisition provenance is not generator origin; generator_order cannot be split into global/local/mutation',
        hof_neighborhood_concentration=None, uncertainty_reduction=None,
        dominated_candidates=None, low_information_repeats=None,
        note='Dominance or region proximity does not prove dispensability; no filtering is applied')


def campaign_repetition(cycles):
    """Linear diagnostic of stored identities in matching stage windows, not a cache."""
    seen, repeats, costs, disagreements = {}, 0, 0., []
    novelty = []
    known_regions = set()
    for cycle in cycles:
        for stage, rows in cycle['stages'].items():
            if not stage.startswith('discovery'):
                continue
            for row in rows:
                key = (stage, row.get('start'), row.get('end'), row['signature'])
                if key in seen and not row.get('reused_from'):
                    repeats += 1
                    costs += row.get('duration') or 0
                    before = seen[key]
                    disagreements.append(abs(before-row['score']) if before is not None and row['score'] is not None else None)
                seen[key] = row['score']
        initial = cycle['stages'][min(cycle['stages'],key=stage_order)] if cycle['stages'] else []
        regions = {region(r['params'],cycle['grid']) for r in initial}
        novelty.append(dict(cycle=cycle['cycle'], regions=len(regions),
                            new_regions=len(regions-known_regions)))
        known_regions.update(regions)
    return dict(stored_identity_same_window_repeats=repeats, repeat_worker_seconds=costs,
        repeat_score_delta=distribution(disagreements), cycle_region_novelty=novelty,
        provably_avoidable_evaluations=None,
        scope='Code/data/policy fingerprints must match before reuse; stored equality alone is insufficient')


def audit_cycle(cycle):
    stages = cycle['stages']
    order = sorted(stages, key=stage_order)
    summaries, information = {}, {}
    final = {r['signature'] for r in stages.get('final', [])}
    for i, stage in enumerate(order):
        rows = stages[stage]
        next_rows = stages[order[i+1]] if i+1 < len(order) else None
        summaries[stage] = cohort_metrics(rows, next_rows, cycle.get('compute',{}).get(stage,{}).get('wall_seconds'))
        summaries[stage]['coverage'] = bounded_coverage(rows, cycle['grid'])
        if stage.startswith('discovery'):
            validation = {r['signature']:r for r in stages.get('validation',[])}
            pairs = [(r['score'],validation[r['signature']]['score']) for r in rows if r['signature'] in validation]
            information[stage] = dict(validation_matched=len(pairs), validation_spearman=rank_correlation(pairs),
                later_finalists=len({r['signature'] for r in rows} & final),
                uncertainty_reduction=None, scope='Survivor-conditioned correlations; no causal value claim')
    initial = stages[order[0]] if order else []
    return dict(cycle=cycle['cycle'], **cycle['metadata'], stages=summaries, information=information,
        signature_scope=cycle.get('signature_scope'), sources=source_productivity(stages),
        saturation=saturation(cycle),
        generation_counts={k:v for k,v in cycle.get('provenance',{}).items() if k in (
            'candidate_pool','selected_candidates','history_samples','actual_selection_counts','mean_uncertainty','diversity_buckets')},
        near_duplicates=near_duplicates(stages.get('discovery',initial),cycle['grid']),
        experiments=[replay(cycle),replay(cycle,.8),replay(cycle,.6),replay(cycle,adaptive=True)] +
            ([replay(cycle,skip_stage='discovery_rung_02')] if 'discovery_rung_02' in stages else []))


@dataclass(frozen=True)
class RecallCriteria:
    finalist_recall: float = .95
    robust_region_recall: float = .95
    top_region_miss_rate: float = .05
    worker_reduction: float = .15
    region_distance: float = .125
    top_regions: int = 5
    exploration_floor: float = .20
    adaptive_novelty_threshold: float = .10
    adaptive_keep: float = .80


def exact_recall(baseline, experimental):
    baseline, experimental = set(baseline), set(experimental)
    return len(baseline & experimental)/len(baseline) if baseline else None


def robust_region_recall(baseline, experimental, grid, criteria=RecallCriteria()):
    """Ranked, non-transitive neighborhoods in the existing generic distance.

    Each baseline anchor is strictly less than .125 from an equivalent accepted
    experimental candidate. Categories never interpolate. No empty-set success.
    """
    from optimizer_temporal import parameter_distance
    anchors = []
    for row in sorted(baseline, key=lambda r: (-(finite(r.get('robust_score'), -math.inf)), r['signature'])):
        if not any(parameter_distance(row['params'], old['params'], grid) < criteria.region_distance for old in anchors):
            anchors.append(row)
    covered = [any(parameter_distance(row['params'], other['params'], grid) < criteria.region_distance
                   for other in experimental) for row in anchors]
    top = covered[:criteria.top_regions]
    return dict(regions=len(anchors), recovered=sum(covered),
        recall=sum(covered)/len(covered) if covered else None,
        top_regions=len(top), top_region_miss_rate=1-sum(top)/len(top) if top else None,
        method='Greedy rank-ordered anchors; existing maximum normalized ordinal distance < .125; categorical mismatch=1; no transitive chaining')


def fullpath_metrics(baseline, experimental, grid, criteria=RecallCriteria()):
    base_final, exp_final = baseline['finalists'], experimental['finalists']
    accepted = lambda rows: [r for r in rows if r.get('temporal_status') == 'ACCEPT' and r.get('temporal_eligible') and r.get('temporal_complete',True)]
    base_robust, exp_robust = accepted(base_final), accepted(exp_final)
    ids = lambda rows: {r['signature'] for r in rows}
    regions = robust_region_recall(base_robust, exp_robust, grid, criteria)
    base_cost, exp_cost = baseline['compute'], experimental['compute']
    # Full-path compute includes temporal resolution, not just saved Discovery.
    reduction = 1-exp_cost['worker_seconds']/base_cost['worker_seconds'] if base_cost['worker_seconds'] else None
    discovery_reduction = 1-exp_cost['discovery_worker_seconds']/base_cost['discovery_worker_seconds'] if base_cost['discovery_worker_seconds'] else None
    unknown = [r for r in exp_final if r.get('temporal_eligible') and (not r.get('temporal_status') or not r.get('temporal_complete',True))]
    base_unknown = [r for r in base_final if r.get('temporal_eligible') and (not r.get('temporal_status') or not r.get('temporal_complete',True))]
    unresolved=bool(unknown or base_unknown)
    regions['coverage_is_lower_bound']=unresolved
    recalls = {s:exact_recall(baseline['stage_signatures'].get(s,[]), experimental['stage_signatures'].get(s,[]))
               for s in ('validation','walk_forward','final')}
    exp_rank = {r['signature']:r.get('robust_score') for r in exp_final}
    status_recall = {status:exact_recall(ids([r for r in base_final if r.get('temporal_status')==status]),
                                      ids([r for r in exp_final if r.get('temporal_status')==status]))
                     for status in ('ACCEPT','WATCH')}
    output = dict(stage_exact_recall=recalls, finalist_recall=exact_recall(ids(base_final),ids(exp_final)),
        robust_candidate_recall=exact_recall(ids(base_robust),ids(exp_robust)) if not unresolved else None,
        robust_region_recall=regions['recall'] if not unresolved else None,
        top_region_miss_rate=regions['top_region_miss_rate'] if not unresolved else None,
        regions=regions, temporal_status_recall=status_recall,
        baseline_finalists=len(base_final), experimental_finalists=len(exp_final),
        baseline_robust_accepted=len(base_robust), experimental_robust_accepted=len(exp_robust),
        baseline_temporal_unknown=len(base_unknown), experimental_temporal_unknown=len(unknown),
        unknown_outcome_fraction=(len(unknown)+len(base_unknown))/max(1,len(exp_final)+len(base_final)),
        top_k_overlap=exact_recall([r['signature'] for r in base_final[:criteria.top_regions]],
                                  [r['signature'] for r in exp_final[:criteria.top_regions]]),
        finalist_rank_spearman=rank_correlation([(r.get('robust_score'),exp_rank[r['signature']])
                                               for r in base_final if r['signature'] in exp_rank]),
        stage_score_spearman={s:rank_correlation([(r.get('comparable_score'),e['comparable_score'])
            for r in baseline.get('stage_outcomes',{}).get(s,[])
            for e in experimental.get('stage_outcomes',{}).get(s,[]) if r['signature']==e['signature']])
            for s in ('discovery','validation','walk_forward')},
        worker_reduction=reduction, discovery_worker_reduction=discovery_reduction,
        evaluation_reduction=1-exp_cost['evaluations']/base_cost['evaluations'] if base_cost['evaluations'] else None,
        baseline_compute=base_cost, experimental_compute=exp_cost,
        baseline_sources=baseline['sources'], experimental_sources=experimental['sources'],
        baseline_regions=baseline['coverage_regions'], experimental_regions=experimental['coverage_regions'],
        exploration=experimental.get('selection',{}), production_enabled=False)
    failures = []
    if output['finalist_recall'] is not None and output['finalist_recall'] < criteria.finalist_recall:
        failures.append('finalist recall below frozen threshold')
    if output['robust_region_recall'] is not None and output['robust_region_recall'] < criteria.robust_region_recall:
        failures.append('robust region loss')
    if output['top_region_miss_rate'] is not None and output['top_region_miss_rate'] > criteria.top_region_miss_rate:
        failures.append('top robust region loss')
    if reduction is not None and reduction < criteria.worker_reduction:
        failures.append('full-path worker saving below frozen target')
    incomplete = (bool(unknown or base_unknown) or not base_robust or not base_final)
    output.update(status='REJECT' if failures else 'KEEP_EXPERIMENTAL' if incomplete else 'ADOPT',
                  reasons=failures or (['No nonempty fully observed robust baseline'] if incomplete else []),
                  criteria=asdict(criteria))
    return output
