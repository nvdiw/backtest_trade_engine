"""Recurring calendar probabilities and strict movement-threshold frequencies."""
import json
import math

import numpy as np
import pandas as pd

from candle_path import describe_groups
from candle_probability import wilson
from candle_screen import ScreenContext, DEFAULT_QUERY as SCREEN_DEFAULT, AXES as SCREEN_AXES, _query


THRESHOLDS=(.25,.5,1.,2.,3.,5.,10.)
KEYS={'weekday':('weekday',),'day':('day',),'month_of_year':('month_of_year',),'week_of_year':('week_of_year',),
      'hour':('hour',),'slot':('slot',),'weekday_hour':('weekday','hour'),'weekday_slot':('weekday','slot'),
      'month_weekday':('month_of_year','weekday'),'month_day':('month_of_year','day'),
      'month_hour':('month_of_year','hour'),'month_slot':('month_of_year','slot'),
      'day_hour':('day','hour'),'day_slot':('day','slot')}
AXES={'native':tuple(KEYS),'hour':tuple(k for k in KEYS if 'slot' not in k),
      'day':('weekday','day','month_of_year','week_of_year','month_weekday','month_day'),
      'week':('week_of_year','month_of_year'),'month':('month_of_year',)}
DEFAULT_QUERY={**SCREEN_DEFAULT,'measure':'range','thresholds':list(THRESHOLDS)}
PRESETS={'weekday':('day','weekday'),'day':('day','day'),'month':('month','month_of_year'),
         'hour':('hour','hour'),'slot':('native','slot'),'week':('week','week_of_year'),
         'month_weekday':('day','month_weekday'),'month_day':('day','month_day'),
         'weekday_hour':('hour','weekday_hour'),'weekday_slot':('native','weekday_slot')}


def validate(query=None):
    value={**DEFAULT_QUERY,**(query or {})};unit=value['unit'];axis=value['axis']
    if unit not in AXES or axis not in AXES[unit]:raise ValueError('Unsupported recurring calendar for this observation unit')
    base=_query({k:v for k,v in value.items() if k in SCREEN_DEFAULT and k!='axis'}|{'axis':SCREEN_AXES[unit][0]})
    if value['measure'] not in ('range','body'):raise ValueError('Movement measure must be range or body')
    thresholds=value['thresholds']
    if not isinstance(thresholds,list) or not 1<=len(thresholds)<=12 or any(isinstance(t,bool) or not isinstance(t,(int,float)) or not math.isfinite(t) or not 0<t<=1000 for t in thresholds):
        raise ValueError('Use 1 to 12 positive finite percentage thresholds, at most 1000')
    return {**base,'axis':axis,'measure':value['measure'],'thresholds':sorted(set(float(t) for t in thresholds))}


class SeasonalityContext:
    def __init__(self,data,screen=None):self.data=data;self.screen=screen or ScreenContext(data);self.cached=None

    def query(self,query=None,evidence_key=None):
        q=validate(query);signature=json.dumps(q,sort_keys=True)
        if self.cached is None or self.cached[0]!=signature:
            _,observed,selected=self.screen.cohort({**q,'axis':SCREEN_AXES[q['unit']][0]})
            if q['axis']=='week_of_year':
                anchors=pd.to_datetime(observed.week)
                observed=observed.assign(week_of_year=(anchors.dt.dayofyear-1)//7+1)
            keys=list(KEYS[q['axis']]);hit_map=self.screen.hit_map(q['unit'],q['shape']) if q['event']=='native_any' and q['unit']!='native' else None
            rows=[];groups={}
            for key,part in observed.groupby(keys,sort=True,observed=True):
                key=key if isinstance(key,tuple) else (key,);group='|'.join(str(int(v)) for v in key);groups[group]=part
                used=part if q['sample']=='observed' or q['unit']=='native' else part.loc[part.complete]
                n=len(used);sides=np.where(used[q['model']+'_up'].to_numpy(bool),'up',np.where(used[q['model']+'_down'].to_numpy(bool),'down','neutral'))
                sharp=used.key.map(hit_map).fillna(0).gt(0).to_numpy() if hit_map is not None else used[[q['shape']+'_raw_'+s for s in ('up','down','neutral')]].sum(axis=1).gt(0).to_numpy()
                counts={s:int(np.sum(sides==s)) for s in ('up','down','neutral')};counts['sharp']=int(sharp.sum())
                magnitude=describe_groups(used.return_pct,sides)
                row=dict(key=group,values={k:int(v) for k,v in zip(keys,key)},n=n,observed_n=len(part),excluded_n=len(part)-n,
                    days=int(used.date.nunique()),years=int(used.year.nunique()),low_sample=n<30,counts=counts,
                    rates_pct={k:v/n*100 if n else None for k,v in counts.items()},
                    wilson95_pct={k:wilson(v,n) for k,v in counts.items()},magnitude=magnitude,
                    mean_range_pct=float(used.range_pct.mean()) if n else None,median_range_pct=float(used.range_pct.median()) if n else None,
                    max_range_pct=float(used.range_pct.max()) if n else None,large_range_count=int(used.range_pct.ge(100).sum()),
                    mean_body_pct=float(used.body_pct.mean()) if n else None,median_body_pct=float(used.body_pct.median()) if n else None,
                    mean_return_pct=magnitude['all']['mean_return_pct'],median_return_pct=magnitude['all']['median_return_pct'],thresholds=[])
                span=(used.high-used.low if q['measure']=='range' else (used.close-used.open).abs()).to_numpy()
                change=(used.close-used.open).to_numpy();opens=used.open.to_numpy()
                for threshold in q['thresholds']:
                    limit=opens*threshold/100;over=span>limit
                    hits=dict(over=int(over.sum()),over_up=int(np.sum(over&(sides=='up'))),over_down=int(np.sum(over&(sides=='down'))),
                              net_up=int(np.sum(change>limit)),net_down=int(np.sum(change< -limit)))
                    row['thresholds'].append(dict(threshold_pct=threshold,counts=hits,rates_pct={k:v/n*100 if n else None for k,v in hits.items()},wilson95_pct=wilson(hits['over'],n)))
                rows.append(row)
            result=dict(query=q,timezone=self.data['config']['timezone'],calendar='gregorian',threshold_operator='>',cohort_n=len(observed),n=len(selected),
                        excluded_n=len(observed)-len(selected),p90_reference_pct=self.data['trend_study']['units'][q['unit'] if q['event']=='period' else 'native']['p90_range_pct'],rows=rows)
            self.cached=(signature,result,groups)
        result=self.cached[1]
        if evidence_key is None:return result
        part=self.cached[2].get(evidence_key);evidence=[]
        if part is not None:
            hits=self.screen.hit_map(q['unit'],q['shape']) if q['event']=='native_any' and q['unit']!='native' else None
            for r in part.to_dict('records'):
                side='up' if r[q['model']+'_up'] else 'down' if r[q['model']+'_down'] else 'neutral'
                sharp=bool(hits.get(r['key'],0)) if hits is not None else any(r[q['shape']+'_raw_'+s] for s in ('up','down','neutral'))
                evidence.append(dict(key=r['key'],time=r['time'],end_time=r.get('end_time'),open=r['open'],high=r['high'],low=r['low'],close=r['close'],
                    return_pct=r['return_pct'],range_pct=r['range_pct'],body_pct=r['body_pct'],direction=side,sharp=sharp,
                    candles=int(r['candles']),complete=bool(r['complete']),included=q['unit']=='native' or q['sample']=='observed' or bool(r['complete'])))
        return {**result,'evidence':evidence}


def build_seasonality_study(data):
    context=SeasonalityContext(data)
    return dict(default_query=validate(),presets={name:dict(unit=unit,axis=axis) for name,(unit,axis) in PRESETS.items()},
                views={name:context.query(dict(unit=unit,axis=axis)) for name,(unit,axis) in PRESETS.items()})


def flatten_record(value,prefix=''):
    result={}
    for key,item in (value.items() if isinstance(value,dict) else enumerate(value)):
        name=f'{prefix}__{key}' if prefix else str(key)
        if isinstance(item,(dict,list)):result.update(flatten_record(item,name))
        else:result[name]=item
    return result
