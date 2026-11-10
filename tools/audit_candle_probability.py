"""Independent CSV audit; intentionally does not import the candle study pipeline."""
import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--report',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();data=json.loads(args.report.read_text(encoding='utf-8'));study=data['probability_study']
    source=Path('data_candle/btc_15m_data_2018_to_2026.csv');digest=hashlib.sha256(source.read_bytes()).hexdigest()
    assert digest==data['source']['sha256']
    raw=pd.read_csv(source,usecols=['Open time','Open','High','Low','Close']).rename(columns=str.lower)
    times=pd.to_datetime(raw.pop('open time'),utc=True).dt.tz_convert(study['timezone']);raw.index=pd.DatetimeIndex(times)
    start=data['raw_candles']['rows'][0][0];end=data['raw_candles']['rows'][-1][0]
    raw=raw.loc[(raw.index>=pd.Timestamp(start))&(raw.index<=pd.Timestamp(end))].copy()
    native=raw.copy();native['date']=native.index.strftime('%Y-%m-%d');native['slot']=native.index.hour*60+native.index.minute;native['complete']=True
    # UTC grid converted to local time handles both missing and repeated DST hours.
    calendar=pd.date_range(raw.index[0].tz_convert('UTC').floor('D')-pd.Timedelta(days=2),raw.index[-1].tz_convert('UTC').ceil('D')+pd.Timedelta(days=2),freq='15min').tz_convert(study['timezone'])
    labels=calendar.strftime('%Y-%m-%d');calendar=calendar[(labels>=native.date.min())&(labels<=native.date.max())]
    expected_days=pd.Series(calendar.strftime('%Y-%m-%d')).value_counts()
    hours=raw.groupby(raw.index.strftime('%Y-%m-%dT%H:00:00%z')).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),candles=('open','size'))
    hours['date']=hours.index.str[:10];hours['hour']=hours.index.str[11:13].astype(int);hours['complete']=hours.candles.eq(4)
    days=raw.groupby(raw.index.strftime('%Y-%m-%d')).agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),candles=('open','size'))
    days['date']=days.index;days['complete']=days.candles.eq(days.date.map(expected_days))
    counters=[model+'_'+side for model in ('raw','band') for side in ('up','down','neutral')]
    for frame in (native,hours,days):
        frame['year']=frame.date.str[:4].astype(int);frame['day']=frame.date.str[8:].astype(int);frame['month_day']=frame.date.str[5:]
        frame['weekday']=(pd.to_datetime(frame.date).dt.dayofweek-5)%7
        frame['return_pct']=(frame.close/frame.open-1)*100;frame['range_pct']=(frame.high-frame.low)/frame.open*100
        frame['raw_up']=frame.close.gt(frame.open);frame['raw_down']=frame.close.lt(frame.open);frame['raw_neutral']=frame.close.eq(frame.open)
        frame['band_up']=frame.return_pct.gt(study['neutral_pct']);frame['band_down']=frame.return_pct.lt(-study['neutral_pct']);frame['band_neutral']=~(frame.band_up|frame.band_down)
    specs={'slot':(native,['slot']),'weekday_slot':(native,['weekday','slot']),'hour':(hours,['hour']),'day':(days,['day']),'weekday':(days,['weekday']),'annual_day':(days,['month_day'])}
    calendar_frame=pd.DataFrame({'date':calendar.strftime('%Y-%m-%d'),'slot':calendar.hour*60+calendar.minute,'hour':calendar.hour})
    calendar_days=calendar_frame[['date']].drop_duplicates()
    for frame in (calendar_frame,calendar_days):
        frame['day']=frame.date.str[8:].astype(int);frame['month_day']=frame.date.str[5:]
        frame['weekday']=(pd.to_datetime(frame.date).dt.dayofweek-5)%7
    checked=0
    def verify(summary,frame):
        assert summary['n']==len(frame)
        for model in ('raw','band'):
            m=summary['models'][model]
            for side in ('up','down','neutral'):
                events=int(frame[model+'_'+side].sum());assert m['counts'][side]==events
                expected=events/len(frame)*100 if len(frame) else None
                assert m['rates_pct'][side]==expected
    for name,(source_frame,keys) in specs.items():
        for mode,rows in study['units'][name]['profiles'].items():
            frame=source_frame if mode=='observed' else source_frame.loc[source_frame.complete]
            verify(study['units'][name]['baselines'][mode],frame)
            groups={key if isinstance(key,tuple) else (key,):part for key,part in frame.groupby(keys)}
            grid=calendar_frame if name in ('slot','weekday_slot','hour') else calendar_days
            expected={key if isinstance(key,tuple) else (key,):int(n)//(4 if name=='hour' else 1) for key,n in grid.groupby(keys).size().items()}
            for row in rows:
                group=tuple(row['values'][k] for k in keys);part=groups.get(group,frame.iloc[:0]);verify(row,part)
                assert row['expected_occurrences']==expected[group]
                assert row['unrepresented_occurrences']==expected[group]-len(part)
                verify(row['older'],part.loc[part.date.lt(study['split_date'])] if study['split_date'] else part.iloc[:0])
                verify(row['newer'],part.loc[part.date.ge(study['split_date'])] if study['split_date'] else part.iloc[:0])
                assert row['days']==part.date.nunique();assert row['years']==part.year.nunique()
                for values in row['yearly']:
                    y=dict(zip(study['year_columns'],values));sub=part.loc[part.year.eq(y['year'])]
                    assert y['n']==len(sub)
                    for c in counters:assert y[c]==int(sub[c].sum())
                checked+=1
            for year,summary in study['units'][name]['baselines_by_year'][mode].items():verify(summary,frame.loc[frame.year.eq(int(year))])
    slot=next(row for row in study['units']['slot']['profiles']['observed'] if row['key']=='960')
    annual=next(row for row in study['units']['annual_day']['profiles']['complete'] if row['key']=='06-15')
    result=dict(status='passed',source_sha256=digest,profile_count=checked,native_candles=len(native),slot1600=slot,june15=annual,
        max_native_slot_green_pct=max(r['models']['raw']['rates_pct']['up'] for r in study['units']['slot']['profiles']['observed'] if r['n']))
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:result[k] for k in ('status','profile_count','native_candles','max_native_slot_green_pct')}))


if __name__=='__main__':main()
