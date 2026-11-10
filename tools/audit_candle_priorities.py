"""Independent CSV oracle for chronological priority statistics and selection gates."""
import argparse
import csv
from datetime import date,timedelta
import hashlib
import json
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd


def main():
    p=argparse.ArgumentParser();p.add_argument('--report',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    data=json.loads(a.report.read_text(encoding='utf-8'));study=data['priorities_study'];q=study['options'];zone=study['timezone'];source=Path(data['source']['path'])
    assert hashlib.sha256(source.read_bytes()).hexdigest()==data['source']['sha256']
    assert q['model']=='raw' and q['shape']=='impulse' and q['sample']=='complete' and q['exclude_large'] and q['month_basis']=='day'
    first=date.fromisoformat(data['raw_candles']['rows'][0][0][:10]);last=date.fromisoformat(data['raw_candles']['rows'][-1][0][:10]);cut=(first+timedelta(days=int(((last-first).days+1)*q['train_pct']/100))).isoformat();assert study['split_date']==cut
    raw=pd.read_csv(source,usecols=['Open time','Open','High','Low','Close']).rename(columns=str.lower);raw.index=pd.DatetimeIndex(pd.to_datetime(raw.pop('open time'),utc=True)).tz_convert(zone);raw.index.name=None
    raw=raw.loc[(raw.index>=pd.Timestamp(data['raw_candles']['rows'][0][0]))&(raw.index<=pd.Timestamp(data['raw_candles']['rows'][-1][0]))].copy();raw['date']=raw.index.strftime('%Y-%m-%d');raw['hour']=raw.index.hour;raw['slot']=raw.index.hour*60+raw.index.minute;raw['complete']=True
    raw['hour_key']=raw.index.strftime('%Y-%m-%dT%H:00:00%z').str[:-2]+':'+raw.index.strftime('%z').str[-2:];sources={'native':raw}
    for unit,key in [('hour','hour_key'),('day','date')]:
        f=raw.groupby(key,sort=True).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),candles=('open','size'));f.index.name=None
        if unit=='hour':f['date']=f.index.str[:10];f['hour']=f.index.str[11:13].astype(int);f['complete']=f.candles.eq(4)
        else:
            f['date']=f.index;expected=[]
            for key in f.index:
                start=pd.Timestamp(key);end=start+pd.Timedelta(days=1);start=start.tz_localize(zone,ambiguous=True,nonexistent='shift_forward');end=end.tz_localize(zone,ambiguous=True,nonexistent='shift_forward');expected.append(int((end-start).total_seconds()/900))
            f['complete']=f.candles.to_numpy()==expected
        sources[unit]=f
    cache={};limits={'native':(.5,.3),'hour':(.5,.3),'day':(2,1)}
    for unit,f in sources.items():
        dates=pd.to_datetime(f.date);f['year']=dates.dt.year;f['day']=dates.dt.day;f['month_of_year']=dates.dt.month;f['weekday']=(dates.dt.dayofweek-5)%7
        delta=f.close-f.open;span=f.high-f.low;f['return_pct']=(f.close/f.open-1)*100;f['range_pct']=span/f.open*100;f['body_pct']=delta.abs()/f.open*100;f['up']=f.close.gt(f.open);f['down']=f.close.lt(f.open);f['neutral']=~(f.up|f.down)
        threshold,body=limits[unit];share=delta.abs()/span.replace(0,np.nan)*100;position=(f.close-f.low)/span.replace(0,np.nan)*100
        f['sharp']=f.range_pct.ge(threshold)&f.body_pct.ge(body)&share.ge(data['config']['direction_body_min_share'])&((delta.gt(0)&position.ge(80))|(delta.lt(0)&position.le(20)))
        valid=f.loc[f.complete&f.range_pct.lt(100)].copy();folds={'full':valid,'train':valid.loc[valid.date.lt(cut)],'validation':valid.loc[valid.date.ge(cut)]}
        cache[unit]=dict(all=f,folds=folds,p90=float(folds['train'].range_pct.quantile(.9)) if len(folds['train']) else None,
            quality=dict(observed=len(f),included=len(valid),excluded_partial=int((~f.complete).sum()),excluded_large=int((f.complete&f.range_pct.ge(100)).sum()),boundary=0))
    checked=folds_checked=year_rows=0;z=NormalDist().inv_cdf(.975)
    def near(x,y,label):
        if y is None:assert x is None,label
        else:assert np.isclose(x,y,rtol=1e-10,atol=1e-10),(label,x,y)
    def verify_summary(actual,part,all_rows,side):
        nonlocal folds_checked,year_rows
        n=len(part);events=int(part[side].sum());factor=1 if side=='up' else -1;fav=part.return_pct*factor;other=len(all_rows)-n;other_events=int(all_rows[side].sum())-events
        assert actual['n']==n and actual['events']==events;assert actual['baseline_n']==other;assert actual['years']==part.year.nunique()
        near(actual['rate_pct'],events/n*100 if n else None,'rate');near(actual['baseline_rate_pct'],other_events/other*100 if other else None,'base');near(actual['lift_pp'],events/n*100-other_events/other*100 if n and other else None,'lift')
        if n:
            probability=events/n;den=1+z*z/n;center=(probability+z*z/(2*n))/den;radius=z*np.sqrt(probability*(1-probability)/n+z*z/(4*n*n))/den;bounds=[max(0,center-radius)*100,min(1,center+radius)*100]
        else:bounds=[None,None]
        for x,y in zip(actual['wilson95_pct'],bounds):near(x,y,'interval')
        for field,expected in [('mean_favorable_pct',float(fav.mean()) if n else None),('median_favorable_pct',float(fav.median()) if n else None),('p10_favorable_pct',float(fav.quantile(.1)) if n else None),('p90_favorable_pct',float(fav.quantile(.9)) if n else None),('mean_abs_pct',float(fav.abs().mean()) if n else None)]:near(actual[field],expected,field)
        strong=int(((part.close-part.open)*factor>part.open*q['move_threshold_pct']/100).sum());adverse=int(((part.close-part.open)*factor< -part.open*q['move_threshold_pct']/100).sum());assert actual['strong_count']==strong and actual['adverse_count']==adverse
        near(actual['strong_pct'],strong/n*100 if n else None,'strong');near(actual['adverse_pct'],adverse/n*100 if n else None,'adverse')
        sharp=int((part.sharp&part[side]).sum());assert actual['sharp_same_count']==(sharp if n else None);near(actual['sharp_same_pct'],sharp/n*100 if n else None,'sharp')
        yearly={int(r['year']):r for r in actual['yearly']};weight=positive=eligible=matched_events=0;weighted_base=0;weighted_lift=0
        for year,yearpart in part.groupby('year'):
            ny=len(yearpart);ey=int(yearpart[side].sum());total_year=all_rows.loc[all_rows.year.eq(year)];rest=len(total_year)-ny;re=int(total_year[side].sum())-ey;rate=ey/ny*100;base=re/rest*100 if rest else None;lift=rate-base if base is not None else None;used=ny>=q['min_year_n'] and rest>=q['min_year_n'];printed=yearly[int(year)]
            assert (printed['n'],printed['events'],printed['baseline_n'],printed['eligible'])==(ny,ey,rest,used)
            for field,value in [('rate_pct',rate),('baseline_rate_pct',base),('lift_pp',lift),('mean_favorable_pct',float((yearpart.return_pct*factor).mean())),('median_favorable_pct',float((yearpart.return_pct*factor).median()))]:near(printed[field],value,field)
            if used:eligible+=1;positive+=int(lift>0);weight+=ny;matched_events+=ey;weighted_base+=ny*base;weighted_lift+=ny*lift
            year_rows+=1
        assert len(yearly)==part.year.nunique();assert (actual['eligible_years'],actual['positive_years'])==(eligible,positive)
        for field,value in [('matched_lift_pp',weighted_lift/weight if weight else None),('matched_rate_pct',matched_events/weight*100 if weight else None),('matched_baseline_pct',weighted_base/weight if weight else None),('stable_years_pct',positive/eligible*100 if eligible else None)]:near(actual[field],value,field)
        folds_checked+=1
    keys={'month':'month_of_year','day':'day','weekday':'weekday','hour':'hour','slot':'slot'}
    for scope,s in study['scopes'].items():
        unit=s['unit'];prepared=cache[unit];assert s['quality']==prepared['quality'];near(s['p90_train_pct'],prepared['p90'],'train percentile');grouped={fold:{int(k):part for k,part in f.groupby(keys[scope])} for fold,f in prepared['folds'].items()}
        for side,rows in s['rows'].items():
            for r in rows:
                key=int(r['key'])
                for fold,source_rows in prepared['folds'].items():verify_summary(r[fold],grouped[fold].get(key,source_rows.iloc[:0]),source_rows,side)
                t=r['train'];v=r['validation'];reasons=[]
                for code,failed in [('samples',t['n']<q['min_n']),('years',t['eligible_years']<q['min_years']),('baseline',t['matched_lift_pp'] is None),('lift',t['matched_lift_pp'] is not None and t['matched_lift_pp']<=q['min_lift_pp']),('majority',t['rate_pct'] is None or t['rate_pct']<=50),('median',t['median_favorable_pct'] is None or t['median_favorable_pct']<=q['min_median_pct']),('stability',t['stable_years_pct'] is None or t['stable_years_pct']<q['min_stable_pct']),('interval',q['require_ci'] and (t['wilson95_pct'][0] is None or t['wilson95_pct'][0]<=50))]:
                    if failed:reasons.append(code)
                assert r['reasons']==reasons and r['eligible']==(not reasons)
                expected_validation='insufficient' if v['n']<q['min_validation_n'] or v['matched_lift_pp'] is None else 'aligned' if v['rate_pct']>50 and v['matched_lift_pp']>0 and v['median_favorable_pct']>q['min_median_pct'] else 'not_aligned';assert r['validation_status']==expected_validation
                checked+=1
            ordering=sorted(rows,key=lambda r:(not r['eligible'],-(r['train']['matched_lift_pp'] if r['train']['matched_lift_pp'] is not None else -np.inf),-(r['train']['median_favorable_pct'] if r['train']['median_favorable_pct'] is not None else -np.inf),-r['train']['n'],int(r['key'])))
            assert [r['key'] for r in rows]==[r['key'] for r in ordering];assert [r['rank'] for r in rows]==list(range(1,len(rows)+1));assert s['best'][side]==next((r['key'] for r in rows if r['eligible']),None)
    with (a.report.parent/'candle_time_priorities.csv').open(encoding='utf-8-sig',newline='') as stream:
        exported=list(csv.DictReader(stream));assert len(exported)==checked;assert all(r['split_date']==cut for r in exported);assert 'train__matched_lift_pp' in exported[0] and 'validation_status' in exported[0]
    result=dict(status='passed',source_sha256=data['source']['sha256'],native_candles=len(raw),split_date=cut,ranked_rows=checked,fold_summaries=folds_checked,year_rows=year_rows,csv_rows=len(exported))
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result))


if __name__=='__main__':main()
