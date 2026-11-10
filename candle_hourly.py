"""Observed clock-hour OHLC and recurring-hour profiles, in the configured zone."""
from collections import defaultdict
from statistics import fmean

import numpy as np
import pandas as pd


EVENTS = ('range_025','range_050','range_100','range_200','body_030','range_p90','directional')
THRESHOLDS = (('025',.25),('050',.5),('100',1.),('200',2.))
COLUMNS = ('time','end_time','open','high','low','close','volume','candles','range_pct','body_pct',
    'return_pct','body_share_pct','upper_wick_pct','lower_wick_pct','up_excursion_pct','down_excursion_pct',
    'close_position_pct','high_time','low_time','first_time','last_time',
    'above_day_median','day_hour_rank','day_reference_hours',*('events_'+key for key in EVENTS))


def _mean(values):
    values = [value for value in values if value is not None]
    return fmean(values) if values else None


def _quantile(values,q):
    return float(np.quantile(values,q)) if values else None


def _boundary(value,timezone):
    return pd.Timestamp(value).tz_localize(timezone,nonexistent='shift_forward',ambiguous=True)


def summarize(records,config,p90):
    n=len(records)
    days={row['date'] for row in records}
    months={row['month'] for row in records}
    ranges=[row['range_pct'] for row in records]
    reference=[row for row in records if row['above_day_median'] is not None]
    pct=lambda count,total:count/total*100 if total else None
    up=sum(row['return_pct']>0 for row in records)
    down=sum(row['return_pct']<0 for row in records)
    result=dict(sample_hours=n,sample_days=len(days),sample_months=len(months),
        repeated_hour_observations=n-len(days),sufficient=len(days)>=config.minimum_days and len(months)>=config.minimum_months,
        mean_range_pct=_mean(ranges),median_range_pct=_quantile(ranges,.5),p90_range_pct=_quantile(ranges,.9),
        max_range_pct=max(ranges) if ranges else None,mean_body_pct=_mean([r['body_pct'] for r in records]),
        mean_return_pct=_mean([r['return_pct'] for r in records]),
        mean_body_share_pct=_mean([r['body_share_pct'] for r in records]),
        up_hours=up,down_hours=down,flat_hours=n-up-down,up_rate_pct=pct(up,n),
        mean_open_index=100. if n else None,
        mean_high_index=_mean([r['high']/r['open']*100 for r in records]),
        mean_low_index=_mean([r['low']/r['open']*100 for r in records]),
        mean_close_index=_mean([r['close']/r['open']*100 for r in records]),
        reference_hours=len(reference),reference_days=len({r['date'] for r in reference}),
        above_day_median_rate_pct=pct(sum(r['above_day_median'] for r in reference),len(reference)),
        day_win_rate_pct=pct(sum(r['day_hour_rank']==1 for r in reference),len(reference)),
        candles=sum(r['candles'] for r in records))
    for key in EVENTS:result['events_'+key]=sum(r['events_'+key] for r in records)
    for key,threshold in (*THRESHOLDS,('p90',p90)):
        hits=[r for r in records if threshold is not None and r['range_pct']>0 and r['range_pct']>=threshold]
        result['hour_events_'+key]=len(hits) if threshold is not None else None
        result['sharp_days_'+key]=len({r['date'] for r in hits}) if threshold is not None else None
    return result


def analyze_hours(frame,daily,config):
    origin=_boundary(frame.index[0].date(),config.timezone)
    hour_ns=pd.Timedelta(hours=1).value
    buckets=pd.to_datetime(((frame.index.asi8-origin.value)//hour_ns)*hour_ns+origin.value,utc=True).tz_convert(config.timezone)
    if np.any(buckets.minute):raise ValueError('Clock-hour buckets must start at minute 00')
    work=frame.assign(bucket=buckets,stamp=frame.index)
    groups=work.groupby('bucket',observed=True,sort=True)
    table=groups.agg(open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),
        candles=('open','size'),high_time=('high','idxmax'),low_time=('low','idxmin'),
        first_time=('stamp','first'),last_time=('stamp','last'),
        **{'events_'+key:('events_'+key,'sum') for key in EVENTS})
    table['volume']=groups.volume.sum(min_count=1)
    records=[]
    for stamp,values in zip(table.index,table.itertuples(index=False)):
        opening,high,low,closing=map(float,(values.open,values.high,values.low,values.close))
        span=high-low
        row=dict(time=stamp.isoformat(),end_time=(stamp+pd.Timedelta(hours=1)).isoformat(),date=stamp.strftime('%Y-%m-%d'),
            month=stamp.strftime('%Y-%m'),hour=stamp.hour,weekday=int((stamp.dayofweek-5)%7),
            open=opening,high=high,low=low,close=closing,volume=float(values.volume) if pd.notna(values.volume) else None,
            candles=int(values.candles),range_pct=span/opening*100,body_pct=abs(closing-opening)/opening*100,
            return_pct=(closing/opening-1)*100,body_share_pct=abs(closing-opening)/span*100 if span else None,
            upper_wick_pct=(high-max(opening,closing))/opening*100,lower_wick_pct=(min(opening,closing)-low)/opening*100,
            up_excursion_pct=(high/opening-1)*100,down_excursion_pct=(1-low/opening)*100,
            close_position_pct=(closing-low)/span*100 if span else None,
            high_time=values.high_time.isoformat(),low_time=values.low_time.isoformat(),
            first_time=values.first_time.isoformat(),last_time=values.last_time.isoformat(),
            **{'events_'+key:int(getattr(values,'events_'+key)) for key in EVENTS})
        records.append(row)
    by_date=defaultdict(list)
    for row in records:
        if row['candles']==4:by_date[row['date']].append(row)
    complete_dates={row['key'] for row in daily if row['complete']}
    day_medians={date:_quantile([row['range_pct'] for row in rows],.5) for date,rows in by_date.items()}
    for row in records:
        references=by_date[row['date']]
        comparable=row['date'] in complete_dates and row['candles']==4
        median=day_medians[row['date']] if comparable else None
        row.update(above_day_median=row['range_pct']>median+1e-12 if comparable else None,
            day_hour_rank=1+sum(r['range_pct']>row['range_pct']+1e-12 for r in references) if comparable else None,
            day_reference_hours=len(references) if comparable else None)
    complete=[row for row in records if row['candles']==4]
    p90=_quantile([row['range_pct'] for row in complete],.9)
    calendar=[]
    for date in pd.date_range(frame.index[0].date(),frame.index[-1].date(),freq='D'):
        first,last=_boundary(date,config.timezone),_boundary(date+pd.Timedelta(days=1),config.timezone)
        clock=pd.date_range(first.tz_convert('UTC'),last.tz_convert('UTC'),freq='h',inclusive='left').tz_convert(config.timezone)
        calendar.append(dict(date=date.strftime('%Y-%m-%d'),expected=[int(np.sum(clock.hour==hour)) for hour in range(24)]))
    profiles={};weekday_profiles={};monthly={}
    for mode in ('complete','observed'):
        selected=complete if mode=='complete' else records
        by_hour=defaultdict(list);by_weekday=defaultdict(list);by_month=defaultdict(list)
        for row in selected:
            by_hour[row['hour']].append(row);by_weekday[(row['weekday'],row['hour'])].append(row);by_month[(row['month'],row['hour'])].append(row)
        profiles[mode]=[dict(hour=hour,observed_hours=sum(r['hour']==hour for r in records),
            incomplete_hours=sum(r['hour']==hour and r['candles']!=4 for r in records),
            expected_hours=sum(day['expected'][hour] for day in calendar),**summarize(by_hour[hour],config,p90)) for hour in range(24)]
        weekday_profiles[mode]=[dict(weekday=day,hour=hour,**summarize(rows,config,p90)) for (day,hour),rows in sorted(by_weekday.items())]
        monthly[mode]=[dict(month=month,hour=hour,**summarize(rows,config,p90)) for (month,hour),rows in sorted(by_month.items())]
    return dict(unit='clock_hour_ohlc',timezone=config.timezone,default_hour=17,default_sample='complete',
        thresholds=[dict(key=key,percent=value) for key,value in THRESHOLDS],percentile90_range_pct=p90,
        complete_hours=len(complete),incomplete_hours=len(records)-len(complete),calendar=calendar,
        records=dict(columns=list(COLUMNS),rows=[[row[key] for key in COLUMNS] for row in records]),
        profiles=profiles,weekday_profiles=weekday_profiles,monthly=monthly,
        quality_review=[dict(time=row['time'],range_pct=row['range_pct']) for row in records if row['range_pct']>=100])
