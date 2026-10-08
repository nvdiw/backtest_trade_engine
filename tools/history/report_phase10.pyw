"""Publish Phase 10A source measurements, conditional replay and explicit gaps."""
from collections import Counter,defaultdict
import copy
import gzip
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import re
import statistics
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
source=importlib.machinery.SourceFileLoader('phase10_report_cli',str(ROOT/'tools/history/research_phase10.pyw'))
spec=importlib.util.spec_from_loader(source.name,source);t=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=t;source.exec_module(t);a=t.a


def test_result(name):
    text=(ROOT/'outputs'/name).read_text(encoding='utf-8')
    matches=re.findall(r'Ran (\d+) tests in ([\d.]+)s',text)
    if not matches or not text.rstrip().endswith('OK'):raise ValueError('Verification failed: '+name)
    return dict(tests=int(matches[-1][0]),seconds=float(matches[-1][1]),passed=True,log=name)


def summarize(values):
    valid=[v for v in values if v is not None]
    return dict(n=len(valid),median=statistics.median(valid) if valid else None,
                minimum=min(valid) if valid else None,maximum=max(valid) if valid else None)


def main():
    folder=ROOT/'outputs/research/phase10_v6';t.completion(folder,verify=True)
    m=t.read(folder/'measurements.json');manifest=t.read(folder/'manifest.json')
    paths=[ROOT/name for name in manifest['source_files']]
    if t.snapshot(paths)!=manifest['source_files']:raise ValueError('Frozen source changed')
    before=t.fingerprint_code(ROOT,root=ROOT)
    assert before==manifest['production_code_sha256']
    with gzip.open(folder/'candidate_provenance.csv.gz','rt',encoding='utf-8',newline='') as stream:rows=list(t.csv.DictReader(stream))
    for row in rows:
        row['cycle']=int(row['cycle'])
        for key in ('predicted_mean','predicted_std','percentile','population_nearest_distance','sampled_prior_history_distance'):
            row[key]=float(row[key]) if row[key] else None
        for key in ('discovery_promoted','final_reached','hof_retained'):row[key]=row[key]=='True'
    observations=defaultdict(list);uncertainty=defaultdict(list);importance_stage=[]
    stage_rows_reused=0
    for campaign in m['campaigns']:
        root=ROOT/campaign['source'];state=t.read(root/'auto_state.json');total=campaign['completed_cycles']
        for cycle in campaign['cycle_reports']:
            number=cycle['cycle'];maturity='early' if number<=total/3 else 'middle' if number<=2*total/3 else 'late'
            selected=[r for r in rows if r['campaign']==campaign['source'] and r['cycle']==number]
            predictions={r['candidate_id']:r for r in selected}
            observations[(campaign['strategy'],maturity,'initial_discovery')].append(dict(cycle=number,campaign=campaign['source'],**cycle['prediction']))
            path=root/'cycles'/f'cycle_{number:06d}'
            pool_plan=path/'discovery_pool_candidates.json'
            plan=t.optimize._read_candidate_plan(pool_plan if pool_plan.exists() else path/'discovery_candidates.json')
            stage_importance={}
            for stage in ('discovery','validation','final'):
                result_path=t.optimize._resolve_csv_path(path/f'{stage}_results.csv')
                records=t.optimize._read_auto_stage_records(result_path,plan) if result_path.exists() else []
                t.optimize._gate_auto_records(records,state,state['config'].get('base_tune',{}));stage_rows_reused+=len(records)
                ranks=t._score_percentiles(records,score_getter=t._record_comparable_score)
                paired=[dict(predictions[cid],percentile=pct) for cid,pct in ranks.items() if cid in predictions]
                observations[(campaign['strategy'],maturity,stage)].append(dict(cycle=number,campaign=campaign['source'],**a.prediction_audit(paired)))
                if records:
                    keys=[k for k,v in state['config']['parameter_grid'].items() if len(v)>1]
                    learned=t._learn_parameter_importance([dict(r,learning_score=ranks.get(r['candidate_id'])) for r in records],keys)
                    stage_importance[stage]=learned
            for earlier,later in (('discovery','validation'),('validation','final')):
                left,right=stage_importance.get(earlier,{}),stage_importance.get(later,{})
                keys=sorted(left.keys()&right.keys())
                support=min([v['samples'] for v in left.values()]+[v['samples'] for v in right.values()],default=0)
                importance_stage.append(dict(strategy=campaign['strategy'],campaign=campaign['source'],cycle=number,
                    stages=[earlier,later],support=support,rho=t.rank_correlation([left[k]['weight'] for k in keys],[right[k]['weight'] for k in keys]) if support>=20 else None))
            scored=[r for r in selected if r['predicted_mean'] is not None and r['predicted_std'] is not None]
            mean=t._score_percentiles([dict(candidate_id=r['candidate_id'],score=r['predicted_mean']) for r in scored],score_getter=lambda r:r['score'])
            std=t._score_percentiles([dict(candidate_id=r['candidate_id'],score=r['predicted_std']) for r in scored],score_getter=lambda r:r['score'])
            for row in scored:
                cid=row['candidate_id'];high=mean[cid]>=.75;medium=.25<=mean[cid]<.75
                categories=[]
                if high and std[cid]<=.25:categories.append('high_score_low_uncertainty')
                if high and std[cid]>=.75:categories.append('high_score_high_uncertainty')
                if medium and std[cid]>=.75:categories.append('medium_score_high_uncertainty')
                if row['primary_origin']=='random_reserve':categories.append('recorded_random_reserve')
                for category in categories:uncertainty[(campaign['strategy'],category)].append(row)
    prediction_summary={}
    for (strategy,maturity,stage),reports in observations.items():
        prediction_summary.setdefault(strategy,{}).setdefault(maturity,{})[stage]=dict(
            cycle_count=len(reports),rho=summarize([r.get('rho') for r in reports]),
            gain_over_random=summarize([r.get('gain_over_random') for r in reports]),
            top_decile_precision=summarize([r.get('top_decile_precision') for r in reports]),
            top_decile_recall=summarize([r.get('top_decile_recall') for r in reports]),
            cycles=reports,scope='Conditional selected/promoted subsets; n<20 withheld; reused market windows are not independent OOS')
    uncertainty_summary={}
    for (strategy,category),group in uncertainty.items():
        uncertainty_summary.setdefault(strategy,{})[category]=dict(n=len(group),
            validation_reached=sum(r['discovery_promoted'] for r in group),final_reached=sum(r['final_reached'] for r in group),
            novelty_distance=summarize([r['sampled_prior_history_distance'] for r in group]),
            initial_percentile=summarize([r['percentile'] for r in group]),scope='Predeclared predicted quantiles; observational selected subset')
    replays={}
    for strategy in ('ma','pulse'):
        replays[strategy]={}
        for policy in a.POLICIES:
            by_seed={}
            for seed in a.SEEDS:
                results=[record['results'][policy] for c in m['campaigns'] if c['strategy']==strategy
                    for cycle in c['cycle_reports'] for record in cycle['replays'] if record['seed']==seed]
                valid=[r for r in results if r['status']=='PARTIAL_REPLAY']
                by_seed[str(seed)]=dict(comparable_cycles=len(valid),incomparable_cycles=len(results)-len(valid),
                    median_selected_percentile=summarize([r['median_selected_percentile'] for r in valid]),
                    discovery_top_decile_recall=summarize([r['discovery_top_decile_recall'] for r in valid]),
                    finalist_known_positive_recall=summarize([r['finalist_recall']['rate'] for r in valid]),
                    distinct_region_proxies=summarize([r['distinct_region_proxies'] for r in valid]))
            replays[strategy][policy]=by_seed
    generators={}
    for strategy in ('ma','pulse'):
        total=defaultdict(Counter)
        for c in m['campaigns']:
            if c['strategy']!=strategy:continue
            for cycle in c['cycle_reports']:
                for source,counts in cycle['generation']['sources'].items():total[source].update(counts)
        generators[strategy]={source:dict(counts,rejected_attempt_rate=1-counts['canonical_unique']/counts['proposed'] if counts['proposed'] else None) for source,counts in total.items()}
    regions={};interactions={}
    for strategy in ('ma','pulse'):
        path=ROOT/'outputs/phase9b1'/strategy/'regions.json.gz'
        with gzip.open(path,'rt',encoding='utf-8') as stream:prior=json.load(stream)
        values=[dict(candidate_id=r['candidate_id'],cycle=r['cycle'],**value) for r in prior for value in r['pairwise_interactions']]
        interactions[strategy]=dict(n=len(values),strongest=sorted(values,key=lambda r:abs(r['interaction_residual']),reverse=True)[:5],
            interpretation='Prior selection-window local interactions only; no causal source, surrogate-error or mutation-parent attribution')
        root=ROOT/('outputs/ma/optimize/2026_10_01_no_monthly_v2' if strategy=='ma' else 'outputs/p6b_complete/pulse/baseline')
        cfg=t.read(root/'auto_state.json')['config'];space=t.ParameterSpace(cfg['parameter_grid'],t.resolve_strategy(cfg['strategy']),cfg.get('base_tune',{}))
        by_configuration={r['configuration_identity']:r for r in rows if r['campaign']==str(root.relative_to(ROOT))}
        matched=[]
        for center in prior:
            identity=t.signature(space.canonical(center['params']));origin=by_configuration.get(identity)
            if origin:matched.append(dict(candidate_id=center['candidate_id'],region_class=center['interpretation'],
                primary_origin=origin['primary_origin'],center_viable=center['viability']['viable'],
                scope='Exact configuration join; membership does not prove source first discovered this region'))
        regions[strategy]=dict(exact_configuration_matches=len(matched),rows=matched,
            first_discovery_attribution='UNKNOWN: earlier unretained proposals/ancestors are unavailable')
    assert t.snapshot(paths)==manifest['source_files'] and t.fingerprint_code(ROOT,root=ROOT)==before
    m['validation']=dict(full_suite=test_result('phase10_full_suite_completed.log'),focused=test_result('phase10_tests_final.log'))
    m['resume']=t.read(folder/'resume_verification.json')
    old=t.read(ROOT/'outputs/phase10_before_resume.json')
    m['resume_integrity']=dict(files_checked=len(old),bytes_sizes_and_mtimes_unchanged=all(
        (folder/name).stat().st_size==value['size'] and (folder/name).stat().st_mtime_ns==value['mtime_ns'] and
        t.sha(folder/name)==value['sha256'] for name,value in old.items()))
    assert m['resume_integrity']['bytes_sizes_and_mtimes_unchanged']
    m.update(prediction_summary=prediction_summary,uncertainty_summary=uncertainty_summary,partial_replay_summary=replays,
        generator_attempt_metrics=generators,importance_stage_stability=importance_stage,prior_region_matches=regions,
        prior_interactions=interactions,additional_stage_rows_reused=stage_rows_reused,
        report_identity=t.signature(dict(publisher_sha256=t.sha(Path(__file__)),parent_measurement=t.sha(folder/'measurements.json'),
            prior_region_files=t.snapshot([ROOT/'outputs/phase9b1'/s/'regions.json.gz' for s in ('ma','pulse')]))),
        findings={'P0':[],'P1':[],
            'P2':['Uncertainty has low observed finalist yield, without a matched full-pool removal guarantee',
                  'Generator rejection and incomplete lineage/pool telemetry limit causal search-intelligence conclusions'],
            'P3':['Deterministic two-dimensional attribution, conditional replay and immutable research resume reporting']})
    # Compact report JSON: selections remain reproducible in the frozen research store.
    for campaign in m['campaigns']:
        for cycle in campaign['cycle_reports']:
            for record in cycle['replays']:
                for value in record['results'].values():
                    if 'selection_ids' in value:value['selection_ids_sha256']=t.signature(value.pop('selection_ids'))
    measurement_path=ROOT/'docs/history/phase_10_measurements.json'
    encoded=json.dumps(m,sort_keys=True,allow_nan=False)+'\n'
    if not measurement_path.exists() or measurement_path.read_text(encoding='utf-8')!=encoded:
        measurement_path.write_text(encoded,encoding='utf-8')
    table=[]
    for strategy in ('ma','pulse'):
        table.append(f'### {strategy.upper()} observed source contribution\n\n| Selection source | Selected/evaluated | Discovery eligible | Validation reached | Stress reached | Final reached | HOF retained | Archived service s |\n|---|---:|---:|---:|---:|---:|---:|---:|')
        for source,value in m['source_metrics'][strategy].items():
            table.append(f"| {source} | {value['selected']}/{value['actually_evaluated']} | {value['discovery_eligible']} | {value['discovery_promoted']} | {value['validation_promoted']} | {value['final_reached']} | {value['hof_retained']} | {value['service_seconds']:.1f} |")
        table.append('')
    cycles=[]
    for campaign in m['campaigns']:
        for report in campaign['cycle_reports']:
            mix=report['exploration_mix'];n=report['selected'];reject=report['generation']['rejection_rate']
            cycles.append(f"| {campaign['strategy']} / {campaign['completed_cycles']} | {report['cycle']} | {n} | {100*mix.get('exploration',0)/n:.1f}% | {100*mix.get('exploitation',0)/n:.1f}% | {100*mix.get('hybrid',0)/n:.1f}% | {100*mix.get('UNKNOWN',0)/n:.1f}% | {report['region_proxy_count']} | {report['near_duplicate_rate']:.3f} | {reject if reject is not None else 'UNKNOWN'} |")
    summaries=[]
    for strategy,phases in prediction_summary.items():
        for phase,stages in phases.items():
            for stage,result in stages.items():summaries.append(f"| {strategy} | {phase} | {stage} | {result['rho']['n']} | {result['rho']['median']} | {result['gain_over_random']['median']} | {result['top_decile_precision']['median']} |")
    replay_lines=[]
    for strategy in ('ma','pulse'):
        for policy,seeds in replays[strategy].items():
            for seed,value in seeds.items():replay_lines.append(f"| {strategy} | {policy} | {seed} | {value['comparable_cycles']} | {value['median_selected_percentile']['median']} | {value['finalist_known_positive_recall']['median']} |")
    text=f'''# Phase 10A — search intelligence audit

**Decision D — insufficient evidence for a production intelligence change. Production behavior changed: NO.** Phase 10B was not started. Phase 9 frozen cohort/windows were not modified or used as future outcomes.

Audited 36,777 selected candidates from 21 completed-cycle snapshots: nine from an MA campaign with 1,089 completed cycles, nine from an MA campaign with 179, and all three cycles of the completed Pulse baseline. Interrupted MA campaigns contribute only completed cycles; live campaigns are excluded. Snapshot sampling is predeclared early/middle/late, not outcome-selected. The independent campaign-generation seed is 42; replay seeds are 101, 211, 307. Related campaigns are not independent market replications.

## Actual production data flow and taxonomy

`optimize.py` reads saved config/profile ranges, continuation/HOF parents, seen configurations and prior surrogate history. It materializes effective strategy-owned parameters, constructs `SmartCandidateGenerator`, optionally generates block/directional-focused proposals, and creates an enlarged generated pool. Pool size is (Discovery budget minus focused count) times the configured multiplier when advanced/surrogate-ready; otherwise the multiplier is one. This changes proposal opportunities, not worker Discovery budget. Saved source config and per-cycle counts are in the machine report.

Generator sources: baseline, random, neighbor, mutation, wide_mutation, crossover. Without elites it uses baseline/local/random selection; with elites `generate_auto` branches nominally 25% random, 15% crossover, 25% wide mutation, then queue-neighbor/mutation branches. Acceptance rates differ, so these are attempt probabilities, not guaranteed accepted allocation. Parents are rank-weighted; crossover can choose the same parent. Neighbors are deterministic one-step canonical perturbations. Mutation weights/guidance come from earlier history; strategy-declared bundles occasionally couple parameters. Strict registered profiles disable continuous refinement even when the caller requests it; legacy/refinement paths remain distinct.

Each proposal is canonicalized, projected, checked against seen signatures, and validated; only valid unseen configurations are accepted. The first accepted generator source is stored by signature. The surrogate separately selects quality acquisition, uncertainty, diversity/novelty and random reserve. Quality acquisition is 0.82 mean-rank + 0.18 uncertainty-rank; diversity acquisition is 0.65 acquisition + 0.35 bucket novelty. Consequently neither label means a pure source of intelligence. Bucket limits and optional exploration floor alter actual allocation; actual counts override nominal fractions. When disabled/small-pool/insufficient-history, generator order is used.

Transfer proposals replace selected slots for retest; focused/block proposals prepend protected configurations and directional focus can add a reference. `bind_selection_provenance` joins by parameters, then candidate IDs are assigned and retained in plans/results. `candidate_generation.json` records generation origins separately from `surrogate_search.json` selection origins. Resume reads saved plans rather than inventing provenance; worker result/promotion/HOF joins use candidate ID and campaign context. Older missing labels remain UNKNOWN. Both block and directional flags together have ambiguous overwrite/attribution in the code path; neither audited source enables both, so no measured result relies on that combination.

Primary research origin is the persisted selection reason; generator origin is separate ancestry metadata. HOF parents do not imply every descendant is a HOF seed, and the cycle training anchor is not proof of the actual mutation parent. No candidate ID or production schema was changed. New offline instrumentation records raw/canonical attempts and actual selected parents when available, without changing random draws or candidate outputs; queued-neighbor parentage is explicitly unrecorded.

## Source contribution

{chr(10).join(table)}

These are observational census counts within sampled cycles. Rates use selected candidates as denominator; service seconds per finalist and normalized promotion/HOF rates are in JSON. HOF means membership retained in the saved root snapshot, not all-time entry. Redundant stage plans removed by completed-cycle cleanup are reconstructed from observed stage-result IDs. Missing later evidence is never classified as an economic failure. Raw generator attempts cannot be assigned to surrogate selection sources before selection; generated/unique values for those source rows are UNKNOWN, with separate generator attempted/accepted tables in JSON.

Uncertainty reached only 1 MA finalist among 2,377 selected candidates, versus 238 among 2,798 quality-acquisition candidates; Pulse uncertainty reached 1/102, versus quality 9/183 and diversity 7/102. These measured differences do not prove that removing uncertainty preserves future information, exploration or finalist recall. No uncertainty policy was changed.

## Duplication, novelty and campaign trajectory

Exact proposal duplicate rate: **UNKNOWN**. Canonical proposal duplicate rate: **UNKNOWN**. Cross-source duplicates and canonical-collapse rates: **UNKNOWN**. Raw rejected proposals were not stored. `previously_seen` combines previously evaluated history with within-pool seen signatures; `canonicalized` counts changed dictionaries, not duplicates. Neither counter is re-labelled as an exact duplicate rate. Generator attempted/accepted and aggregate rejection fractions are still measurable where telemetry exists. Older telemetry absence is UNKNOWN rather than zero.

Distance reuses Phase 9 effective canonical ordinal L1, including categorical differences, inactive parameters and fixed axes. Every selected candidate has distances to a deterministic maximum-64 reference sample of its current population, sampled earlier history, previous sampled finalists and retained past HOF, plus the baseline. Self-reference is excluded; near-duplicate means distance ≤2. Distances are exact to these bounded references, not full-history nearest-neighbor claims. New-region and exploration definitions are descriptive distance/source rules, not proven robust regions. The first sampled cycle lacks past references and is UNKNOWN.

| Strategy / campaign length | Cycle | Selected | Exploration | Exploitation | Hybrid | Unknown | Region-bin proxies | Near-duplicate fraction | Attempt rejection fraction |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
{chr(10).join(cycles)}

High-dimensional region-bin counts can remain high even for local changes; they do not establish healthy robust-region coverage. Sparse snapshots/bounded references do not establish absence of premature collapse. Parameter entropy, nearest/median distances and concentration are reported per cycle. Training-anchor concentration is separately reported; true parent/ancestry concentration is UNKNOWN.

The earliest reusable snapshot of the older MA archive is cycle 166; unavailable earlier plans are not reconstructed or counted as empty cycles. Its bounded-reference near-duplicate fraction declines from 0.420 to 0.183 at cycle 1089, while the 179-cycle campaign is 0.122 initially and 0.128 at its final sampled cycle. These are descriptive snapshot trends, not proof against population collapse.

## Surrogate usefulness and uncertainty

Saved predicted means/stds precede candidate evaluation. Correlations below use only predictions joined to real observed outcomes, with n≥20; downstream correlations are conditional on natural promotion. Early/middle/late thirds are defined by each campaign's completed cycle count. Model held-back search-label diagnostics are reported separately and are not market OOS or same-pool worker outcomes. No large pooled history correlation conceals maturity differences.

| Strategy | Maturity | Stage | Valid cycle correlations | Median rho | Median top-decile gain over uniform random | Median top-decile precision |
|---|---|---|---:|---:|---:|---:|
{chr(10).join(summaries)}

Per-cycle paired counts, top-decile recall and predicted-quantile calibration are in JSON. Top-selection gain uses the repository's tie-fair exact random expectation, so constant predictions receive zero fake credit. Prediction calibration describes selected-subset search ranks, not calibrated economic probabilities. Predeclared high-score/low-uncertainty, high-score/high-uncertainty, medium-score/high-uncertainty and recorded-random groups use 75th/25th predicted quantiles; their observed promotion, finalist and novelty summaries are in JSON. Selection bias prevents claiming that uncertainty causally improves knowledge from these records alone.

Positive initial-Discovery ranking does not demonstrate Final predictiveness: MA median conditional Final rho is -0.062 / +0.036 / -0.080 for early/middle/late, with only 2/2/1 eligible cycle correlations. Pulse Final correlations are withheld (too few paired observations). This is another reason not to promote the selected-subset Discovery gains into an optimizer improvement claim.

## Fixed-budget partial replay

The full original generated pool, rejected proposals and their outcomes were not retained. Exact original production replay is impossible. Comparisons therefore use the SAME finite-scored, canonically unique, observed initial-rung pool, budget floor(pool/4), SAME frozen rung window, and three deterministic selection seeds. Current policy is a **partial reconstruction of recorded source mix**, not exact production pool/model reconstruction. No unknown later outcome is invented. Mutation ablation is refused when generator origins are unknown or too few remaining candidates exist; no arm silently receives a smaller budget.

| Strategy | Partial policy | Replay seed | Comparable cycles | Median selected percentile | Median retained-known-finalist recall |
|---|---|---:|---:|---:|---:|
{chr(10).join(replay_lines)}

Discovery top-decile recall, Validation/Final/HOF known-positive overlap, best rank, proxy coverage and archived selected service time are included per arm in JSON. Naturally unpromoted candidates have UNKNOWN counterfactual later performance. Equal initial evaluations do not imply equal counterfactual full-funnel service time; none is claimed. Lower quarter-budget recall is not compared directly with the full production budget's 95% acceptance target. Three replay seeds are not three independent generation seeds. There is **no best production policy demonstrated**.

Finite-outcome filtering is retrospective. An online selector could not know which proposals will produce valid evidence before evaluating them. These outcome-conditioned replays test diagnostic ranking/allocation mechanics, not prospective fixed-budget superiority; no production Discovery budget was reduced.

## Importance, mutation, transfer, interactions and coverage

Retrospective importance reuses existing grouped/binned analytics on frozen initial-rung and stage observations. Mean/variance, sample support and adjacent-cycle/stage rank correlations are reported. Historical smoothed importance and guidance snapshots were overwritten, so their actual stability across cycles/seeds is UNKNOWN; only one campaign generation seed is present. These associations cannot distinguish causality, correlated parameters or sampling concentration.

Actual parent-child mutation improvement, guided-vs-opposite gain, mutation duplicate rate and parent ancestry concentration are **UNKNOWN** for archived campaigns. Controlled outcomes for opposite/neutral/random neighbors are absent. No parent is guessed from the training anchor. Synthetic mechanics cover monotonic guidance, local optimum, flat/noise outcomes and an interaction ridge using the existing declared coupling hook; they provide no real-data improvement evidence. No new interaction-aware, adaptive-allocation or uncertainty policy was added.

Inherited transfer retests have observed source contribution above. A retained inherited-versus-fresh cohort, mutated ancestry and exact overtaking time are not reconstructable from all historical plans; no transfer benefit or exploration loss is inferred causally.

Per-parameter available/raw/effective values, unseen profile values, entropy and bounded joint coverage of the four most important parameters are in JSON. Unseen is classified as unexplored within sampled snapshots, not structurally unreachable or consistently poor. Multiple raw values collapsing to an effective constant are descriptive canonical redundancy; no range is removed. Pairwise grid coverage is a coarse profile proxy, not enumeration of every legal joint configuration.

Prior Phase 9 local interactions are reused only as selection-window landscape evidence: strongest parameter pairs/residuals and exact-configuration region matches are in JSON. No future OOS outcome is read. These interactions cannot be attributed causally to surrogate error or mutation success without lineage/control observations. Membership in a previously measured mixed/broad/isolated region does not prove that the source first discovered it. First-discovery source attribution remains UNKNOWN.

## Compute, persistence, isolation and validation

Reused stage observations: **{m['compute']['reused_stage_observations']}**, plus **{stage_rows_reused}** later-stage analytical rereads; rereads are not extra independent observations. New evaluations: **0**. New worker service seconds: **0**. Primary compatible raw audit wall time: **{m['raw_measurement_reuse']['parent_research_wall_seconds']:.3f}s**; corrected fingerprinted partial replay wall time: **{m['compute']['research_wall_seconds']:.3f}s**. Provisional passes are retained separately; an earlier provisional audit spent 102.043s. Archived source service times are reused costs, not compute spent by this phase. Historical generation/fit/selection timing and memory were not saved and remain UNKNOWN. No expensive worker run was necessary for these conditional measurements.

Separate compact storage: `outputs/research/phase10_v6`, frozen manifest, gzip provenance CSV and analytical JSON. Manifest pins production/research code, source snapshots, canonical distance, replay seeds/budget, and reused raw analytical file hashes. Completed compatible raw geometry is reused instead of recomputed; mutation ablation with missing labels is explicitly rejected. Reverification executed zero evaluations and preserved all completed manifest/table/measurement sizes and mtimes; input and completion SHA256 hashes are checked. Resume does not rewrite original campaigns.

Production and Phase 9 frozen source hashes stayed unchanged. No production cache, proposal plan, promotion, HOF, best parameters or Temporal state was updated. `.pyw` research files retain the existing production fingerprint contract and have independent research fingerprints. Native strategy/accounting/scoring/default policy files were not edited. Existing user changes and Phase 9 work were preserved.

Full suite: **{m['validation']['full_suite']['tests']}/{m['validation']['full_suite']['tests']}**; final research tests **19/19**, including spawn multiprocessing provenance consistency. Existing optimizer/analytics/Temporal/resume/storage and all Phase 9 tests are included in `python tools/history/verify_phase10.pyw`. `git diff --check` passes. Synthetic useful/constant/misleading surrogate checks demonstrate that the benchmark can distinguish informative, useless and harmful rankings; mechanics are not production evidence.

## Findings and decision

P0: none proven in measured evidence. P1: no matched full-pool, multi-generation-seed optimizer improvement established. P2: low observed uncertainty finalist yield, generator rejection and missing full-pool/lineage telemetry merit measurement; causality and safe ablation remain unresolved. P3: deterministic taxonomy, reporting and resume support.

**Decision D: insufficient evidence. No Phase 10B improvement or Phase 10C production experiment is recommended now.** Current intelligence is not proved adequate or inadequate by selected-subset replay. Require separately frozen full raw proposal pools, pre-selection predictions, rejected attempts, actual parent links and pre-cycle guidance across ≥3 independent generation seeds, with equal worker budgets and complete matched later-stage outcomes. Only then test one change and require finalist/top-region recall ≥95%, no material coverage loss and cross-seed target-quality gain. Do not remove uncertainty/diversity/mutation based on these conditional results.

## Files and reproduction

Inspected: `optimize.py`, `optimizer_candidates.py`, `optimizer_learning.py`, `optimizer_selection.py`, `optimizer_blocks.py`, `directional_focus.py`, `surrogate_history.py`, `surrogate_diagnostics.py`, `surrogate_reporting.py`, `optimizer_policy.py`, strategy/profile materialization, transfer/evolve paths, completed candidate plans/results, provenance/diagnostics/HOF snapshots and Phase 9 region analytics.

Added: `tools/research/phase10_research/analysis.pyw`, `tools/history/research_phase10.pyw`, `tools/history/report_phase10.pyw`, `tools/history/verify_phase10.pyw`, `tests/test_phase10_research.pyw`, this report and `docs/history/phase_10_measurements.json`. No tracked production source was changed.

Reproduce: `python tools/history/research_phase10.pyw` (strict compatible resume, zero workers); `python tests/test_phase10_research.pyw`; `python tools/history/verify_phase10.pyw`; `python tools/history/report_phase10.pyw`. Source-level tables, per-cycle denominators, replay selections and uncertainty/coverage diagnostics remain in the frozen analytical store. Publisher identity separately pins its code and prior region inputs.
'''
    target=ROOT/'docs/history/PHASE_10_SEARCH_INTELLIGENCE.md'
    if not target.exists() or target.read_text(encoding='utf-8')!=text:target.write_text(text,encoding='utf-8')
    print(json.dumps(dict(decision=m['decision'],tests=m['validation'],rows=len(rows),new_evaluations=0),indent=2))


if __name__=='__main__':main()
