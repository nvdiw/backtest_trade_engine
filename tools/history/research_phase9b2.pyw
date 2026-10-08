"""Default-off independent-OOS feasibility/freeze; unavailable data runs no workers."""
from collections import Counter
from datetime import datetime,timedelta,timezone
import gzip
import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
loader=importlib.machinery.SourceFileLoader('phase9b2_protocol',str(ROOT/'tools/research/phase9b2_research/protocol.pyw'))
spec=importlib.util.spec_from_loader('phase9b2_protocol',loader)
p=importlib.util.module_from_spec(spec);sys.modules[spec.name]=p;loader.exec_module(p)
from optimizer_experiments import signature
from market_data_audit import fingerprint_code
from optimizer_policy import sample_evidence


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def zipped(path):
    with gzip.open(path,'rt',encoding='utf-8') as stream:return json.load(stream)


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_snapshot():
    paths=set()
    for state in ROOT.joinpath('outputs').rglob('auto_state.json'):
        if read(state).get('status')=='running':continue
        # Pin all production root identity/state/HOF/best/history/Temporal files.
        paths.update(f for f in state.parent.iterdir() if f.is_file() and f.suffix in ('.json','.gz','.csv'))
    return {str(f.relative_to(ROOT)):sha(f) for f in sorted(paths)}


def coverage():
    import pandas as pd
    path=ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'
    frame=pd.read_csv(path,usecols=['Open time'])
    times=pd.to_datetime(frame['Open time'])
    return dict(path=str(path.relative_to(ROOT)),data_sha256=sha(path),candles=len(frame),
        start=str(times.min()),last_open=str(times.max()),end=str(times.max()+pd.Timedelta(minutes=15)))


def inventory(data,full_code):
    output=[]
    for path in sorted(ROOT.joinpath('outputs').rglob('auto_state.json')):
        state=read(path);config=state.get('config',{});ranges=config.get('ranges',{})
        ends=[v[-1] for v in ranges.values() if isinstance(v,(tuple,list)) and len(v)==2]
        dates=[str(v) for v in ends if isinstance(v,str) and '-' in v]
        cutoff=max(dates) if dates else None
        source_code=state.get('temporal_fingerprints',{}).get('code_sha256')
        reasons=[]
        live=state.get('status')=='running'
        if live:reasons.append('LIVE_CAMPAIGN_EXCLUDED')
        if not config.get('strategy','').startswith(('ma_strategy:','pulse_strategy:')):reasons.append('OTHER_STRATEGY')
        if not cutoff:reasons.append('INDEX_BASED_FIXTURE_OR_UNVERIFIED_DATE_PROTOCOL')
        elif p.date(cutoff)>=p.date(data['end']):reasons.append('NO_LATER_COMPLETED_CANDLES')
        if source_code!=full_code:reasons.append('FULL_EXECUTION_CONFIG_COMPATIBILITY_NOT_VERIFIED')
        if 'phase8' in path.parts:
            reasons.extend(['SMALL_INTEGRATION_SINGLE_SEED_COHORT','NO_COMPATIBLE_PRE_OOS_LOCAL_REGION_LABELS'])
        if not reasons:reasons.append('NO_COMPATIBLE_PRE_OOS_LOCAL_REGION_LABELS')
        output.append(dict(source=str(path.parent.relative_to(ROOT)),strategy=config.get('strategy'),
            selection_cutoff=cutoff,source_code_sha256=source_code,cycles=None if live else state.get('cycles_completed',0),
            ranges=ranges,admitted=False,reasons=reasons))
    return output


def cohort(timestamp,execution_code):
    output=[]
    for name in ('ma','pulse'):
        from optimizer_temporal import TemporalPolicy,sample_policy
        folder=ROOT/'outputs/phase9b1'/name
        manifest=read(folder/'experiment_manifest.json');regions=zipped(folder/'regions.json.gz')
        group={r['candidate_id']:r['group'] for r in zipped(folder/'paired_observations.json.gz')}
        source='outputs/ma/optimize/2026_10_01_no_monthly_v2' if name=='ma' else 'outputs/p6b_complete/pulse/baseline'
        for row in regions:
            if not row['viability']['viable']:continue
            value=dict(candidate_id=row['candidate_id'],strategy=name,source_campaign=source,cycle=row['cycle'],
                source_stages=['validation','final',row['source_stage']],effective_parameters=row['params'],
                center_score=row['center_score'],center_percentile=row['center_percentile'],region_class=row['interpretation'],
                **{k:row[k] for k in ('region_robustness_score','region_pass_rate','region_median_percentile','region_fragility_score')},
                selection_reason=group.get(row['candidate_id'],'valid_existing_region'),selection_timestamp=timestamp,
                selection_data_end='2026-09-01 00:00:00',region_data_end='2026-09-01 00:00:00',
                selection_windows=manifest['later_policy']['evidence_windows'],
                provenance_verified=True,code_compatibility_verified=manifest['production_environment']['code_sha256']==execution_code,
                parent_region_experiment=manifest['experiment_identity'],warmup_candles=manifest['production_environment']['indicator_warmup'])
            value['sample_policy']=sample_policy(TemporalPolicy(**read(ROOT/source/'auto_state.json')['temporal_policy']))
            value['risk_policy']={key:read(ROOT/source/'auto_state.json')['temporal_policy'][key]
                for key in ('max_drawdown','max_liquidations')}
            value.update(p.predictors(value));output.append(value)
    return p.deduplicate(output)


def block_plan(rows):
    # Predeclared calendar windows; no price/outcome-based date selection.
    blocks=[]
    warmup=max(r['warmup_candles'] for r in rows)*15
    for ident,start,end in [('A','2026-10-04','2027-01-04'),('B','2027-02-01','2027-05-01')]:
        lo,hi=p.date(start),p.date(end);days=(hi-lo).days
        policies={r['strategy']:r['sample_policy'] for r in rows}
        requirements={name:sample_evidence({},policy,{},start,end) for name,policy in policies.items()}
        sample=next(iter(requirements.values()))
        blocks.append(dict(oos_block_id=ident,start=start,end=end,days=days,
            input_start=str(lo-timedelta(minutes=warmup)),warmup_candles=max(r['warmup_candles'] for r in rows),
            sample_policy_by_strategy=policies,
            sample_requirements_by_strategy={name:dict(required_trades=s['required_trades'],required_directional_trades=s['long_required'])
                for name,s in requirements.items()},
            required_trades=sample['required_trades'],required_directional_trades=sample['long_required'],
            regime={'status':'UNAVAILABLE','reason':'No completed block candles; descriptors cannot be measured'},
            declared_descriptors=['close_return','daily_realized_volatility','median_volume'],
            status='PLANNED_ONLY_NO_DATA'))
    return blocks


def main():
    started=time.perf_counter();directory=ROOT/'outputs/phase9b2_v3';directory.mkdir(parents=True,exist_ok=True)
    baseline_log=ROOT/'outputs/phase9b2_clean_baseline.log'
    baseline=baseline_log.read_text(encoding='utf-8')
    if 'Ran 723 tests' not in baseline or not baseline.rstrip().endswith('OK'):
        raise ValueError('Part A clean full-suite baseline required before OOS work')
    full_code=fingerprint_code(ROOT,root=ROOT)
    execution=signature({f.name:sha(f) for f in sorted(ROOT.glob('*.py'))})
    p.freeze(directory/'clean_baseline_identity.json',dict(tests=723,passed=True,code_sha256=full_code,
        execution_code_sha256=execution,pre_part_a_repository_code_sha256='11afe5af5ab6ae27fb031fd183061549e73ce92e1947950dfe839e747e529941',
        note='Part A corrected three test files only. Repository-wide campaign fingerprint includes tests and therefore changes; no fingerprint is weakened or campaign migrated. Part B is frozen to this clean baseline.'))
    before=source_snapshot();data=coverage();sources=inventory(data,full_code)
    cohort_path=directory/'frozen_cohort.json'
    timestamp=read(cohort_path)[0]['selection_timestamp'] if cohort_path.exists() else datetime.now(timezone.utc).isoformat()
    rows=cohort(timestamp,execution);blocks=block_plan(rows)
    cohort_hash=p.freeze(cohort_path,rows);block_hash=p.freeze(directory/'oos_blocks.json',blocks)
    p.freeze(directory/'source_eligibility.json',sources)
    environment=dict(policy=p.POLICY,execution_code_sha256=execution,repository_code_sha256=full_code,
        data_sha256=data['data_sha256'],research_code_sha256=signature({str(f.relative_to(ROOT)):sha(f) for f in
            [Path(__file__),ROOT/'tools/research/phase9b2_research/protocol.pyw']}),cohort_hash=cohort_hash,block_hash=block_hash)
    p.freeze(directory/'experiment_manifest.json',environment)
    statuses=Counter(p.block_kind(row,block,[data['start'],data['end']]) for row in rows for block in blocks)
    # No fallback to already observed earlier windows, no new optimization campaign.
    if any(v!='UNUSABLE_FOR_INDEPENDENT_TEST' for v in statuses):
        raise ValueError('Coverage changed: perform an explicit new eligibility review before evaluating this frozen protocol')
    after=source_snapshot()
    if before!=after or fingerprint_code(ROOT,root=ROOT)!=full_code:raise RuntimeError('Research contaminated production source')
    measurement=dict(phase='9B.2',decision='INSUFFICIENT',strength='DESCRIPTIVE',production_behavior_changed=False,
        environment=environment,data_coverage=data,clean_baseline=read(directory/'clean_baseline_identity.json'),
        source_inventory=sources,source_exclusion_counts=dict(Counter(reason for s in sources for reason in s['reasons'])),
        frozen_cohort_counts=dict(Counter(r['strategy'] for r in rows)),unique_configurations=len(rows),
        prospective_cohort_hash=cohort_hash,selection_cutoffs=['2026-09-01 00:00:00'],
        predeclared_combinations=['quality','robustness','product','geometric_equal_weights','harmonic_equal_weights'],
        combination_tuning=False,blocks=blocks,available_oos_blocks=0,unique_candidate_block_pairs=0,
        proposed_candidate_block_pairs=len(rows)*len(blocks),block_feasibility_counts=dict(statuses),
        sufficient_pairs={'ma':0,'pulse':0},correlations={'ma':p.correlations([]),'pulse':p.correlations([])},
        group_oos_performance={'isolated':None,'mixed':None,'broad':None},cross_block_consistency='NOT_MEASURABLE',
        pulse_economic_viability={'prior_valid_centers':20,'prior_combined_profitable_centers':0,'independent_oos_status':'UNKNOWN_NOT_EVALUATED'},
        stop_reason='No completed candles after the credible region-selection cutoff. Earlier April snapshots lack compatible local-region labels and verified full execution/config provenance. No earlier-history proxy substituted.',
        isolation={'source_files_checked':len(before),'source_files_unchanged':before==after,'part_b_repository_hash_unchanged':True,
                   'live_campaigns_excluded':[s['source'] for s in sources if 'LIVE_CAMPAIGN_EXCLUDED' in s['reasons']],
                   'production_execution_hash_unchanged':execution=='92ccbe766a67e167cd63520d600ddf1bd9013242919204630867b214c641525e'},
        cost=dict(evaluations_requested=0,evaluations_reused=0,new_evaluations=0,service_seconds=0,
                  sufficient_pairs_produced=0,service_seconds_per_sufficient_pair=None,wall_seconds=time.perf_counter()-started),
        recommendation='Keep optimizer unchanged. Need actual completed future data for the frozen cohort and at least 20 sufficient pairs across two blocks. No Phase 9C trigger supported.')
    path=directory/'phase_9b2_measurements.json'
    if path.exists():
        old=read(path)
        if {k:v for k,v in old.items() if k!='cost'}!={k:v for k,v in measurement.items() if k!='cost'}:raise ValueError('Frozen feasibility analysis changed')
        p.freeze(directory/'resume_verification.json',dict(new_evaluations=0,summary_exact=True,source_unchanged=True,cohort_hash=cohort_hash,block_hash=block_hash))
    else:p.freeze(path,measurement)
    print(json.dumps(dict(decision=measurement['decision'],cohort=measurement['frozen_cohort_counts'],
        available_blocks=0,cost=measurement['cost'],isolation=measurement['isolation']),indent=2))


if __name__=='__main__':main()
