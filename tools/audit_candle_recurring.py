"""Independent recurring-calendar audit from the CSV, without engine imports."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    p=argparse.ArgumentParser();p.add_argument('--report',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    data=json.loads(a.report.read_text(encoding='utf-8'));zone=data['config']['timezone'];source=Path(data['source']['path'])
    assert hashlib.sha256(source.read_bytes()).hexdigest()==data['source']['sha256']
    raw=pd.read_csv(source,usecols=['Open time','Open','High','Low','Close']).rename(columns=str.lower)
    raw.index=pd.DatetimeIndex(pd.to_datetime(raw.pop('open time'),utc=True)).tz_convert(zone)
    raw=raw.loc[(raw.index>=pd.Timestamp(data['raw_candles']['rows'][0][0]))&(raw.index<=pd.Timestamp(data['raw_candles']['rows'][-1][0]))].copy()
    raw.index.name=None;raw['date']=raw.index.strftime('%Y-%m-%d');dates=pd.to_datetime(raw.date)
    raw['weekday']=(dates.dt.dayofweek-5)%7;raw['week']=(dates-pd.to_timedelta(raw.weekday,unit='D')).dt.strftime('%Y-%m-%d');raw['month']=raw.date.str[:7]
    raw['hour_key']=raw.index.strftime('%Y-%m-%dT%H:00:00%z').str[:-2]+':'+raw.index.strftime('%z').str[-2:]
    raw['hour']=raw.index.hour;raw['slot']=raw.index.hour*60+raw.index.minute;raw['complete']=True;sources={'native':raw}
    for unit,key in [('hour','hour_key'),('day','date'),('week','week'),('month','month')]:
        f=raw.groupby(key,sort=True).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),candles=('open','size'))
        f.index.name=None;starts=[];expected=[]
        for value in f.index:
            if unit=='hour':start=pd.Timestamp(value);finish=start+pd.Timedelta(hours=1)
            else:
                begin=pd.Timestamp(value+'-01' if unit=='month' else value);end=begin+pd.offsets.MonthBegin(1) if unit=='month' else begin+pd.Timedelta(days=7 if unit=='week' else 1)
                start=begin.tz_localize(zone,ambiguous=True,nonexistent='shift_forward');finish=end.tz_localize(zone,ambiguous=True,nonexistent='shift_forward')
            starts.append(start);expected.append(int((finish-start).total_seconds()/900))
        f['date']=[s.strftime('%Y-%m-%d') for s in starts];f['hour']=[s.hour for s in starts];f['complete']=f.candles.to_numpy()==expected;sources[unit]=f
    for f in sources.values():
        dates=pd.to_datetime(f.date);f['weekday']=(dates.dt.dayofweek-5)%7;f['day']=dates.dt.day;f['month_of_year']=dates.dt.month;f['year']=dates.dt.year
        anchors=dates-pd.to_timedelta(f.weekday,unit='D');f['week_of_year']=(anchors.dt.dayofyear-1)//7+1
        f['change']=f.close-f.open;f['span']=f.high-f.low;f['range_pct']=f.span/f.open*100;f['body_pct']=f.change.abs()/f.open*100;f['return_pct']=(f.close/f.open-1)*100
    keys={'weekday_hour':['weekday','hour'],'weekday_slot':['weekday','slot'],'month_weekday':['month_of_year','weekday'],'month_day':['month_of_year','day']}
    limits={'native':.5,'hour':.5,'day':2.,'week':5.,'month':10.};rows_checked=thresholds_checked=0;examples={}
    def near(actual,expected,where):
        if expected is None:assert actual is None,where
        else:assert np.isclose(actual,expected,rtol=1e-10,atol=1e-10), (where,actual,expected)
    for name,result in data['seasonality_study']['views'].items():
        q=result['query'];assert q['sample']=='complete' and q['model']=='raw' and q['shape']=='range' and q['event']=='period' and q['measure']=='range'
        f=sources[q['unit']];columns=keys.get(q['axis'],[q['axis']]);groups={k if isinstance(k,tuple) else (k,):part for k,part in f.groupby(columns,sort=True)}
        assert len(groups)==len(result['rows']);assert result['cohort_n']==len(f);assert result['n']==int(f.complete.sum())
        for row in result['rows']:
            part=groups[tuple(row['values'][c] for c in columns)];used=part.loc[part.complete];n=len(used);assert (row['n'],row['observed_n'],row['excluded_n'])==(n,len(part),len(part)-n)
            up=used.close.gt(used.open);down=used.close.lt(used.open);sharp=used.range_pct.gt(0)&used.range_pct.ge(limits[q['unit']])
            counts=dict(up=int(up.sum()),down=int(down.sum()),neutral=int((~(up|down)).sum()),sharp=int(sharp.sum()));assert row['counts']==counts
            assert row['large_range_count']==int(used.range_pct.ge(100).sum());near(row['max_range_pct'],float(used.range_pct.max()) if n else None,(name,row['key'],'max_range'))
            for field,count in counts.items():near(row['rates_pct'][field],count/n*100 if n else None,(name,row['key'],field))
            for field in ['range_pct','body_pct','return_pct']:
                near(row['mean_'+field],float(used[field].mean()) if n else None,(name,row['key'],'mean_'+field))
                near(row['median_'+field],float(used[field].median()) if n else None,(name,row['key'],'median_'+field))
            for side,subset in [('all',used),('up',used.loc[up]),('down',used.loc[down]),('neutral',used.loc[~(up|down)])]:
                m=row['magnitude'][side];assert m['n']==len(subset)
                near(m['mean_return_pct'],float(subset.return_pct.mean()) if len(subset) else None,(name,row['key'],side,'mean'))
                near(m['median_return_pct'],float(subset.return_pct.median()) if len(subset) else None,(name,row['key'],side,'median'))
            for threshold in row['thresholds']:
                t=threshold['threshold_pct'];limit=used.open*t/100;over=used.span.gt(limit)
                expected=dict(over=int(over.sum()),over_up=int((over&up).sum()),over_down=int((over&down).sum()),net_up=int(used.change.gt(limit).sum()),net_down=int(used.change.lt(-limit).sum()))
                assert threshold['counts']==expected,(name,row['key'],t)
                for field,count in expected.items():near(threshold['rates_pct'][field],count/n*100 if n else None,(name,row['key'],t,field))
                thresholds_checked+=1
            rows_checked+=1
        if name in ('weekday','hour'):examples[name]=next(r for r in result['rows'] if r['key']==('0' if name=='weekday' else '17'))
    with (a.report.parent/'candle_recurring_calendar.csv').open(encoding='utf-8-sig',newline='') as stream:
        exported=list(csv.DictReader(stream));assert len(exported)==rows_checked;assert 'thresholds__6__counts__net_down' in exported[0]
        assert all(row['threshold_operator']=='>' and float(row['thresholds__6__threshold_pct'])==10 for row in exported)
    result=dict(status='passed',source_sha256=data['source']['sha256'],native_candles=len(raw),profile_rows=rows_checked,threshold_rows=thresholds_checked,csv_rows=len(exported),examples=examples)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k!='examples'}))


if __name__=='__main__':main()
