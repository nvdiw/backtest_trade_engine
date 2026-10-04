"""Strict research-only cohort/window contracts; no optimizer policy hooks."""
from datetime import datetime
import gzip
import json
import math
from pathlib import Path
import statistics

from optimizer_experiments import signature
from optimizer_policy import sample_evidence
from surrogate_diagnostics import rank_correlation
from optimizer_learning import _finite_number,_score_percentiles

POLICY='phase9b2-independent-v3-archived-sources'


def date(value):
    return datetime.fromisoformat(str(value).replace('Z','+00:00'))


def freeze(path,value):
    path=Path(path)
    encoded=json.dumps(value,sort_keys=True,allow_nan=False,separators=(',',':'))+'\n'
    if path.exists():
        if json.loads(path.read_text(encoding='utf-8'))!=value:
            raise ValueError('Frozen research manifest changed')
        return signature(value)
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp');temporary.write_text(encoded,encoding='utf-8');temporary.replace(path)
    return signature(value)


def deduplicate(rows):
    unique={}
    for row in rows:
        key=signature(dict(strategy=row['strategy'],params=row['effective_parameters']))
        unique.setdefault(key,row)
    return list(unique.values())


def block_kind(candidate,block,bounds):
    start,end=date(block['start']),date(block['end'])
    warmup=date(block.get('input_start',block['start']))
    if warmup>start or start>=end or warmup<date(bounds[0]) or end>date(bounds[1]):
        return 'UNUSABLE_FOR_INDEPENDENT_TEST'
    for lo,hi in candidate['selection_windows']:
        if warmup<date(hi) and end>date(lo):return 'UNUSABLE_FOR_INDEPENDENT_TEST'
    return 'TRUE_LATER_OOS' if warmup>date(candidate['selection_data_end']) else 'NONOVERLAPPING_HISTORICAL'


def validate_blocks(cohort,blocks,bounds):
    if not cohort or not blocks:raise ValueError('Empty independent cohort/window protocol')
    seen=set()
    for row in cohort:
        if not row.get('provenance_verified') or not row.get('code_compatibility_verified'):
            raise ValueError('Unverified historical candidate provenance/semantics')
        if date(row['region_data_end'])>date(row['selection_data_end']):
            raise ValueError('Region labels use future selection data')
        if any(date(hi)>date(row['selection_data_end']) for lo,hi in row['selection_windows']):
            raise ValueError('Selection cutoff omits evidence windows')
    for block in blocks:
        if block['oos_block_id'] in seen:raise ValueError('Duplicate OOS block ID')
        seen.add(block['oos_block_id'])
        for row in cohort:
            if block_kind(row,block,bounds)!='TRUE_LATER_OOS':
                raise ValueError('Unavailable, overlapping, or earlier historical OOS window')
        for other in blocks:
            if other is block:continue
            if date(block.get('input_start',block['start']))<date(other['end']) and date(block['end'])>date(other.get('input_start',other['start'])):
                raise ValueError('OOS blocks overlap, including feature warmup')


def predictors(row):
    a,b=row.get('center_percentile'),row.get('region_robustness_score')
    if a is None or b is None:return dict(quality=a,robustness=b,product=None,geometric=None,harmonic=None)
    if not all(math.isfinite(v) and 0<=v<=1 for v in (a,b)):raise ValueError('Invalid normalized quality/robustness')
    return dict(quality=a,robustness=b,product=a*b,geometric=math.sqrt(a*b),harmonic=2*a*b/(a+b) if a+b else 0.)


def pair_identity(candidate,block,environment,cohort_hash,block_hash):
    return signature(dict(strategy=candidate['strategy'],params=candidate['effective_parameters'],
        block=block,environment=environment,cohort_hash=cohort_hash,block_hash=block_hash,policy=POLICY))


def classify(observation,policy,params,block):
    if observation.get('error'):return 'EXECUTION_FAILED'
    result=observation.get('result') or {}
    if observation.get('evaluation_censored') or result.get('evaluation_censored'):return 'CENSORED'
    return sample_evidence(result,policy,params,block['start'],block['end'])['sample_status']


def oos_record(candidate,block,observation):
    result=observation.get('result') or {}
    sample=sample_evidence(result,candidate['sample_policy'],candidate['effective_parameters'],block['start'],block['end'])
    status=classify(observation,candidate['sample_policy'],candidate['effective_parameters'],block)
    profit=_finite_number(result.get('total_profit_percent'));dd=_finite_number(result.get('maximum_drawdown'))
    liquidations=_finite_number(result.get('liquidations'));risk=candidate['risk_policy']
    return dict(candidate_id=candidate['candidate_id'],strategy=candidate['strategy'],oos_block_id=block['oos_block_id'],
        start=block['start'],end=block['end'],days=(date(block['end'])-date(block['start'])).total_seconds()/86400,
        total_profit_percent=profit,maximum_drawdown=dd,closed_trades=_finite_number(result.get('closed_trades')),
        long_trades=_finite_number(result.get('long_trades')),short_trades=_finite_number(result.get('short_trades')),
        liquidations=liquidations,sample_status=sample['sample_status'],sufficiency=status,
        directional_sample_status={side:evidence['status'] for side,evidence in sample['directional'].items()},
        economic_status=status if status in ('EXECUTION_FAILED','CENSORED') else 'UNKNOWN' if profit is None else
            'POSITIVE' if profit>0 else 'NEGATIVE' if profit<0 else 'NEUTRAL',
        risk_status='UNKNOWN' if dd is None or liquidations is None else 'FAILED' if abs(dd)>risk['max_drawdown'] or
            liquidations>risk['max_liquidations'] else 'PASSED',objective_score=_finite_number(observation.get('objective_score')),
        oos_percentile=None,configuration_identity=signature(dict(strategy=candidate['strategy'],params=candidate['effective_parameters'])),
        **{key:candidate[key] for key in ('region_class','center_score','center_percentile','region_robustness_score',
            'region_pass_rate','region_median_percentile','region_fragility_score')},**predictors(candidate))


def assign_ranks(rows):
    for strategy,block in {(r['strategy'],r['oos_block_id']) for r in rows}:
        eligible=[r for r in rows if r['strategy']==strategy and r['oos_block_id']==block
            and r['sufficiency']=='SUFFICIENT' and r['economic_status'] not in ('UNKNOWN','EXECUTION_FAILED','CENSORED')]
        ranks=_score_percentiles([dict(candidate_id=r['pair_identity'],profit=r['total_profit_percent']) for r in eligible],
            score_getter=lambda r:r['profit'])
        for row in rows:
            if row['strategy']==strategy and row['oos_block_id']==block:row['oos_percentile']=ranks.get(row['pair_identity'])
    return rows


def evaluate_pairs(directory,cohort,blocks,bounds,environment,evaluator):
    """Guard the entire batch before invoking any worker; immutable pair files."""
    validate_blocks(cohort,blocks,bounds)
    directory=Path(directory)
    cohort_hash=freeze(directory/'frozen_cohort.json',cohort)
    block_hash=freeze(directory/'oos_blocks.json',blocks)
    freeze(directory/'environment.json',environment)
    rows=[];new=reused=0
    for candidate in deduplicate(cohort):
        for block in blocks:
            key=pair_identity(candidate,block,environment,cohort_hash,block_hash)
            path=directory/'pairs'/(key+'.json.gz')
            if path.exists():
                with gzip.open(path,'rt',encoding='utf-8') as stream:row=json.load(stream)
                if row['pair_identity']!=key:raise ValueError('Stored pair fingerprint mismatch')
                reused+=1
            else:
                value=evaluator(candidate,block)
                row=dict(pair_identity=key,candidate=candidate,block=block,**oos_record(candidate,block,value))
                path.parent.mkdir(parents=True,exist_ok=True)
                temporary=path.with_suffix('.tmp')
                with temporary.open('wb') as raw:
                    with gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0) as zipped:
                        zipped.write(json.dumps(row,allow_nan=False,separators=(',',':')).encode())
                temporary.replace(path);new+=1
            rows.append(row)
    return assign_ranks(rows),dict(evaluations_requested=len(rows),evaluations_reused=reused,new_evaluations=new)


def correlations(rows,minimum=20):
    """Only sufficient unique candidate-block evidence; no pseudo-replicated pool."""
    unique={r['pair_identity']:r for r in rows if r['sufficiency']=='SUFFICIENT'}
    groups={block:[r for r in unique.values() if r['oos_block_id']==block]
            for block in sorted({r['oos_block_id'] for r in unique.values()})}
    grouped={}
    for row in unique.values():grouped.setdefault(row['configuration_identity'],[]).append(row)
    groups['pooled_unique_configurations']=[dict(pool[0],oos_percentile=statistics.median(r['oos_percentile'] for r in pool))
        for pool in grouped.values()]
    output={}
    for group,pool in groups.items():
        report={}
        for key in ('center_score','center_percentile','region_robustness_score','region_pass_rate',
                    'region_median_percentile','region_fragility_score','quality','robustness','product','geometric','harmonic'):
            pairs=[(r.get(key),r.get('oos_percentile')) for r in pool]
            pairs=[(a,b) for a,b in pairs if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)]
            n=len(pairs);constant=len({a for a,b in pairs})<2 or len({b for a,b in pairs})<2
            report[key]=dict(paired_n=n,rho=rank_correlation(*zip(*pairs)) if n>=minimum and not constant else None,
                            strength='DESCRIPTIVE',reason='insufficient_pairs' if n<minimum else 'constant_rank' if constant else None)
        output[group]=report
    return output
