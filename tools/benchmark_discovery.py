"""Offline Discovery audit/replay and small real recent-window experiments.

Writes only to its own output directory. No production policy flag is installed.
"""
import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import platform
import shutil
from collections import Counter
from dataclasses import asdict
from pathlib import Path
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from discovery_benchmark import (
    audit_cycle, campaign_repetition, cohort_metrics, load_campaign, rank_correlation, region,
    select_experiment, signature,
    RecallCriteria, fullpath_metrics, distribution,
)


def write_report(path, report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def audit(campaign, output, cycles=4):
    snapshot = load_campaign(campaign, cycles)
    report = dict(campaign=str(campaign), cycles=[audit_cycle(c) for c in snapshot],
        repetition=campaign_repetition(snapshot),
        primary_metric='Robust finalist identity/region recall per worker second',
        acceptance_band=None, adoption='Insufficient counterfactual temporal evidence: production unchanged',
        limitations=[
            'Historical profiles/code are not reinterpreted with current adapter defaults.',
            'Only completed cycles are loaded. Campaign files are never written.',
            'Replay keeps historical downstream promotions fixed: later ranks/learning may change.',
            'Candidate catalog temporal labels may cover only survivors; absent labels stay unknown.',
            'Stored durations measure cumulative worker elapsed service time, not CPU or campaign wall time.',
            'No safety tolerance is assumed. Near-duplicates are analytics only.',
        ])
    write_report(output, report)
    return report


def window_study(spec, data_file, timeframe, output_dir, count=24, seed=42,
                 profile='focused', full_days=30, validation_days=14):
    """Identical legal pool on nested recent screens, full Discovery and validation.

    Ordinary execution, scores and gates are called unchanged. Temporal acceptance
    is intentionally unavailable: these narrow window trials cannot establish it.
    """
    import optimize
    import pandas as pd
    from market_data import MarketDataSource
    from optimizer_candidates import SmartCandidateGenerator
    from strategy_adapter import resolve_strategy
    from strategy_output import portable
    from optimizer_discovery import canonical_groups

    output_dir = Path(output_dir)
    if count < 1 or full_days <= 0 or validation_days <= 0:
        raise ValueError('Candidate count and window lengths must be positive')
    output_dir.mkdir(parents=True, exist_ok=True)
    adapter = resolve_strategy(spec)
    grid = adapter.discovered_profiles(timeframe)[profile]
    generator = SmartCandidateGenerator(grid, seed=seed, strategy_adapter=adapter)
    candidates = [dict(candidate_id=f'pool-{i:04d}', params=p) for i,p in enumerate(generator.generate(count))]
    groups = canonical_groups(candidates, adapter, {})
    candidates = [g[0] for g in groups]
    coverage = MarketDataSource(data_file, timeframe).coverage()
    validation_end = pd.Timestamp(coverage['end_exclusive'])
    discovery_end = validation_end - pd.Timedelta(days=validation_days)
    windows = {
        'screen_half': (discovery_end-pd.Timedelta(days=full_days/2), discovery_end),
        'screen_quarter': (discovery_end-pd.Timedelta(days=full_days/4), discovery_end),
        'recent_subwindow': (discovery_end-pd.Timedelta(days=full_days*.75), discovery_end-pd.Timedelta(days=full_days*.25)),
        'discovery': (discovery_end-pd.Timedelta(days=full_days), discovery_end),
        'validation': (discovery_end, validation_end),
    }
    # Fixed cohort maximum warmup matches the optimizer's stage preparation.
    warmup = adapter.maximum_optimizer_warmup(grid)
    data_hash = hashlib.sha256(Path(data_file).read_bytes()).hexdigest()
    code_hash = hashlib.sha256(Path(adapter.module.__file__).read_bytes()).hexdigest()
    config_hash = hashlib.sha256(Path(sys.modules[adapter.config_builder.__module__].__file__).read_bytes()).hexdigest()
    # Native wrappers delegate to helpers. Include every root Python source so a
    # helper/config/indicator change cannot silently reuse old observations.
    repository = Path(optimize.__file__).parent
    sources = {path.name:hashlib.sha256(path.read_bytes()).hexdigest()
               for path in sorted(repository.glob('*.py'))}
    manifest = dict(strategy=adapter.identifier, timeframe=timeframe, data_sha256=data_hash, code_sha256=code_hash,
        config_sha256=config_hash, profile=profile, grid=grid, seed=seed, warmup=warmup,
        requested_candidates=count, canonical_unique=len(candidates),
        platform_sha256=signature(sources), python_version=platform.python_version(),
        pandas_version=pd.__version__,
        candidates=candidates, windows={k:[str(v) for v in pair] for k,pair in windows.items()},
        scoring='Existing _objective_score with min_trades=30 and max_drawdown=40; not tuned',
        scope='Small recent matched pool; validation is later disjoint data, not robust acceptance')
    manifest_path = output_dir/'manifest.json'
    if manifest_path.exists() and json.loads(manifest_path.read_text(encoding='utf-8')) != manifest:
        raise ValueError('Window-study identity changed; use a new experiment directory')
    write_report(manifest_path, manifest)
    checkpoint_path = output_dir/'observations.json'
    resuming = checkpoint_path.exists()
    saved = json.loads(checkpoint_path.read_text(encoding='utf-8')) if checkpoint_path.exists() else {}
    started = time.perf_counter()
    for window,(start,end) in windows.items():
        observations = saved.setdefault(window, {})
        for candidate in candidates:
            key = signature(candidate['params'])
            if key in observations:
                continue
            tick = time.perf_counter()
            with patch.dict(os.environ, {'BTE_DATA_FILE': str(data_file), 'BTE_TIMEFRAME': timeframe}), contextlib.redirect_stdout(io.StringIO()):
                result = adapter.evaluate(tune=candidate['params'], start=str(start), end=str(end),
                    indicator_warmup_candles=warmup, research=False)
            duration = time.perf_counter()-tick
            objective = optimize._objective_score(result, min_trades=30, max_drawdown=40)
            observations[key] = dict(candidate_id=candidate['candidate_id'], signature=key,
                params=candidate['params'], source='global_legal_generator',
                score=objective if objective is not None and math.isfinite(objective) else None,
                raw_score=result.get('score'), duration=duration,
                result={k:portable(result.get(k)) for k in ('closed_trades','long_trades','short_trades',
                    'maximum_drawdown','liquidations','total_profit_percent')},
                temporal_status=None, uncertainty=None,
                eligible=objective is not None and math.isfinite(objective))
            write_report(checkpoint_path, saved)
        print(f'{adapter.identifier}: {window}, {len(observations)} observations', flush=True)
    stages = {k:list(v.values()) for k,v in saved.items()}
    full, validation = saved['discovery'], saved['validation']
    # Eligibility remains whatever the existing production objective gate said.
    def eligible_top(observations):
        return sorted((s for s in observations if observations[s]['eligible']),
                      key=lambda s: (-observations[s]['score'], s))[:max(1,len(full)//4)]
    full_top, validation_top = eligible_top(full), eligible_top(validation)
    trials = []
    for window in ('screen_half','screen_quarter','recent_subwindow'):
        for keep in (.8,.6):
            rows = stages[window]
            selected, selection = select_experiment(rows, max(1,math.ceil(len(rows)*keep)), grid,seed)
            ids = {r['signature'] for r in selected}
            cost = sum(r['duration'] for r in rows) + sum(full[k]['duration'] for k in ids)
            baseline = sum(r['duration'] for r in full.values())
            trial = dict(window=window, keep_fraction=keep, baseline_evaluations=len(full),
                experiment_evaluations=len(rows)+len(ids), baseline_worker_seconds=baseline,
                experiment_worker_seconds=cost, worker_reduction_percent=100*(1-cost/baseline),
                evaluation_reduction_percent=100*(1-(len(rows)+len(ids))/len(full)),
                validation_top_quartile_recall=len(ids & set(validation_top))/len(validation_top) if validation_top else None,
                full_top_quartile_recall=len(ids & set(full_top))/len(full_top) if full_top else None,
                full_eligible=sum(r['eligible'] for r in full.values()),
                validation_eligible=sum(r['eligible'] for r in validation.values()),
                screen_full_spearman=rank_correlation([(r['score'],full[r['signature']]['score']) for r in rows]),
                screen_validation_spearman=rank_correlation([(r['score'],validation[r['signature']]['score']) for r in rows]),
                raw_screen_full_spearman=rank_correlation([(r['raw_score'],full[r['signature']]['raw_score']) for r in rows]),
                finalist_recall=None, robust_region_recall=None, unknown_robust_fraction=1.,
                eligibility_disagreements=sum(r['eligible'] != full[r['signature']]['eligible'] for r in rows),
                long_trade_spearman=rank_correlation([(r['result']['long_trades'], full[r['signature']]['result']['long_trades']) for r in rows]),
                short_trade_spearman=rank_correlation([(r['result']['short_trades'], full[r['signature']]['result']['short_trades']) for r in rows]),
                selected_regions=len({region(r['params'],grid) for r in selected}),
                baseline_regions=len({region(r['params'],grid) for r in rows}), selection=selection,
                production_enabled=False)
            trials.append(trial)
    report = dict(manifest=manifest, resumed=resuming,
        stage_metrics={k:dict(cohort_metrics(rows),canonical_unique=len(candidates)) for k,rows in stages.items()},
        experiments=trials, new_run_wall_seconds=time.perf_counter()-started,
        limitations='24 legal candidates and recent windows cannot establish finalist or temporal robust recall; gates may make top quartile a tied cohort. No production selection changes.')
    write_report(output_dir/'report.json', report)
    return report


class FullPathExperiment:
    """Scoped native-optimizer experiment, with exact whole-stage CSV reuse.

    No optimizer code imports this class. Native stage checkpoints remain the
    execution source of truth. The shared oracle never mixes partial cohorts.
    """
    def __init__(self, root, manifest, max_evaluations=4000, max_worker_seconds=3600):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root/'manifest.json'
        if path.exists() and json.loads(path.read_text()) != manifest:
            raise ValueError('Full-path fingerprint/criteria mismatch; use a new directory')
        write_report(path,manifest)  # Before the first native evaluation.
        self.manifest = manifest
        self.criteria = RecallCriteria(**manifest['criteria'])
        self.oracle = self.root/'oracle'; self.oracle.mkdir(exist_ok=True)
        self.budget_path = self.root/'actual_compute.json'
        self.budget = json.loads(self.budget_path.read_text()) if self.budget_path.exists() else dict(evaluations=0,worker_seconds=0.)
        self.max_evaluations, self.max_worker_seconds = max_evaluations,max_worker_seconds
        self.interrupt_after = None

    def _evaluate(self, function, *arguments):
        if (self.budget['evaluations'] >= self.max_evaluations or self.budget['worker_seconds'] >= self.max_worker_seconds
                or self.interrupt_after is not None and self.budget['evaluations'] >= self.interrupt_after):
            raise KeyboardInterrupt('Frozen experiment budget/interruption boundary')
        tick = time.perf_counter()
        result = self.native_evaluate(function,*arguments)
        self.budget['evaluations'] += 1
        self.budget['worker_seconds'] += time.perf_counter()-tick
        write_report(self.budget_path,self.budget)
        return result

    def _observations(self,args,cycle,stage,candidates,start,end,base,folder,state,state_path,
                      min_trades_override=None,fixed_warmup_override=None,execution_audit=None):
        import optimize
        warmup = fixed_warmup_override
        if warmup is None:
            warmup = optimize._maximum_candidate_warmup(state['config']['strategy'],base,
                [(c['candidate_id'],c['params']) for c in candidates],state['config'].get('indicator_warmup',False))
        key = signature(dict(manifest=self.manifest, stage=stage,candidates=candidates,
            start=optimize._format_range_bound(start),end=optimize._format_range_bound(end),
            base=base,warmup=warmup,min_trades_override=min_trades_override,
            config=state['config'],features=state.get('optimizer_features'),
            temporal_policy=state.get('temporal_policy')))
        saved = self.oracle/f'{key}.csv'
        destination = Path(folder)/f'{stage}_results.csv'
        # Copy the immutable completed native cohort, then use native CSV resume.
        if saved.exists() and not destination.exists():
            shutil.copyfile(saved,destination)
        rows, interrupted = self.native_observations(args,cycle,stage,candidates,start,end,base,
            folder,state,state_path,min_trades_override,fixed_warmup_override,
            **({'execution_audit':execution_audit} if execution_audit is not None else {}))
        if not interrupted and len(rows)==len(candidates) and destination.exists() and not saved.exists():
            temporary=saved.with_suffix('.tmp'); shutil.copyfile(destination,temporary); temporary.replace(saved)
        return rows,interrupted

    def _stage(self,args,cycle,stage,candidates,start,end,base,folder,state,state_path,
               min_trades_override=None,fixed_warmup_override=None,execution_audit=None):
        import optimize
        from optimizer_evidence import finite
        policy_stage = stage == 'discovery_rung_02' or (stage == 'discovery' and
            not (state.get('optimizer_features') or {}).get('halving_rungs'))
        if policy_stage and self.policy in ('cap80','adaptive'):
            if stage == 'discovery':
                pool_path=Path(folder)/'discovery_pool_candidates.json'
                pool=optimize._read_candidate_plan(pool_path) if pool_path.exists() else candidates
                first=[dict(c,objective_score=None) for c in pool]
                budget_before=len(pool)
            else:
                first = self.snapshots[str(cycle)]['discovery_rung_01']
                budget_before=self.selections.get(str(cycle),{}).get('budget_before',len(candidates))
            ratio = len({region(r['params'],state['config']['parameter_grid']) for r in first})/max(1,len(first))
            trigger = self.policy == 'cap80' or ratio < self.criteria.adaptive_novelty_threshold
            selection = dict(triggered=trigger, region_unique_ratio=ratio, exploration_floor=self.criteria.exploration_floor,
                             budget_before=budget_before,evidence_stage='initial_pool' if stage=='discovery' else 'rung1')
            if trigger:
                rows=[dict(r,score=finite(r.get('objective_score'),None),signature=signature(r['params'])) for r in first]
                chosen, details = select_experiment(rows,math.ceil(budget_before*self.criteria.adaptive_keep),
                    state['config']['parameter_grid'],args.seed+cycle-1,self.criteria.exploration_floor)
                focus=Path(folder)/'direction_focus.json'
                reference=json.loads(focus.read_text()).get('reference_candidate_id') if focus.exists() else None
                if reference and chosen and reference not in {r['candidate_id'] for r in chosen}:
                    reference_row=next((r for r in first if r['candidate_id']==reference),None)
                    if reference_row is not None: chosen[-1]=reference_row
                selection['reference_preserved']=reference is None or reference in {r['candidate_id'] for r in chosen}
                candidates=[dict(candidate_id=r['candidate_id'],params=r['params']) for r in chosen]
                selection.update(details)
                optimize._write_candidate_plan(Path(folder)/f'{stage}_candidates.json',cycle,stage,candidates)
            self.selections[str(cycle)] = selection
            write_report(self.campaign/'benchmark_selections.json',self.selections)
        rows,interrupted = self.native_stage(args,cycle,stage,candidates,start,end,base,folder,state,state_path,
            min_trades_override,fixed_warmup_override,
            **({'execution_audit':execution_audit} if execution_audit is not None else {}))
        self.snapshots.setdefault(str(cycle),{})[stage]=rows
        optimize._write_json(self.campaign/f'benchmark_cycle_{cycle:06d}_{stage}.json',rows)
        write_report(self.campaign/'benchmark_selections.json',self.selections)
        return rows,interrupted

    def _ranges(self,start,end,count,first_months=0):
        ranges=self.native_ranges(start,end,count,first_months)
        if self.policy=='omit_rung2':
            return ranges[:1]  # Preserve the original rung-one boundary.
        if self.policy=='replace_rung2' and len(ranges)>1:
            # Complementary middle third instead of the original recent two thirds.
            ranges[1]=(ranges[1][0],ranges[0][0])
        return ranges

    def run_campaign(self, policy, argv, source=None):
        from evaluation_termination import set_policy, reset_policy
        token = set_policy()
        try:
            return self._run_campaign(policy, argv, source)
        finally:
            reset_policy(token)

    def _run_campaign(self, policy, argv, source=None):
        import optimize
        from contextlib import ExitStack
        self.policy=policy
        if policy not in ('baseline','cap80','omit_rung2','replace_rung2','adaptive'):
            raise ValueError('Only the frozen Phase 6B policies are permitted')
        self.campaign=self.root/policy; self.campaign.mkdir(exist_ok=True)
        self.snapshots={}
        for path in self.campaign.glob('benchmark_cycle_*_*.json'):
            pieces=path.stem.split('_'); number=str(int(pieces[2])); stage='_'.join(pieces[3:])
            self.snapshots.setdefault(number,{})[stage]=json.loads(path.read_text())
        selection_path=self.campaign/'benchmark_selections.json'
        self.selections=json.loads(selection_path.read_text()) if selection_path.exists() else {}
        if source:
            source=Path(source)
            for folder in sorted((source/'cycles').glob('cycle_*')):
                target=self.campaign/'cycles'/folder.name; target.mkdir(parents=True,exist_ok=True)
                pool=optimize._read_candidate_plan(folder/'discovery_pool_candidates.json')
                plan=target/'discovery_pool_candidates.json'
                if not plan.exists(): optimize._write_candidate_plan(plan,int(folder.name.split('_')[-1]),'discovery_pool',pool)
                for name in ('surrogate_search.json','candidate_generation.json','direction_focus.json','block_search.json'):
                    if (folder/name).exists() and not (target/name).exists(): shutil.copyfile(folder/name,target/name)
        self.native_stage=optimize._run_auto_stage
        self.native_observations=optimize._run_auto_stage_observations
        self.native_ranges=optimize._expanding_discovery_ranges
        self.native_evaluate=optimize._timed_auto_evaluation
        actual_before=dict(self.budget); tick=time.perf_counter()
        with ExitStack() as stack:
            stack.enter_context(patch.object(optimize,'_run_auto_stage',self._stage))
            stack.enter_context(patch.object(optimize,'_run_auto_stage_observations',self._observations))
            stack.enter_context(patch.object(optimize,'_expanding_discovery_ranges',self._ranges))
            stack.enter_context(patch.object(optimize,'_timed_auto_evaluation',self._evaluate))
            with (self.campaign/'execution.log').open('a',encoding='utf-8') as log, contextlib.redirect_stdout(log):
                optimize.main([*argv,'--output-dir',str(self.campaign)])
            state=json.loads((self.campaign/'auto_state.json').read_text())
            requested=int(argv[argv.index('--auto-cycles')+1])
            if state['cycles_completed'] < requested:
                raise KeyboardInterrupt('Native checkpoint preserved; experiment incomplete')
            summaries=[]
            adapter=optimize._adapter_from_spec(state['config']['strategy'])
            # Native periodic temporal audit at its default cycle-25 boundary.
            # Shared frozen windows; audit each matched cycle's actual finalists.
            args=optimize.build_parser().parse_args(argv)
            args._strategy_adapter=adapter
            args._detected_timeframe=state['config']['timeframe']
            optimize._restore_auto_resume_args(args,state)
            from optimizer_temporal import run_periodic_audit
            for number,stages in sorted(self.snapshots.items(),key=lambda p:int(p[0])):
                if int(number)>requested: continue
                # The native fold runner returns its aggregate directly, bypassing
                # _run_auto_stage. Include that exact saved aggregate in ranking.
                walk_path=self.campaign/'cycles'/f'cycle_{int(number):06d}'/'walk_forward_summary.json'
                if walk_path.exists():
                    stages['walk_forward']=json.loads(walk_path.read_text())['records']
                combined=optimize._combine_auto_stage_records(
                    {s:r for s,r in stages.items() if s in optimize.AUTO_STAGE_ORDER},
                    average_ties=(state.get('optimizer_features') or {}).get('direction_focus',False))
                for r in combined: r['temporal_required']=True
                local=dict(state)
                temporal_before=dict(self.budget)
                with (self.campaign/'execution.log').open('a',encoding='utf-8') as log, contextlib.redirect_stdout(log):
                    report=run_periodic_audit(args,combined,self.campaign/f'labels_{number}',
                        state['temporal_policy']['cycle_interval'],local,state['config']['parameter_grid'],adapter,state['config']['base_tune'])
                if not report or not report.get('completed'): raise KeyboardInterrupt('Temporal resolution incomplete')
                summaries.append(self._summary(int(number),stages,combined,state,report,
                    dict(evaluations=self.budget['evaluations']-temporal_before['evaluations'],
                         worker_seconds=self.budget['worker_seconds']-temporal_before['worker_seconds'])))
        result=dict(policy=policy,cycles=summaries,actual_new_evaluations=self.budget['evaluations']-actual_before['evaluations'],
            actual_new_worker_seconds=self.budget['worker_seconds']-actual_before['worker_seconds'],
            wall_seconds=time.perf_counter()-tick,production_enabled=False)
        write_report(self.campaign/'fullpath_report.json',result)
        return result

    def _summary(self,number,stages,combined,state,temporal,additional):
        import optimize
        from optimizer_evidence import finite
        from optimizer_temporal import select_candidates
        from strategy_output import portable
        adapter=optimize._adapter_from_spec(state['config']['strategy'])
        grid,base=state['config']['parameter_grid'],state['config']['base_tune']
        effective=lambda p:adapter.canonicalize_candidate(adapter.default_values({**base,**p}),adapter.default_values(base))
        row_signature=lambda r:signature(effective(r['params']))
        provenance=json.loads((self.campaign/'cycles'/f'cycle_{number:06d}'/'candidate_generation.json').read_text())
        sources={r['candidate_id']:r.get('source','unattributed') for r in provenance.get('selection_provenance',[])}
        finalists=[]
        eligible={r['candidate_id'] for r in temporal['candidates']}
        for r in combined:
            params=effective(r['params']); sig=signature(params)
            finalists.append(dict(candidate_id=r['candidate_id'],signature=sig,params=params,
                robust_score=finite(r.get('robust_score'),None),decision=r.get('decision'),
                temporal_eligible=r['candidate_id'] in eligible,
                temporal_status=(r.get('temporal_evidence') or {}).get('status'),
                temporal_complete=(r.get('temporal_evidence') or {}).get('current_matrix',{}).get('windows_evaluated',0)
                    >= state['temporal_policy']['windows'] and not (r.get('temporal_evidence') or {}).get('current_matrix',{}).get('failed_window_count',1),
                source=sources.get(r['candidate_id'],'unattributed')))
        stage_ids={s:[row_signature(r) for r in rows] for s,rows in stages.items()}
        outcome_metrics=('score','total_profit_percent','maximum_drawdown','closed_trades',
                         'liquidations','total_fees','long_trades','short_trades','long_profit','short_profit')
        outcomes={s:[dict(signature=row_signature(r),objective_score=finite(r.get('objective_score'),None),
            comparable_score=finite(r.get('time_normalized_score'),None),
            metrics={k:finite((r.get('result') or {}).get(k),None) for k in outcome_metrics}) for r in rows]
            for s,rows in stages.items()}
        observations=[r for s,rows in stages.items() if s!='walk_forward' for r in rows if not r.get('observation_reused_from')]
        discovery=[r for s,rows in stages.items() if s.startswith('discovery') for r in rows if not r.get('observation_reused_from')]
        temporal_cost=temporal['compute']
        cost=dict(evaluations=len(observations)+temporal_cost['evaluations_executed'],
            worker_seconds=sum(r.get('duration',0) or 0 for r in observations)+temporal_cost['evaluation_service_seconds'],
            discovery_evaluations=len(discovery),discovery_worker_seconds=sum(r.get('duration',0) or 0 for r in discovery),
            temporal_resolution_evaluations=temporal_cost['evaluations_executed'],
            temporal_resolution_worker_seconds=temporal_cost['evaluation_service_seconds'],actual_temporal_resolution=additional)
        information={}
        validation={r['candidate_id']:r for r in stages.get('validation',[])}
        for stage in ('discovery_rung_01','discovery_rung_02'):
            rows=stages.get(stage,[])
            correlation=rank_correlation([(finite(r.get('objective_score'),None),finite(validation[r['candidate_id']].get('objective_score'),None))
                                          for r in rows if r['candidate_id'] in validation])
            seconds=sum(r.get('duration',0) or 0 for r in rows)
            information[stage]=dict(validation_spearman=correlation,worker_seconds=seconds,
                sample_uncertain=sum(bool(r.get('sample_uncertain') or r.get('sample_uncertainty_observed')) for r in rows),
                score=distribution([finite(r.get('objective_score'),None) for r in rows]))
        a,b=(information[s]['validation_spearman'] for s in ('discovery_rung_01','discovery_rung_02'))
        seconds=information['discovery_rung_02']['worker_seconds']
        information['rung2_correlation_improvement_per_worker_second']=(b-a)/seconds if a is not None and b is not None and seconds else None
        return portable(dict(cycle=number,finalists=finalists,stage_signatures=stage_ids,stage_outcomes=outcomes,compute=cost,
            temporal_windows=temporal['windows'],temporal_candidates=len(temporal['candidates']),
            sources={s:dict(Counter(sources.get(r['candidate_id'],'unattributed') for r in rows)) for s,rows in stages.items()},
            coverage_regions={s:len({region(r['params'],grid) for r in rows}) for s,rows in stages.items()},
            selection=self.selections.get(str(number),{}),rung_information=information))


def fullpath_study(spec,data_file,timeframe,output_dir,profile='focused',cycles=3,count=64,seed=42,
                   max_evaluations=4000,max_worker_seconds=3600):
    import optimize
    import pandas as pd
    from market_data import MarketDataSource
    from strategy_adapter import resolve_strategy
    adapter=resolve_strategy(spec)
    if cycles<2 or count<64:
        raise ValueError('Full-path validation requires multiple cycles and the native advanced floor (64)')
    coverage=MarketDataSource(data_file,timeframe).coverage()
    end=pd.Timestamp(coverage['end_exclusive'])
    bounds=[str(end-pd.DateOffset(months=m)) for m in (15,12,9)]+[str(end)]
    if pd.Timestamp(coverage['first_candle'])>end-pd.DateOffset(months=36):
        raise ValueError('Use existing data with the complete default recent temporal horizon')
    argv=['--strategy',spec,'--auto','--profile',profile,'--data-file',str(Path(data_file).resolve()),
        '--timeframe',timeframe,'--date-policy','fixed','--auto-stress-start',bounds[0],
        '--auto-validation-start',bounds[1],'--auto-discovery-start',bounds[2],'--auto-end',bounds[3],
        '--auto-tests',str(count),'--auto-validation-top',str(count//4),
        '--auto-stress-top',str(count//8),'--auto-walk-forward-top',str(3*count//32),
        '--auto-final-top',str(count//16),'--auto-cycles',str(cycles),'--seed',str(seed),
        '--workers','1','--excel-top','0','--log-every','0']
    root=Path(optimize.__file__).parent
    manifest=dict(criteria=asdict(RecallCriteria()),strategy=adapter.identifier,profile=profile,timeframe=timeframe,
        data_sha256=hashlib.sha256(Path(data_file).read_bytes()).hexdigest(),arguments=argv,
        source_sha256=signature({str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [*sorted(root.glob('*.py')),Path(__file__).resolve()]}),
        python_version=platform.python_version(),pandas_version=pd.__version__,
        policies=['cap80','omit_rung2','replace_rung2','adaptive'],
        policy_rules=dict(cap80='80% of next Discovery admission budget using rung1; initial pool if native rungs disabled',
            omit_rung2='Remove only the second existing rung; never create a rung',
            replace_rung2='Existing second rung becomes complementary middle third; no new rung',
            adaptive='Baseline budget unless initial/rung1 region-unique ratio < .10; then the same 80% rule'),
        budget=dict(max_evaluations=max_evaluations,max_worker_seconds=max_worker_seconds),
        scope='Native production baseline and native recomputed downstream promotions; frozen baseline-generated cycle pools; no policy-specific cross-cycle learning inference')
    experiment=FullPathExperiment(output_dir,manifest,max_evaluations,max_worker_seconds)
    baseline=experiment.run_campaign('baseline',argv)
    grid=json.loads((experiment.root/'baseline/auto_state.json').read_text())['config']['parameter_grid']
    reports={}
    for policy in manifest['policies']:
        arguments=list(argv)
        # An absent rung is a provable no-op, not another backtest campaign.
        native_state=json.loads((experiment.root/'baseline/auto_state.json').read_text())
        no_rung2=(native_state.get('optimizer_features') or {}).get('halving_rungs',0)<2
        if policy in ('omit_rung2','replace_rung2') and no_rung2:
            observed=dict(baseline,policy=policy,actual_new_evaluations=0,
                          actual_new_worker_seconds=0.,wall_seconds=0.,noop='No native second rung')
            write_report(experiment.root/policy/'fullpath_report.json',observed)
        else:
            observed=experiment.run_campaign(policy,arguments,experiment.root/'baseline')
        metrics=[fullpath_metrics(b,observed['cycles'][i],grid,experiment.criteria) for i,b in enumerate(baseline['cycles'][:len(observed['cycles'])])]
        reports[policy]=dict(cycles=metrics,status='REJECT' if any(m['status']=='REJECT' for m in metrics) else 'KEEP_EXPERIMENTAL'
            if any(m['status']=='KEEP_EXPERIMENTAL' for m in metrics) else 'ADOPT',
            wall_seconds=observed['wall_seconds'],actual_new_evaluations=observed['actual_new_evaluations'],
            actual_new_worker_seconds=observed['actual_new_worker_seconds'])
        print(f'{adapter.identifier}: {policy} -> {reports[policy]["status"]}',flush=True)
    result=dict(manifest=manifest,baseline=baseline,policies=reports,actual_compute=experiment.budget,
        production_defaults_changed=False,acceptance_scope='Every measured cycle must pass; adoption also requires both MA and Pulse and resume evidence')
    write_report(experiment.root/'report.json',result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    replay_parser = sub.add_parser('replay')
    replay_parser.add_argument('campaign')
    replay_parser.add_argument('--cycles', type=int, default=4)
    replay_parser.add_argument('--output', required=True)
    window = sub.add_parser('windows')
    window.add_argument('--strategy', required=True)
    window.add_argument('--data-file', required=True)
    window.add_argument('--timeframe', required=True)
    window.add_argument('--output-dir', required=True)
    window.add_argument('--count', type=int, default=24)
    window.add_argument('--seed', type=int, default=42)
    window.add_argument('--profile', default='focused')
    full=sub.add_parser('fullpath')
    full.add_argument('--strategy',required=True)
    full.add_argument('--data-file',required=True)
    full.add_argument('--timeframe',required=True)
    full.add_argument('--output-dir',required=True)
    full.add_argument('--profile',default='focused')
    full.add_argument('--cycles',type=int,default=3)
    full.add_argument('--count',type=int,default=64)
    full.add_argument('--seed',type=int,default=42)
    full.add_argument('--max-evaluations',type=int,default=4000)
    full.add_argument('--max-worker-seconds',type=float,default=3600)
    args = parser.parse_args()
    if args.command == 'replay':
        result = audit(args.campaign,args.output,args.cycles)
        print(f'Measured {len(result["cycles"])} completed cycles')
    elif args.command=='windows':
        window_study(args.strategy,args.data_file,args.timeframe,args.output_dir,args.count,args.seed,args.profile)
    else:
        fullpath_study(args.strategy,args.data_file,args.timeframe,args.output_dir,args.profile,args.cycles,args.count,args.seed,
                      args.max_evaluations,args.max_worker_seconds)


if __name__ == '__main__':
    main()
