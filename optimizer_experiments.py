"""Budget-matched selection experiments and measured parameter sensitivity.

Run `python optimizer_experiments.py --help`. Source campaigns are read-only.
"""
import argparse
import contextlib
import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import random
import statistics
import time
from types import SimpleNamespace

from optimizer_learning import _finite_number


def save(path, data):
    from optimize import _json_safe, _replace_with_retry
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(_json_safe(data), indent=2, allow_nan=False), encoding='utf-8')
    _replace_with_retry(temp, path)


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def adaptive_evidence_benchmark(directory, seeds=(11, 29, 47), budget=128):
    """Matched sparse temporal learning and controlled Discovery experiments.

    Synthetic ground truth measures recall without survivor bias. Oracle labels
    are diagnostics only and are never supplied to the search model.
    """
    from optimize import _select_surrogate_candidates
    from optimizer_temporal import TemporalPolicy, aggregate_temporal, digest
    from optimizer_evidence import temporal_learning_overlay
    from optimizer_discovery import annotate_rung, promote_with_uncertainty
    if budget < 64 or budget % 32:
        raise ValueError('Budget must be a multiple of 32 and at least 64')
    class Adapter:
        def default_values(self, params):
            return dict(params)
        def canonicalize_candidate(self, params, baseline):
            return dict(params)
    adapter = Adapter()
    policy = TemporalPolicy(version=2, sample_mode='duration')
    def observation(profit, trades=18, days=180, index=0):
        return dict(window_id=index, pair_id=str(index), objective_score=profit,
                    result=dict(score=profit, total_profit_percent=profit, maximum_drawdown=-5,
                                liquidations=0, closed_trades=trades, backtest_days=days,
                                long_trades=trades//2, short_trades=trades-trades//2,
                                long_profit=profit/2, short_profit=profit/2))
    def matrix(region):
        returns = [8]*12 if region == 'A' else [20, -12]*6
        return aggregate_temporal([observation(p, index=i) for i,p in enumerate(returns)], 12, policy)
    controls = {}
    for name, profits, trades in [('broad_robust', [8]*12, 80), ('narrow_fixed_spike', [20,-12]*6, 80),
                                   ('low_frequency_robust', [8]*12, 18), ('high_frequency_weak', [-4]*12, 400)]:
        rows = [observation(p, trades, index=i) for i,p in enumerate(profits)]
        controls[name] = dict(normalized=aggregate_temporal(rows, 12, policy),
                             fixed_30=aggregate_temporal(rows, 12, TemporalPolicy()))
    learning = []
    grid = dict(region=['A', 'B'], variant=list(range(budget*8)))
    features = dict(surrogate_min_samples=32, surrogate_trees=12,
                    surrogate_max_samples=512, exploration_floor=True, surrogate_model='single_stage')
    for seed in seeds:
        rng = random.Random(seed)
        pools = []
        variants = list(range(budget*8))
        rng.shuffle(variants)
        for batch in range(budget//32):
            pool = [dict(region='A' if i%2 == 0 else 'B', variant=variants[batch*256+i]) for i in range(256)]
            rng.shuffle(pool)
            pools.append(pool)
        for mode in ('off', 'bounded', 'completed'):
            started = time.perf_counter()
            history, evidence, selected, allocations = [], {}, [], []
            for batch, pool in enumerate(pools):
                overlay = temporal_learning_overlay(history, evidence, adapter, {}, 'synthetic-v2', mode)
                with contextlib.redirect_stdout(io.StringIO()):
                    chosen, metadata = _select_surrogate_candidates(pool, overlay, 32, tuple(grid), grid, features, seed+batch)
                for row in metadata.get('selection_provenance', []):
                    allocations.append(dict(region=pool[row['pool_index']]['region'], source=row['source']))
                for index, params in enumerate(chosen):
                    history.append(dict(candidate_id=f'c{batch+1:06d}-{index:06d}', params=params, learning_score=.7))
                # Exactly eight audits per batch in every arm; unaudited labels stay censored.
                for params in chosen[:8]:
                    current = matrix(params['region'])
                    evidence[digest(params)] = dict(current_matrix=current, environment='synthetic-v2', **current)
                selected.extend(chosen)
            audited_accepts = sum(e['status']=='ACCEPT' for e in evidence.values())
            evaluations = budget + (budget//32)*8*12
            quality = [r for r in allocations if r['source'] == 'quality_acquisition']
            learning.append(dict(seed=seed, mode=mode, proposed=budget*8, fixed_evaluations=budget,
                temporal_evaluations=evaluations-budget, total_evaluations=evaluations,
                selected_A=sum(p['region']=='A' for p in selected), selected_B=sum(p['region']=='B' for p in selected),
                exploitation_A=sum(r['region']=='A' for r in quality), exploitation_B=sum(r['region']=='B' for r in quality),
                random_B=sum(r['source']=='random' and r['region']=='B' for r in allocations),
                temporal_accepts=audited_accepts, accepts_per_1000=1000*audited_accepts/evaluations,
                qualified_per_1000=1000*sum(p['region']=='A' for p in selected)/evaluations,
                coverage=len({(p['region'], p['variant']//64) for p in selected}), wall_seconds=time.perf_counter()-started))
    discovery = []
    for seed in seeds:
        rng = random.Random(seed)
        proposed = [dict(candidate_id=str(i), params={'x':i}, kind=('spike' if i<4 else 'robust' if i<84 else 'slow' if i<148 else 'weak')) for i in range(256)]
        rng.shuffle(proposed)
        oracle = {p['candidate_id'] for p in proposed if p['kind'] in ('robust', 'slow')}
        for months in (3, 6, 9):
            for mode in ('fixed', 'duration_uncertainty'):
                started = time.perf_counter()
                def evaluate(candidates, duration):
                    rows=[]
                    for p in candidates:
                        kind=p['kind']
                        trades=math.ceil(duration*(3 if kind=='slow' else 20))
                        profit=(80 if kind=='spike' else 10+(int(p['candidate_id'])%17)/10 if kind=='robust' else 11 if kind=='slow' else -8)
                        row=observation(profit, trades, duration*365.25/12)
                        row.update(candidate_id=p['candidate_id'], params=p['params'], duration=duration/12)
                        if mode=='fixed' and trades<30:
                            row['objective_score']=None
                        rows.append(row)
                    if mode!='fixed':
                        annotate_rung(rows, dict(mode='duration',minimum_per_month=2.5,directional_per_month=1.25), None, None, {})
                    return rows
                first=evaluate(proposed, months)
                chosen=promote_with_uncertainty(first,64)
                chosen_ids={p['candidate_id'] for p in chosen}
                second=evaluate([p for p in proposed if p['candidate_id'] in chosen_ids], max(months, 9))
                promoted=promote_with_uncertainty(second,16)
                full_ids={p['candidate_id'] for p in promoted}
                full=[p for p in proposed if p['candidate_id'] in full_ids]
                # Identical 16 full evaluations and eight finalist audits, independent of arm.
                finalists=sorted(full, key=lambda p:int(p['candidate_id']))[:8]
                accepts=sum(p['candidate_id'] in oracle for p in finalists)
                evaluations=256+64+16+8*12
                work=256*months/12+64*max(months,9)/12+16+8*12*.5
                discovery.append(dict(seed=seed, mode=mode, rung_months=months, proposed=256,
                    evaluation_budget=evaluations, evaluations=evaluations, discovery_evaluations=336,
                    finalist_recall=len(full_ids&oracle)/len(oracle), rung1_recall=len(chosen_ids&oracle)/len(oracle),
                    promotion_precision=len(full_ids&oracle)/len(full_ids), temporal_accepts=accepts,
                    best_qualified_evidence=1. if full_ids&oracle else None,
                    qualified_per_1000=1000*len(full_ids&oracle)/evaluations, accepts_per_1000=1000*accepts/evaluations,
                    modeled_service_units=work, compute_per_finalist=work/8,
                    compute_per_accept=work/accepts if accepts else None,
                    coverage=len({int(p['candidate_id'])//16 for p in full}),
                    regions_per_1000=1000*len({int(p['candidate_id'])//16 for p in proposed})/evaluations,
                    wall_seconds=time.perf_counter()-started))
    report=dict(protocol='adaptive-evidence-v2', controls=controls, learning=learning, discovery=discovery,
        defaults=dict(temporal_learning='off', adaptive_keep='disabled'),
        limitations='Synthetic oracle recall is identifiable; historical counterfactual recall is not. Synthetic wall time is Python model overhead, not a backtest speedup. Learning uses sparse selected audits, overlapping windows never multiply confidence. Rung duration experiments have equal evaluation counts but different modeled duration-work budgets; no equal-CPU performance claim.')
    save(Path(directory)/'adaptive_evidence.json', report)
    return report


def compare_methods(pools, evaluate, grid, features, directory, seed, batch_size, budget, identity, audit_evaluate=None):
    """Each arm gets the same proposal batches, warmup and evaluation count.

    Only selection differs. No model sees another arm's labels or winner audit.
    Checkpoint selected plans before evaluating them, including incomplete batches.
    """
    from optimize import _select_surrogate_candidates
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    manifest = dict(version=1, seed=seed, batch_size=batch_size, budget=budget,
                    features=features, identity=identity, pools_hash=signature(pools), audit_enabled=audit_evaluate is not None)
    path = directory / 'manifest.json'
    if path.exists() and json.loads(path.read_text()) != manifest:
        raise ValueError('Experiment settings differ from the saved manifest; choose a new output directory')
    save(path, manifest)
    summaries = {}
    methods = ['single_stage', 'two_stage', 'random']
    random.Random(seed).shuffle(methods)  # Avoid always warming caches in the same arm.
    for method in methods:
        checkpoint = directory / (method + '.json')
        state = json.loads(checkpoint.read_text()) if checkpoint.exists() else dict(rows=[], batches=[], seconds=0.0)
        for round_index, pool in enumerate(pools):
            if len(state['rows']) >= budget:
                break
            completed_before = round_index * batch_size
            count = min(batch_size, budget-completed_before)
            if len(state['rows']) >= completed_before+count:
                continue
            started = time.perf_counter()
            if len(state['batches']) <= round_index:
                if method == 'random' or completed_before < features['surrogate_min_samples']:
                    chosen, metadata = pool[:count], {'enabled':False, 'reason':'random' if method == 'random' else 'shared_warmup'}
                else:
                    history = [{**row, 'learning_score': row['label']} for row in state['rows'] if not row.get('error')]
                    with contextlib.redirect_stdout(io.StringIO()):
                        chosen, metadata = _select_surrogate_candidates(pool, history, count, tuple(grid), grid,
                            {**features, 'surrogate_model':method, 'stagnation_random_boost':0.0}, seed+round_index)
                if len(chosen) != count:
                    raise ValueError('Insufficient unique proposals for an equal-budget comparison')
                state['batches'].append(dict(params=chosen, selection=metadata))
                save(checkpoint, state)
            chosen = state['batches'][round_index]['params']
            while len(state['rows']) < completed_before + count:
                position = len(state['rows']) - completed_before
                params = chosen[position]
                row = evaluate(params)
                state['rows'].append({**row, 'params':params,
                    'candidate_id':f'c{round_index+1:06d}-{position+1:06d}'})
                state['seconds'] += time.perf_counter()-started
                save(checkpoint, state)
                started = time.perf_counter()
            print(f'{method} seed={seed}: {len(state["rows"])}/{budget} evaluations', flush=True)
        rows = state['rows']
        eligible = [row for row in rows if row.get('eligible') and not row.get('error')]
        winner = max(eligible, key=lambda row: row['objective_score'], default=None)
        if audit_evaluate is not None and 'audit' not in state:
            # Reserve one additional backtest for every arm, even when its
            # search found no eligible winner; never use this label for fitting.
            chosen = winner or rows[0]
            state['audit'] = dict(candidate_basis='eligible_winner' if winner else 'fallback_first_candidate',
                                  params=chosen['params'], observation=audit_evaluate(chosen['params']))
            save(checkpoint,state)
        summaries[method] = dict(evaluations=len(rows), eligible_candidates=len(eligible),
            positive_eligible_candidates=sum((row['result'].get('total_profit_percent') or 0)>0 for row in eligible),
            errors=sum(bool(row.get('error')) for row in rows), elapsed_seconds=state['seconds'],
            seconds_per_eligible=state['seconds']/len(eligible) if eligible else None,
            best_objective_score=winner['objective_score'] if winner else None,
            winner=winner, audit=state.get('audit'), total_backtests=len(rows)+int('audit' in state),
            learned_batches=sum(batch['selection'].get('enabled',False) for batch in state['batches']),
            two_stage_batches=sum(batch['selection'].get('model') == 'two_stage_extra_trees' for batch in state['batches']))
    save(directory/'comparison.json', summaries)
    return summaries


def sensitivity_neighbors(center, grid, adapter, base, fraction=.05):
    """One parameter at a time; respect bounds, integer types and validation."""
    seen = {signature(center)}
    output = []
    continuous = getattr(adapter.module, 'ALLOW_CONTINUOUS_REFINEMENT', True)
    for key, options in grid.items():
        if key not in center or len(set(options)) < 2:
            continue
        value = center[key]
        numeric = isinstance(value, (int,float)) and not isinstance(value,bool)
        numeric = numeric and all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in options)
        if numeric and continuous:
            step = max(1, round(abs(value)*fraction)) if isinstance(value,int) else max(abs(value), (max(options)-min(options))*.01, 1e-8)*fraction
            proposals = [v for v in (value-step,value+step) if min(options) <= v <= max(options)]
        else:
            # Categorical alternatives are explicit rather than numeric interpolation.
            if numeric:
                ordered = sorted(set(options))
                proposals = ([max(v for v in ordered if v < value)] if any(v < value for v in ordered) else [])
                proposals += ([min(v for v in ordered if v > value)] if any(v > value for v in ordered) else [])
            else:
                proposals = [v for v in options if v != value]
        for proposed in proposals:
            candidate = adapter.canonicalize_candidate({**center,key:proposed},base)
            identity = signature(candidate)
            if identity not in seen and adapter.validate_candidate({**base,**candidate}):
                changed = [k for k in center if candidate.get(k) != center[k]]
                if changed != [key]:
                    continue  # Canonicalization must not silently change other axes.
                output.append(dict(parameter=key, before=value, after=candidate[key], params=candidate))
                seen.add(identity)
    return output


def sensitivity_summary(center, observations, drop_fraction=.25):
    reference = _finite_number((center.get('result') or {}).get('total_profit_percent'))
    known = [row for row in observations if not row.get('error') and
             _finite_number((row.get('result') or {}).get('total_profit_percent')) is not None]
    failures = []
    for row in known:
        value = row['result']['total_profit_percent']
        failed = ((reference-value)/max(abs(reference),1.0) >= drop_fraction if reference is not None else False)
        failed = failed or (bool(center.get('eligible')) and not row.get('eligible'))
        failures.append(failed)
    rate = sum(failures)/len(known) if known else None
    enough = reference is not None and len(known)>=4 and len(known)>=.8*len(observations)
    viable = bool(center.get('eligible')) and reference is not None and reference > 0
    return dict(status='insufficient_evidence' if not enough else 'baseline_not_viable' if not viable else 'fragile' if rate>=.3 else 'fragility_not_detected',
        center_eligible=bool(center.get('eligible')), center_profitable=reference is not None and reference>0,
        center_return_percent=reference, tested_neighbors=len(observations), measured_neighbors=len(known),
        tested_parameters=sorted({row['parameter'] for row in observations if 'parameter' in row}),
        failed_neighbors=sum(failures), failure_rate=rate,
        worst_return_percent=min(row['result']['total_profit_percent'] for row in known) if known else None,
        median_return_percent=statistics.median(row['result']['total_profit_percent'] for row in known) if known else None,
        drop_fraction=drop_fraction, return_scale_floor_percentage_points=1.0,
        scope='local one-at-a-time measured sensitivity; not joint robustness or OOS validation')


def run_sensitivity(center, neighbors, evaluate, path, identity):
    path = Path(path)
    manifest = dict(identity=identity, center=center, neighbors=neighbors)
    stamp = signature(manifest)
    state = json.loads(path.read_text()) if path.exists() else dict(manifest_hash=stamp, center=None, rows=[])
    if state['manifest_hash'] != stamp:
        raise ValueError('Sensitivity settings changed; use a new output directory')
    if state['center'] is None:
        state['center'] = evaluate(center)
        save(path,state)
    for neighbor in neighbors[len(state['rows']):]:
        state['rows'].append({**neighbor,**evaluate(neighbor['params'])})
        save(path,state)
    state['summary'] = sensitivity_summary(state['center'],state['rows'])
    save(path,state)
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['compare','sensitivity'])
    parser.add_argument('campaign',type=Path)
    parser.add_argument('--output-dir',type=Path,required=True,help='Separate experiment directory; reuse to resume')
    parser.add_argument('--budget',type=int,default=128,help='Backtests per method per seed, including warmup')
    parser.add_argument('--batch-size',type=int,default=16)
    parser.add_argument('--seeds',type=int,nargs='+',default=[42,43,44])
    parser.add_argument('--warmup',type=int,default=32)
    parser.add_argument('--trees',type=int,default=16)
    parser.add_argument('--start',help='Optional search-window override; date or candle index')
    parser.add_argument('--end',help='Optional search-window override; date or candle index')
    parser.add_argument('--audit-start',help='Comparison winner audit start; defaults to saved Validation')
    parser.add_argument('--audit-end',help='Comparison winner audit end; defaults to saved Validation')
    parser.add_argument('--top',type=int,default=3)
    parser.add_argument('--fraction',type=float,default=.05)
    args = parser.parse_args(argv)
    if min(args.budget,args.batch_size,args.trees,args.top) <= 0 or args.warmup < 4 or not 0 < args.fraction <= .5:
        parser.error('Budgets/counts must be positive, warmup >= 4 and fraction in (0, .5]')
    if args.mode == 'compare' and args.budget <= args.warmup:
        parser.error('Budget must exceed warmup to exercise learned selection')
    import optimize
    from optimizer_candidates import SmartCandidateGenerator
    from optimizer_evidence import profit_evidence
    from optimizer_policy import apply_directional_gate, required_directional_trades
    source = json.loads((args.campaign/'auto_state.json').read_text(encoding='utf-8'))
    config = source['config']
    if args.output_dir.resolve() == args.campaign.resolve() or args.campaign.resolve() in args.output_dir.resolve().parents:
        parser.error('Choose an output directory outside the source campaign')
    grid, base = config['parameter_grid'], config.get('base_tune',{})
    window = list(config['ranges']['discovery' if args.mode == 'compare' else 'final'])
    for index, value in enumerate((args.start,args.end)):
        if value is not None:
            window[index] = int(value) if value.isdigit() else value
    previous = {key:os.environ.get(key) for key in ('BTE_DATA_FILE','BTE_TIMEFRAME')}
    previous_market = (optimize._ACTIVE_MARKET_DATA_SOURCE, optimize._ACTIVE_CANDLES_PER_YEAR)
    try:
        if config.get('data_file'):
            os.environ['BTE_DATA_FILE'] = config['data_file']
        os.environ['BTE_TIMEFRAME'] = config.get('timeframe') or 'auto'
        adapter = optimize._adapter_from_spec(config['strategy'])
        market_args = SimpleNamespace(data_file=config.get('data_file'),strategy=config['strategy'])
        optimize._activate_strategy_market_data(market_args,adapter)
        candles = optimize._range_candle_count(*window)
        if candles <= 0:
            raise ValueError('Experiment window must contain candles')
        warmup = adapter.maximum_optimizer_warmup(grid,base)
        minimum = config.get('minimum_trades',0)
        if source.get('optimizer_features',{}).get('minimum_trades_policy') == 'duration':
            minimum = optimize.duration_trade_requirement(minimum,candles,optimize._range_candle_count(*config['ranges']['discovery']))
        minimum = max(minimum,optimize.daily_trade_requirement(source,candles))
        directional = required_directional_trades(config['strategy'],candles,optimize._range_candle_count(*config['ranges']['final']))
        data = Path(config.get('data_file') or adapter.data_file)
        digest = hashlib.sha256()
        with data.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):
                digest.update(chunk)
        code_hash = signature({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.glob('*.py')})
        identity = dict(strategy=adapter.identifier, config=config, window=window,data_sha256=digest.hexdigest(),
                        code_hash=code_hash, indicator_warmup=warmup, minimum_trades=minimum,
                        required_directional_trades=directional, scope='saved selection data, not independent market OOS')
        def evaluate_window(params, bounds):
            count = optimize._range_candle_count(*bounds)
            required = config.get('minimum_trades',0)
            if source.get('optimizer_features',{}).get('minimum_trades_policy') == 'duration':
                required = optimize.duration_trade_requirement(required,count,optimize._range_candle_count(*config['ranges']['discovery']))
            required = max(required,optimize.daily_trade_requirement(source,count))
            side_required = required_directional_trades(config['strategy'],count,optimize._range_candle_count(*config['ranges']['final']))
            _,_,result,seconds,error = optimize._evaluate_candidate(0,params,base,*bounds,
                use_indicator_warmup=config.get('indicator_warmup',True),strategy_spec=adapter.identifier,
                research=True,indicator_warmup_candles=warmup)
            score = optimize._objective_score(result,required,config.get('maximum_allowed_drawdown'))
            row = dict(params=params,result=result or {},objective_score=_finite_number(score),error=error,seconds=seconds)
            apply_directional_gate(row,side_required,base)
            row['eligible'] = row['objective_score'] is not None and not error
            row['label'] = profit_evidence(row['result']) if row['eligible'] else 0.0
            return row
        def evaluate(params):
            return evaluate_window(params,window)
        if args.mode == 'compare':
            audit_window = list(config['ranges']['validation'])
            for index,value in enumerate((args.audit_start,args.audit_end)):
                if value is not None:
                    audit_window[index] = int(value) if value.isdigit() else value
            if optimize._range_candle_count(*audit_window)<=0:
                raise ValueError('Audit window must contain candles')
            search_bounds = [optimize._bound_index(value) for value in window]
            audit_bounds = [optimize._bound_index(value) for value in audit_window]
            if max(search_bounds[0],audit_bounds[0]) < min(search_bounds[1],audit_bounds[1]):
                raise ValueError('Comparison audit and search windows must not overlap')
            identity['audit_window'] = audit_window
            features = dict(surrogate_min_samples=args.warmup,surrogate_trees=args.trees,
                            surrogate_max_samples=10000,learning_target='profit-evidence')
            reports = {}
            for seed in dict.fromkeys(args.seeds):
                generator = SmartCandidateGenerator(grid,seed=seed,baseline_params=base,strategy_adapter=adapter)
                proposals = generator.generate(args.budget*8)
                if len(proposals)<args.budget:
                    raise ValueError('Grid exhausted before equal per-method budgets could be allocated')
                pools = []
                cursor = 0
                for begin in range(0,args.budget,args.batch_size):
                    end = min(args.budget,begin+args.batch_size)
                    boundary = len(proposals)*end//args.budget
                    pools.append(proposals[cursor:boundary]);cursor=boundary
                reports[str(seed)] = compare_methods(pools,evaluate,grid,features,args.output_dir/f'seed_{seed}',
                                                     seed,args.batch_size,args.budget,identity,
                                                     audit_evaluate=lambda params:evaluate_window(params,audit_window))
            aggregate = {}
            for method in ('single_stage','two_stage','random'):
                values = [report[method] for report in reports.values()]
                scores = [v['best_objective_score'] for v in values if v['best_objective_score'] is not None]
                aggregate[method] = dict(seeds=len(values), seeds_with_eligible_winner=len(scores),
                    median_best_objective_score=statistics.median(scores) if scores else None,
                    median_eligible_candidates=statistics.median(v['eligible_candidates'] for v in values),
                    audited_winners_passing=sum(v['audit']['candidate_basis']=='eligible_winner' and v['audit']['observation']['eligible'] for v in values),
                    audited_profitable_eligible_winners=sum(v['audit']['candidate_basis']=='eligible_winner' and v['audit']['observation']['eligible'] and
                        (_finite_number(v['audit']['observation']['result'].get('total_profit_percent')) or 0)>0 for v in values),
                    two_stage_batches_total=sum(v['two_stage_batches'] for v in values),
                    total_backtests=sum(v['total_backtests'] for v in values))
            save(args.output_dir/'comparison.json',dict(protocol='same proposal stream, budgets, gates and warmup; independent histories; selection-stage comparison plus one disjoint winner audit per arm, not full Auto funnel',
                comparison_status='measured' if aggregate['two_stage']['two_stage_batches_total'] else 'inconclusive_two_stage_not_trained',
                identity=identity, seeds=reports, aggregate=aggregate))
        else:
            hall = json.loads((args.campaign/'hall_of_fame.json').read_text(encoding='utf-8'))
            root_manifest = dict(identity=identity, top=args.top, fraction=args.fraction,
                candidates=[row.get('candidate_id') for row in hall[:args.top]])
            path = args.output_dir/'manifest.json'
            if path.exists() and json.loads(path.read_text()) != root_manifest:
                raise ValueError('Sensitivity source winners/settings changed; choose a new output directory')
            save(path,root_manifest)
            if not hall:
                raise ValueError('No finalists available for sensitivity testing')
            summaries=[]
            for rank,row in enumerate(hall[:args.top],1):
                center = dict(row.get('effective_params') or row['params'])
                neighbors = sensitivity_neighbors(center,grid,adapter,base,args.fraction)
                report = run_sensitivity(center,neighbors,evaluate,args.output_dir/f'rank_{rank:03d}.json',identity)
                summaries.append(dict(rank=rank,candidate_id=row.get('candidate_id'),**report['summary']))
                print(f'Sensitivity rank {rank}: {report["summary"]["status"]} ({len(neighbors)} neighbors)',flush=True)
            save(args.output_dir/'sensitivity.json',summaries)
    finally:
        optimize._ACTIVE_MARKET_DATA_SOURCE, optimize._ACTIVE_CANDLES_PER_YEAR = previous_market
        for key,value in previous.items():
            if value is None:os.environ.pop(key,None)
            else:os.environ[key]=value


def synthetic_intelligence_benchmark(directory, seeds=(11, 29, 47), budget=128):
    """Known broad region and date-specific spike; equal synthetic evaluation cost.

    Every candidate receives one fixed-window observation plus 12 shared temporal
    observations. This is an optimizer regression, never a financial return claim.
    Reuses production generator, surrogate, mutation guidance and audit aggregation.
    """
    from optimizer_candidates import SmartCandidateGenerator
    from optimizer_evidence import profit_evidence
    from optimizer_learning import _learn_mutation_guidance
    from optimizer_temporal import TemporalPolicy, aggregate_temporal, calendar_windows
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    grid = {'x': list(range(41)), 'y': list(range(41))}
    adapter = SimpleNamespace(default_values=lambda base=None: {'x':0,'y':0, **(base or {})},
        canonicalize_candidate=lambda p,b: dict(p), validate_candidate=lambda p: True,
        module=SimpleNamespace(OPTIMIZER_MUTATION_BUNDLES=(('x','y'),)))
    policy = TemporalPolicy()
    windows = calendar_windows('2023-01-01', '2026-01-01', 12, 987, 3, 9)
    def evaluate(params):
        x, y = params['x'], params['y']
        distance = max(abs(x-20), abs(y-20))
        broad = distance <= 8
        spike = x == y == 35
        raw = 450. if spike else 10. - distance/2
        returns = ([90,-35,-20,80,-40,75,-30,100,-45,60,-25,95] if spike else
                   [10.-distance + (i%3-1)*.5 for i in range(12)])
        rows = [dict(window_id=i, start=w['start'], end=w['end'], objective_score=value,
                     result=dict(score=value, total_profit_percent=value, maximum_drawdown=-5.,
                                 closed_trades=80, liquidations=0, monthly_returns=[value/100]))
                for i, (w,value) in enumerate(zip(windows, returns))]
        evidence = aggregate_temporal(rows, 12, policy)
        label = statistics.fmean(profit_evidence(r['result']) for r in rows)
        return dict(label=label, eligible=evidence['status']=='ACCEPT', objective_score=label,
                    result={'total_profit_percent': raw}, error=None, temporal=evidence,
                    known_robust_region=broad, fixed_window_spike=spike)
    runs = []
    for seed in seeds:
        generator = SmartCandidateGenerator(grid, seed=seed, strategy_adapter=adapter)
        pools = [generator.generate(128) for _ in range(math.ceil(budget/32))]
        # Same spike observation in each arm's shared warmup, an explicit control.
        for pool in pools:
            pool[:] = [p for p in pool if p != {'x':35,'y':35}]
        pools[0][0] = {'x':35,'y':35}
        features = dict(surrogate_min_samples=32, surrogate_trees=8,
                        surrogate_max_samples=512, learning_target='profit-evidence', exploration_floor=True)
        with contextlib.redirect_stdout(io.StringIO()):
            comparison = compare_methods(pools, evaluate, grid, features, directory/str(seed),
                                         seed, 32, budget, {'benchmark':'broad-temporal-v1'})
        method_rows = {method: json.loads((directory/str(seed)/(method+'.json')).read_text())['rows']
                       for method in comparison}
        times = {method: result['elapsed_seconds'] for method, result in comparison.items()}
        for guided in (False, True):
            name = 'smart_mutation_guidance' if guided else 'current_smart'
            generator = SmartCandidateGenerator(grid, seed=seed, strategy_adapter=adapter)
            rows, elites = [], []
            started = time.perf_counter()
            for batch in range(math.ceil(budget/32)):
                proposals = generator.generate_auto(min(32, budget-len(rows)), elites=elites)
                if not proposals:
                    raise AssertionError('Synthetic candidate pool unexpectedly exhausted')
                for params in proposals:
                    rows.append({**evaluate(params), 'params':params,
                                 'candidate_id':f'c{batch+1:06d}-{len(rows):06d}'})
                elites = sorted([dict(r, learning_score=r['label']) for r in rows],
                                key=lambda r:r['label'], reverse=True)[:8]
                if guided:
                    generator.mutation_guidance = _learn_mutation_guidance(
                        [dict(r, learning_score=r['label']) for r in rows], tuple(grid), grid)
            method_rows[name], times[name] = rows, time.perf_counter()-started
        for method, rows in method_rows.items():
            qualified = [r for r in rows if r['eligible']]
            first = lambda predicate: next((i+1 for i,r in enumerate(rows) if predicate(r)), None)
            raw_winner = max(rows, key=lambda r:r['result']['total_profit_percent'])
            winner = max(qualified, key=lambda r:r['label'], default=None)
            runs.append(dict(seed=seed, method=method, candidate_evaluations=len(rows),
                synthetic_backtests=len(rows)*13, qualified=len(qualified),
                qualified_per_1000_backtests=1000*len(qualified)/(13*len(rows)),
                finalist_rate=len(qualified)/len(rows), first_qualified=first(lambda r:r['eligible']),
                first_known_robust_region=first(lambda r:r['known_robust_region']),
                canonical_unique_ratio=len({signature(r['params']) for r in rows})/len(rows),
                regions_covered=len({(r['params']['x']//5,r['params']['y']//5) for r in rows}),
                finalist_regions=len({(r['params']['x']//5,r['params']['y']//5) for r in qualified}),
                wall_seconds=times[method], best_qualified_evidence=winner['label'] if winner else None,
                fixed_window_winner=raw_winner['params'], fixed_window_winner_temporal_status=raw_winner['temporal']['status'],
                accepted_winner=winner['params'] if winner else None))
    control = dict(stable=evaluate({'x':20,'y':20}), date_spike=evaluate({'x':35,'y':35}),
                   negative=evaluate({'x':0,'y':0}))
    from optimize import _select_surrogate_candidates
    floor_comparison = []
    for seed in seeds:
        for enabled in (False, True):
            with contextlib.redirect_stdout(io.StringIO()):
                chosen, metadata = _select_surrogate_candidates(
                    [{'x':i} for i in range(50,90)],
                    [dict(params={'x':i}, learning_score=i/40) for i in range(40)],
                    12, ('x',), {'x':list(range(1001))},
                    dict(surrogate_min_samples=4,surrogate_trees=4,exploration_floor=enabled), seed)
            floor_comparison.append(dict(seed=seed, exploration_floor=enabled, evaluations=len(chosen),
                actual_sources=metadata['actual_selection_counts'],
                canonical_unique=len({p['x'] for p in chosen}),
                within_bucket_regions=len({p['x']//5 for p in chosen}),
                qualified=sum(50 <= p['x'] <= 89 for p in chosen)))
    report = dict(protocol='synthetic-broad-temporal-v1', budget=budget, seeds=list(seeds),
                  windows=windows, runs=runs, controls=control, exploration_floor_comparison=floor_comparison,
                  limitations='Synthetic objective and complete per-candidate temporal labels; not a live campaign performance claim.')
    save(directory/'benchmark.json', report)
    return report


if __name__ == '__main__':
    main()
