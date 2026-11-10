"""Calendar averages use complete-period votes and exact, strict threshold counts."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
import pandas as pd

from candle_seasonality import SeasonalityContext,AXES,validate,flatten_record
from candle_study import CandleStudyConfig,load_candles,analyze_candles
from tests.test_candle_study import write_candles


class CandleSeasonalityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name);source=cls.root/'source.csv'
        raw=write_candles(source,'2024-01-01','2024-02-05');at17=raw['Open time'].dt.hour.eq(17);saturday=raw['Open time'].dt.dayofweek.eq(5)
        raw.loc[at17,'High']=104.;raw.loc[at17,'Low']=97.;raw.loc[at17,'Close']=np.where(saturday.loc[at17],98.,102.)
        raw=raw.loc[~raw['Open time'].eq(pd.Timestamp('2024-01-06T17:15Z'))];raw.to_csv(source,index=False)
        config=CandleStudyConfig();frame,meta=load_candles(source,config);cls.data=analyze_candles(frame,meta,config);cls.context=SeasonalityContext(cls.data)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_all_saturdays_have_one_daily_vote_and_disclose_exclusions(self):
        r=self.context.query()['rows'];sat=next(r for r in r if r['key']=='0')
        self.assertEqual((sat['observed_n'],sat['n'],sat['excluded_n']),(5,4,1))
        self.assertEqual(sat['counts']['up'],4);self.assertEqual(sat['rates_pct']['sharp'],100.)

    def test_hour_is_one_ohlc_per_day_and_strict_two_percent_boundary_is_not_exceeded(self):
        result=self.context.query(dict(unit='hour',axis='hour',hour_min=17,hour_max=17));r=result['rows'][0]
        self.assertEqual((r['observed_n'],r['n'],r['excluded_n']),(35,34,1))
        self.assertEqual((r['counts']['up'],r['counts']['down']),(30,4));self.assertAlmostEqual(r['mean_range_pct'],7.)
        two=next(t for t in r['thresholds'] if t['threshold_pct']==2)
        self.assertEqual((two['counts']['over'],two['counts']['net_up'],two['counts']['net_down']),(34,0,0))
        body=self.context.query(dict(unit='hour',axis='hour',hour_min=17,hour_max=17,measure='body'))['rows'][0]
        self.assertEqual(next(t for t in body['thresholds'] if t['threshold_pct']==2)['counts']['over'],0)
        native=self.context.query(dict(unit='native',axis='hour',hour_min=17,hour_max=17))
        self.assertEqual(native['n'],139)

    def test_month_day_calendar_keeps_months_separate_and_weights_observations(self):
        r=self.context.query(dict(axis='month_day',months=[1,2],day_min=1,day_max=2))
        self.assertEqual({row['key']:row['n'] for row in r['rows']},{'1|1':1,'1|2':1,'2|1':1,'2|2':1})
        self.assertEqual(self.context.query(dict(months=[]))['rows'],[])
        self.assertEqual(self.context.query(dict(year='2025'))['n'],0)
        weeks=self.context.query(dict(axis='week_of_year',months=[1],day_max=12))
        self.assertEqual({r['key']:r['n'] for r in weeks['rows']},{'1':6,'52':5})

    def test_no_complete_periods_have_missing_rates_not_zero_and_thresholds_are_monotonic(self):
        months=self.context.query(dict(unit='month',axis='month_of_year'))['rows']
        self.assertTrue(all(r['n']==0 and r['rates_pct']['sharp'] is None and r['mean_range_pct'] is None for r in months))
        for row in self.context.query(dict(unit='hour',axis='weekday_hour'))['rows']:
            counts=[t['counts']['over'] for t in row['thresholds']];self.assertEqual(counts,sorted(counts,reverse=True))
            for t in row['thresholds']:self.assertLessEqual(t['counts']['over_up']+t['counts']['over_down'],t['counts']['over'])

    def test_evidence_and_csv_flatten_keep_every_threshold_and_excluded_observation(self):
        result=self.context.query(dict(unit='hour',axis='hour',hour_min=17,hour_max=17),'17')
        self.assertEqual(len(result['evidence']),35);self.assertEqual(sum(r['included'] for r in result['evidence']),34)
        flat=flatten_record(result['rows'][0]);self.assertIn('thresholds__0__counts__over',flat);self.assertIn('wilson95_pct__sharp__0',flat)
        for value in ([],[0],[True],[float('inf')],[1]*13):
            with self.assertRaises(ValueError):validate(dict(thresholds=value))
        self.assertEqual(validate(dict(thresholds=[2,1,2]))['thresholds'],[1.,2.])

    def test_all_calendar_axes_match_javascript_with_filters_models_and_measures(self):
        queries=[]
        for unit,axes in AXES.items():
            for i,axis in enumerate(axes):
                q=dict(unit=unit,axis=axis,thresholds=[1,2,5],model='band' if i%2 else 'raw',measure='body' if i%3 else 'range',sample='observed' if i%2 else 'complete',event='native_any' if i%3==1 else 'period',shape='impulse' if i%3==2 else 'range')
                if unit=='native':q.update(hour_min=17,hour_max=18)
                queries.append(q)
        queries.extend([dict(months=[]),dict(weekdays=[]),dict(unit='hour',axis='month_hour',months=[1],weekdays=[0],day_max=15),dict(unit='native',axis='day_slot',quarter=15,hour_min=17,hour_max=17)])
        request=self.root/'request.json';output=self.root/'result.json';request.write_text(json.dumps(dict(data=self.data,queries=queries)),encoding='utf-8')
        script="const fs=require('node:fs'),C=require(process.argv[1]),r=JSON.parse(fs.readFileSync(process.argv[2],'utf8')),c=new C.Context(r.data);fs.writeFileSync(process.argv[3],JSON.stringify(r.queries.map(q=>c.query(q))));"
        process=subprocess.run(['node','-e',script,str(Path('candle_ui/seasonality.js').resolve()),str(request),str(output)],capture_output=True,text=True);self.assertEqual(process.returncode,0,process.stderr)
        actual=json.loads(output.read_text(encoding='utf-8'))
        def compare(a,b,where='root'):
            if isinstance(b,dict):
                self.assertEqual(set(a),set(b),where)
                for key,v in b.items():compare(a[key],v,where+'.'+key)
            elif isinstance(b,list):
                self.assertEqual(len(a),len(b),where)
                for i,(x,y) in enumerate(zip(a,b)):compare(x,y,where+f'[{i}]')
            elif isinstance(b,(float,int)) and not isinstance(b,bool):self.assertTrue(np.isclose(a,b,rtol=1e-10,atol=1e-10),f'{where}: {a} != {b}')
            else:self.assertEqual(a,b,where)
        for i,q in enumerate(queries):compare(actual[i],self.context.query(q))


if __name__=='__main__':unittest.main()
