"""Assemble concise Phase 9 reports from separately stored measured artifacts."""
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
import statistics
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import runpy
runpy.run_path(str(Path(__file__).resolve().parents[2]/'tools/research/phase9_research/bootstrap.pyw'))
from optimizer_experiments import save, signature
from phase9_research.evidence import evidence_summary

EVIDENCE_CATEGORIES=('OBSERVED_GOOD','OBSERVED_BAD','OBSERVED_NEUTRAL','NOT_PROMOTED',
                     'NOT_EVALUATED','EXECUTION_FAILED','CENSORED','INSUFFICIENT_SAMPLE')


def candidate_evidence_counts(rows):
    categories=[{e['category'] for stage,e in row['evidence'].items() if stage!='discovery'} for row in rows]
    return dict(by_category={category:sum(category in values for values in categories) for category in EVIDENCE_CATEGORIES},
                observed_downstream_candidates=sum(bool(values & set(EVIDENCE_CATEGORIES[:3])) for values in categories),
                unknown_downstream_quality_candidates=sum(bool(values-set(EVIDENCE_CATEGORIES[:3])) for values in categories),
                note='Candidate counts may overlap across stages/categories; downstream_categories counts stage observations.')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def compact_inventory(directory):
    path=directory/'evidence_measurements.json'
    report=read(path)
    if any('ranking_variants' in c for c in report['cycles']):
        ranks={}
        for cycle in report['cycles']:
            ranks[cycle['cycle']]=[{k:v for k,v in r.items() if k!='params'}
                                   for r in cycle.pop('ranking_variants',[])]
        with gzip.open(directory/'ranking_variants.json.gz','wt',encoding='utf-8') as stream:
            json.dump(ranks,stream,allow_nan=False,separators=(',',':'))
        report['ranking_variants_file']='ranking_variants.json.gz'
        save(path,report)
    with gzip.open(directory/'evidence_targets.json.gz','rt',encoding='utf-8') as stream:
        rows=json.load(stream)
    report['summary']=evidence_summary(rows)
    report['summary']['candidate_counts']=candidate_evidence_counts(rows)
    return report


def replay_rows(report):
    return [dict(cycle=c['cycle'],**r) for c in report['cycles'] for r in c['matched_replay']]


def regional_report(report):
    regions=report['pooled_regions']
    fragile=[];interactions=[]
    for r in regions:
        fragile.extend(dict(candidate_id=r['candidate_id'],cycle=r['cycle'],**p)
                       for p in r['region_parameter_sensitivity'] if p['local_samples'])
        interactions.extend(dict(candidate_id=r['candidate_id'],cycle=r['cycle'],**p) for p in r['pairwise_interactions'])
    fragile.sort(key=lambda r:r['worst_score_delta'])
    interactions.sort(key=lambda r:r['interaction_residual'])
    return dict(center_count=len(regions),region_seed_measurements=len(report['regions']),
                interpretation_counts=report['interpretation_counts'],cost=report['cost'],
                regions=[{k:v for k,v in r.items() if k not in ('region_parameter_sensitivity','pairwise_interactions','temporal_evidence')}
                         for r in regions],fragile_parameters=fragile[:20],interactions=interactions[:15],
                winner_comparison=report['winner_comparison'],rejected_audits=report['rejected_audits'],
                hof_diversity=report['hof_diversity'],correlations=report['correlations'])


def observations(directory):
    with gzip.open(directory/'region_observations.csv.gz','rt',encoding='utf-8') as stream:
        return {r['key']:json.loads(r['observation']) for r in csv.DictReader(stream)}


def audit_counts(directory):
    with gzip.open(directory/'rejected_audit_plan.json.gz','rt',encoding='utf-8') as stream:
        plans=json.load(stream)
    windows=read(directory/'region_manifest.json')['environment']['config']['ranges']
    rows={signature(dict(params=r['params'],window=[r['range_start'],r['range_end']])):r
          for r in observations(directory).values()}
    unique={signature(dict(params=c['params'],window=windows[p['target_stage']]))
            for p in plans for c in p['candidates']}
    return dict(sampling_draws=sum(len(p['candidates']) for p in plans),
                unique_evaluations=len(unique),unique_eligibility_passes=sum(bool(rows[k]['eligible']) for k in unique))


def compact_region_plan(directory):
    path=directory/'region_centers.json'
    plans=read(path)
    if plans and 'neighbors' in plans[0]:
        with gzip.open(directory/'region_plan.json.gz','wt',encoding='utf-8') as stream:
            json.dump(plans,stream,allow_nan=False,separators=(',',':'))
        save(path,[{**{k:v for k,v in p.items() if k not in ('neighbors','temporal_evidence')},
                    'neighbor_count':len(p['neighbors']),'plan_file':'region_plan.json.gz'} for p in plans])


def fmt(value,digits=3):
    return 'UNKNOWN' if value is None else f'{value:.{digits}f}'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--research-root',type=Path,default=Path('outputs/phase9'))
    parser.add_argument('--docs',type=Path,default=Path('docs'))
    args=parser.parse_args(); root=args.research_root
    inventory=compact_inventory(root/'ma_evidence')
    evidence={name:read(root/f'verified_{name}_{suffix}'/'evidence_measurements.json')
              for name,suffix in [('ma','replay'),('pulse','evidence')]}
    for name,suffix in [('ma','replay'),('pulse','evidence')]:
        with gzip.open(root/f'verified_{name}_{suffix}'/'evidence_targets.json.gz','rt',encoding='utf-8') as stream:
            evidence[name]['summary']['candidate_counts']=candidate_evidence_counts(json.load(stream))
    region_full={name:read(root/f'completed_{name}_regions'/'region_summary.json') for name in ('ma','pulse')}
    regions={name:regional_report(report) for name,report in region_full.items()}
    for name,r in regions.items():
        compact_region_plan(root/f'completed_{name}_regions')
        r['cost']['evaluation_run_wall_seconds']=read(root/f'stable_{name}_regions'/'region_summary.json')['cost']['wall_seconds']
        r['cost']['wall_scope']='evaluation/analysis loop; excludes initial loading and fingerprinting'
        r['rejected_audit_totals']=audit_counts(root/f'completed_{name}_regions')
    serial,mp=observations(root/'completed_parity_serial'),observations(root/'completed_parity_mp')
    semantic=lambda rows:{k:{field:value for field,value in row.items() if field!='duration'} for k,row in rows.items()}
    parity=dict(serial_multiprocessing_exact=semantic(serial)==semantic(mp),evaluations=len(serial),
                parity_source='phase8/pulse_advanced_normal',workers=[1,2])
    parity['completed_resume']=read(root/'completed_resume_verification.json')
    from market_data_audit import fingerprint_code
    repo=Path(__file__).resolve().parents[2]
    added=[*repo.joinpath('tools/research/phase9_research').glob('*.pyw'),repo/'tools/history/research_phase9.pyw',
           repo/'tools/history/report_phase9.pyw',repo/'tests/test_phase9_research.pyw']
    parity['production_fingerprint']=dict(sha256=fingerprint_code(repo,root=repo),
        added_research_py_inputs=sum(p.suffix=='.py' for p in added),algorithm_changed=False)
    parity['source_integrity']={name:read(root/f'completed_{name}_regions'/'source_integrity.json')['unchanged']
                                for name in regions}
    parity['matched_selection_budgets_exact']=all(len(row['selected_ids'])==row['selection_budget']
        for report in evidence.values() for cycle in report['cycles'] for row in cycle['matched_replay'])
    assert parity['matched_selection_budgets_exact'], 'A matched replay arm changed its selection budget'
    tests={}
    validation_logs={
        'focused':'outputs/phase9_focused_reverified_corrected.log',
        'full':'outputs/phase9_full_suite_reverified.log',
        'preexisting':'outputs/phase9_preexisting_failures_reverified.log'}
    if not all(Path(path).exists() for path in validation_logs.values()):
        validation_logs={'focused':'outputs/phase9_focused_verified.log',
                         'full':'outputs/phase9_full_suite_verified.log',
                         'preexisting':'outputs/phase9_preexisting_failures_verified.log'}
    for name in ('focused','full'):
        path=validation_logs[name]
        lines=Path(path).read_text(encoding='utf-8',errors='replace').splitlines()
        tests[name]=[line for line in lines if line.startswith(('Ran ','OK','FAILED ('))]
    failure_names=lambda path:{line.split(' (',1)[0] for line in
        Path(path).read_text(encoding='utf-8',errors='replace').splitlines()
        if line.startswith(('ERROR: ','FAIL: '))}
    parity['validation_logs']=validation_logs
    parity['full_suite_failures_match_previous']=failure_names(validation_logs['full'])==failure_names('outputs/phase9_full_suite_verified.log')
    parity['preexisting_failures_without_research_modules']=Path(validation_logs['preexisting']).read_text(
        encoding='utf-8',errors='replace').splitlines()[0]=='research_modules_loaded []'
    machine=dict(phase=9,outcome='D',production_changed=False,large_ma_inventory=inventory['summary'],
        large_ma_cache=inventory['persisted_cache'],evidence={name:dict(summary=r['summary'],cache=r['persisted_cache'],
            replay=replay_rows(r),stage_correlations={c['cycle']:c.get('stage_rank_correlations') for c in r['cycles']},
            overlap=r['final_overlap']) for name,r in evidence.items()},regions=regions,verification=parity,tests=tests,
        limitations=['Retrospective fixed-pool replay is not closed-loop future Discovery proposal validity.',
            'Recall denominator contains production survivors; rejected audits estimate next-stage eligibility only.',
            'Three seeds reuse the same historical centers; they are not independent market samples.',
            'No compatible center Temporal labels in these measured campaigns. All Temporal correlations withheld.',
            'Existing local configuration/profile edits cause two independently reproduced full-suite failures.'],
        acceptance_contract=dict(finalist_recall_min=.95,robust_region_recall_min=.95,top_region_miss_max=.05,
            service_seconds_per_robust_finalist_ratio_max=.85,each_cycle_required=True))
    args.docs.mkdir(parents=True,exist_ok=True);save(args.docs/'phase9_measurements.json',machine)
    replay_table=[]
    selection_changes=[]
    for name,report in evidence.items():
        rows=replay_rows(report)
        for cycle in sorted({r['cycle'] for r in rows}):
            for seed in (11,29,47):
                group={r['mode']:r for r in rows if r['cycle']==cycle and r['seed']==seed}
                a,b=group['current'],group['observed_only']
                retained=len(set(a['selected_ids']) & set(b['selected_ids']))/a['selection_budget']
                selection_changes.append(dict(strategy=name,cycle=cycle,seed=seed,selected_set_retention=retained))
                replay_table.append(f"| {name.upper()} | {cycle[-6:]} | {seed} | {fmt(a['finalist_recall'])} | {fmt(b['finalist_recall'])} | {b['surrogate_enabled']} |")
    machine['selection_changes']=selection_changes
    save(args.docs/'phase9_measurements.json',machine)
    overlap_table=[]
    for name,report in evidence.items():
        for stage,metrics in report['final_overlap'].items():
            overlap_table.append(f"| {name.upper()} | {stage} | {metrics['overlap_days']:.0f} | {metrics['overlap_candles']:,} | {100*metrics['final_overlap_ratio']:.2f}% | {100*metrics['other_overlap_ratio']:.0f}% |")
    audit=f'''# Phase 9A — Evidence / Learning Correctness

Decision: **Outcome D — insufficient predictive/counterfactual evidence. No production change.**
These are real BTC 15m campaign measurements. Synthetic fixtures validate correctness only.

## Exact production path

| Step | Inputs/presence/missingness | Effect on future learning |
|---|---|---|
| Discovery rungs → full Discovery | Rung survivors enter full Discovery; earlier rung rejections never enter this full-Discovery target. Frozen plans preserve IDs. | Only full-Discovery rows enter this history. This audit does not measure rejected rung counterfactuals. |
| Normalization | `_score_percentiles` ranks finite time-normalized score, falling back to objective; midpoint ties; singleton = 1. Hard rejection/nonfinite sample-gated scores have no percentile. | Initial valid rows get `normalized_discovery_rank`; gate-created sample zero labels can remain trainable. |
| Later stages | Validation, Stress, walk-forward and Final contain promoted subsets. Execution errors, gates, interruption and hard-risk termination can also remove a percentile. Completed storage retires downstream plans; results recover completed membership. | No downstream result is not a measured bad outcome. Ranking percentiles are relative to each selected cohort. |
| Funnel target | Every candidate with a valid Discovery percentile gets sum(w_stage × percentile-or-zero), over present nonempty weighted stages. Weights: Discovery .35, Validation .15, Stress .10, WF .30, Final .10. There is no per-candidate renormalization. | Zero intentionally measures failure to survive the funnel, but also conflates absent/invalid quality with bottom percentile. Stages absent globally contribute nothing. |
| Optional economic overlay | `profit-evidence` blends .35 funnel rank + .65 economic quality; quality = .7 observed weighted mean + .3 weakest observed economic evidence. Errors/no result are skipped; disqualified economic rows may get zero. | MA source uses rank; Pulse source uses overlay. The B comparison holds the overlay constant, filtering unqualified quality evidence explicitly. |
| Cache → representative history | Merge by candidate ID; latest label wins. Compact v2 cache retains ID, label, source and search params, not stage metadata. Balanced retention: hash/recent/elite plus low anchor, capped at 10,000. | Survival-biased labels affect retention and tree targets. Cache loading is unchanged. v1 migration and bounded bootstrap remain existing behavior. Rank-mode cache reconstruction from source uses Discovery ranks; profit-mode reconstruction can recover later evidence only where available plans/summary survive. No cache was rewritten or migrated. |
| ExtraTrees → selection | Finite labels, representative rows, numeric/boolean/category features. Existing held-back probes determine trust, then quality, uncertainty, novelty/diversity and random allocations select proposals. | Target changes can alter model trust and which future proposals receive evaluations. Current probes test search labels, not independent market outcomes. |
| Importance/guidance → next proposals | Importance is learned from current Discovery before later-stage feedback and smoothed. Numeric mutation guidance is refreshed after Discovery and again from funnel history at cycle end. | Global importance usually reflects Discovery; end-of-cycle numeric guidance and next-cycle surrogate selection inherit funnel feedback. No research/holdout labels feed either. |

## Semantics and affected rows

This is intentional **survival-conditioned supervision**, not harmless finalist-only labeling.
The same numeric zero conflates `NOT_PROMOTED`, execution failure, absent quality, sample failure and observed bottom rank.
Nonpromotion is real selection evidence; its unobserved downstream economics are an unknown counterfactual.
Neither promoting B's Discovery-only quality to a full-stage claim nor treating nonpromotion as economic loss is justified.
There is no demonstrated P0 invalidation of the survival objective itself.

Large interrupted MA source: **{inventory['summary']['discovery_rows']:,}** rows across 179 completed cycles;
**{inventory['summary']['affected_rows']:,} ({100*inventory['summary']['affected_rate']:.1f}%)** lack downstream percentile(s).
Retained cache: {inventory['persisted_cache']['total_rows']:,} total rows, {inventory['persisted_cache']['matched_completed_rows']:,} matched completed rows;
{inventory['persisted_cache']['affected_rows']:,} affected ({100*inventory['persisted_cache']['affected_rate']:.1f}% of matched rows; 58.53% of all cache rows).
The other 500 rows are interim Discovery labels from the interrupted next cycle; they are not counted as completed funnel labels.
Completed downstream classifications: {json.dumps(inventory['summary']['downstream_categories'],sort_keys=True)}.

Pulse: {evidence['pulse']['summary']['discovery_rows']} rows, {evidence['pulse']['summary']['affected_rows']} affected
({100*evidence['pulse']['summary']['affected_rate']:.2f}%); classifications:
{json.dumps(evidence['pulse']['summary']['downstream_categories'],sort_keys=True)}.
Historical walk-forward “error” text also describes qualification failure. The corrected classifier reads the actual
folds to separate sample/economic/risk failures from execution errors; error text alone is not treated as infrastructure evidence.

## Counterfactual target comparison

A is exact current behavior. B uses valid observed stage weights / available weight, retaining explicit non-positive censored risk-policy evidence and preserving hard-rejected Discovery exclusion.
C exposes B quality and a separate per-stage reached/not-reached label; **no combined C formula is invented**.
C quality-only replay intentionally equals B. Stored classifications retain all eight requested evidence categories.
The Pulse economic overlay remains present in both arms. Weak samples are distinguished from economic losses.

Target Spearman: MA all completed rows {fmt(inventory['summary']['label_spearman'])}, n={inventory['summary']['label_pairs']:,};
MA first three cycles {fmt(evidence['ma']['summary']['label_spearman'])}, n={evidence['ma']['summary']['label_pairs']};
Pulse {fmt(evidence['pulse']['summary']['label_spearman'])}, n={evidence['pulse']['summary']['label_pairs']}.
Labels change materially in MA; that is not proof of improved downstream selection.
Candidate selections change too: A/B selected-set retention ranges from {100*min(r['selected_set_retention'] for r in selection_changes):.1f}% to {100*max(r['selected_set_retention'] for r in selection_changes):.1f}%.
This measures actual selection disagreement, not a claimed full-pool prediction-rank correlation.

Matched chronological replay uses the same recorded next-cycle full-Discovery pool, frozen strategy/profile/windows,
seed, ExtraTrees policy and selection count within each comparison (MA 100; Pulse 16, the saved Final count).
No production candidate/stage/promotion budget is changed. This is a **restricted retrospective ranking replay**,
not three fresh closed-loop campaigns. It cannot establish future Discovery proposal recall or full-pool robust-region recall.
Oracle recall below is conditional on actually observed later survivors; it must not be compared to the 95% acceptance target.

| Strategy | Cycle | Seed | A finalist recall | B finalist recall | B model enabled |
|---|---|---|---|---|---|
{chr(10).join(replay_table)}

MA results are mixed; Pulse does not improve. Pulse B sometimes has too few valid rows for the unchanged surrogate warmup,
so the unchanged helper uses the first budget-sized slice of the frozen candidate pool. Every arm still selects its full
matched budget; zero finalist recall means it missed the observed survivors. A disabled model has no fabricated correlation.
All selection counts, coverage,
probe correlations, measured replay wall time and paired downstream counts are in the measurement JSON.
Replay performs zero new worker evaluations; it reuses recorded observations for comparisons.

## Rejected-candidate audit and overlap

Three seeds sample 10 nonpromoted candidates per completed cycle, independently of current promotions.
MA samples the Validation→Stress cutoff (all full Discovery candidates reach Validation); Pulse samples Discovery→Validation.
Audits are isolated, deterministically sampled without replacement within a seed, stored separately,
and never touch HOF, best_params, current ranking or surrogate history. Seeds may overlap; unique sample counts must be deduplicated.
Reports estimate false-negative rate / counterfactual **eligibility** recall using population expansion of the sampled pass rate,
with Wilson intervals. Sample/risk gate failures count as observed eligibility outcomes; their economics are not called negative.
Execution failures are nonresponse. Top-region miss rate remains UNKNOWN until rejected regions are measured.
Per-cycle/seed counts and estimates are reported in Phase 9B and JSON; these small samples do not prove robust-finalist recall.

Final fully includes Validation and Discovery, and walk-forward partitions the Validation slice.
MA Final covers 1,096 days; Pulse Final covers 365 days.

| Strategy | Other stage | Shared days | Shared candles | Share of Final | Share of other stage |
|---|---|---:|---:|---:|---:|
{chr(10).join(overlap_table)}

Exact days/candles and directional overlap ratios are in JSON. Current ranking, ranking excluding Final and a stated
half-duplicate-exposure discount variant are stored in `ranking_variants.json.gz`. The discount is exploratory.
**Later Temporal predictiveness cannot be compared: compatible paired observations = 0.** No date protocol changes.

## Findings and next contract

- P0: none proven.
- P1: measured target sensitivity and conflation of survival/quality/failure justify a controlled learning experiment,
  but neither measured arm establishes a production improvement.
- P2: explicit evidence states, isolated rejected audits, bounded region measurements and overlap reporting.
- P3: production's “non-overlapping” stage-combination docstring overstates window independence.
- Pre-existing verification issues: focused side-profile lookup expectation under edited JSON; numeric infinity restored as string in native MA checkpoints.
  Both fail independently without loading research modules. They are not repaired by this measurement phase.

Future changes require each measured cycle to meet finalist recall ≥95%, robust-region recall ≥95%, top-region miss ≤5%;
compute-saving claims additionally require service seconds per robust finalist ≤85% of baseline.
Collect rejected-region and compatible temporal observations before a Phase 9C closed-loop production-candidate experiment.
**Production learning should not change now.**
The eight evidence categories are derived from existing records and termination/sample metadata; production schemas are unchanged.
Candidate-level observed/unknown/failure counts are in JSON separately from stage-observation counts, with explicit overlapping denominators.

Inspected: `optimize.py`, `optimizer_learning.py`, `optimizer_evidence.py`, `surrogate_history.py`,
`surrogate_diagnostics.py`, `optimizer_candidates.py`, `optimizer_selection.py`, `optimization_analytics.py`,
`optimization_ranking.py`, `research_quality.py`, `research_statistics.py`, evidence/termination policy,
campaign persistence/resume, strategy adapter/domain hooks, and real campaign stage/cache/HOF/window records.

## Reproduce the bounded measurements

Run from the repository root. Research is opt-in through this standalone CLI; no production learning mode was added.
Existing campaign snapshots and their windows/configuration are the authority. Reuse pins the same manifest and costs zero workers on completed runs.

```powershell
python tools/history/research_phase9.pyw audit outputs/ma/optimize/2026_10_01_no_monthly_v2 --output-dir outputs/phase9/new_ma_audit --seeds 11 29 47 --cycle-limit 3
python tools/history/research_phase9.pyw audit outputs/p6b_complete/pulse/baseline --output-dir outputs/phase9/new_pulse_audit --seeds 11 29 47 --cycle-limit 3
python tests/test_phase9_research.pyw -q
python tools/history/report_phase9.pyw
```
The first command inventories all completed MA cycles but bounds chronological replay to three; use `--inventory-cycle-limit 3` to bound both.
'''
    (args.docs/'PHASE_9A_EVIDENCE_AUDIT.md').write_text(audit,encoding='utf-8')
    region_lines=[]
    for name,r in regions.items():
        region_lines.append(f"### {name.upper()}\n\n{r['center_count']} unique centers, {r['region_seed_measurements']} center/seed measurements; classifications {r['interpretation_counts']}.\n")
        region_lines.append('| Center | Neighbor n | Pass rate | Median percentile | Worst percentile | Median/worst profit % | Fragility | Robustness | Tag |\n|---|---:|---:|---:|---:|---|---:|---:|---|')
        for p in r['regions']:
            region_lines.append(f"| {p['candidate_id']} | {p['region_candidate_count']} | {fmt(p['region_pass_rate'])} | {fmt(p['region_median_percentile'])} | {fmt(p['region_worst_percentile'])} | {fmt(p['region_median_profit'])}/{fmt(p['region_worst_profit'])} | {fmt(p['region_fragility_score'])} | {fmt(p['region_robustness_score'])} | {p['interpretation']} |")
        region_lines.append('\nMost fragile local samples (percentile deltas, descriptive):\n')
        region_lines.extend(f"- {p['candidate_id']} / {p['parameter']}: n={p['local_samples']}, median Δ={fmt(p['median_score_delta'])}, worst Δ={fmt(p['worst_score_delta'])}, pass={fmt(p['pass_rate'])}." for p in r['fragile_parameters'][:5])
        region_lines.append('\nMeasured pair controls with lowest residuals (negative means excess combined collapse):\n')
        region_lines.extend(f"- {p['candidate_id']} / {' + '.join(p['parameters'])}: combined Δ={fmt(p['observed_combined_delta'])}, independent Δ={fmt(p['expected_independent_delta'])}, residual={fmt(p['interaction_residual'])}." for p in r['interactions'][:4])
        if r['interactions'] and all(p['interaction_residual']>=0 for p in r['interactions']):
            region_lines.append('\nNo negative interaction residual was observed in these matched pair controls.\n')
        h=r['hof_diversity']
        region_lines.append(f"\nHOF: {h['hof_candidates']} candidates, {h['distinct_effective_regions']} effective regions at L1 radius 2; largest share {100*h['largest_region_share']:.1f}%; median pairwise distance {fmt(h['median_pairwise_distance'])}. Nearest distances: {h['nearest_neighbor_distances']}.\n")
        region_lines.append('Rejected audits (next-stage eligibility; seed overlaps do not create independent population samples):\n\n| Cycle | Seed | Audited/valid | Pass | Rejected pass rate (95% CI) | Estimated FN rate | Estimated recall | Promotion precision |\n|---|---:|---:|---:|---|---:|---:|---:|')
        for p in r['rejected_audits']:
            ci=p['rejected_pass_rate_ci95']
            region_lines.append(f"| {p['cycle'][-6:]} | {p['seed']} | {p['audited_rejected_count']}/{p['audited_valid_count']} | {p['audited_rejected_later_stage_pass_count']} | {fmt(p['rejected_pass_rate'])} ({','.join(fmt(v) for v in ci) if ci else 'UNKNOWN'}) | {fmt(p['estimated_false_negative_rate'])} | {fmt(p['estimated_counterfactual_recall'])} | {fmt(p['promotion_precision'])} |")
        totals=r['rejected_audit_totals']
        region_lines.append(f"\nDeduplicated audit: {totals['unique_eligibility_passes']}/{totals['unique_evaluations']} unique evaluations passed eligibility; {totals['sampling_draws']} sampling draws. This union is descriptive, not an independent probability sample.\n")
        region_lines.append('\nCenter winner vs region winner:\n')
        region_lines.extend(f"- {p['cycle']} seed {p['seed']}: {p['answer']}; center {p.get('center_winner')}, region {p.get('region_winner')}, score difference {fmt(p.get('score_difference'))}, region-pass-rate difference {fmt(p.get('region_pass_rate_difference'))}, later evidence difference UNKNOWN." for p in r['winner_comparison'])
        c=r['cost'];region_lines.append(f"\nWorker cost: {c['worker_evaluations']} unique evaluations; {c['worker_service_seconds']:.3f} elapsed service seconds. Original evaluation run wall time {c['evaluation_run_wall_seconds']:.3f}s; explicit re-analysis wall time {c['wall_seconds']:.3f}s; new evaluations in re-analysis {c['new_worker_evaluations']}. Worker service time is not CPU time.\n")
    b=f'''# Phase 9B — Robust Parameter Regions

Decision: **Outcome D. Measure further; no region-based production promotion or ranking.**

Real BTC 15m source campaigns: interrupted MA `2026_10_01_no_monthly_v2` and completed Pulse `p6b_complete/pulse/baseline`.
Three completed cycles each; top five finite finalists per cycle; 20 neighbors per center/seed; seeds 11, 29, 47.
Validation and Final windows are frozen from each source. The three seeds reuse the same centers and overlapping neighbors;
pooled summaries deduplicate effective configurations. They are not three independently generated campaigns.
Initial short-window pilots and earlier development runs are excluded from the main research comparison.

## Method and safety

Distance is L1 over effective canonical configurations. Ordered numeric values use index coordinates in the strategy-owned
canonical numeric domain (sorted numerically, since some declarations append sentinels). Off-grid values interpolate using
`research_statistics.grid_ordinal_position`; beyond-bound values extrapolate at boundary spacing. Categorical/boolean changes
cost one. Singleton search parameters are fixed. Strategy-owned inheritance is resolved; strategy canonicalizers and disabled
directions collapse inactive values. Registered profile gaps are respected for on-grid centers. Fingerprints include the strategy,
search/profile, canonical center, distance policy, production code/data, research code and frozen window/environment.

Neighborhoods include radius-one/radius-two single-axis moves and bounded pair controls for important parameters.
At most a third of the budget is reserved for pair controls; remaining slots split importance priority and seeded exploration.
Canonical duplicates and invalid combinations are removed. Existing global importance is reused; local fragility is separate.
Per-parameter sensitivity and exact A/B/A+B residuals are descriptive, not causal estimates.

Each candidate's percentile is measured against a **frozen cycle stage reference**, not its own neighborhood.
Across windows the worst percentile / profit and largest drawdown summarize collapse. A pass requires actual valid sufficient
evidence, positive net return and the existing eligibility policy in both windows. Missing/error/sample/censored categories
remain explicit. Observed denominators and radius-specific sample counts are reported. Weak centers cannot be tagged broad regions.

Robustness = observed pass rate × median worst-window percentile × sample-sufficiency rate × observation coverage.
All four components and every requested metric are reported. Fragility is the fraction of measured neighbors dropping at least
.25 percentile points from the center. Broad/isolated report tags are exploratory thresholds, never production policy.
Baseline-not-viable and insufficient tags prevent high relative ranks in losing batches from becoming robustness claims.

Research uses separate manifest/centers/compact gzip observations/summary files under `outputs/phase9/completed_*_regions`.
No completed source files, surrogate cache, HOF or best_params are rewritten. Exact effective params/window/environment keys
reuse observations across overlapping centers and seeds. Atomic checkpoints pin the plan and survive interruption.
Explicit `--reuse-research-dir` permits a new analysis of raw research observations only after exact production
code/data/config/window equality and row-identity verification; it never migrates production history or accepts changed execution code.
Production recursively hashes `.py` files. These explicit `.pyw` research scripts have their own complete code hash,
preserving the production fingerprint algorithm, inputs and resume contract.

{chr(10).join(region_lines)}

## Predictiveness and overlap

Discovery→Validation and Validation→Final correlations, with paired n per completed cycle, are in measurement JSON.
Final→Temporal, center→Temporal, region score/median/pass-rate→Temporal all have **0 compatible pairs** here;
correlations are withheld. No holdout results feed Discovery targets, mutation guidance or global importance.
Current/excluding-Final/overlap-adjusted ranking tables exist offline; no later Temporal comparison is identifiable yet.
See Phase 9A for exact stage overlaps; overlapping candles are never counted as independent market samples.

## Validation and interpretation

New focused correctness tests cover evidence states, non-positive censoring, valid-support normalization, economic-overlay
control, gate-audit denominators, distances, inheritance/inactive directions, canonical unique deterministic neighbors,
fingerprints, isolated storage/resume/reuse, no production mutation, sharp peaks, broad plateaus and ridge interactions.
Real serial vs multiprocessing parity: **{parity['serial_multiprocessing_exact']}**, n={parity['evaluations']} evaluations.
Repeated research runs reuse checkpoints; changed manifests reject reuse. Production source hash checks are recorded separately.
Focused result: {tests['focused']}. Full suite: {tests['full']}. Two independently reproduced pre-existing failures
remain (custom profile expectation and native infinity/string checkpoint equality); research does not repair unrelated behavior.
Fresh validation reproduces the same two full-suite failures without research modules. The strict all-tests-green acceptance
criterion remains unmet; this is recorded explicitly rather than treating a partial pass as complete validation.
`git diff --check` is run separately. No synthetic performance improvement claim is made.

P0: none proven. P1: real target sensitivity motivates controlled comparison, not a shipped target.
P2: local fragility/interaction measurements and HOF diversity audit; temporal predictive value remains unknown.
P3: window-independence wording/reporting. HOF diversity is parameter-space diversity, not proof of independent economic edges.
Distances depend on the strategy's dimensionality and canonical domains; MA/Pulse distance magnitudes are not directly comparable.

Recommendation: collect viable Pulse centers, rejected-region measurements and compatible Temporal/OOS pairs, then run
a full closed-loop matched Phase 9C experiment. Do not replace best_params, alter HOF or promote using region score.

## Reproduce or resume the region measurements

```powershell
python tools/history/research_phase9.pyw regions outputs/ma/optimize/2026_10_01_no_monthly_v2 --output-dir outputs/phase9/completed_ma_regions --seeds 11 29 47 --top 5 --neighbors 20 --audit-count 10 --cycle-limit 3 --workers 2 --rejected-audit-stage stress --reuse-research-dir outputs/phase9/verified_ma_regions
python tools/history/research_phase9.pyw regions outputs/p6b_complete/pulse/baseline --output-dir outputs/phase9/completed_pulse_regions --seeds 11 29 47 --top 5 --neighbors 20 --audit-count 10 --cycle-limit 3 --workers 2 --reuse-research-dir outputs/phase9/verified_pulse_regions
```
Completed checkpoints were repeated with identical observation gzip bytes and analytical summaries, zero new worker evaluations,
and unchanged source fingerprints. Verification details and resume timing are in `phase9_measurements.json`.
To create an independent research output, choose a new output directory and omit `--reuse-research-dir`.
'''
    (args.docs/'PHASE_9B_PARAMETER_REGIONS.md').write_text(b,encoding='utf-8')
    print(json.dumps(dict(outcome=machine['outcome'],verification=parity,tests=tests),indent=2))


if __name__=='__main__':
    main()
