"""Independent source audit of the direction atlas; no engine modules imported."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--report',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    data=json.loads(args.report.read_text(encoding='utf-8'));study=data['trend_study'];zone=study['timezone']
    source=Path(data['source']['path']);assert hashlib.sha256(source.read_bytes()).hexdigest()==data['source']['sha256']
    raw=pd.read_csv(source,usecols=['Open time','Open','High','Low','Close']).rename(columns=str.lower)
    raw.index=pd.DatetimeIndex(pd.to_datetime(raw.pop('open time'),utc=True)).tz_convert(zone)
    raw=raw.loc[(raw.index>=pd.Timestamp(data['raw_candles']['rows'][0][0]))&(raw.index<=pd.Timestamp(data['raw_candles']['rows'][-1][0]))].copy()
    raw['date']=raw.index.strftime('%Y-%m-%d');dates=pd.to_datetime(raw.date)
    raw['week']=(dates-pd.to_timedelta((dates.dt.dayofweek-5)%7,unit='D')).dt.strftime('%Y-%m-%d');raw['month']=raw.date.str[:7]
    raw['hour']=raw.index.hour;raw['slot']=raw.index.hour*60+raw.index.minute
    raw['native_up']=raw.close.gt(raw.open).astype(int);raw['native_down']=raw.close.lt(raw.open).astype(int);raw['native_neutral']=raw.close.eq(raw.open).astype(int)
    raw['hour_key']=raw.index.strftime('%Y-%m-%dT%H:00:00%z').str[:-2]+':'+raw.index.strftime('%z').str[-2:]
    raw['complete']=True;sources={'native':raw};periods_checked=0
    for unit,key in (('hour','hour_key'),('day','date'),('week','week'),('month','month')):
        grouped=raw.groupby(key).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),candles=('open','size'),native_up=('native_up','sum'),native_down=('native_down','sum'),native_neutral=('native_neutral','sum'))
        columns=study['periods'][unit]['columns'];reported={r[0]:dict(zip(columns,r)) for r in study['periods'][unit]['rows']};assert len(reported)==len(grouped)
        starts=[];complete=[]
        for group,value in grouped.iterrows():
            actual=reported[group]
            for c in ('open','high','low','close','candles','native_up','native_down','native_neutral'):assert actual[c]==value[c],(unit,group,c)
            if unit=='hour':start=pd.Timestamp(group).tz_convert(zone);end=start+pd.Timedelta(hours=1)
            else:
                naive=pd.Timestamp(group+'-01' if unit=='month' else group)
                finish=naive+pd.offsets.MonthBegin(1) if unit=='month' else naive+pd.Timedelta(days=7 if unit=='week' else 1)
                start=naive.tz_localize(zone,nonexistent='shift_forward',ambiguous=True);end=finish.tz_localize(zone,nonexistent='shift_forward',ambiguous=True)
            expected=int((end-start).total_seconds()/900);assert actual['expected_candles']==expected
            assert actual['complete']==(value.candles==expected);assert pd.Timestamp(actual['time'])==start;assert pd.Timestamp(actual['end_time'])==end
            starts.append(start);complete.append(value.candles==expected);periods_checked+=1
        grouped['date']=[d.strftime('%Y-%m-%d') for d in starts];grouped['hour']=[d.hour for d in starts];grouped['complete']=complete;sources[unit]=grouped
    axes_keys={'weekday_hour':['weekday','hour'],'weekday_slot':['weekday','slot'],'annual_day':['month_day']}
    counters=[m+'_'+s for m in ('raw','band') for s in ('up','down','neutral')];hits=[sh+'_'+c for sh in ('range','p90','impulse') for c in counters]
    profiles_checked=0;examples={}
    for unit,frame in sources.items():
        dates=pd.to_datetime(frame.date);frame['year']=dates.dt.year;frame['day']=dates.dt.day;frame['weekday']=(dates.dt.dayofweek-5)%7;frame['half']=np.where(frame.day<=15,1,2);frame['month_of_year']=dates.dt.month
        frame['month']=frame.date.str[:7];frame['month_day']=frame.date.str[5:];frame['week']=(dates-pd.to_timedelta(frame.weekday,unit='D')).dt.strftime('%Y-%m-%d');frame['week_of_year']=(dates.dt.dayofyear-1)//7+1
        span=frame.high-frame.low;frame['return_pct']=(frame.close/frame.open-1)*100;frame['range_pct']=span/frame.open*100;frame['body_pct']=(frame.close-frame.open).abs()/frame.open*100
        share=(frame.close-frame.open).abs()/span.replace(0,np.nan)*100;position=(frame.close-frame.low)/span.replace(0,np.nan)*100
        definition=study['units'][unit];reference=frame if unit=='native' else frame.loc[frame.complete];p90=float(reference.range_pct.quantile(.9)) if len(reference) else None
        assert p90==definition['p90_range_pct']
        masks={'range':frame.range_pct.gt(0)&frame.range_pct.ge(definition['range_min_pct']),
            'p90':frame.range_pct.gt(0)&frame.range_pct.ge(p90) if p90 is not None else pd.Series(False,index=frame.index),
            'impulse':frame.range_pct.gt(0)&frame.range_pct.ge(definition['range_min_pct'])&frame.body_pct.ge(definition['body_min_pct'])&share.ge(study['body_min_share'])&((frame.return_pct.gt(0)&position.ge(80))|(frame.return_pct.lt(0)&position.le(20)))}
        for model in ('raw','band'):
            up=frame.close.gt(frame.open) if model=='raw' else frame.return_pct.gt(study['neutral_pct']);down=frame.close.lt(frame.open) if model=='raw' else frame.return_pct.lt(-study['neutral_pct'])
            frame[model+'_up']=up.astype(int);frame[model+'_down']=down.astype(int);frame[model+'_neutral']=(~(up|down)).astype(int)
            for shape,mask in masks.items():
                for side in ('up','down','neutral'):frame[shape+'_'+model+'_'+side]=(mask&frame[model+'_'+side].eq(1)).astype(int)
        def verify_summary(reported,part,sharp=True):
            assert reported['n']==len(part)
            for model in ('raw','band'):
                m=reported['models'][model]
                for side in ('up','down','neutral'):
                    count=int(part[model+'_'+side].sum());assert m['counts'][side]==count
                    expected=count/len(part)*100 if len(part) else None;assert m['rates_pct'][side]==expected
                    if sharp:
                        for shape in masks:
                            count=int(part[shape+'_'+model+'_'+side].sum());assert m['sharp'][shape]['counts'][side]==count
                            assert m['sharp'][shape]['rates_pct'][side]==(count/len(part)*100 if len(part) else None)
        for mode,selection in definition['modes'].items():
            selected=frame if mode=='observed' else frame.loc[frame.complete];assert selection['n']==len(selected)
            for axis,rows in selection['profiles'].items():
                keys=axes_keys.get(axis,[axis]);groups={k if isinstance(k,tuple) else (k,):v for k,v in selected.groupby(keys)}
                for row in rows:
                    key=tuple(row['values'][c] for c in keys);part=groups[key];verify_summary(row,part)
                    verify_summary(row['older'],part.loc[part.date.lt(study['split_date'])] if study['split_date'] else part.iloc[:0],False)
                    verify_summary(row['newer'],part.loc[part.date.ge(study['split_date'])] if study['split_date'] else part.iloc[:0],False)
                    for values in row['yearly']:
                        y=dict(zip(study['year_columns'],values));sub=part.loc[part.year.eq(y['year'])];assert y['n']==len(sub)
                        for counter in counters:assert y[counter]==int(sub[counter].sum())
                    profiles_checked+=1
                if unit=='native' and axis in ('hour','weekday','day'):examples[axis]=next(r for r in rows if r['key']=={'hour':'17','weekday':'0','day':'1'}[axis])
    result=dict(status='passed',source_sha256=data['source']['sha256'],native_candles=len(raw),periods_checked=periods_checked,profiles_checked=profiles_checked,examples=examples)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k!='examples'}))


if __name__=='__main__':main()
