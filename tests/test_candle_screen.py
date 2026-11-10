"""Whole-Saturday denominators, cohort filtering, and Python/browser query parity."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
import pandas as pd

from candle_screen import ScreenContext
from candle_study import CandleStudyConfig,load_candles,analyze_candles
from tests.test_candle_study import write_candles


class CandleScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();root=Path(cls.temp.name);cls.root=root
        source=root/'candles.csv';raw=write_candles(source,'2024-01-01','2024-03-01')
        weekday=(raw['Open time'].dt.dayofweek-5)%7
        width=np.where(weekday.isin([0,1]),4.,np.where(weekday.eq(2),1.,.8))
        raw['High']=100+width/2;raw['Low']=100-width/2
        raw['Close']=np.where(weekday.eq(0),101.,np.where(weekday.eq(1),99.,np.where(weekday.eq(2),100.,100.1)))
        raw=raw.loc[~raw['Open time'].eq(pd.Timestamp('2024-01-06T00:00Z'))];raw.to_csv(source,index=False)
        config=CandleStudyConfig();frame,meta=load_candles(source,config);cls.data=analyze_candles(frame,meta,config);cls.context=ScreenContext(cls.data)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_all_saturdays_are_scanned_and_partial_day_is_counted_separately(self):
        result=self.context.query(dict(weekdays=[0]));row=result['rows'][0]
        self.assertEqual((result['cohort_n'],result['n'],result['excluded_n']),(8,7,1))
        self.assertEqual((row['observed_n'],row['n'],row['excluded_n']),(8,7,1))
        self.assertEqual((row['sharp_pct'],row['up_pct'],row['down_pct']),(100.,100.,0.))
        observed=self.context.query(dict(weekdays=[0],sample='observed'));self.assertEqual(observed['n'],8)

    def test_month_and_day_filters_change_the_cohort_before_grouping(self):
        result=self.context.query(dict(months=[1],weekdays=[0,1],day_min=1,day_max=15))
        self.assertEqual((result['cohort_n'],result['n']),(4,3))
        self.assertEqual({r['key']:r['n'] for r in result['rows']},{'0':1,'1':2})
        self.assertEqual(self.context.query(dict(year='2023'))['rows'],[])
        self.assertEqual(self.context.query(dict(months=[]))['n'],0)

    def test_daily_sharpness_and_any_native_sharpness_are_different_events(self):
        daily=self.context.query(dict(weekdays=[2]));inside=self.context.query(dict(weekdays=[2],event='native_any'))
        self.assertEqual(daily['rows'][0]['sharp_pct'],0)
        self.assertEqual(inside['rows'][0]['sharp_pct'],100)
        self.assertEqual(inside['rows'][0]['neutral_pct'],100)
        self.assertEqual(inside['rows'][0]['sharp_neutral_pct'],100)

    def test_hour_quarter_and_multiple_months_filter_native_occurrences(self):
        result=self.context.query(dict(unit='native',axis='slot',months=[1],weekdays=[0],hour_min=17,hour_max=17,quarter=0))
        self.assertEqual((result['n'],len(result['rows'])),(4,1));self.assertEqual(result['rows'][0]['key'],'1020')

    def test_invalid_filters_are_rejected(self):
        for query in (dict(day_min=25,day_max=2),dict(hour_min=19,hour_max=2),dict(weekdays=[7]),dict(months=[0]),dict(unit='day',axis='slot'),dict(quarter=False)):
            with self.subTest(query=query),self.assertRaises(ValueError):self.context.query(query)
        no_reference={'trend_study':{'units':{'week':{'p90_range_pct':None}}}}
        with self.assertRaises(ValueError):ScreenContext(no_reference).query(dict(unit='week',axis='week_of_year',shape='p90'))

    def test_filtered_queries_match_offline_javascript(self):
        request=self.root/'query_request.json';output=self.root/'query_result.json'
        queries=[{},dict(weekdays=[0]),dict(months=[1],weekdays=[0,1],day_min=1,day_max=15),dict(year='2023'),dict(months=[]),
            dict(axis='month_weekday',months=[1,2]),dict(axis='dated_month_weekday'),dict(axis='date'),dict(axis='all'),
            dict(model='band',shape='impulse'),dict(event='native_any',weekdays=[2]),dict(event='native_any',shape='p90'),
            dict(unit='native',axis='slot',hour_min=17,hour_max=17,quarter=0),dict(unit='hour',axis='weekday_hour',event='native_any'),
            dict(unit='week',axis='week_of_year',sample='observed'),dict(unit='month',axis='month_of_year',event='native_any')]
        request.write_text(json.dumps(dict(data=self.data,queries=queries)),encoding='utf-8')
        script="const fs=require('node:fs'),S=require(process.argv[1]);const r=JSON.parse(fs.readFileSync(process.argv[2],'utf8')),c=new S.Context(r.data);fs.writeFileSync(process.argv[3],JSON.stringify(r.queries.map(q=>c.query(q))));"
        process=subprocess.run(['node','-e',script,str(Path('candle_ui/screen.js').resolve()),str(request),str(output)],capture_output=True,text=True)
        self.assertEqual(process.returncode,0,process.stderr)
        actual=json.loads(output.read_text(encoding='utf-8'))
        def compare(a,b,where='root'):
            if isinstance(b,dict):
                self.assertEqual(set(a),set(b),where)
                for key,value in b.items():compare(a[key],value,where+'.'+key)
            elif isinstance(b,list):
                self.assertEqual(len(a),len(b),where)
                for i,(x,y) in enumerate(zip(a,b)):compare(x,y,where+f'[{i}]')
            elif isinstance(b,(float,int)) and not isinstance(b,bool):self.assertAlmostEqual(a,b,places=9,msg=where)
            else:self.assertEqual(a,b,where)
        for i,query in enumerate(queries):compare(actual[i],self.context.query(query))


if __name__=='__main__':unittest.main()
