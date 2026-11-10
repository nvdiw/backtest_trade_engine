"""Cohort-first probability tables for time research, independent of strategies."""
import pandas as pd

from candle_probability import wilson
from candle_trend import _calendar, _metrics, _prepare
from candle_path import describe_groups


DEFAULT_QUERY=dict(unit='day',axis='weekday',sample='complete',model='raw',shape='range',event='period',
    year='all',months=list(range(1,13)),weekdays=list(range(7)),day_min=1,day_max=31,hour_min=0,hour_max=23,quarter='all')
KEYS={'all':(), 'weekday':('weekday',),'day':('day',),'month_of_year':('month_of_year',),'month':('month',),
      'date':('date',),'week':('week',),'year':('year',),'annual_day':('month_day',),'hour':('hour',),'slot':('slot',),
      'weekday_hour':('weekday','hour'),'weekday_slot':('weekday','slot'),'month_weekday':('month_of_year','weekday'),
      'dated_month_weekday':('month','weekday'),'week_of_year':('week_of_year',)}
AXES={'native':('weekday','day','month_of_year','month_weekday','dated_month_weekday','month','date','week','hour','slot','weekday_hour','weekday_slot','year','all'),
      'hour':('hour','weekday','day','month_of_year','month_weekday','dated_month_weekday','month','date','week','weekday_hour','year','all'),
      'day':('weekday','day','month_of_year','month_weekday','dated_month_weekday','month','date','annual_day','year','all'),
      'week':('week_of_year','month_of_year','month','year','all'),'month':('month_of_year','year','all')}


def _query(query):
    q={**DEFAULT_QUERY,**query}
    if q['unit'] not in AXES or q['axis'] not in AXES[q['unit']]:raise ValueError('Unsupported observation/group combination')
    for key,allowed in (('model',('raw','band')),('sample',('complete','observed')),('shape',('range','p90','impulse')),('event',('period','native_any'))):
        if q[key] not in allowed:raise ValueError('Invalid '+key)
    for key,low,high in (('day_min',1,31),('day_max',1,31),('hour_min',0,23),('hour_max',0,23)):
        value=q[key]
        if isinstance(value,bool) or not isinstance(value,int) or not low<=value<=high:raise ValueError('Invalid '+key)
    if q['day_min']>q['day_max'] or q['hour_min']>q['hour_max']:raise ValueError('Reversed day/hour filter')
    for key,low,high in (('months',1,12),('weekdays',0,6)):
        if not isinstance(q[key],list) or any(isinstance(v,bool) or not isinstance(v,int) or not low<=v<=high for v in q[key]):raise ValueError('Invalid '+key)
        q[key]=sorted(set(q[key]))
    if q['quarter']!='all' and (isinstance(q['quarter'],bool) or not isinstance(q['quarter'],int) or q['quarter'] not in (0,15,30,45)):raise ValueError('Invalid quarter')
    if q['year']!='all' and (not isinstance(q['year'],str) or len(q['year'])!=4 or not q['year'].isdigit()):raise ValueError('Invalid year')
    return q


class ScreenContext:
    def __init__(self,data):self.data=data;self.cache={};self.native_hits={}

    def source(self,unit):
        if unit in self.cache:return self.cache[unit]
        data=self.data
        if unit=='native':
            table=data['raw_candles'];frame=pd.DataFrame(table['rows'],columns=table['columns'])
            frame['date']=frame.time.str[:10];frame['hour']=frame.time.str[11:13].astype(int);frame['slot']=frame.hour*60+frame.time.str[14:16].astype(int)
            frame['key']=frame.time;frame['candles']=1;frame['complete']=True
        else:
            table=data['trend_study']['periods'][unit];frame=pd.DataFrame(table['rows'],columns=table['columns'])
            frame['date']=frame.time.str[:10];frame['hour']=frame.time.str[11:13].astype(int)
        frame=_metrics(frame);frame=_calendar(frame)
        settings=type('Settings',(),data['config'])
        frame=_prepare(frame,unit,settings,data['trend_study']['units'][unit]['p90_range_pct'])
        self.cache[unit]=frame
        return frame

    def hit_map(self,unit,shape):
        key=(unit,shape)
        if key not in self.native_hits:
            source=self.source('native')
            hits=source[[shape+'_raw_'+s for s in ('up','down','neutral')]].sum(axis=1)
            groups=source.time.str[:13]+':00:00'+source.time.str[19:] if unit=='hour' else source[{'day':'date','week':'week','month':'month'}.get(unit,'key')]
            self.native_hits[key]=hits.groupby(groups).sum().to_dict()
        return self.native_hits[key]

    def cohort(self,query):
        q=_query(query)
        reference=q['unit'] if q['event']=='period' else 'native'
        if q['shape']=='p90' and self.data['trend_study']['units'][reference]['p90_range_pct'] is None:raise ValueError('No complete reference observations for percentile 90; choose a fixed threshold')
        source=self.source(q['unit']);mask=source.month_of_year.isin(q['months'])
        if q['year']!='all':mask&=source.year.eq(int(q['year']))
        if q['unit'] in ('native','hour','day'):mask&=source.weekday.isin(q['weekdays'])&source.day.between(q['day_min'],q['day_max'])
        if q['unit'] in ('native','hour'):mask&=source.hour.between(q['hour_min'],q['hour_max'])
        if q['unit']=='native' and q['quarter']!='all':mask&=source.slot.mod(60).eq(q['quarter'])
        observed=source.loc[mask].copy();frame=observed if q['sample']=='observed' or q['unit']=='native' else observed.loc[observed.complete].copy()
        return q,observed,frame

    def members(self,query,key):
        q,observed,_=self.cohort(query);keys=KEYS[q['axis']];result=[]
        for r in observed.to_dict('records'):
            group='|'.join(str(r[k]) for k in keys) if keys else 'all'
            if group!=key:continue
            result.append(dict(key=r['key'],time=r['time'],end_time=r.get('end_time'),open=r['open'],high=r['high'],low=r['low'],close=r['close'],
                complete=bool(r['complete']),included=q['unit']=='native' or q['sample']=='observed' or bool(r['complete'])))
        return result

    def query(self,query):
        q,observed,frame=self.cohort(query)
        columns=[q['shape']+'_'+q['model']+'_'+s for s in ('up','down','neutral')]
        if q['event']=='native_any' and q['unit']!='native':
            hit_map=self.hit_map(q['unit'],q['shape']);frame['sharp']=frame.key.map(hit_map).fillna(0).gt(0).astype(int)
        else:frame['sharp']=frame[columns].sum(axis=1).astype(int)
        for side in ('up','down','neutral'):
            frame[side]=frame[q['model']+'_'+side];frame['sharp_'+side]=(frame.sharp&frame[side]).astype(int)
        keys=list(KEYS[q['axis']]);frame['all']='all';observed['all']='all';group_keys=keys or ['all']
        observed_counts=observed.groupby(group_keys).size().to_dict();rows=[]
        for key,part in frame.groupby(group_keys,sort=True,observed=True):
            key=key if isinstance(key,tuple) else (key,);values={k:(str(v) if k in ('date','month','week','month_day') else int(v)) for k,v in zip(keys,key)}
            n=len(part);row=dict(key='|'.join(map(str,key)),values=values,n=n,days=part.date.nunique(),years=part.year.nunique(),
                observed_n=int(observed_counts[key[0] if len(key)==1 else key]),low_sample=n<30,
                mean_return_pct=float(part.return_pct.mean()),median_return_pct=float(part.return_pct.median()),median_range_pct=float(part.range_pct.median()))
            row['excluded_n']=row['observed_n']-n
            side_labels=['up' if r.up else 'down' if r.down else 'neutral' for r in part.itertuples()]
            row['magnitude']=describe_groups(part.return_pct,side_labels)
            for metric in ('sharp','up','down','neutral','sharp_up','sharp_down','sharp_neutral'):
                events=int(part[metric].sum());row[metric+'_count']=events;row[metric+'_pct']=events/n*100
                if metric in ('sharp','up','down'):row[metric+'_wilson95_pct']=wilson(events,n)
            for name,subset in (('older',part.loc[part.date.lt(self.data['trend_study']['split_date'])] if self.data['trend_study']['split_date'] else part.iloc[:0]),
                                ('newer',part.loc[part.date.ge(self.data['trend_study']['split_date'])] if self.data['trend_study']['split_date'] else part.iloc[:0])):
                row[name]=dict(n=len(subset),**{metric+'_pct':int(subset[metric].sum())/len(subset)*100 if len(subset) else None for metric in ('sharp','up','down')})
            row['yearly']=[dict(year=int(year),n=len(subset),**{metric+'_count':int(subset[metric].sum()) for metric in ('sharp','up','down','neutral')}) for year,subset in part.groupby('year')]
            rows.append(row)
        return dict(query=q,cohort_n=len(observed),n=len(frame),excluded_n=len(observed)-len(frame),rows=rows,
            p90_reference_pct=self.data['trend_study']['units'][q['unit'] if q['event']=='period' else 'native']['p90_range_pct'],
            timezone=self.data['config']['timezone'],calendar='gregorian',split_date=self.data['trend_study']['split_date'])


def build_screen_study(data):
    context=ScreenContext(data)
    return dict(default_query=DEFAULT_QUERY,views={axis:context.query(dict(axis=axis)) for axis in ('weekday','day','month_of_year','month_weekday','month','date')})
