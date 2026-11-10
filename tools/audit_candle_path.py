"""Independent CSV audit of conditional magnitudes, default horizons and daily paths."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    p=argparse.ArgumentParser();p.add_argument('--report',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    data=json.loads(args.report.read_text(encoding='utf-8'));source=Path(data['source']['path']);digest=hashlib.sha256(source.read_bytes()).hexdigest();assert digest==data['source']['sha256']
    raw=pd.read_csv(source,usecols=['Open time','Close time','Open','High','Low','Close']).rename(columns=str.lower)
    starts=pd.to_datetime(raw.pop('open time'),utc=True,format='mixed');ends=pd.to_datetime(raw.pop('close time'),utc=True,format='mixed')
    raw['early']=(ends<starts+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1)).to_numpy();raw.index=pd.DatetimeIndex(starts)
    raw=raw.loc[(raw.index>=pd.Timestamp(data['raw_candles']['rows'][0][0]))&(raw.index<=pd.Timestamp(data['raw_candles']['rows'][-1][0]))]
    zone=data['config']['timezone'];local=raw.index.tz_convert(zone);raw['date']=local.strftime('%Y-%m-%d')
    day=raw.groupby('date').agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),n=('open','size'),early=('early','any'))
    day.index.name=None
    expected={};boundaries={}
    for key in day.index:
        start=pd.Timestamp(key).tz_localize(zone,nonexistent='shift_forward',ambiguous=True);end=(pd.Timestamp(key)+pd.Timedelta(days=1)).tz_localize(zone,nonexistent='shift_forward',ambiguous=True)
        expected[key]=int((end-start).total_seconds()/900);boundaries[key]=(start.tz_convert('UTC'),end.tz_convert('UTC'))
    day['complete']=[int(row.n)==expected[key] for key,row in day.iterrows()];day['date']=day.index;dates=pd.to_datetime(day.date);day['weekday']=(dates.dt.dayofweek-5)%7;day['day']=dates.dt.day;day['month_of_year']=dates.dt.month;day['month']=day.date.str[:7]
    day['return_pct']=(day.close/day.open-1)*100;included=day.loc[day.complete];groups_checked=0
    def stats(values):
        a=np.asarray(values,dtype=float);return dict(n=len(a),mean_return_pct=float(np.mean(a)) if len(a) else None,median_return_pct=float(np.median(a)) if len(a) else None,p10_return_pct=float(np.quantile(a,.1)) if len(a) else None,p90_return_pct=float(np.quantile(a,.9)) if len(a) else None,mean_abs_return_pct=float(np.mean(np.abs(a))) if len(a) else None,min_return_pct=float(min(a)) if len(a) else None,max_return_pct=float(max(a)) if len(a) else None)
    def compare(a,b):
        if isinstance(b,dict):
            for k,v in b.items():compare(a[k],v)
        elif b is None:assert a is None
        elif isinstance(b,(int,float)):assert np.isclose(a,b,rtol=1e-10,atol=1e-10),(a,b)
        else:assert a==b
    for axis,result in data['screen_study']['views'].items():
        keys=['month_of_year','weekday'] if axis=='month_weekday' else [axis];parts={k if isinstance(k,tuple) else (k,):v for k,v in included.groupby(keys)}
        for row in result['rows']:
            part=parts[tuple(row['values'][k] for k in keys)];ret=part.return_pct
            for side,values in [('all',ret),('up',ret.loc[part.close.gt(part.open)]),('down',ret.loc[part.close.lt(part.open)]),('neutral',ret.loc[part.close.eq(part.open)])]:compare(row['magnitude'][side],stats(values))
            groups_checked+=1
    report=data['path_study']['result'];assert report['options']['anchor']=='start';saturdays=included.loc[included.weekday.eq(0)];assert report['unique_anchors']==len(saturdays)
    checked=0;valid_by_h={h:[] for h in report['options']['horizons']}
    for row in report['evidence']:
        key=row['source_key'];anchor=boundaries[key][0];stop=anchor+pd.Timedelta(minutes=row['horizon_minutes']);clock=pd.date_range(anchor,stop,freq='15min',inclusive='left');window=raw.reindex(clock)
        status='after_end' if stop>raw.index[-1]+pd.Timedelta(minutes=15) else 'missing_candles' if window.open.isna().any() else 'early_close' if window.early.any() else 'valid'
        assert row['status']==status;price=float(saturdays.loc[key,'open']);assert row['anchor_price']==price
        if status=='valid':
            change=(window.close.iloc[-1]/price-1)*100;peak=(max(price,window.high.max())/price-1)*100;trough=(min(price,window.low.min())/price-1)*100
            compare(row,dict(close=float(window.close.iloc[-1]),return_pct=float(change),peak_pct=float(peak),trough_pct=float(trough)))
            valid_by_h[row['horizon_minutes']].append(float(change))
        else:assert row['return_pct'] is None
        checked+=1
    for row in report['forward']:
        values=valid_by_h[row['horizon_minutes']];assert row['n']==len(values);compare(row['magnitude']['all'],stats(values))
        for side,predicate in [('up',lambda v:v>0),('down',lambda v:v<0),('neutral',lambda v:v==0)]:assert row['counts'][side]==sum(predicate(v) for v in values)
    paths={};quality=[]
    for key,r in saturdays.iterrows():
        status='early_close' if r.early else 'valid';quality.append(status)
        if status!='valid':continue
        values=(raw.loc[raw.date.eq(key),'close'].to_numpy()/r.open-1)*100;paths.setdefault(0,[]).append(0.)
        for i,v in enumerate(values):paths.setdefault((i+1)*15,[]).append(float(v))
    assert report['daily']['eligible_days']==quality.count('valid');assert len(report['daily']['points'])==len(paths)
    for point in report['daily']['points']:compare(point,stats(paths[point['elapsed_minutes']]))
    saturday=next(r for r in data['screen_study']['views']['weekday']['rows'] if r['key']=='0')
    result=dict(status='passed',source_sha256=digest,magnitude_groups_checked=groups_checked,forward_windows_checked=checked,profile_points_checked=len(paths),eligible_days=quality.count('valid'),saturday_magnitude=saturday['magnitude'],forward=report['forward'])
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k not in ('saturday_magnitude','forward')}))


if __name__=='__main__':main()
