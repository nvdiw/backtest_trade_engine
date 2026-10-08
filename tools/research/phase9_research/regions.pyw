"""Bounded, offline local-region measurements with isolated resumable storage.

Uses strategy canonicalization and existing ordinal interpolation/rank analytics.
No region metric enters production history, Hall of Fame or promotion.
"""
import csv
import gzip
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
import statistics
import time

from optimizer_experiments import save, signature
from optimizer_learning import _finite_number, _score_percentiles
from phase9_research.evidence import classify_stage, OBSERVED
from research_statistics import grid_ordinal_position

DISTANCE_POLICY = 'effective-ordinal-l1-v1'
METRIC_POLICY = 'local-worst-window-v1'


class ParameterSpace:
    def __init__(self, grid, adapter, base):
        self.grid = {k: list(dict.fromkeys(v)) for k,v in grid.items()}
        if any(not v for v in self.grid.values()):
            raise ValueError('Empty parameter domain')
        self.adapter = adapter
        self.base = adapter.default_values(base)
        canonical_domains = getattr(getattr(adapter,'module',None),'CANONICAL_PARAMETER_DOMAINS',{})
        self.domains = {k:list(dict.fromkeys(canonical_domains.get(k,v))) for k,v in self.grid.items()}
        # Strategy declarations sometimes append numeric options (including
        # disabled sentinel zero) out of order. Numeric order is deterministic;
        # categorical declarations retain their explicit labels.
        for key,domain in self.domains.items():
            if all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in domain):
                self.domains[key]=sorted(domain)

    def canonical(self, params):
        effective = self.adapter.default_values({**self.base, **params})
        effective = self.adapter.canonicalize_candidate(effective, self.base)
        for side in ('long','short'):
            if effective.get('enable_'+side) is False or effective.get(side+'_enabled') is False:
                for key in effective:
                    if key.startswith(side+'_') and key!=side+'_enabled' and key in self.base:
                        effective[key]=self.base[key]
        inherited = getattr(self.adapter,'inherited_parameter',None)
        if callable(inherited):
            for key,value in list(effective.items()):
                parent = inherited(key)
                if value is None and parent:
                    effective[key]=effective.get(parent)
        return effective

    def axis_distance(self, key, a, b):
        domain = self.domains[key]
        if len(self.grid[key]) == 1 or a == b:
            return 0.0
        numeric = all(isinstance(v, (float,int)) and not isinstance(v,bool) for v in domain)
        if not numeric:
            return float(a != b)
        # Canonical domain order is the ordinal authority. Refined values
        # interpolate using existing analytics; extrapolate at boundary spacing
        # so distinct beyond-domain values do not collapse to zero distance.
        def coordinate(value):
            value = _finite_number(value)
            if value is None:
                raise ValueError(f'Invalid numeric coordinate: {key}')
            if value < domain[0]:
                return (value-domain[0])/(domain[1]-domain[0])
            if value > domain[-1]:
                return len(domain)-1+(value-domain[-1])/(domain[-1]-domain[-2])
            return grid_ordinal_position(domain,value)
        return abs(coordinate(a)-coordinate(b))

    def distances(self, left, right):
        left, right = self.canonical(left), self.canonical(right)
        return {k: self.axis_distance(k,left[k],right[k]) for k in self.grid}

    def distance(self, left, right):
        return sum(self.distances(left,right).values())

    def neighbors(self, center, budget=30, seed=42, importance=None, pair_parameters=3):
        if budget < 0:
            raise ValueError('Neighbor budget must be nonnegative')
        center = self.canonical(center)
        importance = importance or {}
        def weight(k):
            v = importance.get(k, 0)
            return float(v.get('weight',0) if isinstance(v,dict) else v)
        keys = sorted((k for k,v in self.grid.items() if len(v)>1), key=lambda k:(-weight(k),k))
        axes, singles = {}, []
        for key in keys:
            domain, current = self.domains[key], center[key]
            numeric = all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in domain)
            if numeric:
                # Radius by ordinal steps, including interpolation for off-grid centers.
                coordinate = grid_ordinal_position(domain,current)
                if coordinate is None:
                    continue
                proposals = []
                for radius in (1,2):
                    for direction in (-1,1):
                        position = coordinate+radius*direction
                        if 0 <= position <= len(domain)-1:
                            low = math.floor(position); high = math.ceil(position)
                            value = domain[low]+(position-low)*(domain[high]-domain[low])
                            if all(type(v) is int for v in domain):
                                value = int(round(value))
                            refined = current not in self.grid[key]
                            if min(self.grid[key]) <= value <= max(self.grid[key]) and (refined or value in self.grid[key]):
                                proposals.append((value,radius))
            else:
                proposals = [(v,1) for v in self.grid[key] if v != current]
            axes[key] = []
            for value,radius in proposals:
                candidate = self.canonical({**center,key:value})
                changed = [k for k in self.grid if candidate[k] != center[k] and len(self.grid[k])>1]
                if changed != [key] or not self.adapter.validate_candidate(candidate):
                    continue
                actual = self.distance(center,candidate)
                item = dict(params=candidate, parameters=[key], radius=radius, distance=actual)
                singles.append(item)
                if radius == 1:
                    axes[key].append(item)
        # Reserve both complete pair controls and exploration. Do not prioritize
        # all slots by global importance, which would hide other fragile axes.
        paired = []
        for a,b in itertools.combinations(keys[:pair_parameters],2):
            if axes[a] and axes[b]:
                first,second = axes[a][0],axes[b][0]
                combined = self.canonical({**first['params'],b:second['params'][b]})
                changed = [k for k in self.grid if combined[k] != center[k] and len(self.grid[k])>1]
                if set(changed)=={a,b} and self.adapter.validate_candidate(combined):
                    paired.extend([first,second,dict(params=combined,parameters=[a,b],radius=2,
                                                    distance=self.distance(center,combined))])
        seen = {signature(center)}
        output = []
        def accept(item):
            stamp = signature(item['params'])
            if stamp not in seen and len(output)<budget:
                output.append(item); seen.add(stamp)
        # Pair controls get at most a third of slots; remaining slots split
        # importance priority and seed-shuffled exploration across both radii.
        for item in paired[:max(0,budget//3)]:
            accept(item)
        priority = singles[:max(0,(budget-len(output))//2)]
        for item in priority:
            accept(item)
        exploration = list(singles)
        random.Random(seed).shuffle(exploration)
        for item in exploration:
            accept(item)
        return output


def region_fingerprint(strategy, search_fingerprint, center, environment):
    return signature(dict(strategy=strategy,search_fingerprint=search_fingerprint,
                          center=center,distance_policy=DISTANCE_POLICY,environment=environment))


def interaction_analysis(center_score, observations):
    """Match exact single-axis controls; negative residual means excess collapse."""
    singles = {(r['parameters'][0],signature(r['params'])):r for r in observations
               if len(r['parameters'])==1 and r.get('score') is not None}
    output = []
    for joint in observations:
        if len(joint['parameters'])!=2 or joint.get('score') is None or center_score is None:
            continue
        a,b = joint['parameters']; controls=[]
        for key in (a,b):
            expected = dict(joint['center_params']); expected[key]=joint['params'][key]
            control = singles.get((key,signature(expected)))
            if control is not None:
                controls.append(control)
        if len(controls)!=2:
            continue
        expected = sum(r['score']-center_score for r in controls)
        observed = joint['score']-center_score
        output.append(dict(parameters=[a,b],expected_independent_delta=expected,
                           observed_combined_delta=observed,interaction_residual=observed-expected,
                           distance=joint['distance']))
    return sorted(output,key=lambda r:r['interaction_residual'])


def region_summary(center, neighbors, windows, percentiles, collapse_fraction=.25):
    """Conservative candidate metric = worst frozen-window percentile.

    Pass requires valid sufficient evidence, positive net profit and existing
    eligibility on every window. Percentiles use a fixed cycle reference, never
    ranks inside each tiny neighborhood. Unobserved denominators are reported.
    """
    reduced=[]
    def reduce(params):
        observations=[windows.get(signature(params),{}).get(s) for s in percentiles]
        known=[r for r in observations if r is not None and not r.get('error') and r.get('result')]
        sufficient=[r for r in known if classify_stage(r) in OBSERVED]
        valid=[r for r in sufficient if _finite_number(r.get('objective_score')) is not None and not r.get('hard_rejected')]
        complete=len(known)==len(percentiles) and bool(percentiles)
        passed=(complete and len(valid)==len(percentiles) and all(r.get('eligible') and
                     (_finite_number(r['result'].get('total_profit_percent')) or 0)>0 for r in valid))
        scores=[percentiles[s].get(signature(params)) for s in percentiles]
        score=min(scores) if scores and all(v is not None for v in scores) else None
        profits=[_finite_number(r['result'].get('total_profit_percent')) for r in known]
        drawdowns=[_finite_number(r['result'].get('maximum_drawdown')) for r in known]
        return dict(observed=complete,valid=complete and len(valid)==len(percentiles),passed=bool(passed),
                    sufficient=complete and len(sufficient)==len(percentiles),score=score,
                    profit=min(profits) if complete and all(v is not None for v in profits) else None,
                    drawdown=max(abs(v) for v in drawdowns) if complete and all(v is not None for v in drawdowns) else None)
    center_stats=reduce(center)
    for neighbor in neighbors:
        reduced.append({**neighbor,**reduce(neighbor['params']), 'center_params':center})
    n=len(reduced)
    measured=[r for r in reduced if r['observed']]
    scores=[r['score'] for r in reduced if r['score'] is not None]
    profits=[r['profit'] for r in reduced if r['profit'] is not None]
    dd=[r['drawdown'] for r in reduced if r['drawdown'] is not None]
    pass_rate=sum(r['passed'] for r in measured)/len(measured) if measured else None
    sufficiency=sum(r['sufficient'] for r in reduced)/n if n else None
    median=statistics.median(scores) if scores else None
    center_score=center_stats['score']
    collapses=[(center_score-r['score'])>=collapse_fraction for r in reduced
               if r['score'] is not None and center_score is not None]
    fragility=sum(collapses)/len(collapses) if collapses else None
    # Coverage multiplies three transparent components; failed sample evidence
    # cannot yield a strong region simply from a high center rank.
    components=dict(pass_rate=pass_rate,median_percentile=median,sample_sufficiency=sufficiency,
                    observation_coverage=len(measured)/n if n else None)
    robustness=math.prod(components.values()) if all(v is not None for v in components.values()) else None
    sensitivity=[]
    for key in sorted({r['parameters'][0] for r in reduced if len(r['parameters'])==1}):
        rows=[r for r in reduced if r['parameters']==[key] and r['score'] is not None and center_score is not None]
        deltas=[r['score']-center_score for r in rows]
        sensitivity.append(dict(parameter=key,local_samples=len(rows),median_score_delta=statistics.median(deltas) if deltas else None,
            worst_score_delta=min(deltas) if deltas else None,pass_rate=sum(r['passed'] for r in rows)/len(rows) if rows else None,
            sensitivity=sum(v<=-collapse_fraction for v in deltas)/len(deltas) if deltas else None))
    output=dict(region_candidate_count=n,region_observed_count=len(measured),region_valid_count=sum(r['valid'] for r in reduced),
        region_pass_count=sum(r['passed'] for r in reduced),region_pass_rate=pass_rate,
        region_median_percentile=median,region_mean_percentile=statistics.fmean(scores) if scores else None,
        region_worst_percentile=min(scores) if scores else None,
        region_median_profit=statistics.median(profits) if profits else None,region_worst_profit=min(profits) if profits else None,
        region_median_drawdown=statistics.median(dd) if dd else None,region_worst_drawdown=max(dd) if dd else None,
        region_sample_sufficiency_rate=sufficiency,region_fragility_score=fragility,region_robustness_score=robustness,
        robustness_components=components,region_parameter_sensitivity=sensitivity,center=center_stats,
        collapse_fraction=collapse_fraction,metric_policy=METRIC_POLICY,
        pairwise_interactions=interaction_analysis(center_score,reduced))
    output['window_metrics']={}
    for stage in percentiles:
        observations=[windows.get(signature(r['params']),{}).get(stage) for r in reduced]
        known=[r for r in observations if r is not None and r.get('result') and not r.get('error')]
        profits=[_finite_number(r['result'].get('total_profit_percent')) for r in known]
        profits=[v for v in profits if v is not None]
        ranks=[percentiles[stage].get(signature(r['params'])) for r in reduced]
        ranks=[v for v in ranks if v is not None]
        output['window_metrics'][stage]=dict(observed=len(known),valid=sum(classify_stage(r) in OBSERVED for r in known),
            median_percentile=statistics.median(ranks) if ranks else None,
            median_profit=statistics.median(profits) if profits else None,worst_profit=min(profits) if profits else None,
            pass_count=sum(bool(r.get('eligible')) and classify_stage(r) in OBSERVED and
                (_finite_number(r['result'].get('total_profit_percent')) or 0)>0 for r in known))
    for radius in (1,2):
        rows=[r for r in measured if r['radius']==radius and len(r['parameters'])==1]
        output[f'region_distance_{radius}_pass_rate']=sum(r['passed'] for r in rows)/len(rows) if rows else None
        output[f'region_distance_{radius}_sample_count']=len(rows)
    output['interpretation']=('INSUFFICIENT' if n<4 or len(measured)<.8*n or sufficiency<.8 or center_score is None else
        'BASELINE_NOT_VIABLE' if not center_stats['passed'] else
        'ISOLATED_PEAK' if center_score>=.8 and fragility>=.5 and median<center_score-.25 else
        'BROAD_REGION' if pass_rate>=.8 and median>=center_score-.1 and fragility<=.2 else 'MIXED')
    return output


def empirical_percentiles(reference, evaluations, stage):
    """Frozen reference empirical CDF, tie-aware and [0,1]."""
    reference=[_finite_number(r.get('time_normalized_score',r.get('objective_score'))) for r in reference]
    reference=sorted(v for v in reference if v is not None)
    output={}
    for key,records in evaluations.items():
        record=records.get(stage)
        score=_finite_number(record.get('time_normalized_score',record.get('objective_score'))) if record else None
        if reference and score is not None and classify_stage(record) in OBSERVED:
            # Out-of-reference points are clipped; ties match repository ranking.
            lower=sum(v<score for v in reference); equal=sum(v==score for v in reference)
            output[key]=(1. if len(reference)==1 and equal else
                         max(0.,min(1.,(lower+(equal-1)/2)/max(1,len(reference)-1))))
    return output


class ResearchStore:
    """One compact observation per exact effective params/window/environment.

    Atomic gzip checkpoints; no production result copying. Manifest pins plans.
    Completed errors are recorded as errors and never reused as economic labels.
    """
    def __init__(self,directory,manifest):
        self.directory=Path(directory); self.directory.mkdir(parents=True,exist_ok=True)
        self.manifest=manifest
        path=self.directory/'region_manifest.json'
        if path.exists() and json.loads(path.read_text(encoding='utf-8'))!=manifest:
            raise ValueError('Research manifest differs; use a new research directory')
        save(path,manifest)
        self.path=self.directory/'region_observations.csv.gz'
        self.rows={}
        if self.path.exists():
            with gzip.open(self.path,'rt',encoding='utf-8',newline='') as stream:
                for row in csv.DictReader(stream):
                    self.rows[row['key']]=json.loads(row['observation'])

    def key(self,params,window):
        return signature(dict(params=params,window=window,environment=self.manifest['environment']))

    def put(self,key,row):
        self.rows[key]=row
        temp=self.path.with_suffix('.tmp')
        with temp.open('wb') as raw:
            with gzip.GzipFile(fileobj=raw,mode='wb',mtime=0,filename='') as zipped:
                import io
                with io.TextIOWrapper(zipped,encoding='utf-8',newline='') as stream:
                    writer=csv.writer(stream); writer.writerow(['key','observation'])
                    for stamp in sorted(self.rows):
                        writer.writerow([stamp,json.dumps(self.rows[stamp],sort_keys=True,allow_nan=False)])
        temp.replace(self.path)

    def evaluate(self,params,window,evaluator):
        key=self.key(params,window)
        if key not in self.rows:
            self.put(key,evaluator(params,window))
        return self.rows[key]

    def import_observations(self,directory):
        """Explicit research re-analysis; never accept changed evaluation code.

        Only research-method hash may differ. Raw evaluation evidence is reused,
        not historical production targets. New method/plan gets its own manifest.
        """
        directory=Path(directory)
        source_manifest=json.loads((directory/'region_manifest.json').read_text(encoding='utf-8'))
        comparable=lambda env:{k:v for k,v in env.items() if k!='research_code_sha256'}
        if comparable(source_manifest['environment'])!=comparable(self.manifest['environment']):
            raise ValueError('Research reuse requires identical production code/data/config/windows')
        imported=0
        with gzip.open(directory/'region_observations.csv.gz','rt',encoding='utf-8',newline='') as stream:
            for entry in csv.DictReader(stream):
                row=json.loads(entry['observation'])
                window=[row['range_start'],row['range_end']]
                old_key=signature(dict(params=row['params'],window=window,environment=source_manifest['environment']))
                if old_key!=entry['key']:
                    raise ValueError('Imported observation identity does not match its manifest')
                key=self.key(row['params'],window)
                if key not in self.rows:
                    self.rows[key]=row;imported+=1
        if imported:
            key=next(reversed(self.rows));self.put(key,self.rows[key])
        return imported


def hof_diversity(records,space,radius=2):
    centers=[space.canonical(r.get('effective_params') or r['params']) for r in records]
    unique=list({signature(p):p for p in centers}.values())
    distances={(i,j):space.distance(a,b) for i,a in enumerate(unique) for j,b in enumerate(unique) if i<j}
    parent=list(range(len(unique)))
    def root(i):
        while parent[i]!=i:
            i=parent[i]
        return i
    for (i,j),distance in distances.items():
        if distance<=radius:
            parent[root(j)]=root(i)
    clusters={}
    for i,p in enumerate(unique):
        clusters.setdefault(root(i),[]).append(signature(p))
    counts=[sum(signature(p) in members for p in centers) for members in clusters.values()]
    nearest=[min((d for (i,j),d in distances.items() if k in (i,j)),default=None) for k in range(len(unique))]
    known=[v for v in nearest if v is not None]
    return dict(hof_candidates=len(records),effective_unique=len(unique),distinct_effective_regions=len(clusters),
                largest_region_share=max(counts)/len(records) if records else None,
                median_pairwise_distance=statistics.median(distances.values()) if distances else None,
                nearest_neighbor_distances=known,region_radius=radius,
                clustering='connected components at L1 radius; transitive chains may span more than radius')
