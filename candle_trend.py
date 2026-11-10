"""Time atlas: exact period OHLC, internal colour votes, and directional impulses."""
import numpy as np
import pandas as pd

from candle_probability import wilson


SIDES=('up','down','neutral')
SHAPES=('range','p90','impulse')
LIMITS={'native':(.5,.3),'hour':(.5,.3),'day':(2.,1.),'week':(5.,2.),'month':(10.,3.)}
AXES={'native':('hour','weekday','day','half','month_of_year','slot','weekday_hour','weekday_slot','week','month'),
      'hour':('hour','weekday_hour','weekday','day','half','month_of_year'),
      'day':('weekday','day','half','month_of_year','annual_day'),
      'week':('week_of_year','month_of_year'),'month':('month_of_year',)}
KEYS={axis:tuple(axis.split('_')) if axis in ('weekday_hour','weekday_slot') else (axis,) for axes in AXES.values() for axis in axes}
KEYS['annual_day']=('month_day',)
COLUMNS=('key','time','end_time','open','high','low','close','candles','expected_candles','complete',
         'return_pct','range_pct','body_pct','body_share_pct','close_position_pct','native_up','native_down','native_neutral')
COUNTERS=tuple(f'{model}_{side}' for model in ('raw','band') for side in SIDES)
HITS=tuple(f'{shape}_{model}_{side}' for shape in SHAPES for model in ('raw','band') for side in SIDES)
YEAR_COLUMNS=('year','n',*COUNTERS)


def _boundary(value,zone):
    return pd.Timestamp(value).tz_localize(zone,nonexistent='shift_forward',ambiguous=True)


def _calendar(frame):
    result=frame.copy();dates=pd.to_datetime(result['date'])
    result['year']=dates.dt.year;result['day']=dates.dt.day;result['weekday']=(dates.dt.dayofweek-5)%7
    result['half']=np.where(result.day<=15,1,2);result['month_of_year']=dates.dt.month
    result['month']=result.date.str[:7];result['month_day']=result.date.str[5:]
    result['week']=(dates-pd.to_timedelta(result.weekday,unit='D')).dt.strftime('%Y-%m-%d')
    result['week_of_year']=(dates.dt.dayofyear-1)//7+1
    return result


def _metrics(frame):
    result=frame.copy();span=result.high-result.low
    result['return_pct']=(result.close/result.open-1)*100
    result['range_pct']=span/result.open*100;result['body_pct']=(result.close-result.open).abs()/result.open*100
    result['body_share_pct']=(result.close-result.open).abs()/span.replace(0,np.nan)*100
    result['close_position_pct']=(result.close-result.low)/span.replace(0,np.nan)*100
    return result


def _prepare(frame,unit,config,p90):
    result=_calendar(frame)
    for model in ('raw','band'):
        up=result.close.gt(result.open) if model=='raw' else result.return_pct.gt(config.direction_neutral_pct)
        down=result.close.lt(result.open) if model=='raw' else result.return_pct.lt(-config.direction_neutral_pct)
        result[model+'_up']=up.astype(int);result[model+'_down']=down.astype(int);result[model+'_neutral']=(~(up|down)).astype(int)
    threshold,body=LIMITS[unit]
    active=result.range_pct.gt(0)
    masks={'range':active&result.range_pct.ge(threshold),
        'p90':active&result.range_pct.ge(p90) if p90 is not None else pd.Series(False,index=result.index),
        'impulse':active&result.range_pct.ge(threshold)&result.body_pct.ge(body)&result.body_share_pct.ge(config.direction_body_min_share)&
            ((result.return_pct.gt(0)&result.close_position_pct.ge(80))|(result.return_pct.lt(0)&result.close_position_pct.le(20)))}
    for shape,mask in masks.items():
        for counter in COUNTERS:result[shape+'_'+counter]=(mask&result[counter].eq(1)).astype(int)
    return result


def _aggregate(frame,keys):
    if frame.empty:return []
    return frame.groupby(list(keys),sort=True,observed=True).agg(n=('date','size'),days=('date','nunique'),years=('year','nunique'),
        mean_return_pct=('return_pct','mean'),median_return_pct=('return_pct','median'),median_range_pct=('range_pct','median'),
        mean_body_share_pct=('body_share_pct','mean'),**{c:(c,'sum') for c in (*COUNTERS,*HITS)}).reset_index().to_dict('records')


def _summary(row=None,full=True):
    row=row or {};n=int(row.get('n',0));models={}
    for model in ('raw','band'):
        counts={side:int(row.get(model+'_'+side,0)) for side in SIDES};rates={side:counts[side]/n*100 if n else None for side in SIDES}
        highest=max(counts.values());leaders=[s for s in SIDES if counts[s]==highest]
        item=dict(counts=counts,rates_pct=rates,balance_pp=(counts['up']-counts['down'])/n*100 if n else None,
            dominant=leaders[0] if n and len(leaders)==1 else 'tie')
        if full:
            item['wilson95_pct']={side:wilson(counts[side],n) for side in SIDES}
            item['sharp']={shape:dict(counts={side:int(row.get(shape+'_'+model+'_'+side,0)) for side in SIDES},
                rates_pct={side:int(row.get(shape+'_'+model+'_'+side,0))/n*100 if n else None for side in SIDES}) for shape in SHAPES}
        models[model]=item
    return dict(n=n,models=models)


def build_trend_study(frame,hourly,config,split):
    native=frame[['open','high','low','close','date','slot','hour','week','month']].copy()
    native=_metrics(native);native['key']=[stamp.isoformat() for stamp in native.index];native['time']=native['key']
    native['complete']=True
    native['hour_key']=native.index.strftime('%Y-%m-%dT%H:00:00%z').str[:-2]+':'+native.index.strftime('%z').str[-2:]
    native['native_up']=native.close.gt(native.open).astype(int);native['native_down']=native.close.lt(native.open).astype(int)
    native['native_neutral']=native.close.eq(native.open).astype(int)
    sources={'native':native};tables={}
    for unit,group_key in (('hour','hour_key'),('day','date'),('week','week'),('month','month')):
        groups=native.groupby(group_key,sort=True).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),
            candles=('open','size'),native_up=('native_up','sum'),native_down=('native_down','sum'),native_neutral=('native_neutral','sum'))
        records=[]
        for key,value in groups.iterrows():
            if unit=='hour':begin=pd.Timestamp(key).tz_convert(config.timezone);end=begin+pd.Timedelta(hours=1)
            else:
                start=pd.Timestamp(key+'-01' if unit=='month' else key)
                stop=start+pd.offsets.MonthBegin(1) if unit=='month' else start+pd.Timedelta(days=7 if unit=='week' else 1)
                begin=_boundary(start,config.timezone);end=_boundary(stop,config.timezone)
            expected=int((end-begin).total_seconds()//900)
            records.append(dict(key=key,time=begin.isoformat(),end_time=end.isoformat(),date=begin.strftime('%Y-%m-%d'),
                hour=begin.hour,candles=int(value.candles),expected_candles=expected,complete=int(value.candles)==expected,
                **{c:float(value[c]) for c in ('open','high','low','close')},**{c:int(value[c]) for c in ('native_up','native_down','native_neutral')}))
        source=_metrics(pd.DataFrame(records));sources[unit]=source
        tables[unit]=dict(columns=list(COLUMNS),rows=[[None if pd.isna(v) else v for v in values] for values in source[list(COLUMNS)].itertuples(index=False,name=None)])
    units={}
    for unit,source in sources.items():
        reference=source if unit=='native' else source.loc[source.complete]
        p90=float(reference.range_pct.quantile(.9)) if len(reference) else None
        prepared=_prepare(source,unit,config,p90);modes={}
        for mode in (('observed',) if unit=='native' else ('complete','observed')):
            selected=prepared if mode=='observed' else prepared.loc[prepared.complete]
            profiles={}
            for axis in AXES[unit]:
                keys=KEYS[axis]
                old={tuple(r[c] for c in keys):r for r in _aggregate(selected.loc[selected.date.lt(split)] if split else selected.iloc[:0],keys)}
                new={tuple(r[c] for c in keys):r for r in _aggregate(selected.loc[selected.date.ge(split)] if split else selected.iloc[:0],keys)}
                yearly={}
                for r in _aggregate(selected,(*keys,'year')):
                    yearly.setdefault(tuple(r[c] for c in keys),[]).append([int(r['year']),int(r['n']),*[int(r[c]) for c in COUNTERS]])
                rows=[]
                for r in _aggregate(selected,keys):
                    key=tuple(r[c] for c in keys);values={c:int(r[c]) if isinstance(r[c],(int,float,np.integer)) else r[c] for c in keys}
                    rows.append(dict(key='|'.join(map(str,key)),values=values,**_summary(r),days=int(r['days']),years=int(r['years']),
                        low_sample=int(r['n'])<30,older=_summary(old.get(key),False),newer=_summary(new.get(key),False),yearly=yearly[key],
                        **{c:float(r[c]) if pd.notna(r[c]) else None for c in ('mean_return_pct','median_return_pct','median_range_pct','mean_body_share_pct')}))
                profiles[axis]=rows
            modes[mode]=dict(n=len(selected),profiles=profiles)
        units[unit]=dict(range_min_pct=LIMITS[unit][0],body_min_pct=LIMITS[unit][1],p90_range_pct=p90,modes=modes,
            observed=len(source),complete=int(source.complete.sum()),default_sample='observed' if unit=='native' else 'complete')
    return dict(calendar='gregorian',timezone=config.timezone,week_start='Saturday',split_date=split,
        neutral_pct=config.direction_neutral_pct,body_min_share=config.direction_body_min_share,close_edge_pct=20,
        year_columns=list(YEAR_COLUMNS),periods=tables,units=units)
