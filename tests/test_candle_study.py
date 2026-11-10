"""Pure-candle numerical and standalone-publication contracts."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

from candle_study import CandleStudyConfig, load_candles, analyze_candles, date_bounds
from candle_report import candle_html, publish_candle_report


def write_candles(path,start='2025-01-01',end='2025-03-01',*,missing=None,flat=False):
    times=pd.date_range(start,end,freq='15min',inclusive='left',tz='UTC')
    width=np.where(times.day<=15,2.,.2)
    if flat:width=np.zeros(len(times))
    frame=pd.DataFrame({'Open time':times,'Close time':times+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1),
        'Open':100.,'High':100.+width/2,'Low':100.-width/2,'Close':100.+width/4,'Volume':10.})
    if missing is not None:frame=frame.drop(missing)
    frame.to_csv(path,index=False)
    return frame


class CandleStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.path=Path(cls.temp.name)/'candles.csv'
        write_candles(cls.path)
        cls.config=CandleStudyConfig()
        cls.frame,cls.metadata=load_candles(cls.path,cls.config)
        cls.data=analyze_candles(cls.frame,cls.metadata,cls.config)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_month_halves_never_overlap_and_keep_day_31(self):
        first,second=self.data['dimensions']['half']['rows']
        self.assertEqual((first['days'],second['days']),(30,29))
        self.assertEqual((first['candles'],second['candles']),(2880,2784))
        self.assertEqual(first['events_range_050'],2880)
        self.assertEqual(second['events_range_050'],0)
        self.assertAlmostEqual(first['mean_range_pct'],2.)
        day31=next(row for row in self.data['dimensions']['day']['rows'] if row['values']['day']==31)
        self.assertEqual(day31['candles'],96)
        self.assertEqual(day31['events_range_050'],0)
        pair=self.data['paired_halves']['range_050']
        self.assertEqual((pair['months'],pair['first_higher'],pair['second_higher']),(2,2,0))

    def test_weekday_hour_and_exact_quarter_hour_are_distinct(self):
        self.assertEqual([r['label'] for r in self.data['dimensions']['weekday']['rows']],
            ['شنبه','یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنجشنبه','جمعه'])
        hour=next(r for r in self.data['dimensions']['hour']['rows'] if r['values']['hour']==12)
        slot=next(r for r in self.data['dimensions']['slot']['rows'] if r['values']['slot']==720)
        self.assertEqual(hour['candles'],59*4)
        self.assertEqual(slot['candles'],59)
        self.assertEqual(slot['label'],'12:00–12:15')
        self.assertEqual(len(self.data['dimensions']['slot']['rows']),96)

    def test_every_dimension_and_monthly_history_partitions_the_input(self):
        for key,dimension in self.data['dimensions'].items():
            with self.subTest(dimension=key):
                self.assertEqual(sum(row['candles'] for row in dimension['rows']),5664)
                self.assertEqual(sum(row['events_range_050'] for row in dimension['rows']),2880)
        profile=self.data['monthly_history'];columns=profile['columns']
        for key,groups in profile['dimensions'].items():
            rows=[dict(zip(columns,values)) for values_list in groups.values() for values in values_list]
            with self.subTest(history=key):
                self.assertEqual(sum(r['candles'] for r in rows),5664)
                self.assertEqual(sum(r['events_range_050'] for r in rows),2880)
        noon=profile['dimensions']['slot']['720']
        self.assertEqual([row[0] for row in noon],['2025-01','2025-02'])
        self.assertEqual([row[columns.index('candles')] for row in noon],[31.,28.])

    def test_missing_candle_changes_denominator_and_complete_month_status(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'gap.csv';write_candles(path,missing=3)
            frame,meta=load_candles(path,self.config)
            data=analyze_candles(frame,meta,self.config)
            self.assertEqual(meta['missing_candles'],1)
            self.assertEqual(data['overall']['candles'],5663)
            self.assertFalse(data['dimensions']['month_half']['rows'][0]['complete'])
            self.assertEqual(data['paired_halves']['range_050']['months'],1)
            self.assertEqual(data['hourly_candles']['incomplete_hours'],1)

    def test_real_hour_ohlc_requires_all_four_quarters(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'hours.csv';raw=write_candles(path,'2025-01-01 00:15','2025-01-01 02:45')
            raw['High']=101.+np.arange(len(raw));raw['Low']=99.-np.arange(len(raw));raw.to_csv(path,index=False)
            frame,meta=load_candles(path,self.config);data=analyze_candles(frame,meta,self.config)
            self.assertEqual(data['hourly_candles']['candles'],1)
            self.assertEqual(data['hourly_candles']['incomplete_hours'],2)
            row=data['hourly_candles']['rows'][0]
            self.assertEqual(row['values']['hour'],1)
            expected=(raw.High.iloc[3:7].max()-raw.Low.iloc[3:7].min())/raw.Open.iloc[3]*100
            self.assertAlmostEqual(row['mean_range_pct'],expected)

    def test_percentile_ties_and_flat_candles_are_reported_honestly(self):
        self.assertEqual(self.data['overall']['events_range_p90'],2880)
        self.assertGreater(2880/5664,.1)
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'flat.csv';write_candles(path,'2025-01-01','2025-01-02',flat=True)
            frame,meta=load_candles(path,self.config);data=analyze_candles(frame,meta,self.config)
            self.assertEqual(data['overall']['events_range_p90'],0)
            self.assertIsNone(data['overall']['mean_body_share_pct'])
            self.assertEqual(data['overall']['flat_candles'],96)

    def test_timezone_and_historical_dst_use_the_actual_calendar_day(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'dst.csv';write_candles(path,'2018-03-21 20:30','2018-03-22 19:30')
            config=CandleStudyConfig(timezone='Asia/Tehran')
            frame,meta=load_candles(path,config);data=analyze_candles(frame,meta,config)
            day=data['daily'][0]
            self.assertEqual(day['key'],'2018-03-22')
            self.assertEqual(day['candles'],92)
            self.assertEqual(day['expected_candles'],92)
            self.assertTrue(day['complete'])

    def test_exact_bounds_exclude_other_candles(self):
        frame,meta=load_candles(self.path,self.config,start='2025-01-15 23:30',end='2025-01-16 00:30')
        self.assertEqual(len(frame),4)
        self.assertEqual(frame.half.tolist(),[1,1,2,2])
        self.assertEqual(meta['candles'],4)

    def test_inclusive_calendar_dates_and_input_validation(self):
        lower,upper=date_bounds('2025-01-15','2025-01-15','UTC')
        frame,meta=load_candles(self.path,self.config,start=lower,end=upper)
        self.assertEqual(len(frame),96)
        self.assertEqual(frame.half.unique().tolist(),[1])
        lower,upper=date_bounds('2018-03-22','2018-03-22','Asia/Tehran')
        self.assertEqual((upper-lower).total_seconds()/3600,23)
        for start,end in [('2025-02-02','2025-02-01'),('2025-02-30','2025-03-01'),('20250101','2025-01-02')]:
            with self.subTest(start=start),self.assertRaises(ValueError):date_bounds(start,end,'UTC')

    @unittest.skipUnless(shutil.which('node'),'Node is needed for the offline/Python parity contract')
    def test_offline_range_calculations_match_python_for_all_report_sections(self):
        compute=Path(__file__).resolve().parents[1]/'candle_ui/compute.js'
        driver="const fs=require('node:fs'); const {analyzeRange}=require(process.argv[1]); const input=JSON.parse(fs.readFileSync(process.argv[2],'utf8')); fs.writeFileSync(process.argv[3],JSON.stringify(analyzeRange(input.base,input.start,input.end,input.settings)));"
        def compare(actual,expected,location='root'):
            if isinstance(expected,dict):
                for key,value in expected.items():
                    self.assertIn(key,actual,location)
                    compare(actual[key],value,location+'.'+key)
            elif isinstance(expected,list):
                self.assertEqual(len(actual),len(expected),location)
                for i,(a,b) in enumerate(zip(actual,expected)):compare(a,b,location+f'[{i}]')
            elif isinstance(expected,(float,int)) and not isinstance(expected,bool):
                self.assertTrue(np.isclose(actual,expected,rtol=1e-10,atol=1e-10),f'{location}: {actual} != {expected}')
            else:self.assertEqual(actual,expected,location)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            cases=[('halves','2025-01-15','2025-01-16','UTC',None),
                ('p90_changes','2025-01-16','2025-01-31','UTC',None),
                ('single_day','2025-02-20','2025-02-20','UTC',None),
                ('several_months','2025-01-10','2025-02-20','UTC',None),
                ('dst','2018-03-22','2018-03-22','Asia/Tehran',('2018-03-20','2018-03-24',False)),
                ('dst_repeat','2018-09-21','2018-09-21','Asia/Tehran',('2018-09-20','2018-09-23',False)),
                ('tehran_clock','2025-01-15','2025-01-16','Asia/Tehran',None),
                ('custom_direction','2025-01-15','2025-01-16','UTC',None),
                ('flat','2025-01-01','2025-01-01','UTC',('2025-01-01','2025-01-02',True)),
                ('extreme','2025-01-01','2025-01-01','UTC',('2025-01-01','2025-01-03',False)),
                ('one_candle','2025-01-01','2025-01-01','UTC',('2025-01-01 00:15','2025-01-01 00:30',False))]
            for name,start,end,timezone,fixture in cases:
                with self.subTest(case=name):
                    path=self.path;config=CandleStudyConfig(timezone=timezone,
                        **(dict(direction_neutral_pct=.6,direction_body_min_share=70) if name=='custom_direction' else {}))
                    if fixture:
                        path=root/(name+'.csv');write_candles(path,fixture[0],fixture[1],flat=fixture[2])
                    if name=='extreme':
                        raw=pd.read_csv(path);raw.loc[0,'High']=5000;raw.to_csv(path,index=False)
                    frame,meta=load_candles(path,config);base=analyze_candles(frame,meta,config)
                    if name=='custom_direction':
                        base_config=CandleStudyConfig(timezone=timezone)
                        original_frame,original_meta=load_candles(path,base_config)
                        base=analyze_candles(original_frame,original_meta,base_config)
                    # Exercise gaps, zero-range, missing volume and unusual close times too.
                    if name=='several_months':
                        path=root/'gap.csv';raw=pd.read_csv(self.path).drop([3,1000,2000]);raw=raw.drop(columns='Volume')
                        raw.loc[1001,'Close time']=(pd.Timestamp(raw.loc[1001,'Open time'])+pd.Timedelta(minutes=10)).isoformat()
                        raw.to_csv(path,index=False);frame,meta=load_candles(path,config);base=analyze_candles(frame,meta,config)
                    lower,upper=date_bounds(start,end,timezone)
                    selected,selected_meta=load_candles(path,config,start=lower,end=upper)
                    expected=analyze_candles(selected,selected_meta,config)
                    request=root/'request.json';result=root/'result.json'
                    request.write_text(json.dumps(dict(base=base,start=start,end=end,
                        settings=dict(direction_neutral_pct=.6,direction_body_min_share=70) if name=='custom_direction' else {})),encoding='utf-8')
                    process=subprocess.run(['node','-e',driver,str(compute),str(request),str(result)],capture_output=True,text=True)
                    self.assertEqual(process.returncode,0,process.stderr)
                    actual=json.loads(result.read_text(encoding='utf-8'))
                    for section in ('overall','rules','dimensions','daily','daily_study','hourly_study','direction_study','probability_study','trend_study','screen_study','path_study','seasonality_study','priorities_study','hourly_candles','monthly_history',
                                    'paired_halves','extremes','distribution','period_summary','raw_candles'):
                        compare(actual[section],expected[section],section)
                    for key in ('candles','missing_candles','early_close_timestamps'):compare(actual['source'][key],expected['source'][key],key)
                    for key in ('requested_start_utc','requested_end_exclusive_utc','start_utc','end_exclusive_utc','start_local','end_exclusive_local'):
                        self.assertEqual(pd.Timestamp(actual['source'][key]),pd.Timestamp(expected['source'][key]),key)
                    if name=='p90_changes':self.assertNotEqual(base['rules'][5]['threshold'],actual['rules'][5]['threshold'])

    def test_cli_inclusive_dates_are_applied_to_the_generated_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            result=subprocess.run([sys.executable,'candle_study.py','--data-file',str(self.path),
                '--start-date','2025-01-15','--end-date','2025-01-16','--output-dir',str(root)],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            data=json.loads((root/'candle_analysis.json').read_text(encoding='utf-8'))
            self.assertEqual(data['overall']['candles'],192)
            self.assertEqual(data['daily'][-1]['key'],'2025-01-16')

    def test_invalid_prices_duplicates_and_wrong_spacing_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'bad.csv'
            for case in ('price','duplicate','spacing'):
                raw=write_candles(path,'2025-01-01','2025-01-02')
                if case=='price':raw.loc[0,'High']=90.
                elif case=='duplicate':raw.loc[1,'Open time']=raw.loc[0,'Open time']
                else:raw['Open time']=pd.date_range('2025-01-01',periods=len(raw),freq='1min',tz='UTC')
                raw.to_csv(path,index=False)
                with self.subTest(case=case),self.assertRaises(ValueError):load_candles(path,self.config)

    def test_optional_volume_is_unavailable_and_csv_is_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'no_volume.csv';raw=write_candles(path,'2025-01-01','2025-01-02')
            raw.drop(columns='Volume').to_csv(path,index=False)
            before=path.read_bytes();frame,meta=load_candles(path,self.config)
            data=analyze_candles(frame,meta,self.config)
            self.assertIsNone(data['overall']['mean_volume'])
            self.assertEqual(meta['sha256'],hashlib.sha256(before).hexdigest())
            self.assertEqual(path.read_bytes(),before)

    def test_report_embeds_exact_data_and_publishes_only_candle_artifacts(self):
        data=json.loads(json.dumps(self.data));data['source']['path']='</script><script>alert(1)</script>'
        text=candle_html(data)
        encoded=re.search(r'<script id="candle-data"[^>]*>(.*?)</script>',text,re.S).group(1)
        self.assertEqual(json.loads(gzip.decompress(base64.b64decode(encoded))),data)
        self.assertNotIn('</script><script>alert(1)',text)
        self.assertNotRegex(text,r'(?:src|href)="https?://')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);publish_candle_report(root,self.data)
            manifest=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
            self.assertTrue((root/'candle_report.html').is_file())
            self.assertEqual(len(manifest['artifacts']),27)
            for artifact in manifest['artifacts']:
                self.assertEqual(hashlib.sha256((root/artifact['file']).read_bytes()).hexdigest(),artifact['sha256'])

    def test_independent_process_never_imports_execution_or_indicator_modules(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'input.csv';write_candles(path,'2025-01-01','2025-01-03')
            code="import sys; import candle_study; candle_study.main(['--data-file',sys.argv[1],'--output-dir',sys.argv[2]]); assert {'trade_engine','backtest_runner','strategy_adapter','indicators','temporal_analysis','temporal_research'}.isdisjoint(sys.modules)"
            result=subprocess.run([sys.executable,'-c',code,str(path),str(root/'report')],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            data=json.loads((root/'report/candle_analysis.json').read_text(encoding='utf-8'))
            self.assertEqual(data['kind'],'candle_calendar_study')
            self.assertNotIn('trades',data)
            self.assertNotIn('relative_range',data['overall'])


if __name__=='__main__':unittest.main()
