"""Default-off Phase 10A archive audit. No workers, production writes or OOS reads."""
from collections import Counter,defaultdict
import csv
import gzip
import hashlib
import importlib.machinery
import importlib.util
import json
import math
from pathlib import Path
import runpy
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
runpy.run_path(str(ROOT/'tools/research/phase9_research/bootstrap.pyw'))
from phase9_research.regions import ParameterSpace,DISTANCE_POLICY
from optimizer_experiments import signature
from market_data_audit import fingerprint_code
from optimizer_learning import _record_comparable_score,_finite_number,_score_percentiles,_learn_parameter_importance
from surrogate_diagnostics import rank_correlation
from strategy_adapter import resolve_strategy
from evaluation_termination import hard_rejected
import optimize

loader=importlib.machinery.SourceFileLoader('phase10_analysis',str(ROOT/'tools/research/phase10_research/analysis.pyw'))
spec=importlib.util.spec_from_loader(loader.name,loader);a=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=a;loader.exec_module(a)

SOURCES=('outputs/ma/optimize/2026_09_16_no_monthly','outputs/ma/optimize/2026_10_01_no_monthly_v2',
         'outputs/p6b_complete/pulse/baseline')


def read(path,default=None):return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda:stream.read(1024*1024),b''):h.update(part)
    return h.hexdigest()


def freeze(path,value):
    if path.exists():
        if read(path)!=value:raise ValueError('Frozen Phase 10 identity/result mismatch: '+str(path))
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value,sort_keys=True,allow_nan=False)+'\n',encoding='utf-8')
        temporary.replace(path)


def snapshot(paths):return {str(p.relative_to(ROOT)):sha(p) for p in sorted(set(paths)) if p.is_file()}


def completion(folder,verify=False):
    files=('manifest.json','measurements.json','candidate_provenance.csv.gz')
    hashes={name:sha(folder/name) for name in files}
    path=folder/'completion.json'
    if verify:
        if read(path)!=hashes:raise ValueError('Completed research output changed or incomplete')
    else:freeze(path,hashes)
    return hashes


def selected_cycles(root,state):
    maximum=state['cycles_completed'];available=[p for p in sorted((root/'cycles').glob('cycle_*'))
        if int(p.name.split('_')[-1])<=maximum and (p/'discovery_candidates.json').exists()]
    if len(available)<=9:return available
    indexes={0,1,2,len(available)//3,len(available)//2,2*len(available)//3,len(available)-3,len(available)-2,len(available)-1}
    return [available[i] for i in sorted(indexes)]


def reference_distances(space,effective,references,self_indexes=None):
    """Canonical Phase 9 L1; deterministic bounded references, exact to that set."""
    import numpy as np
    if not references:return [None]*len(effective),[None]*len(effective)
    keys=[k for k,v in space.grid.items() if len(v)>1]
    numeric=[all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in space.domains[k]) for k in keys]
    labels={k:{repr(v):i for i,v in enumerate(space.domains[k])} for k,is_num in zip(keys,numeric) if not is_num}
    def encode(rows):
        return np.array([[space.axis_distance(k,r[k],space.domains[k][0]) if is_num else
                          labels[k].setdefault(repr(r[k]),len(labels[k])) for k,is_num in zip(keys,numeric)] for r in rows],dtype=float)
    left,right=encode(effective),encode(references);mask=np.array(numeric,dtype=bool)
    nearest=[];medians=[]
    for start in range(0,len(left),64):
        delta=np.abs(left[start:start+64,None,:]-right[None,:,:]);delta[:,:,~mask]=(delta[:,:,~mask]!=0)
        distance=delta.sum(axis=2)
        if self_indexes:
            for local in range(len(distance)):
                index=self_indexes.get(start+local)
                if index is not None:distance[local,index]=np.nan
        for line in distance:
            valid=line[~np.isnan(line)]
            nearest.append(float(valid.min()) if len(valid) else None)
            medians.append(float(np.median(valid)) if len(valid) else None)
    return nearest,medians


def inspect_campaign(root,state):
    config=state['config'];strategy='ma' if config['strategy'].startswith('ma_') else 'pulse'
    adapter=resolve_strategy(config['strategy']);space=ParameterSpace(config['parameter_grid'],adapter,config.get('base_tune',{}))
    cycles=selected_cycles(root,state);hof=read(root/'hall_of_fame.json',[]) or []
    hof_ids={r['candidate_id'] for r in hof};allrows=[];reports=[];history=[];previous=[];parent_ids=[]
    importance=[];used_observations=0
    for path in cycles:
        cycle=int(path.name.split('_')[-1]);generation=read(path/'candidate_generation.json',{})
        surrogate=read(path/'surrogate_search.json',{});parent=read(path/'training_parent.json',{})
        plan_path=path/'discovery_pool_candidates.json'
        if not plan_path.exists():plan_path=path/'discovery_candidates.json'
        plan=optimize._read_candidate_plan(plan_path)
        gens={r['candidate_id']:r for r in generation.get('selection_provenance',[])}
        sels={r['candidate_id']:r for r in surrogate.get('selection_provenance',[])}
        records={};plans={};durations=defaultdict(float)
        for stage in ('discovery','validation','stress','final'):
            stages_path=path/f'{stage}_candidates.json';csv_path=optimize._resolve_csv_path(path/f'{stage}_results.csv')
            stage_plan=optimize._read_candidate_plan(stages_path) if stages_path.exists() else plan
            plans[stage]={r['candidate_id'] for r in stage_plan} if stages_path.exists() else set()
            stage_rows=optimize._read_auto_stage_records(csv_path,stage_plan) if csv_path.exists() else []
            optimize._gate_auto_records(stage_rows,state,config.get('base_tune',{}))
            records[stage]={r['candidate_id']:r for r in stage_rows};used_observations+=len(stage_rows)
            if not stages_path.exists():plans[stage]=set(records[stage])
            for row in stage_rows:durations[row['candidate_id']]+=_finite_number(row.get('duration')) or 0
        wf=read(path/'walk_forward_summary.json',{}) or {}
        for row in wf.get('records',[]):durations[row['candidate_id']]+=_finite_number(row.get('duration')) or 0
        initial_path=optimize._resolve_csv_path(path/'discovery_rung_01_results.csv')
        initial=optimize._read_auto_stage_records(initial_path,plan) if initial_path.exists() else list(records['discovery'].values())
        optimize._gate_auto_records(initial,state,config.get('base_tune',{}))
        initial={r['candidate_id']:r for r in initial};used_observations+=len(initial) if initial_path.exists() else 0
        # Include rung 2 service cost where it is not the final Discovery CSV.
        rung2=optimize._resolve_csv_path(path/'discovery_rung_02_results.csv')
        if rung2.exists():
            for row in optimize._read_auto_stage_records(rung2,plan):durations[row['candidate_id']]+=_finite_number(row.get('duration')) or 0
        if initial_path.exists():
            for row in initial.values():durations[row['candidate_id']]+=_finite_number(row.get('duration')) or 0
        percentile=_score_percentiles(list(initial.values()),score_getter=_record_comparable_score)
        effective=[space.canonical(row['params']) for row in plan]
        order=sorted(range(len(plan)),key=lambda i:signature(dict(cycle=cycle,params=effective[i])))[:64]
        current=[effective[i] for i in order]
        nn,median=reference_distances(space,effective,current,{index:j for j,index in enumerate(order)})
        # Sparse sampled-cycle history, not the full unavailable pre-generation history.
        hist=sorted(history,key=signature)[:64]
        previous_refs=sorted(previous,key=signature)[:64]
        past_hof=[space.canonical(r['params']) for r in hof if int(r['candidate_id'].split('-')[0][1:])<cycle]
        refs={'sampled_prior_history':hist,'previous_sampled_finalists':previous_refs,
              'retained_past_hof':past_hof[:64],'baseline':[space.canonical({})]}
        distances={name:reference_distances(space,effective,values)[0] for name,values in refs.items()}
        rows=[];regions=[]
        for index,row in enumerate(plan):
            cid=row['candidate_id'];at=a.attribution(cid,gens.get(cid),sels.get(cid))
            region=signature(optimize._diversity_fingerprint(effective[index],tuple(space.grid),space.grid))
            regions.append(region);obs=initial.get(cid,{})
            value=dict(**at,campaign=str(root.relative_to(ROOT)),strategy=strategy,cycle=cycle,
                configuration_identity=signature(effective[index]),region_proxy=region,
                actually_evaluated=cid in initial,discovery_eligible=cid in records['discovery'] and
                    _finite_number(records['discovery'][cid].get('objective_score')) is not None and not hard_rejected(records['discovery'][cid]),
                discovery_promoted=cid in plans['validation'],validation_promoted=cid in plans['stress'],
                final_reached=cid in records['final'],hof_retained=cid in hof_ids,percentile=percentile.get(cid),
                initial_service_seconds=_finite_number(obs.get('duration')) or 0,service_seconds=durations[cid],
                population_nearest_distance=nn[index],population_median_distance=median[index],
                **{name+'_distance':values[index] for name,values in distances.items()})
            value['exploration_class']=a.exploration(value,distances['sampled_prior_history'][index])
            rows.append(value)
        valid=[r for r in rows if r['predicted_mean'] is not None and r['percentile'] is not None]
        seen=set();unique=[]
        for row in valid:
            if row['configuration_identity'] not in seen:seen.add(row['configuration_identity']);unique.append(row)
        budget=max(1,len(unique)//4)
        replay=[dict(seed=seed,budget=budget,results=a.replay(unique,budget,seed)) for seed in a.SEEDS] if len(unique)>=20 else []
        baselinekeys=[k for k,v in space.grid.items() if len(v)>1]
        coverage={k:dict(available_values=len(space.grid[k]),raw_sampled_values=len({repr(r['params'].get(k)) for r in plan}),
                        effective_sampled_values=len({repr(r[k]) for r in effective}),
                        profile_values_unseen=[v for v in space.grid[k] if repr(v) not in {repr(r['params'].get(k)) for r in plan}],
                        entropy=a.entropy([r[k] for r in effective])) for k in baselinekeys}
        learned_rows=[dict(r,learning_score=percentile.get(r['candidate_id'])) for r in initial.values() if r['candidate_id'] in percentile]
        learned=_learn_parameter_importance(learned_rows,baselinekeys) if len(learned_rows)>=8 else {}
        importance.append(learned)
        topkeys=sorted(learned,key=lambda k:learned[k]['weight'],reverse=True)[:4]
        joint={str((x,y)):dict(observed=len({(repr(r[x]),repr(r[y])) for r in effective}),
               available=len(space.grid[x])*len(space.grid[y])) for i,x in enumerate(topkeys) for y in topkeys[i+1:]}
        generation_counts=dict(generation.get('sources',{}));proposal_n=generation.get('proposed',0)
        unique_n=generation.get('canonical_unique',0)
        reports.append(dict(campaign=str(root.relative_to(ROOT)),strategy=strategy,cycle=cycle,source_seed=config['seed'],
            selected=len(rows),generation= dict(proposed=proposal_n,canonical_unique=unique_n,
                rejected_seen=generation.get('previously_seen'),invalid=generation.get('invalid'),
                canonicalized=generation.get('canonicalized'),sources=generation_counts,
                rejection_rate=(proposal_n-unique_n)/proposal_n if proposal_n else None,
                exact_duplicate_rate=None,canonical_duplicate_rate=None,
                note='Previously-seen counter conflates prior-campaign seen and this-pool duplicate; canonicalized is changed proposals, not duplicates'),
            prediction=a.prediction_audit(rows),stored_surrogate_probe={k:surrogate.get(k) for k in
                ('validation_rank_correlation','validation_samples','validation_scope','mean_uncertainty')},
            observed_mix=dict(Counter(r['primary_origin'] for r in rows)),
            exploration_mix=dict(Counter(r['exploration_class'] for r in rows)),region_proxy_count=len(set(regions)),
            region_concentration=a.concentration(regions),nearest_population_median=statistics.median(v for v in nn if v is not None) if any(v is not None for v in nn) else None,
            near_duplicate_rate=sum(v is not None and v<=2 for v in nn)/len(rows),
            new_region_rate_to_sampled_history=sum(v is not None and v>2 for v in distances['sampled_prior_history'])/len(rows) if hist else None,
            parent=parent,coverage=coverage,joint_coverage=joint,retrospective_importance=learned,
            replays=replay,scope='Selected archived proposals; bounded-reference novelty and partial evaluated-pool replay'))
        parent_ids.append(parent.get('candidate_id'));allrows+=rows;history+=effective
        previous=[effective[i] for i,r in enumerate(rows) if r['final_reached']]
    imp_keys=sorted({k for m in importance for k in m})
    stability={k:dict(mean=statistics.fmean(m[k]['weight'] for m in importance if k in m),
                      variance=statistics.pvariance(m[k]['weight'] for m in importance if k in m),
                      sampled_cycles=sum(k in m for m in importance),sample_support=sum(m[k]['samples'] for m in importance if k in m)) for k in imp_keys}
    rank_stability=[rank_correlation([left[k]['weight'] for k in sorted(left.keys()&right.keys())],
                                    [right[k]['weight'] for k in sorted(left.keys()&right.keys())]) for left,right in zip(importance,importance[1:]) if left and right]
    return dict(source=str(root.relative_to(ROOT)),strategy=strategy,completed_cycles=state['cycles_completed'],
        measured_cycles=len(cycles),source_seed=config['seed'],cycle_reports=reports,
        source_metrics=a.source_metrics(allrows),training_anchor_concentration=a.concentration(parent_ids),
        mutation_parent_ancestry='UNKNOWN: training anchor does not identify each actual mutation parent',
        importance_stability=stability,importance_adjacent_rank_correlations=rank_stability,
        importance_scope='Retrospective initial-rung evidence; actual cycle-specific smoothed guidance was not saved',
        reused_stage_observations=used_observations),allrows


def main():
    started=time.perf_counter();folder=ROOT/'outputs/research/phase10_v6';folder.mkdir(parents=True,exist_ok=True)
    sources=[];paths=[]
    for name in SOURCES:
        root=ROOT/name;state=read(root/'auto_state.json')
        if state.get('status')=='running':raise ValueError('Cannot freeze a live campaign')
        sources.append((root,state));paths += list(p for p in root.iterdir() if p.is_file() and p.suffix in ('.json','.gz','.csv'))
        for cycle in selected_cycles(root,state):paths+=list(p for p in cycle.iterdir() if p.is_file() and p.suffix in ('.json','.gz','.csv'))
    protected=list((ROOT/'outputs/phase9b2_v3').rglob('*'))+[ROOT/'docs/history/phase_9b2_measurements.json',ROOT/'docs/history/PHASE_9B2_INDEPENDENT_OOS.md']
    before=snapshot(paths+protected);code=fingerprint_code(ROOT,root=ROOT)
    identity=dict(policy=a.POLICY,production_code_sha256=code,source_files=before,seeds=a.SEEDS,
        research_code_sha256=signature({str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__),ROOT/'tools/research/phase10_research/analysis.pyw']}),
        distance_policy=DISTANCE_POLICY,reference_limit=64,replay_budget='floor(common finite scored initial-rung pool / 4)',
        original_pool_replay=False,new_worker_evaluations=False)
    prior=ROOT/'outputs/research/phase10_v3'
    parent_paths=[prior/name for name in ('manifest.json','measurements.json','candidate_provenance.csv.gz')]
    identity['raw_reuse_files']=snapshot(parent_paths)
    # JSON tuple normalization avoids unequal in-memory/round-trip manifests.
    identity=json.loads(json.dumps(identity));freeze(folder/'manifest.json',identity)
    if (folder/'measurements.json').exists():
        completion(folder,verify=True)
        if snapshot(paths+protected)!=before or fingerprint_code(ROOT,root=ROOT)!=code:raise ValueError('Source changed')
        freeze(folder/'resume_verification.json',dict(new_evaluations=0,duplicate_executions=0,compatible_manifest=True,completed_outputs_not_rewritten=True))
        print('Reverification: zero worker evaluations; completed outputs reused');return
    if (prior/'measurements.json').exists():
        parent=read(prior/'manifest.json')
        if parent['source_files']!=before or parent['production_code_sha256']!=code:
            raise ValueError('Prior raw research observations incompatible')
        previous=read(prior/'measurements.json');measurements=previous['campaigns']
        with gzip.open(prior/'candidate_provenance.csv.gz','rt',encoding='utf-8',newline='') as stream:rows=list(csv.DictReader(stream))
        bool_keys=('actually_evaluated','discovery_eligible','discovery_promoted','validation_promoted','final_reached','hof_retained')
        float_keys=('predicted_mean','predicted_std','percentile','initial_service_seconds','service_seconds',
            'population_nearest_distance','population_median_distance','sampled_prior_history_distance',
            'previous_sampled_finalists_distance','retained_past_hof_distance','baseline_distance')
        for row in rows:
            row['cycle']=int(row['cycle'])
            for key in bool_keys:row[key]=row[key]=='True'
            for key in float_keys:row[key]=float(row[key]) if row[key] else None
        for campaign in measurements:
            for report in campaign['cycle_reports']:
                pool=[r for r in rows if r['campaign']==campaign['source'] and r['cycle']==report['cycle']
                      and r['predicted_mean'] is not None and r['percentile'] is not None]
                unique=list({r['configuration_identity']:r for r in reversed(pool)}.values());unique.reverse()
                budget=max(1,len(unique)//4)
                report['replays']=[dict(seed=seed,budget=budget,results=a.replay(unique,budget,seed)) for seed in a.SEEDS] if len(unique)>=20 else []
                if not report['generation']['sources']:
                    report['generation'].update(proposed=None,canonical_unique=None,rejection_rate=None,
                        note='Generator-attempt telemetry not persisted in this older cycle')
        reuse=dict(parent_measurement_sha256=sha(prior/'measurements.json'),parent_candidate_table_sha256=sha(prior/'candidate_provenance.csv.gz'),
                   reused_raw_candidate_rows=len(rows),parent_research_wall_seconds=previous['compute']['research_wall_seconds'],
                   note='Reuse compatible archived geometry/provenance only; new fingerprinted replay refuses mutation ablation with unknown generator labels')
    else:
        measurements=[];rows=[];reuse=None
        for root,state in sources:
            result,part=inspect_campaign(root,state);measurements.append(result);rows+=part
    if (snapshot(paths+protected)!=before or fingerprint_code(ROOT,root=ROOT)!=code
        or snapshot(parent_paths)!=identity['raw_reuse_files']):raise RuntimeError('Production/Phase 9/raw research artifacts changed')
    table=folder/'candidate_provenance.csv.gz'
    with table.open('wb') as raw:
        with gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0) as stream:
            import io
            text=io.TextIOWrapper(stream,encoding='utf-8',newline='');writer=csv.DictWriter(text,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows);text.flush()
    freeze(folder/'measurements.json',dict(phase='10A',decision='D',production_behavior_changed=False,
        manifest_identity=signature(identity),campaigns=measurements,source_metrics={strategy:a.source_metrics([r for r in rows if r['strategy']==strategy]) for strategy in ('ma','pulse')},
        selected_candidate_rows=len(rows),raw_measurement_reuse=reuse,source_campaign_seeds=[42],replay_seeds=list(a.SEEDS),
        compute=dict(new_evaluations=0,reused_stage_observations=sum(m['reused_stage_observations'] for m in measurements),
                     new_worker_service_seconds=0,research_wall_seconds=time.perf_counter()-started),
        isolation=dict(production_hash_unchanged=True,phase9_frozen_unchanged=True,source_files_unchanged=True,files_checked=len(before)),
        limitations=['Original rejected generator pool was not serialized','Only one independent campaign seed',
            'No actual mutation parent links or historical importance/guidance snapshots',
            'Naturally rejected candidates lack counterfactual later-stage outcomes','Bounded sampled novelty references; no full-history distance claim'],
        recommendation='No Phase 10B variant or production integration justified by partial, selected-subset replay. Need a separately authorized frozen full-pool/lineage experiment across independent generation seeds.'))
    completion(folder)
    print(json.dumps(dict(candidates=len(rows),campaigns=len(measurements),new_evaluations=0,decision='D')))


if __name__=='__main__':main()
