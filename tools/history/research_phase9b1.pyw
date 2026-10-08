"""Opt-in Phase 9B.1 inventory and isolated accumulation from frozen sources."""
import argparse
from collections import Counter
import csv
import gzip
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import sys
import copy
from datetime import datetime, timedelta
import math
import statistics
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))


def load(name,path):
    loader=importlib.machinery.SourceFileLoader(name,str(path))
    spec=importlib.util.spec_from_loader(name,loader)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module
    loader.exec_module(module)
    return module


p9=load('phase9_cli',ROOT/'tools/history/research_phase9.pyw')
a=load('phase9b1_analysis',ROOT/'tools/research/phase9b1_research/analysis.pyw')
from optimizer_experiments import save, signature
from optimizer_learning import _finite_number, _score_percentiles
from phase9_research.regions import ResearchStore, region_summary, empirical_percentiles
from phase9_research.evidence import target_comparison, classify_stage, OBSERVED, wilson


def freeze(path, value):
    value=json.loads(json.dumps(value,allow_nan=False))
    if path.exists():
        if read(path)!=value: raise ValueError(f'Frozen research identity/plan changed: {path}')
    else: save(path,value)


def freeze_gzip(path,value):
    if path.exists():
        with gzip.open(path,'rt',encoding='utf-8') as stream:
            if json.load(stream)!=value:raise ValueError(f'Frozen compressed plan changed: {path}')
    else:
        with gzip.open(path,'wt',encoding='utf-8') as stream:
            json.dump(value,stream,allow_nan=False,separators=(',',':'))


class PinnedStore(ResearchStore):
    def __init__(self,directory,manifest):
        directory=Path(directory)
        if not (directory/'region_manifest.json').exists():
            super().__init__(directory,manifest)
            return
        if read(directory/'region_manifest.json')!=manifest:
            raise ValueError('Research fingerprint mismatch; completed evidence cannot be silently reused')
        self.directory=directory;self.manifest=manifest;self.path=directory/'region_observations.csv.gz';self.rows={}
        if self.path.exists():
            with gzip.open(self.path,'rt',encoding='utf-8') as stream:
                self.rows={r['key']:json.loads(r['observation']) for r in csv.DictReader(stream)}


def observation_index(campaign):
    expected={k:v for k,v in campaign.environment.items() if k!='research_code_sha256'}
    output={};checked=[]
    paths=[p for p in ROOT.joinpath('outputs/phase9').glob('*/region_manifest.json')
           if p.parent.name.startswith(('completed_','verified_','stable_'))]
    for path in sorted(paths,key=lambda p:(not p.parent.name.startswith('completed_'),str(p))):
        manifest=read(path)
        if {k:v for k,v in manifest['environment'].items() if k!='research_code_sha256'}!=expected:
            checked.append(dict(path=str(path.parent),compatible=False));continue
        count=0
        with gzip.open(path.parent/'region_observations.csv.gz','rt',encoding='utf-8') as stream:
            for entry in csv.DictReader(stream):
                row=json.loads(entry['observation']);window=[row['range_start'],row['range_end']]
                if entry['key']!=signature(dict(params=row['params'],window=window,environment=manifest['environment'])):
                    raise ValueError('Existing research row identity is corrupt')
                key=signature(dict(params=row['params'],window=window))
                output.setdefault(key,row);count+=1
        checked.append(dict(path=str(path.parent),compatible=True,observations=count))
    # Campaign/Temporal evidence is checked before execution. Historical code
    # differs from current execution; do not claim it is reusable current data.
    from market_data_audit import fingerprint_code
    current=fingerprint_code(ROOT,root=ROOT)
    historical=campaign.state.get('temporal_fingerprints',{})
    checked.append(dict(path=str(campaign.path),kind='production_and_temporal',
        compatible=historical.get('code_sha256')==current and historical.get('data_sha256')==campaign.environment['data_sha256'],
        production_code=historical.get('code_sha256'),current_code=current,
        reason='Saved code fingerprint differs; compact surrogate cache has no economic observations. No unsafe production/Temporal reuse.'))
    return output,checked


def choose_window(campaign):
    import optimize
    from collections import deque
    with Path(campaign.config['data_file']).open() as stream:
        reader=csv.DictReader(stream);first=next(reader);last=deque(reader,maxlen=1)[0]
    step=timedelta(minutes=15)
    bounds=[first['Open time'],str(datetime.fromisoformat(last['Open time'])+step)]
    evidence=[]
    for start,end in campaign.config['ranges'].values():
        index=max(0,optimize._bound_index(start)-campaign.warmup)
        evidence.append([optimize._format_range_bound(index),str(end)])
    latest=max(datetime.fromisoformat(e) for s,e in evidence)
    upper=datetime.fromisoformat(bounds[1])
    policy=campaign.state['temporal_policy']
    if optimize._shift_calendar_months(latest,policy['min_months'])<=upper:
        window=[str(latest),str(min(upper,optimize._shift_calendar_months(latest,policy['max_months'])))]
        kind='TRULY_LATER'
    else:
        earliest=min(datetime.fromisoformat(s) for s,e in evidence)
        end=earliest.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
        window=[str(optimize._shift_calendar_months(end,-policy['max_months'])),str(end)]
        kind='NONOVERLAPPING_HISTORICAL'
    if not a.compatible_window(window,evidence,bounds):
        raise ValueError('No independent completed audit window available')
    return dict(window=window,kind=kind,evidence_windows=evidence,data_bounds=bounds,
        indicator_warmup_embargo=True,temporal_policy=policy,
        note='Historical fallback is earlier, not forward OOS. One shared market window is not independent market replication.')


def build_plan(campaign,strategy,seed,count=32,centers_count=20,neighbors=20):
    import optimize
    stage_sets={};stage_plans={};combined={};targets={};potential=[]
    prior_dir=ROOT/f'outputs/phase9/completed_{strategy}_regions'
    prior=read(prior_dir/'region_summary.json')
    prior_ids={r['candidate_id'] for r in prior['pooled_regions']}
    hof=read(campaign.path/'hall_of_fame.json');hof_ids={r['candidate_id'] for r in hof}
    for cycle in campaign.cycles()[:3]:
        stages,plans=campaign.stage_records(cycle)
        stage_sets[cycle.name]=stages;stage_plans[cycle.name]=plans
        combined.update({r['candidate_id']:r for r in optimize._combine_auto_stage_records(stages)})
        targets.update({r['candidate_id']:r for r in target_comparison(stages,plans,stages,
            profit_overlay=campaign.features.get('learning_target')=='profit-evidence')})
        for row in stages.get('final',[]):
            cid=row['candidate_id'];val=next((r for r in stages.get('validation',[]) if r['candidate_id']==cid),None)
            potential.append(dict(candidate_id=cid,cycle=cycle.name,params=campaign.space.canonical(row['params']),
                viability=a.viable(val,row),source_stage='hof' if cid in hof_ids else 'finalist',
                center_score=_finite_number(combined.get(cid,{}).get('robust_score'))))
    # HOF first for Pulse; preserve pre-existing coverage without later labels.
    potential.sort(key=lambda r:(r['source_stage']!='hof' if strategy=='pulse' else False,
        r['candidate_id'] not in prior_ids,-(r['center_score'] or -1e10),r['candidate_id']))
    promoted=[];seen=set()
    for row in potential:
        key=signature(row['params'])
        if row['viability']['viable'] and key not in seen:
            promoted.append(row);seen.add(key)
            if len(promoted)==centers_count:break
    if strategy=='pulse' and len(promoted)<10:
        raise ValueError(f'Only {len(promoted)} viable Pulse centers; inventory required before more compute')
    rejected=[]
    for cycle,stages in stage_sets.items():
        for stage,rows in stages.items():
            following=a.next_stage(stage,campaign.features.get('walk_forward_folds',0)>0)
            if not following:continue
            if following not in stage_plans[cycle]:continue
            ranks=_score_percentiles(rows)
            for row in rows:
                if row['candidate_id'] in stage_plans[cycle][following]:continue
                params=campaign.space.canonical(row['params'])
                reason=a.rejection_reason(row,campaign.config.get('maximum_allowed_drawdown'))
                if not campaign.adapter.validate_candidate(params):reason='invalid_config'
                rejected.append(dict(candidate_id=row['candidate_id'],cycle=cycle,params=params,
                    natural_stage=stage,natural_decision='NOT_PROMOTED',audit_stage=following,reason=reason,
                    rank_band='low_rank' if ranks.get(row['candidate_id'],0)<.5 else 'upper_rank',
                    natural_percentile=ranks.get(row['candidate_id'])))
    sample,sampling=a.stratified_sample(rejected,count,seed)
    # Preserve complete metadata but exclude raw result payloads from plans.
    identity=dict(policy=a.POLICY,code=campaign.environment['code_sha256'],data=campaign.environment['data_sha256'],
        strategy=campaign.adapter.identifier,strategy_fingerprint=p9.file_hash(campaign.adapter.module.__file__),
        production_environment=campaign.environment,profile=campaign.config.get('profile'),
        profile_fingerprint=signature(dict(profile=campaign.config.get('profile'),grid=campaign.grid,base=campaign.base)),
        search_space_fingerprint=signature(campaign.grid),date_protocol=campaign.state.get('date_protocol'),
        seed=seed,neighbor_seeds=[11,29,47],center_selection='HOF then finalists; prior-region coverage priority; valid sample/risk evidence, profit separate',
        neighbor_policy=dict(distance=p9.DISTANCE_POLICY,budget=neighbors,canonical=True,importance_and_exploration=True),
        rejected_policy=dict(count=count,stratification='cycle x natural stage x rank band; proportional allocation; effective dedup'),
        surprising_policy='eligible, positive profit, percentile >= .5 relative to naturally promoted next-stage reference; top five',
        center_score_policy='current compatible Final time-normalized objective; source robust score used only for predeclared selection',
        calibration_policy='region percentiles retain frozen Phase 9 campaign reference; audit references and natural-stage gates re-evaluated under current code',
        later_policy=choose_window(campaign),initial_centers=signature(promoted),rejected_sample=signature(sample),
        research_code=signature({str(p.relative_to(ROOT)):p9.file_hash(p) for p in
            [ROOT/'tools/history/research_phase9b1.pyw',ROOT/'tools/research/phase9b1_research/analysis.pyw']}))
    return dict(identity=identity,promoted=promoted,rejected=sample,sampling=sampling,
                potential_center_diagnosis=a.diagnostic(potential)),stage_sets,combined,targets,prior


def execute_strategy(directory,strategy,seed):
    import optimize
    path=ROOT/('outputs/ma/optimize/2026_10_01_no_monthly_v2' if strategy=='ma' else 'outputs/p6b_complete/pulse/baseline')
    campaign=p9.Campaign(path);source_before=p9.source_snapshot(path)
    started=time.perf_counter();plan,stages,combined,targets,prior=build_plan(campaign,strategy,seed)
    directory=directory/strategy;directory.mkdir(parents=True,exist_ok=True)
    identity=signature(plan['identity']);plan['experiment_identity']=identity
    freeze(directory/'experiment_manifest.json',dict(**plan['identity'],experiment_identity=identity,
        source_snapshot_sha256=signature(source_before)))
    plan_path=directory/'initial_plan.json.gz'
    if plan_path.exists():
        with gzip.open(plan_path,'rt',encoding='utf-8') as stream:
            if json.load(stream)!=plan:raise ValueError('Initial research selection changed')
    else:
        with gzip.open(plan_path,'wt',encoding='utf-8') as stream:json.dump(plan,stream,allow_nan=False,separators=(',',':'))
    store=PinnedStore(directory/'observations',dict(environment=campaign.environment,experiment_identity=identity))
    cache,cache_checks=observation_index(campaign)
    new=0;reused=0;existing=0;new_seconds=0
    def observe(params,window):
        nonlocal new,reused,existing,new_seconds
        stamp=store.key(params,window)
        if stamp in store.rows:
            existing+=1;return store.rows[stamp]
        key=signature(dict(params=params,window=window))
        if key in cache:
            row=copy.deepcopy(cache[key]);reused+=1
        else:
            row=campaign.evaluate(params,window);new+=1;new_seconds+=row['duration']
            if new%20==0:print(f'{strategy}: {new} new evaluations, {reused} reused',flush=True)
        row['experiment_identity']=identity;row['research_policy']=a.POLICY
        store.put(stamp,row)
        return row
    def audit(row):
        stage=row['audit_stage']
        if stage!='walk_forward':return observe(row['params'],campaign.config['ranges'][stage])
        folds=optimize._walk_forward_ranges(campaign.config['ranges'],campaign.features['walk_forward_folds'])
        records={}
        for i,window in enumerate(folds):
            result=copy.deepcopy(observe(row['params'],list(window)));result['candidate_id']=row['candidate_id']
            records[str(i)]=[result]
        result=optimize._aggregate_walk_forward_records(records,[row],campaign.features['walk_forward_stability_penalty'])
        if not result:
            rejected=next((r[0] for r in records.values() if a.hard_rejected(r[0])),None)
            return rejected or dict(result={},error='Incomplete walk-forward evidence')
        out=result[0];out['research_fold_evidence']=[classify_stage(r[0]) for r in records.values()]
        out['eligible']=out['objective_score'] is not None and not out.get('error')
        return out
    audit_references={}
    for cycle,stage in sorted({(r['cycle'],r['audit_stage']) for r in plan['rejected']}):
        reference=[]
        for natural in stages[cycle].get(stage,[]):
            request=dict(params=campaign.space.canonical(natural['params']),candidate_id=natural['candidate_id'],audit_stage=stage)
            result=copy.deepcopy(audit(request));result['candidate_id']=natural['candidate_id'];reference.append(result)
        audit_references[(cycle,stage)]=reference
    audits=[]
    for row in plan['rejected']:
        if row['natural_stage']=='walk_forward':
            natural=audit(dict(row,audit_stage='walk_forward'))
        else:natural=observe(row['params'],campaign.config['ranges'][row['natural_stage']])
        observation=audit(row);reference=audit_references[(row['cycle'],row['audit_stage'])]
        ranks=empirical_percentiles(reference,{signature(row['params']):{row['audit_stage']:observation}},row['audit_stage'])
        audits.append(dict(**row,audit_result=observation,audit_percentile=ranks.get(signature(row['params'])),
            audit_eligibility=bool(observation.get('eligible')),natural_current_status=a.status(natural),experiment_identity=identity))
    surprising=[r for r in audits if r['natural_current_status']['valid'] and r['audit_eligibility'] and (r['audit_percentile'] or 0)>=.5
                and (_finite_number(r['audit_result']['result'].get('total_profit_percent')) or 0)>0]
    surprising.sort(key=lambda r:(-r['audit_percentile'],r['candidate_id']))
    region_centers=plan['promoted']+[dict(r,center_score=None,source_stage='rejected_audit') for r in surprising[:5]]
    regions=[];region_plans=[]
    for index,center in enumerate(region_centers):
        params=center['params'];cycle=center['cycle'];neighbor_seed=[11,29,47][index%3]
        importance=optimize._learn_parameter_importance(stages[cycle]['discovery'],tuple(campaign.grid))
        neighbors=campaign.space.neighbors(params,20,neighbor_seed,importance)
        region_plans.append(dict(candidate_id=center['candidate_id'],cycle=cycle,params=params,neighbors=neighbors,seed=neighbor_seed,
            source_stage=center['source_stage'],experiment_identity=identity))
    freeze_gzip(directory/'region_plan.json.gz',region_plans)
    # Region selection/neighbor plans are frozen before their outcomes and OOS.
    for center,region_plan in zip(region_centers,region_plans):
        evaluations={};neighbors=region_plan['neighbors'];cycle=center['cycle']
        for params in [center['params']]+[n['params'] for n in neighbors]:
            evaluations[signature(params)]={s:observe(params,campaign.config['ranges'][s]) for s in ('validation','final')}
        percentile={s:empirical_percentiles(stages[cycle][s],evaluations,s) for s in ('validation','final')}
        summary=region_summary(center['params'],neighbors,evaluations,percentile)
        validity=a.viable(evaluations[signature(center['params'])]['validation'],evaluations[signature(center['params'])]['final'])
        original=next((r['interpretation'] for r in prior['pooled_regions'] if r['candidate_id']==center['candidate_id']),None)
        current_center=evaluations[signature(center['params'])]['final']
        summary.update(candidate_id=center['candidate_id'],cycle=cycle,params=center['params'],
            center_score=_finite_number(current_center.get('time_normalized_score')),
            source_center_score=center.get('center_score'),
            center_percentile=summary['center']['score'],source_stage=center['source_stage'],viability=validity,
            original_phase9_tag=original,seed=region_plan['seed'],experiment_identity=identity,
            current_learning=targets.get(center['candidate_id'],{}).get('current'),
            observed_only_learning=targets.get(center['candidate_id'],{}).get('observed_only'))
        regions.append(summary)
    # Predeclared quartiles from earlier evidence. Constant zero robustness is
    # never labelled a high/robust region just because its quantile is zero.
    scores=sorted(r['center_score'] for r in regions if r['center_score'] is not None)
    robustness=sorted(r['region_robustness_score'] for r in regions if r['region_robustness_score'] is not None)
    boundaries=dict(center_q75=scores[min(len(scores)-1,math.floor(.75*len(scores)))],
        region_q75=robustness[min(len(robustness)-1,math.floor(.75*len(robustness)))])
    pairing=[]
    for r in regions:
        if not r['viability']['viable']:continue
        high_center=r['center_score'] is not None and r['center_score']>=boundaries['center_q75']
        high_region=r['region_robustness_score']>0 and r['region_robustness_score']>=boundaries['region_q75']
        group='rejected_audit_good' if r['source_stage']=='rejected_audit' else (
            'high_center_high_region' if high_center and high_region else 'high_center_low_region' if high_center else
            'moderate_center_high_region' if high_region else 'moderate_center_low_region')
        pairing.append(dict(candidate_id=r['candidate_id'],params=r['params'],cycle=r['cycle'],seed=r['seed'],
            group=group,center_score=r['center_score'],center_percentile=r['center_percentile'],
            **{k:r[k] for k in ('region_robustness_score','region_pass_rate','region_median_percentile','region_fragility_score',
                              'current_learning','observed_only_learning')},region_type=r['interpretation'],
            learning_code_compatible=False,
            original_phase9_tag=r['original_phase9_tag'] or 'UNMEASURED',experiment_identity=identity))
    frozen=dict(evidence_windows=plan['identity']['later_policy']['evidence_windows'],
        data_bounds=plan['identity']['later_policy']['data_bounds'],pair_selection=signature(pairing),boundaries=boundaries)
    later_window=plan['identity']['later_policy']['window']
    for row in pairing:
        row['pair_identity']=a.pair_identity(row['params'],campaign.environment,frozen,later_window)
    freeze_gzip(directory/'pair_plan.json.gz',dict(selection=frozen,candidates=pairing,window=later_window))
    for row in pairing:
        observation=observe(row['params'],later_window);metrics=observation['result'];category=classify_stage(observation)
        from optimizer_policy import sample_evidence
        from optimizer_temporal import TemporalPolicy,sample_policy
        temporal=TemporalPolicy(**campaign.state['temporal_policy'])
        sample=sample_evidence(metrics,sample_policy(temporal),row['params'],*later_window)
        profit=_finite_number(metrics.get('total_profit_percent'));drawdown=_finite_number(metrics.get('maximum_drawdown'))
        economic='EXECUTION_FAILED' if observation.get('error') else 'CENSORED' if category=='CENSORED' else (
            'UNKNOWN' if profit is None else 'POSITIVE' if profit>0 else 'NEGATIVE' if profit<0 else 'NEUTRAL')
        row.update(later_total_profit_percent=profit,later_max_drawdown=drawdown,
            later_closed_trades=_finite_number(metrics.get('closed_trades')),later_sample_status=sample['sample_status'],
            later_sample_evidence=sample,later_economic_status=economic,
            later_risk_status='UNKNOWN' if drawdown is None else 'FAILED' if abs(drawdown)>temporal.max_drawdown
                or (metrics.get('liquidations') or 0)>temporal.max_liquidations else 'PASSED',
            later_window=later_window,window_kind=plan['identity']['later_policy']['kind'])
    a.later_ranks(pairing)
    source_after=p9.source_snapshot(path)
    if source_before!=source_after:raise RuntimeError('Production source changed during isolated research')
    rejected_regions=[r for r in regions if r['source_stage']=='rejected_audit']
    stratum_metrics=[];estimate=lower=upper=0
    for stratum in plan['sampling']['strata']:
        group=[r for r in audits if r['stratum']==stratum['stratum']]
        valid=[r for r in group if r['natural_current_status']['valid'] and not r['audit_result'].get('error') and r['audit_result'].get('result')]
        passed=sum(r['audit_eligibility'] for r in valid);ci=wilson(passed,len(valid))
        stratum_metrics.append(dict(**stratum,observed=len(valid),passed=passed,pass_rate=passed/len(valid) if valid else None,ci95=ci))
        if valid:
            estimate+=stratum['population']*passed/len(valid)
            lower+=stratum['population']*ci[0];upper+=stratum['population']*ci[1]
    natural_passes=sum(r.get('eligible',False) for reference in audit_references.values() for r in reference)
    stable=sum(r['interpretation']=='BROAD_REGION' for r in rejected_regions)
    metrics=dict(rejected_center_audit_count=len(audits),rejected_center_next_stage_pass_count=sum(r['audit_eligibility'] for r in audits),
        rejected_region_count=len(rejected_regions),rejected_region_viable_count=sum(r['viability']['viable'] for r in rejected_regions),
        rejected_region_stable_count=stable,estimated_candidate_false_negative_rate=estimate/(natural_passes+estimate) if natural_passes+estimate else None,
        candidate_false_negative_interval=[lower/(natural_passes+lower),upper/(natural_passes+upper)] if natural_passes else None,
        candidate_denominator=dict(natural_promoted_passes=natural_passes,estimated_missed_eligibility_passes=estimate),
        ordinary_sample_invalid_under_current_code=sum(not r['natural_current_status']['valid'] for r in audits),
        estimated_region_false_negative_rate=None,top_region_miss_rate=None,
        region_sample_bound=wilson(stable,len(rejected_regions)),
        note='Candidate estimate is stage eligibility, not economic/region recall. Region selection is outcome-dependent top five; no population region-FN estimate is identified.')
    broad_failure=Counter()
    for r in regions:
        for name,failed in [('center_not_profit_viable',not r['center']['passed']),('neighbor_pass_rate',r['region_pass_rate'] is None or r['region_pass_rate']<.8),
            ('median_collapse',r['region_median_percentile'] is None or r['center']['score'] is None or r['region_median_percentile']<r['center']['score']-.1),
            ('fragility',r['region_fragility_score'] is None or r['region_fragility_score']>.2),('sample_insufficiency',r['region_sample_sufficiency_rate']<.8),
            ('drawdown_deterioration',r['region_worst_drawdown'] is not None and r['center']['drawdown'] is not None and r['region_worst_drawdown']>r['center']['drawdown'])]:
            broad_failure[name]+=int(failed)
    report=dict(experiment_identity=identity,strategy=strategy,plan_identity=plan['identity'],metrics=metrics,
        selected_promoted_centers=len(plan['promoted']),viable_region_centers=sum(r['viability']['viable'] for r in regions),
        positive_both_window_centers=sum(r['viability']['combined_profit_pass'] for r in regions),
        paired_candidates=len(pairing),sufficient_rank_pairs=sum(r['later_percentile'] is not None for r in pairing),
        truly_later_pairs=len(pairing) if plan['identity']['later_policy']['kind']=='TRULY_LATER' else 0,
        correlations=a.paired_correlations(pairing),region_types=dict(Counter(r['interpretation'] for r in regions)),
        groups=a.distributions(pairing,'group'),region_type_performance=a.distributions(pairing,'region_type'),
        original_phase9_peak_hypothesis=a.distributions(pairing,'original_phase9_tag'),
        center_diagnosis=a.diagnostic([dict(viability=r['viability']) for r in regions]),broad_failure_components=dict(broad_failure),
        strata=stratum_metrics,sampling=plan['sampling'],cache_checks=cache_checks,final_overlap=p9.overlap_report(campaign),
        cost=dict(new_evaluations=new,reused_prior_evaluations=reused,reused_checkpoint_requests=existing,
                  stored_evaluations=len(store.rows),new_worker_service_seconds=new_seconds,
                  retained_worker_service_seconds=sum(r['duration'] for r in store.rows.values()),wall_seconds=time.perf_counter()-started,
                  evaluations_per_paired_candidate=len(store.rows)/len(pairing) if pairing else None),
        production_source_unchanged=True,phase9c_decision='INSUFFICIENT',
        learning_target_pair_limit='Legacy campaign learning labels have a different saved production code hash; no compatible learning-to-later correlation is claimed.',
        limitation='Non-overlapping historical audit is not truly later OOS; one shared regime, selected centers and outcome-selected rejected regions limit generalization. Frozen legacy region-percentile calibration is retained explicitly, not silently migrated.')
    for name,rows in [('rejected_audits',audits),('regions',regions),('paired_observations',pairing)]:
        target=directory/f'{name}.json.gz'
        if target.exists():
            with gzip.open(target,'rt',encoding='utf-8') as stream:
                if json.load(stream)!=rows:raise ValueError(f'Completed research analysis changed: {target}')
        else:
            with gzip.open(target,'wt',encoding='utf-8') as stream:json.dump(rows,stream,allow_nan=False,separators=(',',':'))
    summary_path=directory/'summary.json'
    if summary_path.exists():
        old=read(summary_path)
        if {k:v for k,v in old.items() if k!='cost'}!={k:v for k,v in report.items() if k!='cost'}:
            raise ValueError('Completed summary changed')
        save(directory/'resume_verification.json',dict(new_evaluations=new,analytical_summary_exact=True,source_unchanged=True,
             current_cost=report['cost'],experiment_identity=identity))
    else:save(summary_path,report)
    print(json.dumps(dict(strategy=strategy,metrics=metrics,paired_candidates=len(pairing),cost=report['cost']),indent=2),flush=True)
    return report


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def baseline(directory):
    old=ROOT/'outputs/phase9_preexisting_failures_reverified.log'
    new=ROOT/'outputs/phase9b1_baseline_failures.log'
    def signatures(path):
        lines=path.read_text(encoding='utf-8',errors='replace').splitlines()
        return [line for line in lines if line.startswith(('ERROR: ','FAIL: ','KeyError:','AssertionError:'))]
    expected=signatures(old);actual=signatures(new)
    if actual!=expected or new.read_text(encoding='utf-8').splitlines()[0]!='research_modules_loaded []':
        raise ValueError('Known baseline failure signature changed; investigate before evaluations')
    record=dict(signature=signature(actual),exact_signature=actual,production_only_reproduced=True,
        pre_9a_execution_archive_verified=False,pre_9b1_match=True,
        note='Pre-9B.1 failures reproduced with no research modules. Phase 9 changed no production files; no timestamped pre-9A execution is claimed.',
        failures=[dict(test='tests.test_runtime_settings.RuntimeTests.test_focused_grid_loads_user_editable_values',
            file='tests/test_runtime_settings.py:112',error="KeyError: long_entry_score_threshold",
            cause='Edited mother focused JSON contains a side key absent from separately authoritative side profiles.',
            production_relevance='Profile authority expectation; not caused by research. Do not synthesize side JSON from mother JSON.',
            expected='Each explicit profile remains authoritative; test should compare against the actual side-profile source.'),
            dict(test='tests.test_runtime_hotpaths.RuntimeHotPathTests.test_native_ma_pulse_checkpoint_resume_and_promotion_exact',
            file='tests/test_runtime_hotpaths.py:85',error='semantic baseline/resume result inequality',
            cause='Numeric infinity becomes string inf in stored result JSON (profit_factor/payoff fields).',
            production_relevance='Actual numeric-type round-trip defect, independently reproduced; no Phase 9 causality.',
            expected='Resume preserves semantic numeric result types including non-finite values.')])
    path=directory/'known_baseline.json'
    if path.exists() and read(path)!=record:
        raise ValueError('Frozen baseline changed')
    if not path.exists(): save(path,record)
    return record


def inventory(directory,seed=20261003):
    baseline(directory)
    sources=[];centers=[]
    seen_sources=set()
    paths=sorted(ROOT.joinpath('outputs').rglob('auto_state.json'))
    paths=[p for p in paths if not any(x in p.parts for x in ('snapshot','phase9b1'))]
    for path in paths:
        state=read(path)
        if 'pulse' not in str(state.get('config',{}).get('strategy')) or state.get('cycles_completed',0)<1:
            continue
        # Exact replicated cycle sources must not masquerade as new evidence.
        stamps=[p9.file_hash(p) for p in sorted((path.parent/'cycles').glob('cycle_*/final_results.csv*'))]
        source_key=signature(dict(config=state['config'],results=stamps))
        if source_key in seen_sources: continue
        seen_sources.add(source_key)
        campaign=p9.Campaign(path.parent)
        source=dict(path=str(path.parent.relative_to(ROOT)),cycles=len(campaign.cycles()),source_key=source_key,
                    config=campaign.config,environment=campaign.environment)
        sources.append(source)
        hof=read(path.parent/'hall_of_fame.json') if (path.parent/'hall_of_fame.json').exists() else []
        hof_ids={r['candidate_id'] for r in hof}
        for cycle in campaign.cycles():
            stages,plans=campaign.stage_records(cycle)
            maps={s:{r['candidate_id']:r for r in rows} for s,rows in stages.items()}
            candidates={r['candidate_id']:r for s in ('final','validation') for r in stages.get(s,[])}
            for cid,row in candidates.items():
                validation=maps.get('validation',{}).get(cid);final=maps.get('final',{}).get(cid)
                params=campaign.space.canonical(row['params'])
                evidence=a.viable(validation,final)
                centers.append(dict(candidate_id=cid,source=source['path'],cycle=cycle.name,
                    source_stage='hof' if cid in hof_ids else 'finalist' if final else 'validation',
                    params=params,viability=evidence,
                    validation_score=_finite_number((validation or {}).get('objective_score')),
                    final_score=_finite_number((final or {}).get('objective_score'))))
        print(f"inventory {source['path']}: {len(centers)} potential center records",flush=True)
    inventory_identity=dict(policy=a.POLICY,seed=seed,center_selection='HOF then existing finalists/Validation/Final; no generated candidates',
        sources=signature(sources),observations=signature(centers),
        code=signature({str(p.relative_to(ROOT)):p9.file_hash(p) for p in
            [ROOT/'tools/history/research_phase9b1.pyw',ROOT/'tools/research/phase9b1_research/analysis.pyw']}))
    stamp=signature(inventory_identity)
    for row in centers:row['experiment_identity']=stamp
    report=dict(experiment_identity=stamp,inventory_identity=inventory_identity,sources=sources,potential_centers=len(centers),
        viable_records=sum(r['viability']['viable'] for r in centers),
        combined_profit_records=sum(r['viability']['combined_profit_pass'] for r in centers),
        viable_unique_effective=len({signature(r['params']) for r in centers if r['viability']['viable']}),
        diagnosis=a.diagnostic(centers),production_changed=False)
    with gzip.open(directory/'pulse_center_inventory.json.gz','wt',encoding='utf-8') as stream:
        json.dump(centers,stream,allow_nan=False,separators=(',',':'))
    save(directory/'inventory.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='sources'},indent=2))
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['inventory','run'])
    parser.add_argument('--output-dir',type=Path,default=ROOT/'outputs/phase9b1')
    parser.add_argument('--strategy',choices=['ma','pulse','both'],default='both')
    parser.add_argument('--seed',type=int,default=20261003)
    args=parser.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    if args.mode=='inventory':inventory(args.output_dir,args.seed)
    else:
        baseline(args.output_dir)
        for strategy in (['ma','pulse'] if args.strategy=='both' else [args.strategy]):
            execute_strategy(args.output_dir,strategy,args.seed)


if __name__=='__main__':main()
