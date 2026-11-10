"""Offline publication for candle_study, using only the supplied candle facts."""
from contextlib import contextmanager
from pathlib import Path
import base64
import csv
import gzip
import hashlib
import html
import json
import re
import uuid


UI = Path(__file__).resolve().parent / 'candle_ui'


@contextmanager
def atomic_path(path):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary = path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        yield temporary
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path,data):
    with atomic_path(path) as temporary:
        temporary.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n',encoding='utf-8')


def write_csv(path,columns,rows):
    with atomic_path(path) as temporary:
        with temporary.open('w',encoding='utf-8-sig',newline='') as stream:
            writer = csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore')
            writer.writeheader()
            writer.writerows(rows)


def _flat(dimension,row):
    return dict(dimension=dimension,**row['values'],**{k:v for k,v in row.items() if k!='values'})


def candle_html(data):
    raw = json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
    encoded = base64.b64encode(gzip.compress(raw,compresslevel=6,mtime=0)).decode('ascii')
    font = Path(__file__).resolve().parent / 'chart_ui/fonts/Vazirmatn-VF.woff2'
    font_css = '@font-face{font-family:Vazirmatn;src:url(data:font/woff2;base64,'+base64.b64encode(font.read_bytes()).decode('ascii')+") format('woff2');font-weight:100 900;font-display:swap}\n"
    font_css += '/*\n'+(font.parent/'OFL.txt').read_text(encoding='utf-8').replace('*/','* /')+'\n*/\n'
    replacements = {'__GUIDE__':(UI/'guide.html').read_text(encoding='utf-8'),
        '__WORKSPACE__':(UI/'workspace.html').read_text(encoding='utf-8'),
        '__SEASONALITY__':(UI/'seasonality.html').read_text(encoding='utf-8'),
        '__PRIORITIES__':(UI/'priorities.html').read_text(encoding='utf-8'),
        '__BRAND_MARK__':'data:image/webp;base64,'+base64.b64encode((UI/'brand/magnal-mark.webp').read_bytes()).decode('ascii'),
        '__SCREEN__':(UI/'screen.html').read_text(encoding='utf-8').replace('__PATH__',(UI/'path.html').read_text(encoding='utf-8')),'__TREND__':(UI/'trend.html').read_text(encoding='utf-8'),'__PROBABILITY__':(UI/'probability.html').read_text(encoding='utf-8'),
        '__STYLE__':font_css+(UI/'style.css').read_text(encoding='utf-8')+'\n'+(UI/'magnal.css').read_text(encoding='utf-8'),
        '__DATA__':encoded,'__SCRIPT__':'\n'.join((UI/name).read_text(encoding='utf-8') for name in ('direction.js','probability.js','trend.js','path.js','screen.js','seasonality.js','priorities.js','workspace.js','priorities_view.js','seasonality_view.js','path_view.js','screen_view.js','trend_view.js','probability_view.js','direction_view.js','hour_view.js','view.js')),
        '__COMPUTE__':'\n'.join((UI/name).read_text(encoding='utf-8') for name in ('hourly.js','direction.js','probability.js','trend.js','path.js','screen.js','seasonality.js','priorities.js','compute.js')),
        '__SCREEN_COMPUTE__':'\n'.join((UI/name).read_text(encoding='utf-8') for name in ('probability.js','trend.js','path.js','screen.js','seasonality.js','priorities.js','screen_worker.js'))}
    return re.sub('|'.join(map(re.escape,replacements)),lambda match:replacements[match.group()],
                  (UI/'report.html').read_text(encoding='utf-8'))


def publish_candle_report(directory,data):
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    for name in ('manifest.json','index.html'):
        (directory/name).unlink(missing_ok=True)
    write_json(directory/'candle_analysis.json',data)
    groups = [_flat(key,row) for key,dimension in data['dimensions'].items() for row in dimension['rows']]
    fields = list(dict.fromkeys(key for row in groups for key in row))
    write_csv(directory/'candle_groups.csv',fields,groups)
    for name,key,rows in (('candle_month_halves.csv','month_half',data['dimensions']['month_half']['rows']),
                          ('candle_daily.csv','date',data['daily']),
                          ('candle_hourly_ohlc.csv','hour',data['hourly_candles']['rows'])):
        flat = [_flat(key,row) for row in rows]
        columns = list(dict.fromkeys(field for row in flat for field in row)) or ['dimension','key']
        write_csv(directory/name,columns,flat)
    profiles = data['monthly_history']
    write_csv(directory/'candle_monthly_history.csv',['dimension','group',*profiles['columns']],
        (dict(dimension=dimension,group=group,**dict(zip(profiles['columns'],values)))
         for dimension,groups in profiles['dimensions'].items() for group,rows in groups.items() for values in rows))
    extremes = data['extremes']
    write_csv(directory/'candle_extremes.csv',list(extremes[0]) if extremes else ['time'],extremes)
    daily_profiles = [dict(sample_mode=mode,**row) for mode,rows in data['daily_study']['profiles'].items() for row in rows]
    write_csv(directory/'candle_day_of_month.csv',list(daily_profiles[0]),daily_profiles)
    hours=data['hourly_study']
    hour_rows=[dict(zip(hours['records']['columns'],row)) for row in hours['records']['rows']]
    write_csv(directory/'candle_hourly.csv',hours['records']['columns'],hour_rows)
    hour_profiles=[dict(sample_mode=mode,dimension=dimension,**row)
        for dimension,source in [('hour',hours['profiles']),('weekday_hour',hours['weekday_profiles'])]
        for mode,rows in source.items() for row in rows]
    write_csv(directory/'candle_hour_profiles.csv',list(dict.fromkeys(key for row in hour_profiles for key in row)),hour_profiles)
    hour_months=[dict(sample_mode=mode,**row) for mode,rows in hours['monthly'].items() for row in rows]
    write_csv(directory/'candle_hour_monthly.csv',list(hour_months[0]),hour_months)
    def flatten(value,prefix='',result=None):
        result={} if result is None else result
        for key,item in value.items():
            name=prefix+'__'+key if prefix else key
            if isinstance(item,dict):flatten(item,name,result)
            elif not isinstance(item,list):result[name]=item
        return result
    directions=[dict(unit=unit,sample_mode=mode,neutral_pct=data['direction_study']['neutral_pct'],
        body_min_share=data['direction_study']['body_min_share'],wick_max_share=data['direction_study']['wick_max_share'],
        split_date=data['direction_study']['split_date'],**flatten(row)) for unit,study in data['direction_study']['units'].items()
        for mode,rows in study['profiles'].items() for row in rows]
    write_csv(directory/'candle_direction_profiles.csv',list(dict.fromkeys(key for row in directions for key in row)),directions)
    probability=data['probability_study'];prob_rows=[];year_rows=[]
    for unit,study in probability['units'].items():
        for mode,rows in study['profiles'].items():
            for row in rows:
                common=dict(unit=unit,sample_mode=mode,key=row['key'],calendar=probability['calendar'],timezone=probability['timezone'],
                    neutral_pct=probability['neutral_pct'],**row['values'])
                for model in ('raw','band'):
                    for target in ('up','down','neutral'):
                        m=row['models'][model];old=row['older'];new=row['newer']
                        prob_rows.append(dict(**common,model=model,target=target,n=row['n'],days=row['days'],years=row['years'],
                            events=m['counts'][target],not_events=row['n']-m['counts'][target],rate_pct=m['rates_pct'][target],
                            lower_95_pct=m['wilson95_pct'][target][0],upper_95_pct=m['wilson95_pct'][target][1],
                            expected_occurrences=row['expected_occurrences'],unrepresented_occurrences=row['unrepresented_occurrences'],
                            low_sample=row['low_sample'],single_year=row['single_year'],
                            older_n=old['n'],older_events=old['models'][model]['counts'][target],older_rate_pct=old['models'][model]['rates_pct'][target],
                            newer_n=new['n'],newer_events=new['models'][model]['counts'][target],newer_rate_pct=new['models'][model]['rates_pct'][target],
                            mean_return_pct=row['mean_return_pct'],median_return_pct=row['median_return_pct'],median_range_pct=row['median_range_pct']))
                for values in row['yearly']:year_rows.append(dict(**common,**dict(zip(probability['year_columns'],values))))
    write_csv(directory/'candle_probability_profiles.csv',list(dict.fromkeys(key for row in prob_rows for key in row)),prob_rows)
    write_csv(directory/'candle_probability_yearly.csv',list(dict.fromkeys(key for row in year_rows for key in row)) or ['unit','key','year','n'],year_rows)
    trend=data['trend_study'];trend_profiles=[];trend_years=[]
    for unit,definition in trend['units'].items():
        for mode,selected in definition['modes'].items():
            for axis,rows in selected['profiles'].items():
                for row in rows:
                    common=dict(unit=unit,sample_mode=mode,axis=axis,timezone=trend['timezone'],neutral_pct=trend['neutral_pct'],
                        body_min_share=trend['body_min_share'],close_edge_pct=trend['close_edge_pct'],range_min_pct=definition['range_min_pct'],
                        body_min_pct=definition['body_min_pct'],p90_range_pct=definition['p90_range_pct'])
                    exported=dict(**common,**flatten(row))
                    for model in ('raw','band'):
                        for side,bounds in row['models'][model]['wilson95_pct'].items():
                            exported[f'models__{model}__wilson95_pct__{side}__lower']=bounds[0]
                            exported[f'models__{model}__wilson95_pct__{side}__upper']=bounds[1]
                    trend_profiles.append(exported)
                    for values in row['yearly']:trend_years.append(dict(**common,key=row['key'],**row['values'],**dict(zip(trend['year_columns'],values))))
    period_rows=[dict(unit=unit,timezone=trend['timezone'],**dict(zip(table['columns'],values))) for unit,table in trend['periods'].items() for values in table['rows']]
    for name,rows,fallback in (('candle_trend_profiles.csv',trend_profiles,['unit','axis','key','n']),
                               ('candle_trend_yearly.csv',trend_years,['unit','axis','key','year','n']),
                               ('candle_trend_periods.csv',period_rows,['unit','key','time','open','high','low','close'])):
        write_csv(directory/name,list(dict.fromkeys(key for row in rows for key in row)) or fallback,rows)
    screened=[dict(axis=axis,timezone=data['config']['timezone'],sample_mode=result['query']['sample'],shape=result['query']['shape'],
        event=result['query']['event'],**flatten(row),sharp_lower95=row['sharp_wilson95_pct'][0],sharp_upper95=row['sharp_wilson95_pct'][1],
        up_lower95=row['up_wilson95_pct'][0],up_upper95=row['up_wilson95_pct'][1],down_lower95=row['down_wilson95_pct'][0],down_upper95=row['down_wilson95_pct'][1])
        for axis,result in data['screen_study']['views'].items() for row in result['rows']]
    write_csv(directory/'candle_screen_summary.csv',list(dict.fromkeys(key for row in screened for key in row)),screened)
    magnitudes=[dict(axis=axis,key=row['key'],direction=side,unit=result['query']['unit'],model=result['query']['model'],sample_mode=result['query']['sample'],neutral_pct=data['config']['direction_neutral_pct'],timezone=data['config']['timezone'],**row['values'],**stats)
        for axis,result in data['screen_study']['views'].items() for row in result['rows'] for side,stats in row['magnitude'].items()]
    paths=data['path_study'];path_common=dict(query=json.dumps(paths['default_query'],ensure_ascii=False),group=paths['default_group'],options=json.dumps(paths['default_options']),neutral_pct=data['config']['direction_neutral_pct'],timezone=data['config']['timezone'])
    forward=[]
    for row in paths['result']['forward']:
        exported=dict(**path_common,**flatten(row))
        for side,bounds in row['wilson95_pct'].items():exported['wilson95__'+side+'__lower']=bounds[0];exported['wilson95__'+side+'__upper']=bounds[1]
        forward.append(exported)
    for filename,rows,headers in (
        ('candle_magnitudes.csv',magnitudes,['axis','key','direction','n']),
        ('candle_path_forward.csv',forward,['horizon_minutes','n']),
        ('candle_path_evidence.csv',[dict(**path_common,kind='window',**r) for r in paths['result']['evidence']]+[dict(**path_common,kind='anchor_issue',**r) for r in paths['result']['anchor_issues']],['anchor_time','horizon_minutes','status']),
        ('candle_path_daily.csv',[dict(**path_common,**flatten(r)) for r in paths['result']['daily']['points']],['elapsed_minutes','n']),
        ('candle_path_days.csv',[dict(**path_common,**r) for r in paths['result']['daily']['days']],['date','status'])):
        write_csv(directory/filename,list(dict.fromkeys(key for row in rows for key in row)) or headers,rows)
    comparisons = [dict(rule=rule,**row) for rule,summary in data['paired_halves'].items() for row in summary['observations']]
    from candle_seasonality import flatten_record
    recurring=[dict(view=name,query=json.dumps(result['query'],ensure_ascii=False),timezone=data['config']['timezone'],threshold_operator='>',**flatten_record(row))
               for name,result in data['seasonality_study']['views'].items() for row in result['rows']]
    write_csv(directory/'candle_recurring_calendar.csv',list(dict.fromkeys(key for row in recurring for key in row)) or ['view','key','n'],recurring)
    priorities=data['priorities_study'];ranked=[dict(scope=scope,options=json.dumps(priorities['options'],ensure_ascii=False),split_date=priorities['split_date'],timezone=priorities['timezone'],**flatten_record(row))
        for scope,study in priorities['scopes'].items() for side,rows in study['rows'].items() for row in rows]
    write_csv(directory/'candle_time_priorities.csv',list(dict.fromkeys(key for row in ranked for key in row)) or ['scope','key','side','rank'],ranked)
    write_csv(directory/'candle_paired_months.csv',['rule','month','first_rate_pct','second_rate_pct',
        'difference_pp','first_events','second_events','first_mean_range_pct','second_mean_range_pct'],comparisons)
    with atomic_path(directory/'candle_report.html') as temporary:
        temporary.write_text(candle_html(data),encoding='utf-8')
    files = [directory/name for name in ('candle_report.html','candle_analysis.json','candle_groups.csv',
        'candle_month_halves.csv','candle_daily.csv','candle_hourly_ohlc.csv','candle_monthly_history.csv',
        'candle_extremes.csv','candle_paired_months.csv','candle_day_of_month.csv',
        'candle_hourly.csv','candle_hour_profiles.csv','candle_hour_monthly.csv','candle_direction_profiles.csv',
        'candle_probability_profiles.csv','candle_probability_yearly.csv','candle_trend_profiles.csv','candle_trend_yearly.csv','candle_trend_periods.csv','candle_screen_summary.csv',
        'candle_magnitudes.csv','candle_path_forward.csv','candle_path_evidence.csv','candle_path_daily.csv','candle_path_days.csv','candle_recurring_calendar.csv','candle_time_priorities.csv')]
    manifest = []
    for path in files:
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream,'sha256').hexdigest()
        manifest.append(dict(file=path.name,bytes=path.stat().st_size,sha256=digest))
    write_json(directory/'manifest.json',dict(kind=data['kind'],schema_version=data['schema_version'],
        source=data['source'],config=data['config'],artifacts=manifest))
    links = ''.join('<li><a href="'+html.escape(p.name)+'">'+html.escape(p.name)+'</a></li>' for p in files)
    with atomic_path(directory/'index.html') as temporary:
        temporary.write_text('<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><title>مطالعهٔ کندل‌ها</title>'
            '<style>body{font:16px system-ui;max-width:1000px;margin:40px auto;line-height:2}a{color:#087f83}</style>'
            '<h1>مطالعهٔ زمانی کندل‌های ۱۵ دقیقه‌ای</h1><p><a href="candle_report.html">باز کردن گزارش تعاملی</a></p><ul>'+links+'</ul></html>',encoding='utf-8')
