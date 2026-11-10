"""Descriptive direction/shape research. No entries, positions or trading scores."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import fmean

import numpy as np


DIRECTIONS=('up','down','neutral')
MONTH_COLUMNS=('month','n','up_pct','down_pct','neutral_pct','body_dominant_pct','median_return_pct',
    'baseline_up_pct','baseline_down_pct','up_lift_pp','down_lift_pp','eligible')


def classify(change,band):
    return 'up' if change>band else 'down' if change < -band else 'neutral'


def _mean(values):
    values=[v for v in values if v is not None]
    return fmean(values) if values else None


def _quantile(values,q):
    return float(np.quantile(values,q)) if values else None


def basic(rows,config):
    n=len(rows);counts={key:0 for key in DIRECTIONS};clean=wick=flat=0
    for row in rows:
        direction=classify(row['return_pct'],config.direction_neutral_pct);counts[direction]+=1
        share=row['body_share_pct']
        clean+=direction!='neutral' and share is not None and share>=config.direction_body_min_share
        wick+=row['range_pct']>0 and share is not None and share<=config.direction_wick_max_share
        flat+=row['range_pct']==0
    rates={key:counts[key]/n*100 if n else None for key in DIRECTIONS}
    largest=max(counts.values()) if n else 0;leaders=[key for key in DIRECTIONS if counts[key]==largest]
    return dict(n=n,counts=counts,rates=rates,dominant=leaders[0] if n and len(leaders)==1 else 'tie',
        balance_pp=(counts['up']-counts['down'])/n*100 if n else None,
        body_dominant_count=clean,body_dominant_pct=clean/n*100 if n else None,
        wick_dominant_count=wick,wick_dominant_pct=wick/n*100 if n else None,flat_count=flat,
        median_return_pct=_quantile([row['return_pct'] for row in rows],.5),
        mean_return_pct=_mean([row['return_pct'] for row in rows]))


def view(rows,config,thresholds):
    n=len(rows);dates={row['date'] for row in rows};months={row['month'] for row in rows}
    changes=[row['return_pct'] for row in rows];ranges=[row['range_pct'] for row in rows]
    result=dict(n=n,days=len(dates),months=len(months),sufficient=len(dates)>=config.minimum_days and len(months)>=config.minimum_months,
        mean_range_pct=_mean(ranges),median_range_pct=_quantile(ranges,.5),p90_range_pct=_quantile(ranges,.9),
        max_range_pct=max(ranges) if ranges else None,mean_body_pct=_mean([row['body_pct'] for row in rows]),
        median_body_pct=_quantile([row['body_pct'] for row in rows],.5),
        mean_return_pct=_mean(changes),median_return_pct=_quantile(changes,.5),
        p10_return_pct=_quantile(changes,.1),p90_return_pct=_quantile(changes,.9),
        mean_body_share_pct=_mean([row['body_share_pct'] for row in rows]),
        mean_upper_wick_pct=_mean([row['upper_wick_pct'] for row in rows]),
        mean_lower_wick_pct=_mean([row['lower_wick_pct'] for row in rows]),
        mean_close_position_pct=_mean([row['close_position_pct'] for row in rows]),
        mean_open_index=100. if n else None,
        mean_high_index=_mean([row['high']/row['open']*100 for row in rows]),
        mean_low_index=_mean([row['low']/row['open']*100 for row in rows]),
        mean_close_index=_mean([row['close']/row['open']*100 for row in rows]))
    shape=basic(rows,config)
    result.update(body_dominant_pct=shape['body_dominant_pct'],wick_dominant_pct=shape['wick_dominant_pct'])
    sharp={};clean={}
    for key,threshold in thresholds.items():
        hits=[row for row in rows if threshold is not None and row['range_pct']>0 and row['range_pct']>=threshold]
        sharp[key]=len(hits) if threshold is not None else None
        clean[key]=sum(classify(row['return_pct'],config.direction_neutral_pct)!='neutral'
            and row['body_share_pct'] is not None and row['body_share_pct']>=config.direction_body_min_share for row in hits) if threshold is not None else None
    result.update(sharp_counts=sharp,body_sharp_counts=clean)
    return result


def _group(rows,key):
    result=defaultdict(list)
    for row in rows:result[row[key]].append(row)
    return result


def describe(rows,config,thresholds,split,baseline,monthly_baseline,minimum_month):
    stats=basic(rows,config)
    buckets={key:[] for key in DIRECTIONS}
    for row in rows:buckets[classify(row['return_pct'],config.direction_neutral_pct)].append(row)
    stats['views']={'all':view(rows,config,thresholds),**{key:view(values,config,thresholds) for key,values in buckets.items()}}
    stats['baseline_lift_pp']={key:stats['rates'][key]-baseline['rates'][key] if stats['n'] and baseline['n'] else None for key in DIRECTIONS}
    stats['periods']=dict(older=basic([row for row in rows if split and row['date']<split],config),
        newer=basic([row for row in rows if split and row['date']>=split],config))
    monthly=[];lifts_up=[];lifts_down=[]
    for month,group in sorted(_group(rows,'month').items()):
        m=basic(group,config);b=monthly_baseline[month];eligible=m['n']>=minimum_month
        up=m['rates']['up']-b['rates']['up'];down=m['rates']['down']-b['rates']['down']
        monthly.append([month,m['n'],m['rates']['up'],m['rates']['down'],m['rates']['neutral'],
            m['body_dominant_pct'],m['median_return_pct'],b['rates']['up'],b['rates']['down'],up,down,eligible])
        if eligible:lifts_up.append(up);lifts_down.append(down)
    stats.update(monthly=monthly,stability=dict(minimum_month_samples=minimum_month,eligible_months=len(lifts_up),
        mean_up_lift_pp=_mean(lifts_up),mean_down_lift_pp=_mean(lifts_down),
        up_lift_positive_months=sum(v>1e-12 for v in lifts_up),down_lift_positive_months=sum(v>1e-12 for v in lifts_down)))
    return stats


def build_direction_study(hourly,daily,config):
    hours=[]
    for values in hourly['records']['rows']:
        raw=dict(zip(hourly['records']['columns'],values));stamp=raw['time'];day=date.fromisoformat(stamp[:10])
        raw.update(date=stamp[:10],month=stamp[:7],hour=int(stamp[11:13]),weekday=(day.weekday()-5)%7,complete=raw['candles']==4)
        hours.append(raw)
    days=[]
    for row in daily:
        days.append(dict(date=row['key'],month=row['values']['month'],day=row['values']['day'],weekday=row['values']['weekday'],
            complete=row['complete'],open=row['daily_open'],high=row['daily_high'],low=row['daily_low'],close=row['daily_close'],
            **{key:row['day_'+key] for key in ('range_pct','body_pct','return_pct','body_share_pct','upper_wick_pct','lower_wick_pct','close_position_pct')}))
    first=date.fromisoformat(daily[0]['key']);last=date.fromisoformat(daily[-1]['key']);span=(last-first).days+1
    split=(first+timedelta(days=span//2)).isoformat() if span>=2 else None
    units={}
    specs=[('hour','ساعت روز',hours,('hour',),5),('weekday_hour','روز هفته × ساعت',hours,('weekday','hour'),3),
        ('day','شمارهٔ روز ماه',days,('day',),1),('weekday','روز هفته؛ OHLC روزانه',days,('weekday',),3)]
    for name,title,source,columns,minimum in specs:
        thresholds={item['key']:item['percent'] for item in hourly['thresholds']} if source is hours else {str(int(value)):value for value in (1,2,3,5)}
        thresholds['p90']=hourly['percentile90_range_pct'] if source is hours else _quantile([r['range_pct'] for r in days if r['complete']],.9)
        profiles={};baselines={}
        for mode in ('complete','observed'):
            selected=[row for row in source if mode=='observed' or row['complete']]
            base=basic(selected,config);monthly_base={month:basic(rows,config) for month,rows in _group(selected,'month').items()}
            baselines[mode]=base;groups=defaultdict(list)
            for row in selected:groups[tuple(row[key] for key in columns)].append(row)
            profiles[mode]=[dict(key='|'.join(map(str,key)),values=dict(zip(columns,key)),
                **describe(rows,config,thresholds,split,base,monthly_base,minimum)) for key,rows in sorted(groups.items())]
        units[name]=dict(title=title,observation='hour' if source is hours else 'day',thresholds=thresholds,profiles=profiles,baselines=baselines)
    return dict(neutral_pct=config.direction_neutral_pct,body_min_share=config.direction_body_min_share,
        wick_max_share=config.direction_wick_max_share,split_date=split,month_columns=list(MONTH_COLUMNS),units=units)
