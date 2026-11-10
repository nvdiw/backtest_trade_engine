"""Standalone calendar statistics from a 15-minute OHLCV CSV.

Run ``python candle_study.py``. Only timestamps and candle prices/volume are
inputs. Sharpness is defined directly by candle range and body percentages.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
from datetime import date, timedelta
import hashlib
import math

import numpy as np
import pandas as pd


DEFAULT_DATA = Path('data_candle/btc_15m_data_2018_to_2026.csv')
WEEKDAYS = ('شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه')
INTERVAL = pd.Timedelta(minutes=15)
RULES = (
    ('range_025', 'دامنه حداقل ۰٫۲۵٪', 'range_pct', .25),
    ('range_050', 'دامنه حداقل ۰٫۵٪', 'range_pct', .5),
    ('range_100', 'دامنه حداقل ۱٪', 'range_pct', 1.),
    ('range_200', 'دامنه حداقل ۲٪', 'range_pct', 2.),
    ('body_030', 'بدنه حداقل ۰٫۳٪', 'body_pct', .3),
    ('range_p90', 'دامنه حداقل صدک ۹۰ کل داده', 'range_pct', None),
    ('directional', 'دامنه ≥ ۰٫۵٪ و بدنه ≥ ۶۰٪ دامنه', 'range_pct', .5),
)
DIMENSIONS = {
    'half': ('نیمهٔ ماه', ('half',)),
    'weekday': ('روز هفته؛ شنبه تا جمعه', ('weekday',)),
    'hour': ('ساعت شروع کندل ۱۵ دقیقه‌ای', ('hour',)),
    'slot': ('بازهٔ دقیق ۱۵ دقیقه‌ای', ('slot',)),
    'day': ('روز ماه', ('day',)),
    'month': ('ماه‌به‌ماه', ('month',)),
    'month_half': ('نیمه‌ها در تک‌تک ماه‌ها', ('month', 'half')),
    'year': ('سال‌به‌سال', ('year',)),
    'month_of_year': ('ماه سال', ('month_of_year',)),
    'week': ('هفته‌به‌هفته؛ شروع شنبه', ('week',)),
    'half_weekday': ('نیمهٔ ماه × روز هفته', ('half', 'weekday')),
    'half_hour': ('نیمهٔ ماه × ساعت', ('half', 'hour')),
    'weekday_hour': ('روز هفته × ساعت', ('weekday', 'hour')),
    'weekday_slot': ('روز هفته × بازهٔ ۱۵ دقیقه‌ای', ('weekday', 'slot')),
}
COUNT_COLUMNS = tuple('events_' + rule[0] for rule in RULES)
METRICS = ('candles', 'days', 'months', 'mean_range_pct', 'median_range_pct',
    'p90_range_pct', 'p95_range_pct', 'p99_range_pct', 'max_range_pct', 'std_range_pct',
    'mean_body_pct', 'median_body_pct', 'mean_return_pct', 'mean_abs_return_pct',
    'up_candles', 'down_candles', 'flat_candles', 'mean_body_share_pct',
    'mean_upper_wick_pct', 'mean_lower_wick_pct', 'mean_volume', *COUNT_COLUMNS)
HISTORY_DIMENSIONS = ('half', 'weekday', 'hour', 'slot', 'half_weekday', 'half_hour', 'weekday_hour', 'weekday_slot')
HISTORY_METRICS = ('candles', 'days', 'mean_range_pct', 'mean_body_pct',
                   'mean_body_share_pct', 'up_candles', 'down_candles', *COUNT_COLUMNS)


@dataclass(frozen=True)
class CandleStudyConfig:
    timezone: str = 'UTC'
    minimum_candles: int = 30
    minimum_days: int = 5
    minimum_months: int = 3
    primary_rule: str = 'range_050'
    direction_neutral_pct: float = .05
    direction_body_min_share: float = 60.
    direction_wick_max_share: float = 30.

    def __post_init__(self):
        ZoneInfo(self.timezone)
        if self.primary_rule not in {r[0] for r in RULES}:
            raise ValueError('Unknown primary candle rule')
        for key in ('direction_neutral_pct','direction_body_min_share','direction_wick_max_share'):
            value=getattr(self,key)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not 0<=value<=100:
                raise ValueError(f'{key} must be finite and between 0 and 100')
        if self.direction_wick_max_share>=self.direction_body_min_share:
            raise ValueError('Wick-dominant threshold must be below body-dominant threshold')
        for key in ('minimum_candles', 'minimum_days', 'minimum_months'):
            value = getattr(self, key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f'{key} must be a positive integer')


def _utc(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp):
        raise ValueError('Invalid date boundary')
    return stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')


def _boundary(value, timezone):
    return pd.Timestamp(value).tz_localize(timezone, nonexistent='shift_forward', ambiguous=True)


def date_bounds(start, end, timezone):
    """Inclusive local calendar dates, converted to exclusive UTC bounds."""
    def parse(value):
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError('Dates must use YYYY-MM-DD')
        return parsed
    first = parse(start) if start else None
    last = parse(end) if end else None
    if first and last and first > last:
        raise ValueError('Start date must not be after end date')
    return (_boundary(first, timezone).tz_convert('UTC') if first else None,
            _boundary(last + timedelta(days=1), timezone).tz_convert('UTC') if last else None)


def _number(value):
    return float(value) if pd.notna(value) and math.isfinite(float(value)) else None


def add_calendar(frame):
    clock = frame.index
    naive = clock.tz_localize(None).normalize()
    frame['date'] = clock.strftime('%Y-%m-%d')
    frame['month'] = clock.strftime('%Y-%m')
    frame['year'] = clock.year
    frame['month_of_year'] = clock.month
    frame['day'] = clock.day
    frame['half'] = np.where(clock.day <= 15, 1, 2)
    frame['weekday'] = (clock.dayofweek - 5) % 7
    frame['hour'] = clock.hour
    frame['slot'] = clock.hour * 60 + clock.minute
    frame['week'] = (naive - pd.to_timedelta(frame.weekday.to_numpy(), unit='D')).strftime('%Y-%m-%d')
    return frame


def add_candle_fields(frame):
    frame['range_pct'] = (frame.high - frame.low) / frame.open * 100
    frame['body_pct'] = (frame.close - frame.open).abs() / frame.open * 100
    frame['return_pct'] = (frame.close / frame.open - 1) * 100
    frame['abs_return_pct'] = frame.return_pct.abs()
    frame['body_share_pct'] = (frame.close - frame.open).abs() / (frame.high - frame.low).replace(0, np.nan) * 100
    frame['upper_wick_pct'] = (frame.high - frame[['open', 'close']].max(axis=1)) / frame.open * 100
    frame['lower_wick_pct'] = (frame[['open', 'close']].min(axis=1) - frame.low) / frame.open * 100
    for name, label, metric, threshold in RULES:
        if threshold is None:
            threshold = float(frame[metric].quantile(.9))
        mask = frame[metric].ge(threshold) & frame[metric].gt(0)
        if name == 'directional':
            mask &= frame.body_share_pct.ge(60)
        frame['events_' + name] = mask.astype(int)
    frame['up_candles'] = frame.return_pct.gt(0).astype(int)
    frame['down_candles'] = frame.return_pct.lt(0).astype(int)
    frame['flat_candles'] = frame.return_pct.eq(0).astype(int)
    return frame


def load_candles(path, config, *, start=None, end=None):
    path = Path(path).resolve()
    revision = (path.stat().st_size, path.stat().st_mtime_ns)
    raw = pd.read_csv(path, usecols=lambda key: key in ('Open time', 'Close time', 'Open', 'High', 'Low', 'Close', 'Volume'))
    required = {'Open time', 'Open', 'High', 'Low', 'Close'}
    if not required.issubset(raw):
        raise ValueError('CSV must include Open time, Open, High, Low and Close')
    times = pd.DatetimeIndex(pd.to_datetime(raw['Open time'], utc=True, format='mixed', errors='raise')).as_unit('ns')
    if not len(times) or times.hasnans or not times.is_monotonic_increasing or times.has_duplicates:
        raise ValueError('Candle timestamps must be nonempty, strictly increasing and unique')
    if np.any(times.asi8 % INTERVAL.value) or np.any(np.diff(times.asi8) % INTERVAL.value):
        raise ValueError('Input must use aligned 15-minute candle timestamps')
    if len(times) > 2 and pd.Series(np.diff(times.asi8)).mode().iloc[0] != INTERVAL.value:
        raise ValueError('Input spacing is not predominantly 15 minutes')
    lower = _utc(start) if start is not None else times[0]
    upper = _utc(end) if end is not None else times[-1] + INTERVAL
    if upper <= lower:
        raise ValueError('End must be after start')
    mask = (times >= lower) & (times + INTERVAL <= upper)
    names = {'Open':'open', 'High':'high', 'Low':'low', 'Close':'close', 'Volume':'volume'}
    frame = pd.DataFrame({value: pd.to_numeric(raw[key], errors='raise').to_numpy(dtype=float)
                          for key, value in names.items() if key in raw}, index=times).loc[mask].copy()
    if frame.empty:
        raise ValueError('No complete 15-minute candles in the requested range')
    volume_available = 'volume' in frame
    if not volume_available:
        frame['volume'] = np.nan
    prices = frame[['open', 'high', 'low', 'close']]
    valid = (np.isfinite(prices).all(axis=1) & prices.gt(0).all(axis=1)
             & frame.high.ge(prices.max(axis=1)) & frame.low.le(prices.min(axis=1)))
    if volume_available:
        valid &= np.isfinite(frame.volume) & frame.volume.ge(0)
    if not valid.all():
        raise ValueError(f'Invalid candle prices/volume at {frame.index[~valid][0]}')
    frame['early_close'] = False
    early_closes = 0
    if 'Close time' in raw:
        closed = pd.DatetimeIndex(pd.to_datetime(raw['Close time'], utc=True, format='mixed', errors='raise'))[mask]
        opens = frame.index
        if closed.hasnans or np.any(closed <= opens) or np.any(closed > opens + INTERVAL):
            raise ValueError('Close time must be inside its 15-minute candle or at its ending boundary')
        frame['early_close'] = closed < opens + INTERVAL - pd.Timedelta(milliseconds=1)
        early_closes = int(frame.early_close.sum())
    missing = int(np.sum(np.diff(frame.index.asi8) // INTERVAL.value - 1))
    frame.index = frame.index.tz_convert(config.timezone)
    if np.any((frame.index.hour * 60 + frame.index.minute) % 15):
        raise ValueError('This timezone does not align with the supplied 15-minute grid')
    frame = add_candle_fields(add_calendar(frame))
    with path.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    if revision != (path.stat().st_size, path.stat().st_mtime_ns):
        raise ValueError('Input CSV changed while the study was being read')
    meta = dict(path=str(path), sha256=checksum, bytes=revision[0], mtime_ns=revision[1],
        csv_rows=len(raw), candles=len(frame), missing_candles=missing, volume_available=volume_available,
        early_close_timestamps=early_closes, interval_minutes=15,
        requested_start_utc=lower.isoformat(), requested_end_exclusive_utc=upper.isoformat(),
        start_utc=frame.index[0].tz_convert('UTC').isoformat(),
        end_exclusive_utc=(frame.index[-1] + INTERVAL).tz_convert('UTC').isoformat(),
        start_local=frame.index[0].isoformat(), end_exclusive_local=(frame.index[-1] + INTERVAL).isoformat())
    return frame, meta


def _label(columns, key, minutes=15):
    labels = []
    for name, value in zip(columns, key):
        if name == 'half':
            labels.append('روز ۱ تا ۱۵' if value == 1 else 'روز ۱۶ تا پایان ماه')
        elif name == 'weekday':
            labels.append(WEEKDAYS[int(value)])
        elif name == 'hour':
            labels.append(f'{int(value):02d}:00–{int(value)+1:02d}:00')
        elif name == 'slot':
            ending = int(value) + minutes
            labels.append(f'{int(value)//60:02d}:{int(value)%60:02d}–{ending//60:02d}:{ending%60:02d}')
        else:
            labels.append(str(value))
    return ' · '.join(labels)


def grouped_statistics(frame, columns):
    keys = list(columns)
    group = frame.groupby(keys, observed=True, sort=True, dropna=False)
    table = group.agg(candles=('range_pct','size'), days=('date','nunique'), months=('month','nunique'),
        mean_range_pct=('range_pct','mean'), median_range_pct=('range_pct','median'),
        max_range_pct=('range_pct','max'), std_range_pct=('range_pct','std'),
        mean_body_pct=('body_pct','mean'), median_body_pct=('body_pct','median'),
        mean_return_pct=('return_pct','mean'), mean_abs_return_pct=('abs_return_pct','mean'),
        up_candles=('up_candles','sum'), down_candles=('down_candles','sum'), flat_candles=('flat_candles','sum'),
        mean_body_share_pct=('body_share_pct','mean'), mean_upper_wick_pct=('upper_wick_pct','mean'),
        mean_lower_wick_pct=('lower_wick_pct','mean'), mean_volume=('volume','mean'),
        **{name:(name,'sum') for name in COUNT_COLUMNS})
    quantiles = group.range_pct.quantile([.9,.95,.99]).unstack(-1).rename(columns={.9:'p90_range_pct',.95:'p95_range_pct',.99:'p99_range_pct'})
    return table.join(quantiles)


def rows_for(table, columns, config, *, minutes=15):
    table = table.reset_index()
    fields = list(columns) + list(METRICS)
    rows = []
    for values in table[fields].itertuples(index=False, name=None):
        group_values = values[:len(columns)]
        group = {name:int(value) if isinstance(value, (int,np.integer)) else value for name,value in zip(columns,group_values)}
        metrics = {name:_number(value) for name,value in zip(METRICS,values[len(columns):])}
        for key in ('candles','days','months','up_candles','down_candles','flat_candles',*COUNT_COLUMNS):
            metrics[key] = int(metrics[key])
        period = any(name in columns for name in ('date','week','month'))
        rows.append(dict(key='|'.join(map(str,group_values)), label=_label(columns,group_values,minutes), values=group,
            sufficient=metrics['candles'] >= config.minimum_candles
                       and metrics['days'] >= (1 if 'date' in columns else config.minimum_days)
                       and (period or metrics['months'] >= config.minimum_months), **metrics))
    return rows


def _add_coverage(rows, kind, frame, config, minutes=15):
    for row in rows:
        values = row['values']
        if kind == 'date':
            first = pd.Timestamp(values['date']); last = first + pd.DateOffset(days=1)
        elif kind == 'week':
            first = pd.Timestamp(values['week']); last = first + pd.DateOffset(days=7)
        else:
            first = pd.Timestamp(values['month'] + '-01')
            if kind == 'month_half' and values['half'] == 1:
                last = first + pd.DateOffset(days=15)
            elif kind == 'month_half':
                last = first + pd.offsets.MonthBegin(1); first += pd.DateOffset(days=15)
            else:
                last = first + pd.offsets.MonthBegin(1)
        beginning, ending = _boundary(first,config.timezone), _boundary(last,config.timezone)
        expected = int((ending-beginning).total_seconds() // (minutes*60))
        row.update(expected_candles=expected, coverage_pct=row['candles']/expected*100,
                   complete=row['candles']==expected,
                   start_utc=beginning.tz_convert('UTC').isoformat(),
                   end_exclusive_utc=ending.tz_convert('UTC').isoformat())
    return rows


def _history(frame):
    result = {}
    for key in HISTORY_DIMENSIONS:
        columns = DIMENSIONS[key][1]
        group = frame.groupby(['month',*columns], observed=True, sort=True)
        table = group.agg(candles=('range_pct','size'), days=('date','nunique'),
            mean_range_pct=('range_pct','mean'), mean_body_pct=('body_pct','mean'),
            mean_body_share_pct=('body_share_pct','mean'), up_candles=('up_candles','sum'),
            down_candles=('down_candles','sum'), **{name:(name,'sum') for name in COUNT_COLUMNS})
        rows = {}
        for values in table.reset_index()[['month',*columns,*HISTORY_METRICS]].itertuples(index=False,name=None):
            offset = 1+len(columns)
            rows.setdefault('|'.join(map(str,values[1:offset])),[]).append([values[0],*[_number(v) for v in values[offset:]]])
        result[key] = rows
    return dict(columns=['month',*HISTORY_METRICS], dimensions=result)


def _paired(halves):
    months = {}
    for row in halves:
        months.setdefault(row['values']['month'],{})[row['values']['half']] = row
    results = {}
    for rule, *_ in RULES:
        pairs = []
        for month, values in sorted(months.items()):
            if not all(h in values and values[h]['complete'] for h in (1,2)):
                continue
            a,b = values[1],values[2]
            first = a['events_'+rule]/a['candles']*100
            second = b['events_'+rule]/b['candles']*100
            pairs.append(dict(month=month, first_rate_pct=first, second_rate_pct=second,
                difference_pp=first-second, first_events=a['events_'+rule], second_events=b['events_'+rule],
                first_mean_range_pct=a['mean_range_pct'],second_mean_range_pct=b['mean_range_pct']))
        results[rule] = dict(months=len(pairs),first_higher=sum(r['difference_pp']>1e-12 for r in pairs),
            second_higher=sum(r['difference_pp'] < -1e-12 for r in pairs),
            ties=sum(abs(r['difference_pp'])<=1e-12 for r in pairs), observations=pairs)
    return results


def analyze_candles(frame, metadata, config=None):
    config = config or CandleStudyConfig()
    groups = {key:dict(title=title,columns=list(columns),rows=rows_for(grouped_statistics(frame,columns),columns,config))
              for key,(title,columns) in DIMENSIONS.items()}
    for key in ('month','month_half','week'):
        _add_coverage(groups[key]['rows'],key,frame,config)
    daily = rows_for(grouped_statistics(frame,('date',)),('date',),config)
    _add_coverage(daily,'date',frame,config)
    from candle_daily import enrich_daily
    daily_study = enrich_daily(frame,daily,groups['month']['rows'],config,COUNT_COLUMNS)
    from candle_hourly import analyze_hours
    hourly_study = analyze_hours(frame,daily,config)
    from candle_direction import build_direction_study
    direction_study = build_direction_study(hourly_study,daily,config)
    from candle_probability import build_probability_study
    probability_study = build_probability_study(frame,hourly_study,daily,config,direction_study['split_date'])
    from candle_trend import build_trend_study
    trend_study = build_trend_study(frame,hourly_study,config,direction_study['split_date'])
    overall_frame = frame.assign(all='all')
    overall = rows_for(grouped_statistics(overall_frame,('all',)),('all',),config)[0]
    origin = _boundary(frame.index[0].date(),config.timezone)
    hourly = frame.resample('60min',origin=origin,closed='left',label='left').agg(
        open=('open','first'),high=('high','max'),low=('low','min'),close=('close','last'),volume=('volume','sum'))
    counts = frame.open.resample('60min',origin=origin,closed='left',label='left').count()
    hourly = hourly.loc[counts.eq(4)].copy()
    if not metadata['volume_available']:
        hourly['volume'] = np.nan
    hourly_rows = []
    if len(hourly):
        if np.any(hourly.index.minute):
            raise ValueError('Local hour bins are not aligned with the clock')
        hourly = add_candle_fields(add_calendar(hourly))
        hourly_rows = rows_for(grouped_statistics(hourly,('hour',)),('hour',),config,minutes=60)
    rules = [dict(key=key,label=label,field=field,threshold=(float(frame.range_pct.quantile(.9)) if threshold is None else threshold),
                  unit='percent',body_share_min=60 if key=='directional' else None) for key,label,field,threshold in RULES]
    extreme_rows = []
    for stamp,row in frame.nlargest(100,'range_pct').iterrows():
        extreme_rows.append(dict(time=stamp.isoformat(),open=float(row.open),high=float(row.high),low=float(row.low),
            close=float(row.close),range_pct=float(row.range_pct),body_pct=float(row.body_pct),return_pct=float(row.return_pct),
            body_share_pct=_number(row.body_share_pct),volume=_number(row.volume)))
    bins = [0,.05,.1,.15,.2,.3,.5,.75,1,1.5,2,3,5,10,float('inf')]
    distribution = []
    for lower,upper in zip(bins,bins[1:]):
        subset = frame.loc[frame.range_pct.ge(lower)&frame.range_pct.lt(upper)]
        distribution.append(dict(lower=lower,upper=upper if math.isfinite(upper) else None,
            candles=len(subset),up=int(subset.up_candles.sum()),down=int(subset.down_candles.sum()),
            **{name:int(subset[name].sum()) for name in COUNT_COLUMNS}))
    raw_rows = [[stamp.isoformat(),float(row.open),float(row.high),float(row.low),float(row.close),
                 _number(row.volume),int(getattr(row,'early_close',False))]
                for stamp,row in zip(frame.index,frame.itertuples(index=False))]
    payload = dict(schema_version=11,kind='candle_calendar_study',calendar='gregorian',config=asdict(config),
        source=metadata,rules=rules,overall=overall,dimensions=groups,daily=daily,daily_study=daily_study,hourly_study=hourly_study,direction_study=direction_study,probability_study=probability_study,trend_study=trend_study,
        hourly_candles=dict(candles=len(hourly),incomplete_hours=int((counts.gt(0)&counts.ne(4)).sum()),
            percentile90_range_pct=float(hourly.range_pct.quantile(.9)) if len(hourly) else None, rows=hourly_rows),
        monthly_history=_history(frame),paired_halves=_paired(groups['month_half']['rows']),
        extremes=extreme_rows,distribution=distribution,
        period_summary=dict(open=float(frame.open.iloc[0]),close=float(frame.close.iloc[-1]),
            high=float(frame.high.max()),low=float(frame.low.min()),
            change_pct=float((frame.close.iloc[-1]/frame.open.iloc[0]-1)*100)),
        raw_candles=dict(columns=['time','open','high','low','close','volume','early_close'],rows=raw_rows))
    from candle_screen import build_screen_study
    payload['screen_study']=build_screen_study(payload)
    from candle_path import build_path_study
    payload['path_study']=build_path_study(payload)
    from candle_seasonality import build_seasonality_study
    payload['seasonality_study']=build_seasonality_study(payload)
    from candle_priorities import build_priorities_study
    payload['priorities_study']=build_priorities_study(payload)
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-file',type=Path,default=DEFAULT_DATA)
    parser.add_argument('--output-dir',type=Path,default=Path('outputs/market/candle_study'))
    parser.add_argument('--timezone',default='Asia/Tehran')
    start_group = parser.add_mutually_exclusive_group()
    start_group.add_argument('--start',help='Inclusive UTC timestamp; naive values use UTC')
    start_group.add_argument('--start-date',help='Inclusive local calendar date, YYYY-MM-DD')
    end_group = parser.add_mutually_exclusive_group()
    end_group.add_argument('--end',help='Exclusive UTC timestamp; naive values use UTC')
    end_group.add_argument('--end-date',help='Inclusive local calendar date, YYYY-MM-DD')
    parser.add_argument('--primary-rule',choices=[r[0] for r in RULES],default='range_050')
    parser.add_argument('--neutral-pct',type=float,default=.05)
    parser.add_argument('--body-share-min',type=float,default=60.)
    args = parser.parse_args(argv)
    try:
        config = CandleStudyConfig(timezone=args.timezone,primary_rule=args.primary_rule,
            direction_neutral_pct=args.neutral_pct,direction_body_min_share=args.body_share_min)
        lower,upper = date_bounds(args.start_date,args.end_date,config.timezone)
        frame,metadata = load_candles(args.data_file,config,
            start=lower if lower is not None else args.start,end=upper if upper is not None else args.end)
    except ValueError as error:
        parser.error(str(error))
    payload = analyze_candles(frame,metadata,config)
    from candle_report import publish_candle_report
    publish_candle_report(args.output_dir,payload)
    print(f"Candle study: {(args.output_dir/'candle_report.html').resolve()}")
    print(f"Candles: {len(frame):,} | Calendar: Gregorian | Timezone: {config.timezone}")
    return 0


if __name__=='__main__':
    raise SystemExit(main())
