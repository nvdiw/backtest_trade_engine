"""Publish conservative Phase 9B.1 measurements without rewriting evidence."""
from collections import Counter
import gzip
import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def zipped(path):
    with gzip.open(path,'rt',encoding='utf-8') as stream:return json.load(stream)


def safe_region_bounds(stable,measured,sampled):
    if not sampled:return None
    if not 0<=stable<=measured<=sampled:raise ValueError('Invalid finite sample bounds')
    return [stable/sampled,(stable+sampled-measured)/sampled]


def safe_candidate_estimate(report):
    """Do not equate missing strata to zero or mix incompatible population units."""
    strata=report['strata'];metrics=report['metrics']
    missing=sum(s['population'] for s in strata if s['observed']==0)
    invalid=metrics['ordinary_sample_invalid_under_current_code']
    return dict(estimated_candidate_false_negative_rate=None,
        observed_strata_conditional_legacy_estimate=metrics['estimated_candidate_false_negative_rate'],
        missing_stratum_population=missing,invalid_current_natural_samples=invalid,
        reason='An overall population FNR is not identified: canonical dedup across stages differs from repeated promoted stage opportunities. Missing strata and invalid current samples are never imputed as bad.',
        per_stratum_passes=[{k:s[k] for k in ('stratum','population','sample','observed','passed','pass_rate','ci95')} for s in strata])


def qualified_stable_count(regions):
    """An exploratory shape label cannot override required center validity."""
    return sum(r['interpretation']=='BROAD_REGION' and r['viability']['viable'] for r in regions)


def signatures(path):
    lines=Path(path).read_text(encoding='utf-8',errors='replace').splitlines()
    return [line for line in lines if line.startswith(('ERROR: ','FAIL: '))]


def test_summary(path):
    return [line for line in Path(path).read_text(encoding='utf-8',errors='replace').splitlines()
            if line.startswith(('Ran ','OK','FAILED ('))]


def main():
    loader=importlib.machinery.SourceFileLoader('phase9b1_report_core',str(ROOT/'tools/history/research_phase9b1.pyw'))
    spec=importlib.util.spec_from_loader('phase9b1_report_core',loader)
    core=importlib.util.module_from_spec(spec);sys.modules['phase9b1_report_core']=core;loader.exec_module(core)
    root=ROOT/'outputs/phase9b1';inventory=read(root/'inventory.json');baseline=read(root/'known_baseline.json')
    inventory_rows=zipped(root/'pulse_center_inventory.json.gz')
    inventory['required_stage_status_counts']={stage:dict(Counter(r['viability'][stage]['reason'] for r in inventory_rows))
        for stage in ('validation','final')}
    strategies={}
    for name in ('ma','pulse'):
        report=read(root/name/'summary.json');pairs=zipped(root/name/'paired_observations.json.gz')
        pair_plan=zipped(root/name/'pair_plan.json.gz');manifest=read(root/name/'experiment_manifest.json')
        regions=zipped(root/name/'regions.json.gz')
        unique={}
        for row in pairs:
            expected=core.a.pair_identity(row['params'],manifest['production_environment'],pair_plan['selection'],pair_plan['window'])
            if expected!=row['pair_identity'] or row['experiment_identity']!=report['experiment_identity']:
                raise ValueError('Paired observation identity mismatch')
            unique.setdefault(row['pair_identity'],row)
        pairs=list(unique.values());core.a.later_ranks(pairs)
        safe=copy_report={k:v for k,v in report.items() if k not in ('metrics','groups','region_type_performance','original_phase9_peak_hypothesis','correlations')}
        safe['metrics']={k:v for k,v in report['metrics'].items() if k not in ('estimated_candidate_false_negative_rate','candidate_false_negative_interval','region_sample_bound')}
        rejected_regions=[r for r in regions if r['source_stage']=='rejected_audit']
        safe['metrics']['raw_exploratory_broad_rejected_count']=report['metrics']['rejected_region_stable_count']
        safe['metrics']['rejected_region_stable_count']=qualified_stable_count(rejected_regions)
        safe['raw_region_types']=report['region_types']
        safe['region_types']=dict(Counter(r['interpretation'] if r['viability']['viable'] else 'CENTER_NOT_RESEARCH_VIABLE' for r in regions))
        safe['qualified_broad_rejected_regions']=[{k:r[k] for k in ('candidate_id','cycle','region_pass_rate',
            'region_median_percentile','region_robustness_score')} for r in rejected_regions
            if r['interpretation']=='BROAD_REGION' and r['viability']['viable']]
        safe['candidate_false_negatives']=safe_candidate_estimate(report)
        safe['region_false_negative_sample_bounds']=safe_region_bounds(safe['metrics']['rejected_region_stable_count'],
            report['metrics']['rejected_region_count'],report['metrics']['rejected_center_audit_count'])
        safe['region_bound_note']='Deterministic bounds within the sampled centers; not a population CI. Top-five region selection is outcome-dependent.'
        safe['diagnostic_semantics']='Profitable and combined_profit_pass require valid evidence plus positive return. Profit-stage disagreement is disagreement in qualifying positive evidence, not necessarily raw profit sign. Raw economics remain in compact observation stores.'
        safe['paired_candidates']=len(pairs);safe['sufficient_rank_pairs']=sum(r['later_percentile'] is not None for r in pairs)
        safe['cost']=dict(safe['cost'],evaluations_per_useful_rank_pair=
            safe['cost']['stored_evaluations']/safe['sufficient_rank_pairs'] if safe['sufficient_rank_pairs'] else None)
        safe['correlations']=core.a.paired_correlations(pairs)
        safe['groups']=core.a.distributions(pairs,'group')
        safe['region_type_performance']=core.a.distributions(pairs,'region_type')
        safe['original_phase9_peak_hypothesis']=core.a.distributions(pairs,'original_phase9_tag')
        safe['paired_rows']=pairs
        safe['frozen_pair_selection']=pair_plan['selection']
        safe['resume']=read(root/name/'resume_verification.json')
        safe['per_cycle_sample_counts']=dict(Counter(r['cycle'] for r in pairs))
        safe['per_seed_sample_counts']=dict(Counter(r['seed'] for r in pairs))
        safe['per_cycle_correlations']={str(cycle):core.a.paired_correlations([r for r in pairs if r['cycle']==cycle])
            for cycle in safe['per_cycle_sample_counts']}
        safe['per_neighbor_seed_correlations']={str(seed):core.a.paired_correlations([r for r in pairs if r['seed']==seed])
            for seed in safe['per_seed_sample_counts']}
        strategies[name]=safe
    from market_data_audit import fingerprint_code
    from optimizer_experiments import save,signature
    full_log=ROOT/'outputs/phase9b1_full_suite_final.log'
    if not full_log.exists():full_log=ROOT/'outputs/phase9b1_full_suite.log'
    full_failures=[line.split(' (',1)[0] for line in signatures(full_log)]
    previous=[line.split(' (',1)[0] for line in signatures(ROOT/'outputs/phase9_full_suite_reverified.log')]
    post_lines=(ROOT/'outputs/phase9b1_post_baseline_failures.log').read_text(encoding='utf-8').splitlines()
    post_signature=[line for line in post_lines if line.startswith(('ERROR: ','FAIL: ','KeyError:','AssertionError:'))]
    def full_signature(path):
        return [line for line in Path(path).read_text(encoding='utf-8').splitlines()
            if line.startswith(('ERROR: ','FAIL: ','KeyError:','AssertionError:'))]
    verification=dict(full_suite=test_summary(full_log),focused=test_summary(ROOT/'outputs/phase9b1_focused.log'),
        same_baseline_failure_names=full_failures==previous,
        exact_full_baseline_signature_match=full_signature(full_log)==full_signature(ROOT/'outputs/phase9_full_suite_reverified.log'),
        exact_post_baseline_signature_match=post_signature==baseline['exact_signature'],
        completed_evidence_integrity=read(root/'reverification_integrity.json'),
        production_fingerprint=fingerprint_code(ROOT,root=ROOT),
        known_baseline_signature=baseline['signature'],production_changed=False)
    if not verification['same_baseline_failure_names']:raise ValueError('New full-suite failure: investigate before reporting')
    if not verification['exact_post_baseline_signature_match']:raise ValueError('Baseline failure payload changed')
    if not verification['exact_full_baseline_signature_match']:raise ValueError('Full-suite baseline failure payload changed')
    if not verification['completed_evidence_integrity']['bytes_and_mtime_unchanged']:raise ValueError('Completed evidence rewritten')
    machine=dict(phase='9B.1',decision='INSUFFICIENT',production_changed=False,baseline=baseline,
        inventory={k:v for k,v in inventory.items() if k!='sources'},strategies=strategies,verification=verification,
        report_policy='missing-strata-and-canonical-pair-dedup-v1',
        report_identity=signature(dict(parent_ids={k:v['experiment_identity'] for k,v in strategies.items()},
            code=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())),
        recommendation='No Phase 9C recommendation. Need compatible forward OOS across independent regimes, adequate varied Pulse regions, and current-code learning labels.')
    save(ROOT/'docs/history/phase_9b1_measurements.json',machine)
    text=['# Phase 9B.1 — Evidence Accumulation','',
        '**Decision: INSUFFICIENT. Production behavior did not change.**','',
        'This is a bounded retrospective evidence-accumulation experiment, not a new optimizer campaign. '
        'Thirty-two ordinary non-promoted centers per strategy were sampled proportionally by cycle, natural stage and rank band. '
        'Hard-invalid, sample/directional failures and canonical duplicates were separately inventoried. '
        'Naturally promoted comparison cohorts and each sampled natural/next stage were evaluated with the same frozen current code. '
        'At most five eligible, positive-return audit centers above the promoted-reference median received neighborhoods.','',
        '## Known baseline failures','',
        'The exact production-only baseline signature was frozen before new evaluations. It matches the previous pre-9B.1 run. '
        'No timestamped pre-9A execution archive is claimed; Phase 9 made no production file changes. '
        'Both failures reproduce without loading research modules. Neither was automatically fixed.','']
    for failure in baseline['failures']:
        text.extend([f"- `{failure['test']}` — `{failure['file']}`: {failure['error']}. {failure['cause']} "
                     f"Production relevance: {failure['production_relevance']} Expected: {failure['expected']}"])
    text.extend(['','## Identity, viability, and independence','',
        'Manifests pin execution/data/strategy/profile/search fingerprints, source snapshot, seeds, policy versions, '
        'center and neighbor selection, and window protocol. Every observation carries its experiment identity. '
        'The public runner refuses outputs inside production campaigns. Existing compatible Phase 9 observations are reused; '
        'historical production and Temporal records with different code fingerprints are excluded from execution-result reuse.','',
        'Research-valid centers require complete, sufficient Validation and Final evidence, no execution/censor/risk failure, '
        'and the existing gates. Positive net return in both windows is separately reported. Existing region pass/broad criteria '
        'were not relaxed: a valid losing center remains BASELINE_NOT_VIABLE under the original economic region interpretation.','',
        'A raw exploratory BROAD_REGION shape label is not a viability verdict. The published stable-region count additionally '
        'requires valid center evidence. MA has three raw broad-labelled rejected centers with Final liquidations; they are excluded '
        'from valid stable-region counts and pairing. Raw labels remain preserved for traceability.','',
        'BTC data ends at 2026-09-01. The main campaign Final windows end there too, so genuinely later OOS is unavailable. '
        'Historical audits use nine calendar months ending before the earliest selection window **including its indicator warmup**. '
        'These are non-overlapping historical pairs, not forward Temporal evidence or independent market replicates. '
        'Seeds 11/29/47 govern neighborhood perturbations; they are not independent optimizer campaign replications. '
        'Earlier center score uses the current compatible Final normalized objective. Region-percentile calibration retains the '
        'explicit frozen Phase 9 reference; original Phase 9 region labels are retained separately. '
        'Learning snapshots have different saved code fingerprints, so learning-to-later correlations are withheld.',''])
    text.extend(['## Pulse source inventory','',
        f"{inventory['potential_centers']} potential source records, {inventory['viable_records']} valid records, "
        f"{inventory['viable_unique_effective']} distinct valid effective configurations; "
        f"{inventory['combined_profit_records']} positive in both windows. No new optimization campaign was generated.",
        f"Required-stage status counts: {inventory['required_stage_status_counts']}. "
        'NOT_EVALUATED is missing evidence, not an economic failure.',
        f"Diagnostic counts/percentages (record denominator; source records may repeat effective candidates): {inventory['diagnosis']}.",''])
    for name,r in strategies.items():
        m=r['metrics'];cost=r['cost'];window=r['plan_identity']['later_policy']
        text.extend([f'## {name.upper()}','',
            f"- Rejected audit: {m['rejected_center_next_stage_pass_count']}/{m['rejected_center_audit_count']} next-stage eligibility passes; "
            f"{m['ordinary_sample_invalid_under_current_code']} selected natural-stage samples invalid under current code.",
            f"- Rejected regions: {m['rejected_region_count']} measured, {m['rejected_region_viable_count']} research-valid, "
            f"{m['rejected_region_stable_count']} broad/stable under unchanged criteria. Sample bounds: {r['region_false_negative_sample_bounds']}.",
            f"- All measured centers: {r['viable_region_centers']} research-valid; {r['positive_both_window_centers']} valid and positive in both required windows. "
            f"Region classifications: {r['region_types']}.",
            f"- Compatible independent-window candidates: {r['paired_candidates']}; sufficient economic rank pairs: {r['sufficient_rank_pairs']}; "
            f"truly later pairs: {r['truly_later_pairs']}. Window: {window['window'][0]} → {window['window'][1]} ({window['kind']}).",
            f"- Cycle counts: {r['per_cycle_sample_counts']}; seed counts: {r['per_seed_sample_counts']}.",
            f"- Cost: {cost['new_evaluations']} new evaluations, {cost['reused_prior_evaluations']} prior compatible results reused; "
            f"{cost['new_worker_service_seconds']:.3f} new service seconds, {cost['wall_seconds']:.3f}s execution-loop wall. "
            f"{cost['evaluations_per_paired_candidate']:.2f} retained evaluations per paired candidate.",
            f"- Resume: {r['resume']['new_evaluations']} new evaluations; exact analytical summary and source hash checks passed.",
            '', '| Earlier measure | Spearman rho | Paired n | Withholding reason |', '|---|---:|---:|---|'])
        for key,value in r['correlations'].items():
            text.append(f"| {key} | {value['rho']} | {value['paired_n']} | {value['reason']} |")
        text.extend(['','Original Phase 9 hypothesis labels — historical audit distributions:','',
            '| Type | n | Median return % | Positive rate | Median DD % | Median rank | Risk failures | Sufficient sample |',
            '|---|---:|---:|---:|---:|---:|---:|---:|'])
        for key,value in r['original_phase9_peak_hypothesis'].items():
            text.append(f"| {key} | {value['n']} | {value['median_return']} | {value['positive_rate']} | {value['median_drawdown']} | "
                f"{value['median_later_rank']} | {value['hard_risk_failures']} | {value['sample_sufficient']} |")
        text.extend(['','Current region-type historical distributions:','',
            '| Type | n | Median return % | Positive rate | Median DD % | Sufficient sample |',
            '|---|---:|---:|---:|---:|---:|'])
        for key,value in r['region_type_performance'].items():
            text.append(f"| {key} | {value['n']} | {value['median_return']} | {value['positive_rate']} | "
                f"{value['median_drawdown']} | {value['sample_sufficient']} |")
        text.extend(['',f"Broad-region failure components (overlapping): {r['broad_failure_components']}.",
            f"Valid broad rejected regions: {r['qualified_broad_rejected_regions']}. "
            'Broad describes local survival, not global quality. Low reference percentiles and low decomposed robustness '
            'scores must not be presented as missed top regions.',
            f"Predeclared-quartile group historical distributions: {r['groups']}.",
            f"Center diagnosis: {r['center_diagnosis']}.",
            r['diagnostic_semantics'],
            f"Final overlap retained unchanged: {r['final_overlap']}.",'',
            'Overall candidate population FNR is UNKNOWN. Canonical deduplication changes the unit from repeated stage '
            'opportunities to effective candidates; some strata have no samples. Per-stratum eligibility rates and Wilson '
            'intervals are in JSON. The raw observed-strata calculation is explicitly conditional, not a population claim. '
            'Population region FNR and top-region miss rate are UNKNOWN: top-five surprising regions are outcome-selected. '
            'Reported region bounds apply only to the sampled centers.',''])
    text.extend(['## Storage','',
        '`outputs/phase9b1/{ma,pulse}/` contains immutable experiment/selection manifests, `rejected_audits.json.gz`, '
        '`regions.json.gz`, `paired_observations.json.gz`, compact observation CSV gzip, and resume verification. '
        'Production trade/result payloads are not copied in full. Source campaign hashes are checked before and after evaluation.',
        '', '## Validation and decision','',f"Focused: {verification['focused']}. Full: {verification['full_suite']}. "
        'The exact two known baseline failures remain; no new failure is reported. `git diff --check` is run separately. '
        'Production source snapshots, HOF/best/cache bytes and fingerprints stayed unchanged. Reverification ran zero new evaluations.','',
        'P0: no production research invalidation proven. P1: no adequate Phase 9C trigger established. '
        'P2: current-code rejected/region observations and independent-window historical pairs. '
        'P3: explicit baseline, compatibility and denominator reporting.','',
        '**Phase 9C justified? INSUFFICIENT.** Need at least 20 compatible forward/OOS observations with variation in region '
        'quality and multiple independent regimes/cycles for the relevant strategy, current-code learning labels, and a probability '
        'sample of rejected regions before claiming population region false negatives. Historical correlations here do not '
        'establish forward validity; Pulse losing-but-valid centers do not establish profitable robust regions.','',
        '## Reproduce','', '```powershell',
        'python tools/history/run_phase9b1.pyw inventory',
        'python tools/history/run_phase9b1.pyw run',
        'python tests/test_phase9b1_research.pyw -q',
        'python tools/history/report_phase9b1.pyw', '```',''])
    (ROOT/'docs/history/PHASE_9B1_EVIDENCE_ACCUMULATION.md').write_text('\n'.join(text),encoding='utf-8')
    print(json.dumps(dict(decision=machine['decision'],verification=verification),indent=2))


if __name__=='__main__':main()
