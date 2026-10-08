"""Read-only campaign evidence replay and separately stored region research.

python tools/history/research_phase9.pyw audit CAMPAIGN --output-dir OUTPUT
python tools/history/research_phase9.pyw regions CAMPAIGN --output-dir OUTPUT

All new evaluations are research-only. Output must be outside source campaigns.
The source campaign and current code/data are independently fingerprinted.
"""
import argparse
from collections import Counter
import contextlib
import copy
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import runpy
runpy.run_path(str(Path(__file__).resolve().parents[2]/'tools/research/phase9_research/bootstrap.pyw'))
from optimizer_experiments import save, signature
from optimizer_learning import _finite_number, _score_percentiles, _surrogate_target, _learn_parameter_importance
from phase9_research.evidence import (target_comparison,evidence_summary,rejected_sample,
    rejected_audit_metrics,paired_correlation,classify_stage,OBSERVED)
from phase9_research.regions import (ParameterSpace,ResearchStore,region_summary,empirical_percentiles,
                               region_fingerprint,hof_diversity,DISTANCE_POLICY,METRIC_POLICY)


def file_hash(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()


def source_snapshot(campaign):
    # Pin source files needed by this research, including compressed cycles,
    # HOF, best params and the cache; exclude mutable logs/locks and live writes.
    paths=[p for p in Path(campaign).rglob('*') if p.is_file() and
           (p.suffix in ('.json','.gz','.csv')) and
           ('cycles' in p.parts or p.parent==Path(campaign))]
    return {str(p.relative_to(campaign)):file_hash(p) for p in sorted(paths)}


class Campaign:
    def __init__(self,path):
        import optimize
        from evaluation_termination import set_policy
        self.path=Path(path).resolve()
        self.state=json.loads((self.path/'auto_state.json').read_text(encoding='utf-8'))
        self.config=self.state['config']; self.features=self.state.get('optimizer_features',{})
        self.base=self.config.get('base_tune',{})
        self.adapter=optimize._adapter_from_spec(self.config['strategy'])
        self.grid=self.config['parameter_grid']
        self.space=ParameterSpace(self.grid,self.adapter,self.base)
        os.environ['BTE_DATA_FILE']=self.config.get('data_file') or str(self.adapter.data_file)
        os.environ['BTE_TIMEFRAME']=self.config.get('timeframe') or 'auto'
        optimize._activate_strategy_market_data(SimpleNamespace(data_file=os.environ['BTE_DATA_FILE'],
                                                               strategy=self.adapter.identifier),self.adapter)
        set_policy(self.config.get('max_drawdown_termination_limit'))
        self.warmup=self.adapter.maximum_optimizer_warmup(self.grid,self.base)
        self.policy=optimize._duration_sample_policy(self.state)
        data=Path(os.environ['BTE_DATA_FILE'])
        self.environment=dict(strategy=self.adapter.identifier,config=self.config,features=self.features,
            data_sha256=file_hash(data),code_sha256=signature({str(p.name):file_hash(p) for p in Path(__file__).resolve().parents[2].glob('*.py')}),
            research_code_sha256=signature({p.name:file_hash(p) for p in
                [*sorted(Path(__file__).resolve().parents[2].joinpath('tools/research/phase9_research').glob('*.pyw')),Path(__file__)]}),
            distance_policy=DISTANCE_POLICY,metric_policy=METRIC_POLICY,indicator_warmup=self.warmup,
            scope='selection windows; no holdout learning')

    def cycles(self):
        return [p for p in sorted((self.path/'cycles').glob('cycle_*'))
                if int(p.name.split('_')[-1])<=self.state.get('cycles_completed',0)]

    def stage_records(self,cycle):
        import optimize
        stages,plans={},{}
        discovery_plan=optimize._read_candidate_plan(cycle/'discovery_candidates.json')
        for stage in ('discovery','validation','stress','walk_forward','final'):
            path=cycle/f'{stage}_candidates.json'
            result_path=optimize._resolve_csv_path(cycle/f'{stage}_results.csv')
            if not path.exists() and not result_path.exists() and not (stage=='walk_forward' and (cycle/'walk_forward_summary.json').exists()):
                continue
            candidates=optimize._read_candidate_plan(path) if path.exists() else discovery_plan
            if stage=='walk_forward':
                summary=optimize._load_json(cycle/'walk_forward_summary.json',{})
                stages[stage]=summary.get('records',[])
                folds=[]
                for fold in summary.get('folds',[]):
                    name=f"walk_forward_fold_{fold['fold']:02d}"
                    records=optimize._read_auto_stage_records(cycle/f'{name}_results.csv',discovery_plan)
                    optimize._gate_auto_records(records,self.state,self.base,fold['start'],fold['end'])
                    self.sample_annotate(records,[fold['start'],fold['end']])
                    folds.append({r['candidate_id']:r for r in records})
                for record in stages[stage]:
                    record['research_fold_evidence']=[classify_stage(fold.get(record['candidate_id'])) for fold in folds]
            else:
                stages[stage]=optimize._read_auto_stage_records(cycle/f'{stage}_results.csv',candidates)
            # Storage Phase 1 retires completed downstream plans. Completed
            # result membership then recovers promotion, including error rows.
            # Incomplete stages must keep a plan; never infer their missing rows.
            plans[stage]={r['candidate_id'] for r in candidates} if path.exists() else {r['candidate_id'] for r in stages[stage]}
            if stage=='walk_forward' and folds:
                plans[stage]=set(folds[0])
                existing={r['candidate_id'] for r in stages[stage]}
                from evaluation_termination import hard_rejected
                for cid in sorted(plans[stage]-existing):
                    rejected=next((fold.get(cid) for fold in folds if hard_rejected(fold.get(cid))),None)
                    if rejected:
                        stages[stage].append(copy.deepcopy(rejected))
            if stages[stage]:
                optimize._gate_auto_records(stages[stage],self.state,self.base)
                self.sample_annotate(stages[stage],self.config['ranges'].get(stage))
        return stages,plans

    def sample_annotate(self,rows,window):
        import optimize
        from optimizer_policy import sample_evidence
        for row in rows:
            bounds=window or (row.get('range_start'),row.get('range_end'))
            if self.policy:
                row['sample_evidence']=sample_evidence(row.get('result') or {},self.policy,
                    self.space.canonical(row['params']),
                    optimize._format_range_bound(bounds[0]) if bounds[0] is not None else None,
                    optimize._format_range_bound(bounds[1]) if bounds[1] is not None else None)
            else:
                row['required_trades']=self.minimum(window) if window else self.config.get('minimum_trades',0)
            row['eligible']=bool(_finite_number(row.get('objective_score')) is not None and not row.get('error'))

    def minimum(self,window):
        import optimize
        candles=optimize._range_candle_count(*window)
        minimum=self.config.get('minimum_trades',0)
        if self.features.get('minimum_trades_policy')=='duration':
            minimum=optimize.duration_trade_requirement(minimum,candles,optimize._range_candle_count(*self.config['ranges']['discovery']))
        return max(minimum,optimize.daily_trade_requirement(self.state,candles))

    def evaluate(self,params,window):
        import optimize
        from evaluation_termination import hard_rejected
        _,_,result,seconds,error=optimize._evaluate_candidate(0,params,self.base,*window,
            use_indicator_warmup=self.config.get('indicator_warmup',True),strategy_spec=self.adapter.identifier,
            research=True,indicator_warmup_candles=self.warmup)
        score=optimize._objective_score(result,self.minimum(window),self.config.get('maximum_allowed_drawdown'))
        candles=optimize._range_candle_count(*window)
        row=dict(params=params,result=result or {},objective_score=_finite_number(score),error=error,
                 duration=seconds,range_start=window[0],range_end=window[1],range_candles=candles,
                 time_normalized_score=optimize._time_normalized_score(score,candles),hard_rejected=hard_rejected(result))
        optimize._gate_auto_records([row],self.state,self.base,*window)
        self.sample_annotate([row],window)
        # Only the analytical columns required downstream are persisted.
        metrics=('total_profit_percent','maximum_drawdown','closed_trades','long_trades','short_trades',
                 'long_profit','short_profit','liquidations','backtest_days','evaluation_status',
                 'evaluation_censored','termination_reason')
        row['result']={k:row['result'][k] for k in metrics if k in row['result']}
        for key in ('objective_score','time_normalized_score'):
            row[key]=_finite_number(row[key])
        return row


def overlap_report(campaign):
    import optimize
    ranges=campaign.config['ranges']
    final=[optimize._bound_index(v) for v in ranges['final']]
    intervals={s:[[optimize._bound_index(v) for v in bounds]] for s,bounds in ranges.items() if s!='final'}
    intervals['walk_forward']=[list(b) for b in optimize._walk_forward_ranges(ranges,campaign.features.get('walk_forward_folds',0))]
    result={}
    candles_day=optimize._ACTIVE_CANDLES_PER_YEAR/365.25
    for stage,windows in intervals.items():
        overlap=sum(max(0,min(final[1],w[1])-max(final[0],w[0])) for w in windows)
        count=sum(w[1]-w[0] for w in windows)
        result[stage]=dict(overlap_candles=overlap,overlap_days=overlap/candles_day,
            final_overlap_ratio=overlap/(final[1]-final[0]),other_overlap_ratio=overlap/count if count else None,
            intervals=windows)
    return result


def temporal_rows(campaign):
    output={}
    for path in (campaign.path/'temporal_audit').rglob('report.json'):
        payload=json.loads(path.read_text(encoding='utf-8'))
        if isinstance(payload,dict):
            for candidate in payload.get('candidates',[]):
                evidence=(payload.get('candidate_evidence') or {}).get(candidate.get('evidence_id'))
                params=candidate.get('effective_params')
                if params and evidence and evidence.get('environment')==payload.get('environment'):
                    output[signature(campaign.space.canonical(params))]=evidence
    return output


_RESEARCH_WORKER=None


def initialize_worker(campaign_path):
    global _RESEARCH_WORKER
    with contextlib.redirect_stdout(io.StringIO()):
        _RESEARCH_WORKER=Campaign(campaign_path)


def evaluate_worker(task):
    params,window=task
    return _RESEARCH_WORKER.evaluate(params,window)


def ranking_variants(stages,campaign):
    import optimize
    current=optimize._combine_auto_stage_records(copy.deepcopy(stages),average_ties=campaign.features.get('direction_focus',False))
    # Removing Final must preserve the exact finalist cohort. Production
    # combination may enumerate more candidates when its latest stage changes.
    without=optimize._combine_auto_stage_records({s:copy.deepcopy(r) for s,r in stages.items() if s!='final'},
                                               average_ties=campaign.features.get('direction_focus',False))
    nofinal={r['candidate_id']:r['robust_score'] for r in without}
    percentiles={s:_score_percentiles(records) for s,records in stages.items()}
    overlap=overlap_report(campaign)
    from optimizer_defaults import AUTO_STAGE_WEIGHTS
    output=[]
    for row in current:
        terms=[]
        for s,weight in AUTO_STAGE_WEIGHTS.items():
            p=percentiles.get(s,{}).get(row['candidate_id'])
            # Research discount reflects duplicate window exposure; no change
            # to financial formulas or production robust-score policy.
            adjusted=weight if s=='final' else weight*(1-(overlap.get(s,{}).get('other_overlap_ratio') or 0)/2)
            if p is not None:
                terms.append((adjusted,p))
        output.append(dict(candidate_id=row['candidate_id'],current=row['robust_score'],
            excluding_final=_finite_number(nofinal.get(row['candidate_id'])),
            overlap_adjusted=sum(w*p for w,p in terms)/sum(w for w,_ in terms) if terms else None,
            overlap_policy='retain Final; discount half of earlier duplicate exposure, exploratory only'))
    return output


def audit_campaign(campaign,directory,seeds,replay_cycles=3,inventory_cycles=None):
    import optimize
    directory=Path(directory)
    all_rows,cycles,training=[],[],[]
    for cycle in campaign.cycles()[:inventory_cycles]:
        stages,plans=campaign.stage_records(cycle)
        rows=target_comparison(stages,plans,completed=stages,profit_overlay=campaign.features.get('learning_target')=='profit-evidence')
        summary=evidence_summary(rows); summary['cycle']=cycle.name
        summary['cache_rows']=0;summary['cache_affected_rows']=0
        all_rows.extend(dict(row,cycle=cycle.name) for row in rows)
        replay=[]
        # Chronological, equal candidate pool/seed/count/config replay. Its
        # oracle contains survivors only: recall is explicitly conditional.
        pool=[r['params'] for r in stages.get('discovery',[])]
        count=min(campaign.config['final_top'],len(pool))
        if training and pool and len(cycles)<replay_cycles:
            oracle={signature(r['params']) for r in stages.get('final',[]) if r.get('eligible')}
            validation={signature(r['params']) for r in stages.get('validation',[]) if r.get('eligible')}
            final_scores={signature(r['params']):r['objective_score'] for r in stages.get('final',[]) if r.get('eligible')}
            for seed in seeds:
                for mode in ('current','observed_only','promotion_aware_quality'):
                    history=[]
                    for r in training:
                        label=r['current'] if mode=='current' else r['observed_only']
                        if label is not None:
                            history.append(dict(candidate_id=r['candidate_id'],params=r['params'],learning_score=label))
                    started=time.perf_counter()
                    features={**campaign.features,'surrogate_min_samples':campaign.features.get('surrogate_min_samples',64),
                              'surrogate_trees':campaign.features.get('surrogate_trees',64)}
                    with contextlib.redirect_stdout(io.StringIO()):
                        chosen,metadata=optimize._select_surrogate_candidates(pool,history,count,tuple(campaign.grid),campaign.grid,features,seed)
                    selected={signature(p) for p in chosen}
                    diversity=len({optimize._diversity_fingerprint(p,tuple(campaign.grid),campaign.grid) for p in chosen})
                    replay.append(dict(seed=seed,mode=mode,candidate_pool=len(pool),selection_budget=count,
                        surrogate_enabled=metadata.get('enabled',False),finalist_recall=len(selected&oracle)/len(oracle) if oracle else None,
                        validation_recall=len(selected&validation)/len(validation) if validation else None,
                        finalist_recall_denominator=len(oracle),validation_recall_denominator=len(validation),
                        temporal_recall=None,robust_region_recall=None,top_region_recall=None,
                        promotion_precision=len(selected&oracle)/len(selected) if selected else None,
                        candidate_diversity=diversity,parameter_space_coverage=diversity/len(chosen) if chosen else None,
                        surrogate_rank_correlation=metadata.get('validation_diagnostics',{}).get('single_stage',{}).get('rank_correlation'),
                        surrogate_correlation_scope='held-back training labels, not downstream predictiveness',
                        selected_downstream_correlation=paired_correlation([
                            dict(predicted=p['predicted_mean'],final=final_scores.get(signature(pool[p['pool_index']])))
                            for p in metadata.get('selection_provenance',[])],'predicted','final'),
                        worker_evaluations=0,worker_service_seconds=0,wall_seconds=time.perf_counter()-started,
                        selected_ids=[stages['discovery'][i]['candidate_id'] for i,p in enumerate(pool) if signature(p) in selected]))
        summary['matched_replay']=replay
        summary['ranking_variants']=ranking_variants(stages,campaign)
        stage_maps={s:{r['candidate_id']:r for r in records} for s,records in stages.items()}
        transitions=[]
        for row in stages.get('discovery',[]):
            transitions.append({s:_finite_number(mapping.get(row['candidate_id'],{}).get('time_normalized_score'))
                                for s,mapping in stage_maps.items()})
        summary['stage_rank_correlations']={f'{a}_to_{b}':paired_correlation(transitions,a,b)
            for a,b in (('discovery','validation'),('validation','final'))}
        cycles.append(summary);training.extend(rows)
    cache_path=campaign.path/'surrogate_history_cache.json.gz'
    cache=None
    if cache_path.exists():
        with gzip.open(cache_path,'rt',encoding='utf-8') as stream:
            cache=json.load(stream)
    row_map={r['candidate_id']:r for r in all_rows}
    cached=[r for r in (cache or {}).get('rows',[]) if r[0] in row_map]
    affected=sum(any(v['percentile'] is None for s,v in row_map[r[0]]['evidence'].items() if s!='discovery') for r in cached)
    report=dict(source=str(campaign.path),environment=campaign.environment,summary=evidence_summary(all_rows),cycles=cycles,
        persisted_cache=dict(total_rows=len((cache or {}).get('rows',[])),matched_completed_rows=len(cached),affected_rows=affected,
                             affected_rate=affected/len(cached) if cached else None,
                             learning_sources=dict(Counter(r[2] for r in (cache or {}).get('rows',[]) if len(r)>2))),
        final_overlap=overlap_report(campaign),production_changed=False,
        limitations='Matched chronological ranking replay over actually evaluated Discovery pools; not a closed-loop proposal experiment. Recall is conditional on observed survivors. Promotion-aware quality arm intentionally equals B; survival labels are separately reported, no C blend inferred.',
        acceptance_contract=dict(finalist_recall_min=.95,robust_region_recall_min=.95,top_robust_region_miss_max=.05,
            compute_per_robust_finalist_ratio_max=.85,each_cycle_must_pass=True))
    # Analytical per-candidate rank tables belong in gzip; the JSON summary
    # holds counts and file references rather than duplicating configurations.
    directory.mkdir(parents=True,exist_ok=True)
    ranks={c['cycle']:c.pop('ranking_variants') for c in cycles}
    with gzip.open(directory/'ranking_variants.json.gz','wt',encoding='utf-8') as stream:
        json.dump(ranks,stream,allow_nan=False,separators=(',',':'))
    report['ranking_variants_file']='ranking_variants.json.gz'
    save(directory/'evidence_measurements.json',report)
    directory.mkdir(parents=True,exist_ok=True)
    with gzip.open(directory/'evidence_targets.json.gz','wt',encoding='utf-8') as stream:
        json.dump([{k:v for k,v in r.items() if k!='params'} for r in all_rows],stream,allow_nan=False,separators=(',',':'))
    return report


def region_campaign(campaign,directory,seeds,top,neighbors,audit_count,cycle_limit,workers=1,reuse_directory=None,audit_stage='validation'):
    import optimize
    directory=Path(directory)
    cycles=campaign.cycles()[:cycle_limit]
    plans=[]; sources={}; references={}; audits=[]
    temporal=temporal_rows(campaign)
    for cycle in cycles:
        stages,stage_plans=campaign.stage_records(cycle)
        sources[cycle.name]=stages
        finalists=optimize._combine_auto_stage_records(stages,average_ties=campaign.features.get('direction_focus',False))
        finalists=[r for r in finalists if _finite_number(r.get('robust_score')) is not None][:top]
        importance=_learn_parameter_importance(stages.get('discovery',[]),tuple(campaign.grid))
        references[cycle.name]={s:stages.get(s,[]) for s in ('validation','final')}
        for seed in seeds:
            for center in finalists:
                params=campaign.space.canonical(center['params'])
                local=campaign.space.neighbors(params,neighbors,seed,importance)
                stamp=region_fingerprint(campaign.adapter.identifier,signature(campaign.grid),params,campaign.environment)
                plans.append(dict(cycle=cycle.name,seed=seed,candidate_id=center['candidate_id'],center=params,
                    center_robust_score=center['robust_score'],region_id=stamp,neighbors=local,
                    temporal_evidence=temporal.get(signature(params))))
            source_stage=('discovery' if audit_stage=='validation' else 'validation' if audit_stage=='stress' else
                          'walk_forward' if stages.get('walk_forward') else 'stress')
            promoted=stage_plans.get(audit_stage,set())
            pool=stages.get(source_stage,[])
            sample=rejected_sample(pool,promoted,audit_count,seed)
            audits.append(dict(cycle=cycle.name,seed=seed,source_stage=source_stage,target_stage=audit_stage,
                population=len(pool)-len(promoted),
                candidates=[dict(candidate_id=r['candidate_id'],params=campaign.space.canonical(r['params'])) for r in sample]))
    manifest=dict(version=1,environment=campaign.environment,source=source_snapshot(campaign.path),
        seeds=list(seeds),top=top,neighbors=neighbors,audit_count=audit_count,cycle_limit=cycle_limit,
        plans_sha256=signature(plans),audit_sha256=signature(audits))
    manifest['reuse_directory']=str(Path(reuse_directory).resolve()) if reuse_directory else None
    store=ResearchStore(directory,manifest)
    imported=store.import_observations(reuse_directory) if reuse_directory else 0
    save(directory/'region_centers.json',plans)
    with gzip.open(directory/'rejected_audit_plan.json.gz','wt',encoding='utf-8') as stream:
        json.dump(audits,stream,allow_nan=False,separators=(',',':'))
    before=len(store.rows); started=time.perf_counter(); actual_calls=0
    evaluations={}; all_params={signature(p['center']):p['center'] for p in plans}
    for plan in plans:
        all_params.update({signature(n['params']):n['params'] for n in plan['neighbors']})
    for audit in audits:
        all_params.update({signature(r['params']):r['params'] for r in audit['candidates']})
    # Audits need Validation only. Region candidates need both frozen windows.
    region_keys={signature(p['center']) for p in plans}|{signature(n['params']) for p in plans for n in p['neighbors']}
    requested_stages={key:{'validation','final'} for key in region_keys}
    for audit in audits:
        for row in audit['candidates']:
            requested_stages.setdefault(signature(row['params']),set()).add(audit['target_stage'])
    pending=[]
    for key,params in sorted(all_params.items()):
        evaluations[key]={}
        for stage in sorted(requested_stages[key]):
            window=campaign.config['ranges'][stage]
            stamp=store.key(params,window)
            if stamp in store.rows:
                evaluations[key][stage]=store.rows[stamp]
            else:
                pending.append((key,stage,params,window,stamp))
    def commit(task,observation):
        nonlocal actual_calls
        key,stage,params,window,stamp=task
        store.put(stamp,observation);evaluations[key][stage]=observation;actual_calls+=1
        if actual_calls%20==0 or actual_calls==len(pending):
            print(f'{campaign.adapter.name}: research worker evaluations {actual_calls}/{len(pending)}',flush=True)
    if workers>1 and pending:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers,initializer=initialize_worker,initargs=(str(campaign.path),)) as pool:
            for task,observation in zip(pending,pool.map(evaluate_worker,[(t[2],t[3]) for t in pending])):
                commit(task,observation)
    else:
        for task in pending:
            commit(task,campaign.evaluate(task[2],task[3]))
    summaries=[]
    for plan in plans:
        percentile={s:empirical_percentiles(references[plan['cycle']][s],evaluations,s) for s in ('validation','final')}
        summary=region_summary(plan['center'],plan['neighbors'],evaluations,percentile)
        summary.update(cycle=plan['cycle'],seed=plan['seed'],candidate_id=plan['candidate_id'],region_id=plan['region_id'],
                       center_robust_score=plan['center_robust_score'],temporal_evidence=plan['temporal_evidence'])
        summaries.append(summary)
    audit_reports=[]
    for audit in audits:
        observations=[evaluations[signature(r['params'])][audit['target_stage']] for r in audit['candidates']]
        metrics=rejected_audit_metrics(observations,audit['population'],sources[audit['cycle']].get(audit['target_stage'],[]))
        metrics.update(cycle=audit['cycle'],seed=audit['seed'],source_stage=audit['source_stage'],target_stage=audit['target_stage'])
        audit_reports.append(metrics)
    winner_reports=[]
    for cycle in cycles:
        for seed in seeds:
            group=[r for r in summaries if r['cycle']==cycle.name and r['seed']==seed]
            if not group:
                winner_reports.append(dict(cycle=cycle.name,seed=seed,answer='UNKNOWN',reason='No eligible Final center'))
                continue
            best=max(group,key=lambda r:r['center_robust_score'])
            valid=[r for r in group if r['interpretation'] not in ('INSUFFICIENT','BASELINE_NOT_VIABLE')]
            region=max(valid,key=lambda r:r['region_robustness_score'],default=None)
            unique_winner=region is not None and sum(abs(r['region_robustness_score']-region['region_robustness_score'])<1e-12 for r in valid)==1
            winner_reports.append(dict(cycle=cycle.name,seed=seed,answer='UNKNOWN' if not unique_winner else
                'YES' if region['candidate_id']==best['candidate_id'] else 'NO',center_winner=best['candidate_id'],
                region_winner=region['candidate_id'] if region else None,
                score_difference=best['center_robust_score']-region['center_robust_score'] if region else None,
                region_pass_rate_difference=region['region_pass_rate']-best['region_pass_rate'] if region else None,
                later_stage_evidence_difference=None,
                reason=None if unique_winner else 'No unique viable measured region winner'))
    hof=json.loads((campaign.path/'hall_of_fame.json').read_text(encoding='utf-8'))
    diversity=hof_diversity(hof,campaign.space)
    # Pool deduplicated neighborhoods for center-level interpretation. Seeds
    # perturb the same centers, so they cannot inflate paired correlation n.
    unique={}
    for stamp in dict.fromkeys(p['region_id'] for p in plans):
        group=[p for p in plans if p['region_id']==stamp]
        plan=group[0]
        neighbors_union=list({signature(n['params']):n for p in group for n in p['neighbors']}.values())
        percentile={s:empirical_percentiles(references[plan['cycle']][s],evaluations,s) for s in ('validation','final')}
        pooled=region_summary(plan['center'],neighbors_union,evaluations,percentile)
        pooled.update(cycle=plan['cycle'],candidate_id=plan['candidate_id'],region_id=stamp,
            center_robust_score=plan['center_robust_score'],temporal_evidence=plan['temporal_evidence'],seeds=list(seeds))
        unique[stamp]=pooled
    paired=[]
    for r in unique.values():
        evidence=r.get('temporal_evidence') or {}; current=evidence.get('current_matrix') or evidence
        temporal_score=_finite_number(current.get('positive_window_ratio'))
        paired.append(dict(center=r['center_robust_score'],region=r['region_robustness_score'],
            region_median=r['region_median_percentile'],region_pass_rate=r['region_pass_rate'],temporal=temporal_score))
    report=dict(source=str(campaign.path),regions=summaries,pooled_regions=list(unique.values()),winner_comparison=winner_reports,rejected_audits=audit_reports,
        hof_diversity=diversity,interpretation_counts=dict(Counter(r['interpretation'] for r in unique.values())),
        correlations={k:paired_correlation(paired,k,'temporal') for k in ('center','region','region_median','region_pass_rate')},
        cost=dict(worker_evaluations=len(store.rows),new_worker_evaluations=actual_calls,reused_research_evaluations=before,
                  imported_research_observations=imported,
                  worker_service_seconds=sum(r['duration'] for r in store.rows.values()),wall_seconds=time.perf_counter()-started),
        production_changed=False,limitations='Seeds reuse exact center/window evaluations; not independent cycles. Frozen reference percentiles are historical selection ranks, not OOS quality. Broad/isolated thresholds are exploratory report tags. No neighbor temporal evaluations automatically run.')
    save(directory/'region_summary.json',report)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['audit','regions'])
    parser.add_argument('campaign',type=Path)
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--seeds',type=int,nargs='+',default=[11,29,47])
    parser.add_argument('--top',type=int,default=5)
    parser.add_argument('--neighbors',type=int,default=30)
    parser.add_argument('--audit-count',type=int,default=20)
    parser.add_argument('--rejected-audit-stage',choices=['validation','stress','final'],default='validation',
                        help='Next stage for a frozen nonpromoted pool; no current-cycle learning')
    parser.add_argument('--cycle-limit',type=int,default=3)
    parser.add_argument('--inventory-cycle-limit',type=int,help='Optional bounded evidence inventory; omitted means all completed cycles')
    parser.add_argument('--workers',type=int,default=1,help='Separate research evaluators; never production workers')
    parser.add_argument('--reuse-research-dir',type=Path,help='Explicitly reuse raw observations with identical evaluation code/data/config; permits a new research-method hash')
    args=parser.parse_args()
    if min(args.top,args.cycle_limit,args.workers)<1 or min(args.neighbors,args.audit_count)<0:
        parser.error('Invalid research limits')
    if args.inventory_cycle_limit is not None and args.inventory_cycle_limit<1:
        parser.error('Inventory limit must be positive')
    source=args.campaign.resolve(); output=args.output_dir.resolve()
    if output==source or source in output.parents or output in source.parents:
        parser.error('Output must be separate from the source campaign')
    initial=source_snapshot(source)
    campaign=Campaign(source)
    if args.mode=='audit':
        result=audit_campaign(campaign,output,args.seeds,args.cycle_limit,args.inventory_cycle_limit)
    else:
        result=region_campaign(campaign,output,args.seeds,args.top,args.neighbors,args.audit_count,args.cycle_limit,args.workers,args.reuse_research_dir,args.rejected_audit_stage)
    if source_snapshot(source)!=initial:
        raise RuntimeError('Source campaign changed during research; discard comparison and take a frozen snapshot')
    save(output/'source_integrity.json',dict(unchanged=True,source_sha256=signature(initial)))
    print(json.dumps(result.get('summary',result.get('cost')),indent=2),flush=True)


if __name__=='__main__':
    main()
