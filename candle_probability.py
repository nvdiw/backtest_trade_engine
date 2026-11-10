"""Empirical recurrence of candle colours and completed-period directions."""
from collections import defaultdict
from datetime import date
import math

import pandas as pd


COUNTERS=tuple(f'{model}_{side}' for model in ('raw','band') for side in ('up','down','neutral'))
YEAR_COLUMNS=('year','n',*COUNTERS,'mean_return_pct','median_range_pct')


def wilson(success,total):
    if not total:return [None,None]
    z=1.959963984540054;z2=z*z;p=success/total;den=1+z2/total
    center=(p+z2/(2*total))/den;radius=z*math.sqrt(p*(1-p)/total+z2/(4*total*total))/den
    return [max(0,center-radius)*100,min(1,center+radius)*100]


def _models(row):
    n=int(row['n']);result={}
    for model in ('raw','band'):
        counts={side:int(row.get(model+'_'+side,0)) for side in ('up','down','neutral')}
        result[model]=dict(counts=counts,rates_pct={side:counts[side]/n*100 if n else None for side in counts},
            wilson95_pct={side:wilson(counts[side],n) for side in counts})
    return result


def _summary(row=None):
    row=row or dict(n=0)
    return dict(n=int(row['n']),models=_models(row))


def _number(value):
    return float(value) if pd.notna(value) and math.isfinite(float(value)) else None


def _prepare(frame,config):
    result=frame.copy()
    if 'time' in result:
        result['date']=result.time.str[:10];result['hour']=result.time.str[11:13].astype(int)
    result['month']=result.date.str[:7];result['year']=result.date.str[:4].astype(int)
    result['month_day']=result.date.str[5:10]
    calendar=pd.to_datetime(result.date)
    result['day']=calendar.dt.day;result['weekday']=(calendar.dt.dayofweek-5)%7
    masks={'raw_up':result.close.gt(result.open),'raw_down':result.close.lt(result.open),
        'band_up':result.return_pct.gt(config.direction_neutral_pct),'band_down':result.return_pct.lt(-config.direction_neutral_pct)}
    masks['raw_neutral']=~(masks['raw_up']|masks['raw_down']);masks['band_neutral']=~(masks['band_up']|masks['band_down'])
    for key,value in masks.items():result[key]=value.astype(int)
    return result


def _aggregate(frame,keys):
    if frame.empty:return []
    return frame.groupby(keys,observed=True,sort=True).agg(n=('date','size'),days=('date','nunique'),years=('year','nunique'),
        mean_return_pct=('return_pct','mean'),median_return_pct=('return_pct','median'),mean_range_pct=('range_pct','mean'),
        median_range_pct=('range_pct','median'),mean_body_pct=('body_pct','mean'),
        **{key:(key,'sum') for key in COUNTERS}).reset_index().to_dict('records')


def build_probability_study(frame,hourly,daily,config,split):
    native=frame[['open','high','low','close','return_pct','range_pct','body_pct','date','slot']].reset_index(drop=True).copy()
    native['complete']=True;native=_prepare(native,config)
    names=['time','open','high','low','close','return_pct','range_pct','body_pct','candles']
    indices=[hourly['records']['columns'].index(key) for key in names]
    hours=pd.DataFrame([[row[i] for i in indices] for row in hourly['records']['rows']],columns=names)
    hours['complete']=hours.candles.eq(4);hours=_prepare(hours,config)
    days=pd.DataFrame([dict(date=row['key'],open=row['daily_open'],high=row['daily_high'],low=row['daily_low'],close=row['daily_close'],
        return_pct=row['day_return_pct'],range_pct=row['day_range_pct'],body_pct=row['day_body_pct'],complete=row['complete']) for row in daily])
    days=_prepare(days,config)
    opportunities={name:defaultdict(int) for name in ('slot','weekday_slot','hour','day','weekday','annual_day')}
    for entry in hourly['calendar']:
        stamp=date.fromisoformat(entry['date']);weekday=(stamp.weekday()-5)%7
        for hour,count in enumerate(entry['expected']):
            opportunities['hour'][(hour,)]+=count
            for quarter in range(4):
                slot=hour*60+quarter*15;opportunities['slot'][(slot,)]+=count
                opportunities['weekday_slot'][(weekday,slot)]+=count
        opportunities['day'][(stamp.day,)]+=1;opportunities['weekday'][(weekday,)]+=1
        opportunities['annual_day'][(entry['date'][5:10],)]+=1
    specs=[('slot','پنجرهٔ ۱۵ دقیقه‌ای',native,['slot'],'15min'),('weekday_slot','روز هفته × ۱۵ دقیقه',native,['weekday','slot'],'15min'),
        ('hour','ساعت روز',hours,['hour'],'hour'),('day','شمارهٔ روز ماه',days,['day'],'day'),
        ('weekday','روز هفته؛ OHLC روزانه',days,['weekday'],'day'),('annual_day','تاریخ تکرارشوندهٔ سال؛ میلادی',days,['month_day'],'day')]
    units={}
    for name,title,source,keys,observation in specs:
        profiles={};baselines={};year_baselines={}
        for mode in (('observed',) if observation=='15min' else ('complete','observed')):
            selected=source if mode=='observed' else source.loc[source.complete]
            baseline=dict(n=len(selected),**{key:int(selected[key].sum()) for key in COUNTERS})
            baselines[mode]=_summary(baseline)
            year_baselines[mode]={str(int(row['year'])):_summary(row) for row in _aggregate(selected,['year'])}
            groups={tuple(row[key] for key in keys):row for row in _aggregate(selected,keys)}
            older={tuple(row[key] for key in keys):row for row in _aggregate(selected.loc[selected.date.lt(split)] if split else selected.iloc[:0],keys)}
            newer={tuple(row[key] for key in keys):row for row in _aggregate(selected.loc[selected.date.ge(split)] if split else selected.iloc[:0],keys)}
            yearly=defaultdict(list)
            for row in _aggregate(selected,[*keys,'year']):
                yearly[tuple(row[key] for key in keys)].append([int(row['year']),int(row['n']),*[int(row[key]) for key in COUNTERS],
                    _number(row['mean_return_pct']),_number(row['median_range_pct'])])
            rows=[]
            for group,expected in sorted(opportunities[name].items()):
                values={key:int(value) if key!='month_day' else value for key,value in zip(keys,group)}
                raw=groups.get(group,dict(n=0,days=0,years=0));n=int(raw['n'])
                rows.append(dict(key='|'.join(map(str,group)),values=values,n=n,days=int(raw['days']),years=int(raw['years']),
                    expected_occurrences=expected,unrepresented_occurrences=max(0,expected-n),
                    low_sample=n<30,single_year=int(raw['years'])<2,models=_models(raw),
                    mean_return_pct=_number(raw.get('mean_return_pct')),median_return_pct=_number(raw.get('median_return_pct')),
                    mean_range_pct=_number(raw.get('mean_range_pct')),median_range_pct=_number(raw.get('median_range_pct')),
                    mean_body_pct=_number(raw.get('mean_body_pct')),older=_summary(older.get(group)),newer=_summary(newer.get(group)),yearly=yearly[group]))
            profiles[mode]=rows
        units[name]=dict(title=title,observation=observation,default_sample='observed' if observation=='15min' else 'complete',profiles=profiles,baselines=baselines,baselines_by_year=year_baselines)
    return dict(calendar='gregorian',timezone=config.timezone,neutral_pct=config.direction_neutral_pct,split_date=split,
        low_sample_threshold=30,default_scope='slot',default_slot=960,default_annual_day='06-15',
        confidence_method='Wilson 95%, pointwise; independent Bernoulli approximation; not multiple-testing adjusted',
        year_columns=list(YEAR_COLUMNS),units=units)
