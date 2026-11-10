"""Independent daily summary audit from the original CSV, including all Saturdays."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    p=argparse.ArgumentParser();p.add_argument('--report',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    data=json.loads(args.report.read_text(encoding='utf-8'));source=Path(data['source']['path']);digest=hashlib.sha256(source.read_bytes()).hexdigest();assert digest==data['source']['sha256']
    raw=pd.read_csv(source,usecols=['Open time','Open','High','Low','Close']).rename(columns=str.lower)
    raw.index=pd.DatetimeIndex(pd.to_datetime(raw.pop('open time'),utc=True)).tz_convert(data['config']['timezone'])
    raw=raw.loc[(raw.index>=pd.Timestamp(data['raw_candles']['rows'][0][0]))&(raw.index<=pd.Timestamp(data['raw_candles']['rows'][-1][0]))]
    days=raw.groupby(raw.index.strftime('%Y-%m-%d')).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),candles=('open','size'))
    clock=pd.date_range(raw.index[0].tz_convert('UTC').floor('D')-pd.Timedelta(days=2),raw.index[-1].tz_convert('UTC').ceil('D')+pd.Timedelta(days=2),freq='15min').tz_convert(data['config']['timezone'])
    expected=pd.Series(clock.strftime('%Y-%m-%d')).value_counts();days['complete']=days.candles.eq(pd.Series(days.index,index=days.index).map(expected))
    dates=pd.to_datetime(days.index);days['weekday']=(dates.dayofweek-5)%7;days['day']=dates.day;days['month_of_year']=dates.month;days['month']=dates.strftime('%Y-%m');days['date']=days.index
    days['up']=days.close.gt(days.open).astype(int);days['down']=days.close.lt(days.open).astype(int);days['neutral']=days.close.eq(days.open).astype(int);days['sharp']=((days.high-days.low)/days.open*100).ge(2).astype(int)
    for side in ('up','down','neutral'):days['sharp_'+side]=days.sharp&days[side]
    included=days.loc[days.complete];count=0;examples={}
    def bounds(events,n):
        z=1.959963984540054;z2=z*z;p=events/n;d=1+z2/n;c=(p+z2/(2*n))/d;r=z*math.sqrt(p*(1-p)/n+z2/(4*n*n))/d;return [max(0,c-r)*100,min(1,c+r)*100]
    for axis,result in data['screen_study']['views'].items():
        keys=['month_of_year','weekday'] if axis=='month_weekday' else [axis]
        groups={k if isinstance(k,tuple) else (k,):v for k,v in included.groupby(keys)};observed={k if isinstance(k,tuple) else (k,):len(v) for k,v in days.groupby(keys)}
        assert result['cohort_n']==len(days);assert result['n']==len(included);assert result['excluded_n']==len(days)-len(included);assert len(result['rows'])==len(groups)
        for row in result['rows']:
            key=tuple(row['values'][k] for k in keys);part=groups[key];assert row['n']==len(part);assert row['observed_n']==observed[key];assert row['excluded_n']==observed[key]-len(part)
            for metric in ('sharp','up','down','neutral','sharp_up','sharp_down','sharp_neutral'):
                events=int(part[metric].sum());assert row[metric+'_count']==events;assert row[metric+'_pct']==events/len(part)*100
                if metric in ('sharp','up','down'):assert np.allclose(row[metric+'_wilson95_pct'],bounds(events,len(part)),rtol=1e-12,atol=1e-12)
            count+=1
        if axis=='weekday':examples={row['key']:row for row in result['rows']}
    result=dict(status='passed',source_sha256=digest,native_candles=len(raw),observed_days=len(days),included_days=len(included),excluded_days=len(days)-len(included),summary_rows_checked=count,saturday=examples['0'],all_weekdays=examples)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k not in ('saturday','all_weekdays')}))


if __name__=='__main__':main()
