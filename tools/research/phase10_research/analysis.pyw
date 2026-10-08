"""Offline search attribution and conditional fixed-budget replay. No policy hooks."""
from collections import Counter,defaultdict
import math
import random
import statistics

from optimizer_experiments import signature
from optimizer_candidates import SmartCandidateGenerator
from surrogate_diagnostics import rank_correlation,selection_metrics

POLICY='phase10a-observational-partial-v2'
SEEDS=(101,211,307)
POLICIES=('current_mix_partial','random_only','surrogate_only','surrogate_plus_random',
          'minus_mutation','minus_diversity','minus_uncertainty','balanced_source_allocation')
MUTATIONS={'mutation','wide_mutation','neighbor','crossover'}
SELECTION_NAMES={'quality_acquisition':'surrogate_exploitation','fallback_quality':'surrogate_exploitation',
    'uncertainty':'surrogate_uncertainty','diversity_novelty':'diversity','random':'random_reserve',
    'transfer':'transfer_seed','parameter_block':'block_search','direction_focus':'focused_direction',
    'focus_reference':'focused_reference','generator_order':'generator_order','unknown':'unknown'}


def attribution(identifier,generator=None,selection=None):
    selection=selection or {};generator=generator or {}
    selected=selection.get('source','unknown');generated=generator.get('source','unknown')
    return dict(candidate_id=identifier,primary_origin=SELECTION_NAMES.get(selected,'unknown'),
                generation_origin=generated,selection_origin=selected,
                attribution_quality='persisted' if selected!='unknown' else 'unknown',
                predicted_mean=selection.get('predicted_mean'),predicted_std=selection.get('predicted_std'))


def deduplicate(rows,canonical):
    output={};raw=set();duplicates=canonical_duplicates=0
    for row in rows:
        raw_key=signature(row['params']);key=signature(canonical(row['params']))
        duplicates+=raw_key in raw;canonical_duplicates+=key in output and raw_key not in raw
        raw.add(raw_key)
        if key not in output:output[key]=dict(row,configuration_identity=key,ancestry_sources=[])
        else:output[key]['ancestry_sources'].append(row.get('primary_origin','unknown'))
    return list(output.values()),dict(proposed=len(rows),exact_duplicates=duplicates,canonical_duplicates=canonical_duplicates)


def source_metrics(rows):
    output={}
    for source in sorted({r['primary_origin'] for r in rows}):
        group=[r for r in rows if r['primary_origin']==source];n=len(group)
        stages={key:sum(bool(r.get(key)) for r in group) for key in
            ('actually_evaluated','discovery_eligible','discovery_promoted','validation_promoted','final_reached','hof_retained')}
        seconds=sum(r.get('service_seconds',0) for r in group)
        output[source]=dict(selected=n,**stages,service_seconds=seconds,
            promotion_rate=stages['discovery_promoted']/n,finalist_rate=stages['final_reached']/n,
            retained_hof_rate=stages['hof_retained']/n,
            service_seconds_per_finalist=seconds/stages['final_reached'] if stages['final_reached'] else None,
            generated=None,unique_after_canonicalization=None,
            note='Selection origin is not generator origin; HOF means retained snapshot membership, not lifetime membership')
    return output


def exploration(row,distance):
    if distance is None:return 'UNKNOWN'
    if row['primary_origin'] in ('transfer_seed','block_search','focused_direction','focused_reference'):
        return 'exploitation' if distance<=2 else 'hybrid'
    if row['generation_origin'] in ('random','wide_mutation','crossover') or row['primary_origin'] in ('diversity','random_reserve','surrogate_uncertainty'):
        return 'exploration' if distance>2 else 'hybrid'
    return 'exploitation' if distance<=2 else 'hybrid'


def concentration(values):
    counts=Counter(v for v in values if v is not None);n=sum(counts.values())
    return dict(observed=n,unique=len(counts),largest_share=max(counts.values())/n if n else None,
                herfindahl=sum((c/n)**2 for c in counts.values()) if n else None)


def lineage(parent,child,canonical,distance):
    a,b=canonical(parent),canonical(child)
    changed=sorted(k for k in a.keys()|b.keys() if a.get(k)!=b.get(k))
    return dict(parent_configuration=signature(a),child_configuration=signature(b),changed_parameters=changed,
                distance=distance(a,b),canonical_collapse=not changed)


class RecordingGenerator(SmartCandidateGenerator):
    """Explicit offline instrumentation; production generator is untouched."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.proposal_records=[];self.parent_choices=[]
    def _elite_choice(self,elites):
        row=super()._elite_choice(elites);self.parent_choices.append(dict(row['params']));return row
    def _accept_generated(self,candidate,source):
        before=dict(candidate);parents=self.parent_choices;self.parent_choices=[]
        value=super()._accept_generated(candidate,source)
        self.proposal_records.append(dict(raw=before,canonical=self._canonicalize(before),source=source,
            accepted=value is not None,parents=parents,
            lineage_status='RECORDED' if parents else 'NOT_APPLICABLE_OR_QUEUE_PARENT_UNRECORDED'))
        return value


def _mix(rows,budget,rng,balanced=False):
    groups=defaultdict(list)
    for row in rows:groups[row['primary_origin']].append(row)
    for group in groups.values():rng.shuffle(group)
    counts={k:len(v) for k,v in groups.items()};selected=[];used=Counter()
    while len(selected)<budget:
        available=[k for k in sorted(groups) if groups[k]]
        key=max(available,key=lambda k:(1 if balanced else counts[k])/sum(counts.values())*(len(selected)+1)-used[k])
        selected.append(groups[key].pop());used[key]+=1
    return selected


def select(rows,budget,policy,seed):
    if not 0<budget<=len(rows):raise ValueError('Invalid fixed budget')
    if policy not in POLICIES:raise ValueError('Unknown replay policy')
    rng=random.Random(seed);pool=list(rows);rng.shuffle(pool)
    if policy=='minus_mutation':
        if any(r['generation_origin'] in ('unknown','seed_or_focused') for r in pool):return None
        pool=[r for r in pool if r['generation_origin'] not in MUTATIONS]
    if policy=='minus_diversity':pool=[r for r in pool if r['primary_origin']!='diversity']
    if policy=='minus_uncertainty':pool=[r for r in pool if r['primary_origin']!='surrogate_uncertainty']
    if len(pool)<budget:return None
    if policy=='random_only':return pool[:budget]
    if policy in ('surrogate_only','surrogate_plus_random'):
        if any(r.get('predicted_mean') is None for r in pool):return None
        ranked=sorted(pool,key=lambda r:r['predicted_mean'],reverse=True)
        if policy=='surrogate_only':return ranked[:budget]
        k=budget//2;chosen=ranked[:k];ids={r['candidate_id'] for r in chosen}
        return chosen+[r for r in pool if r['candidate_id'] not in ids][:budget-k]
    return _mix(pool,budget,rng,policy=='balanced_source_allocation')


def replay(rows,budget,seed):
    """Conditional on archived evaluated/scored proposals. Never original-pool claims."""
    ids=[r['configuration_identity'] for r in rows]
    if len(set(ids))!=len(ids):raise ValueError('Canonical duplicates inflate replay')
    top=sorted(rows,key=lambda r:r['percentile'],reverse=True)[:max(1,math.ceil(len(rows)*.1))]
    top_ids={r['candidate_id'] for r in top};output={}
    for policy in POLICIES:
        selected=select(rows,budget,policy,seed)
        if selected is None:
            output[policy]=dict(status='INSUFFICIENT_ELIGIBLE_POOL',budget=budget);continue
        keys={r['candidate_id'] for r in selected}
        def recall(field):
            winners={r['candidate_id'] for r in rows if r.get(field)}
            return dict(numerator=len(keys&winners),denominator=len(winners),rate=len(keys&winners)/len(winners) if winners else None)
        output[policy]=dict(status='PARTIAL_REPLAY',budget=budget,selected_count=len(selected),
            median_selected_percentile=statistics.median(r['percentile'] for r in selected),
            best_percentile=max(r['percentile'] for r in selected),
            discovery_top_decile_recall=len(keys&top_ids)/len(top_ids),
            validation_recall=recall('discovery_promoted'),finalist_recall=recall('final_reached'),hof_recall=recall('hof_retained'),
            service_seconds=sum(r.get('initial_service_seconds',0) for r in selected),
            distinct_region_proxies=len({r['region_proxy'] for r in selected}),
            selection_ids=[r['candidate_id'] for r in selected],
            counterfactual_later_outcomes='UNKNOWN for naturally unpromoted candidates; recall is retained-known-positive overlap')
    return output


def prediction_audit(rows):
    pool=[r for r in rows if r.get('predicted_mean') is not None and r.get('percentile') is not None]
    if len(pool)<20:return dict(paired_n=len(pool),rho=None,reason='insufficient_pairs')
    actual=[r['percentile'] for r in pool];pred=[r['predicted_mean'] for r in pool]
    metrics=selection_metrics(actual,pred,.1)
    threshold=sorted(actual,reverse=True)[max(0,math.ceil(len(actual)*.1)-1)]
    hits=selection_metrics([float(v>=threshold) for v in actual],pred,.1)
    order=sorted(range(len(pool)),key=pred.__getitem__)
    calibration=[]
    for q in range(5):
        indexes=order[q*len(pool)//5:(q+1)*len(pool)//5]
        calibration.append(dict(predicted_quantile=q+1,n=len(indexes),mean_percentile=statistics.fmean(actual[i] for i in indexes)))
    return dict(paired_n=len(pool),rho=rank_correlation(actual,pred),
                gain_over_random=metrics['mean_label_gain_over_random'],top_decile_precision=hits['top_mean_label'],
                top_decile_recall=hits['top_mean_label']*hits['top_k']/sum(v>=threshold for v in actual),
                calibration=calibration,scope='Pre-selection predictions on selected evaluated subset; conditional, not original proposal pool')


def entropy(values):
    counts=Counter(map(str,values));n=sum(counts.values())
    return -sum(c/n*math.log(c/n) for c in counts.values()) if n else None
