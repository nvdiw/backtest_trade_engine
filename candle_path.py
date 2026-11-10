"""Return magnitudes, exact future windows and elapsed-time daily price paths."""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from candle_probability import wilson


STEP=900000
DEFAULT_OPTIONS=dict(anchor='start',hour=17,minute=0,horizons=[15,30,60,120])
SIDES=('up','down','neutral')


def describe_returns(values):
    a=np.asarray(list(values),dtype=float);n=len(a)
    return dict(n=n,mean_return_pct=float(a.mean()) if n else None,median_return_pct=float(np.median(a)) if n else None,
        p10_return_pct=float(np.quantile(a,.1)) if n else None,p90_return_pct=float(np.quantile(a,.9)) if n else None,
        mean_abs_return_pct=float(np.abs(a).mean()) if n else None,min_return_pct=float(a.min()) if n else None,max_return_pct=float(a.max()) if n else None)


def direction(value,model,band):
    threshold=0 if model=='raw' else band
    return 'up' if value>threshold else 'down' if value< -threshold else 'neutral'


def describe_groups(values,sides):
    values=list(values);sides=list(sides)
    return dict(all=describe_returns(values),**{side:describe_returns([v for v,s in zip(values,sides) if s==side]) for side in SIDES})


def options(value=None):
    o={**DEFAULT_OPTIONS,**(value or {})}
    if o['anchor'] not in ('start','end','clock'):raise ValueError('Invalid reference mode')
    if isinstance(o['hour'],bool) or not isinstance(o['hour'],int) or not 0<=o['hour']<=23:raise ValueError('Invalid reference hour')
    if isinstance(o['minute'],bool) or not isinstance(o['minute'],int) or o['minute'] not in (0,15,30,45):raise ValueError('Invalid reference minute')
    if not isinstance(o['horizons'],list) or any(isinstance(h,bool) or h not in (15,30,60,120) for h in o['horizons']):raise ValueError('Invalid forward horizon')
    o['horizons']=sorted(set(int(h) for h in o['horizons']));return o


def _ms(value):return int(pd.Timestamp(value).value//1000000)
def _utc(ms):return pd.Timestamp(ms,unit='ms',tz='UTC').strftime('%Y-%m-%dT%H:%M:%S.000Z')


class PathContext:
    def __init__(self,data):
        self.data=data;self.raw=data['raw_candles']['rows'];stamps=pd.to_datetime([r[0] for r in self.raw],utc=True)
        self.epochs=(stamps.asi8//1000000).tolist();self.index={t:i for i,t in enumerate(self.epochs)};self.by_date={};self.by_clock={}
        for i,r in enumerate(self.raw):
            self.by_date.setdefault(r[0][:10],[]).append(i);self.by_clock.setdefault(r[0][:16],[]).append(i)
        table=data['trend_study']['periods']['day'];self.days={r[0]:dict(zip(table['columns'],r)) for r in table['rows']}

    def analyze(self,members,unit='day',model='raw',settings=None):
        o=options(settings);included=[r for r in members if r['included']];anchors={};issues=[];duplicates=0;band=self.data['config']['direction_neutral_pct']
        for r in included:
            if o['anchor']=='clock':
                ids=self.by_clock.get(r['time'][:10]+f"T{o['hour']:02d}:{o['minute']:02d}",[])
                if not ids:issues.append(dict(source_key=r['key'],status='missing_clock_anchor'));continue
                requests=[(self.epochs[i],self.raw[i][1]) for i in ids]
            else:
                t=_ms(r.get('end_time') or _utc(_ms(r['time'])+STEP)) if o['anchor']=='end' else _ms(r['time'])
                if o['anchor']=='end' and not r['complete']:issues.append(dict(source_key=r['key'],status='incomplete_close_anchor'));continue
                previous=self.index.get(t-STEP)
                if o['anchor']=='end' and (previous is None or bool(self.raw[previous][6])):issues.append(dict(source_key=r['key'],status='unreliable_close_anchor'));continue
                if o['anchor']=='start' and t not in self.index:issues.append(dict(source_key=r['key'],status='missing_start_anchor'));continue
                requests=[(t,r['close'] if o['anchor']=='end' else r['open'])]
            for t,price in requests:
                if t in anchors:duplicates+=1;continue
                anchors[t]=dict(time=self.raw[self.index[t]][0] if t in self.index else r.get('end_time') or _utc(t),epoch_ms=t,price=float(price),source_key=r['key'])
        evidence=[];summary=[];end=self.epochs[-1]+STEP
        for horizon in o['horizons']:
            valid=[];statuses=dict(valid=0,after_end=0,missing_candles=0,early_close=0)
            for t,a in sorted(anchors.items()):
                stop=t+horizon*60000;ids=[self.index.get(at) for at in range(t,stop,STEP)]
                status='after_end' if stop>end else 'missing_candles' if any(i is None for i in ids) else 'early_close' if any(bool(self.raw[i][6]) for i in ids) else 'valid'
                row=dict(anchor_time=a['time'],source_key=a['source_key'],anchor_price=a['price'],horizon_minutes=horizon,end_utc=_utc(stop),status=status,
                    close_bar_time=None,close=None,return_pct=None,peak_pct=None,trough_pct=None,direction=None)
                if status=='valid':
                    last=self.raw[ids[-1]];price=a['price'];change=(last[4]/price-1)*100
                    row.update(close_bar_time=last[0],close=last[4],return_pct=change,
                        peak_pct=(max(price,*[self.raw[i][2] for i in ids])/price-1)*100,
                        trough_pct=(min(price,*[self.raw[i][3] for i in ids])/price-1)*100,direction=direction(change,model,band))
                    valid.append(row)
                statuses[status]+=1;evidence.append(row)
            n=len(valid);counts={side:sum(r['direction']==side for r in valid) for side in SIDES}
            summary.append(dict(horizon_minutes=horizon,candidates=len(anchors),n=n,status_counts=statuses,counts=counts,
                rates_pct={side:counts[side]/n*100 if n else None for side in SIDES},wilson95_pct={side:wilson(counts[side],n) for side in SIDES},
                magnitude=describe_groups([r['return_pct'] for r in valid],[r['direction'] for r in valid]),
                median_peak_pct=float(np.median([r['peak_pct'] for r in valid])) if n else None,
                median_trough_pct=float(np.median([r['trough_pct'] for r in valid])) if n else None))
        dates=set()
        for r in included:
            if unit in ('week','month'):
                begin=date.fromisoformat(r['time'][:10]);stop=date.fromisoformat(r['end_time'][:10])
                while begin<stop:
                    key=begin.isoformat()
                    if self.raw[0][0][:10]<=key<=self.raw[-1][0][:10]:dates.add(key)
                    begin+=timedelta(days=1)
            else:dates.add(r['time'][:10])
        values={};day_rows=[];eligible=0
        for key in sorted(dates):
            day=self.days.get(key);ids=self.by_date.get(key,[])
            status='missing_day' if not day else 'partial_day' if not day['complete'] else 'early_close' if any(bool(self.raw[i][6]) for i in ids) else 'valid'
            day_rows.append(dict(date=key,status=status,candles=len(ids),expected_candles=day['expected_candles'] if day else None,open=day['open'] if day else None))
            if status!='valid':continue
            eligible+=1;first=self.epochs[ids[0]];price=self.raw[ids[0]][1];values.setdefault(0,[]).append(0.)
            for i in ids:values.setdefault(int((self.epochs[i]-first)/60000)+15,[]).append((self.raw[i][4]/price-1)*100)
        points=[]
        for minute,returns in sorted(values.items()):
            counts={side:sum(direction(v,model,band)==side for v in returns) for side in SIDES};n=len(returns)
            points.append(dict(elapsed_minutes=minute,**describe_returns(returns),rates_pct={s:counts[s]/n*100 for s in SIDES},low_sample=n<30))
        return dict(options=o,unit=unit,model=model,timezone=self.data['config']['timezone'],observations=len(members),included_observations=len(included),
            unique_anchors=len(anchors),duplicate_anchor_requests=duplicates,anchor_issues=issues,forward=summary,evidence=evidence,
            daily=dict(requested_days=len(dates),eligible_days=eligible,status_counts={s:sum(r['status']==s for r in day_rows) for s in ('valid','partial_day','missing_day','early_close')},points=points,days=day_rows))


def build_path_study(data):
    from candle_screen import ScreenContext, DEFAULT_QUERY
    members=ScreenContext(data).members(DEFAULT_QUERY,'0')
    return dict(default_query=DEFAULT_QUERY,default_group='0',default_options=DEFAULT_OPTIONS,result=PathContext(data).analyze(members,'day','raw'))
