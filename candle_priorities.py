"""Historical long/short research priorities, ranked on older observations only."""
from datetime import date,datetime,timedelta
import json
import math

import numpy as np

from candle_path import describe_returns
from candle_probability import wilson
from candle_screen import ScreenContext
from candle_trend import LIMITS


DEFAULT=dict(train_pct=70,model='raw',shape='impulse',sample='complete',exclude_large=True,month_basis='day',
             min_n=60,min_years=3,min_year_n=5,min_lift_pp=1.,min_stable_pct=60.,min_median_pct=0.,
             min_validation_n=20,require_ci=True,move_threshold_pct=1.)
SCOPES={'month':('day',('month_of_year',)),'day':('day',('day',)),
        'weekday':('day',('weekday',)),'hour':('hour',('hour',)),'slot':('native',('slot',))}


def validate(value=None):
    q={**DEFAULT,**(value or {})}
    for key,low,high in [('train_pct',20,90),('min_n',1,1000000),('min_years',1,100),('min_year_n',1,100000),('min_validation_n',1,1000000)]:
        if isinstance(q[key],bool) or not isinstance(q[key],int) or not low<=q[key]<=high:raise ValueError('Invalid '+key)
    for key,low,high in [('min_lift_pp',0,100),('min_stable_pct',0,100),('min_median_pct',0,1000),('move_threshold_pct',0.000001,1000)]:
        if isinstance(q[key],bool) or not isinstance(q[key],(int,float)) or not math.isfinite(q[key]) or not low<=q[key]<=high:raise ValueError('Invalid '+key)
    for key in ('exclude_large','require_ci'):
        if not isinstance(q[key],bool):raise ValueError('Invalid '+key)
    for key,allowed in [('model',('raw','band')),('shape',('range','p90','impulse')),('sample',('complete','observed')),('month_basis',('day','month'))]:
        if q[key] not in allowed:raise ValueError('Invalid '+key)
    return {key:q[key] for key in DEFAULT}


def _sharp(r,unit,config,shape,p90):
    if shape=='p90':return None if p90 is None else r['range_pct']>0 and r['range_pct']>=p90
    threshold,body=LIMITS[unit]
    if shape=='range':return r['range_pct']>=threshold and r['range_pct']>0
    return bool(r['range_pct']>=threshold and r['body_pct']>=body and r['body_share_pct'] is not None and r['body_share_pct']>=config['direction_body_min_share'] and
                ((r['return_pct']>0 and r['close_position_pct']>=80) or (r['return_pct']<0 and r['close_position_pct']<=20)))


def _totals(rows):
    result=dict(n=len(rows),counts={s:0 for s in ('up','down','neutral')},years={})
    for r in rows:
        result['counts'][r['side']]+=1;y=result['years'].setdefault(r['year'],dict(n=0,up=0,down=0,neutral=0));y['n']+=1;y[r['side']]+=1
    return result


def _summary(rows,total,side,q):
    n=len(rows);count=sum(r['side']==side for r in rows);opposite='down' if side=='up' else 'up';factor=1 if side=='up' else -1
    stats=describe_returns([factor*r['return_pct'] for r in rows]);rest=total['n']-n;rest_count=total['counts'][side]-count
    by_year={}
    for r in rows:by_year.setdefault(r['year'],[]).append(r)
    years=[];weight=0;lift_sum=0;baseline_sum=0;matched_events=0;positive=0;eligible=0
    for year,part in sorted(by_year.items()):
        ny=len(part);events=sum(r['side']==side for r in part);other_n=total['years'][year]['n']-ny;other_events=total['years'][year][side]-events
        p=events/ny*100;base=other_events/other_n*100 if other_n else None;lift=p-base if base is not None else None
        used=ny>=q['min_year_n'] and other_n>=q['min_year_n']
        if used:eligible+=1;weight+=ny;lift_sum+=ny*lift;baseline_sum+=ny*base;matched_events+=events;positive+=int(lift>0)
        annual=describe_returns([factor*r['return_pct'] for r in part])
        years.append(dict(year=year,n=ny,events=events,rate_pct=p,baseline_n=other_n,baseline_rate_pct=base,lift_pp=lift,eligible=used,
                          mean_favorable_pct=annual['mean_return_pct'],median_favorable_pct=annual['median_return_pct']))
    sharp_known=bool(n) and all(r['sharp'] is not None for r in rows)
    sharp_events=sum(bool(r['sharp']) and r['side']==side for r in rows) if sharp_known else None
    strong=sum((r['close']-r['open'])*factor>r['open']*q['move_threshold_pct']/100 for r in rows)
    adverse=sum((r['close']-r['open'])*factor< -r['open']*q['move_threshold_pct']/100 for r in rows)
    return dict(n=n,years=len(by_year),events=count,opposite_events=sum(r['side']==opposite for r in rows),neutral_events=sum(r['side']=='neutral' for r in rows),
                rate_pct=count/n*100 if n else None,wilson95_pct=wilson(count,n),baseline_n=rest,baseline_rate_pct=rest_count/rest*100 if rest else None,
                lift_pp=count/n*100-rest_count/rest*100 if n and rest else None,matched_lift_pp=lift_sum/weight if weight else None,
                matched_rate_pct=matched_events/weight*100 if weight else None,matched_baseline_pct=baseline_sum/weight if weight else None,eligible_years=eligible,positive_years=positive,stable_years_pct=positive/eligible*100 if eligible else None,
                mean_favorable_pct=stats['mean_return_pct'],median_favorable_pct=stats['median_return_pct'],p10_favorable_pct=stats['p10_return_pct'],p90_favorable_pct=stats['p90_return_pct'],
                mean_abs_pct=stats['mean_abs_return_pct'],sharp_same_count=sharp_events,sharp_same_pct=sharp_events/n*100 if sharp_events is not None else None,
                strong_count=strong,strong_pct=strong/n*100 if n else None,adverse_count=adverse,adverse_pct=adverse/n*100 if n else None,yearly=years)


def _assess(train,validation,q):
    reasons=[]
    if train['n']<q['min_n']:reasons.append('samples')
    if train['eligible_years']<q['min_years']:reasons.append('years')
    if train['matched_lift_pp'] is None:reasons.append('baseline')
    elif train['matched_lift_pp']<=q['min_lift_pp']:reasons.append('lift')
    if train['rate_pct'] is None or train['rate_pct']<=50:reasons.append('majority')
    if train['median_favorable_pct'] is None or train['median_favorable_pct']<=q['min_median_pct']:reasons.append('median')
    if train['stable_years_pct'] is None or train['stable_years_pct']<q['min_stable_pct']:reasons.append('stability')
    if q['require_ci'] and (train['wilson95_pct'][0] is None or train['wilson95_pct'][0]<=50):reasons.append('interval')
    status='insufficient' if any(r in reasons for r in ('samples','years','baseline')) else 'no_edge' if reasons else 'eligible'
    valid='insufficient' if validation['n']<q['min_validation_n'] or validation['matched_lift_pp'] is None else 'aligned' if validation['rate_pct']>50 and validation['matched_lift_pp']>0 and validation['median_favorable_pct']>q['min_median_pct'] else 'not_aligned'
    return dict(eligible=not reasons,training_status=status,reasons=reasons,validation_status=valid)


class PriorityContext:
    def __init__(self,data,screen=None):self.data=data;self.screen=screen or ScreenContext(data);self.cached=None

    def build(self,settings=None):
        q=validate(settings);signature=json.dumps(q,sort_keys=True)
        if self.cached and self.cached[0]==signature:return self.cached[1]
        raw=self.data['raw_candles']['rows'];begin=date.fromisoformat(raw[0][0][:10]);end=date.fromisoformat(raw[-1][0][:10]);days=(end-begin).days+1
        split=(begin+timedelta(days=int(days*q['train_pct']/100))).isoformat();units={};scopes={}
        for unit in set([v[0] for v in SCOPES.values()]+[q['month_basis']]):
            source=self.screen.source(unit);observed=[];included=[];excluded_partial=excluded_large=0
            fields=['key','time','end_time','open','high','low','close','return_pct','range_pct','body_pct','body_share_pct','close_position_pct','date','year','month_of_year','day','weekday','hour','slot','complete',q['model']+'_up',q['model']+'_down']
            for r in source[[c for c in fields if c in source]].to_dict('records'):
                r['end_time']=r.get('end_time');r['side']='up' if r[q['model']+'_up'] else 'down' if r[q['model']+'_down'] else 'neutral'
                reason='partial' if q['sample']=='complete' and not r['complete'] else 'large_range' if q['exclude_large'] and r['range_pct']>=100 else None
                excluded_partial+=int(reason=='partial');excluded_large+=int(reason=='large_range');r['exclusion']=reason
                r['fold']='validation' if r['date']>=split else 'train' if unit=='native' or r['end_time'][:10]<=split else 'boundary'
                observed.append(r)
                if reason is None:included.append(r)
            training=[r for r in included if r['fold']=='train'];reference=[r['range_pct'] for r in training if r['complete']]
            p90=float(np.quantile(reference,.9)) if reference else None
            for r in observed:r['sharp']=_sharp(r,unit,self.data['config'],q['shape'],p90)
            folds={name:[r for r in included if name=='full' or r['fold']==name] for name in ('train','validation','full')}
            units[unit]=dict(observed=observed,included=included,totals={name:_totals(rows) for name,rows in folds.items()},
                             quality=dict(observed=len(observed),included=len(included),excluded_partial=excluded_partial,excluded_large=excluded_large,boundary=sum(r['fold']=='boundary' for r in included)),p90_train_pct=p90)
        for scope,(default_unit,keys) in SCOPES.items():
            unit=q['month_basis'] if scope=='month' else default_unit;prepared=units[unit];groups={};rows=[]
            for r in prepared['included']:groups.setdefault(tuple(r[k] for k in keys),[]).append(r)
            for key,part in sorted(groups.items()):
                for side in ('up','down'):
                    folds={name:_summary([r for r in part if name=='full' or r['fold']==name],prepared['totals'][name],side,q) for name in ('train','validation','full')}
                    rows.append(dict(key='|'.join(str(int(k)) for k in key),values={k:int(v) for k,v in zip(keys,key)},unit=unit,side=side,**folds,**_assess(folds['train'],folds['validation'],q)))
            ranked={};best={}
            for side in ('up','down'):
                ordered=[r for r in rows if r['side']==side]
                def sort_key(r):
                    t=r['train'];return (not r['eligible'],-(t['matched_lift_pp'] if t['matched_lift_pp'] is not None else -math.inf),-(t['median_favorable_pct'] if t['median_favorable_pct'] is not None else -math.inf),-t['n'],tuple(r['values'].values()))
                ordered.sort(key=sort_key)
                for i,r in enumerate(ordered):r['rank']=i+1
                ranked[side]=ordered;best[side]=next((r['key'] for r in ordered if r['eligible']),None)
            scopes[scope]=dict(unit=unit,axis=keys[0],quality=prepared['quality'],p90_train_pct=prepared['p90_train_pct'],rows=ranked,best=best)
        result=dict(options=q,split_date=split,start_date=begin.isoformat(),end_date=end.isoformat(),timezone=self.data['config']['timezone'],
                    ranking_basis='train only; matched-year lift, signed median, sample size, calendar tie',confidence_method='Pointwise Wilson 95%; dependence and multiple comparisons are not corrected',scopes=scopes)
        self.cached=(signature,result,units);return result

    def evidence(self,settings,scope,key):
        result=self.build(settings)
        if scope not in SCOPES:raise ValueError('Invalid priority scope')
        unit=result['scopes'][scope]['unit'];keys=SCOPES[scope][1];rows=[]
        for r in self.cached[2][unit]['observed']:
            if '|'.join(str(int(r[k])) for k in keys)!=key:continue
            rows.append({k:r[k] for k in ('key','time','end_time','open','high','low','close','return_pct','range_pct','body_pct','complete','side','sharp','fold','exclusion')})
        return sorted(rows,key=lambda r:datetime.fromisoformat(r['time']).timestamp())


def build_priorities_study(data):return PriorityContext(data).build()
