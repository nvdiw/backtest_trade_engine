"""Priority selection, temporal isolation, year baselines and cross-runtime parity."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
import pandas as pd

from candle_priorities import PriorityContext,validate
from candle_trend import COLUMNS


def fixture():
    # Prevalidated aggregate observations: loader/completeness invariants have
    # separate source-CSV tests. These dates make year and split arithmetic real.
    periods={u:[] for u in ('day','hour','month')};raw=[];daily=[]
    def record(unit,key,start,end,close):
        change=close-100.;high=max(100.,close)+.1;low=min(100.,close)-.1
        values=dict(key=key,time=start.isoformat(),end_time=end.isoformat(),open=100.,high=high,low=low,close=close,
            candles=96 if unit=='day' else 4 if unit=='hour' else 96*start.days_in_month,expected_candles=96 if unit=='day' else 4 if unit=='hour' else 96*start.days_in_month,complete=True,
            return_pct=change,range_pct=high-low,body_pct=abs(change),body_share_pct=abs(change)/(high-low)*100,close_position_pct=(close-low)/(high-low)*100,native_up=int(change>0),native_down=int(change<0),native_neutral=int(change==0))
        return [values[c] for c in COLUMNS]
    for stamp in pd.date_range('2018-01-01','2026-01-01',inclusive='left',freq='D',tz='UTC'):
        weekday=(stamp.dayofweek-5)%7;change=2. if weekday==0 else -2. if weekday==3 else .5 if stamp.dayofyear%2 else -.5
        daily.append((stamp,100+change));periods['day'].append(record('day',stamp.date().isoformat(),stamp,stamp+pd.Timedelta(days=1),100+change))
        for hour,move in ((12,2.),(13,-2.)):
            start=stamp+pd.Timedelta(hours=hour);periods['hour'].append(record('hour',start.isoformat(),start,start+pd.Timedelta(hours=1),100+move))
            for quarter in range(4):
                at=start+pd.Timedelta(minutes=15*quarter);raw.append([at.isoformat(),100.,max(100.,100+move)+.1,min(100.,100+move)-.1,100+move,1.,0])
    for start in pd.date_range('2018-01-01','2026-01-01',inclusive='left',freq='MS',tz='UTC'):
        end=start+pd.offsets.MonthBegin(1);close=next(close for stamp,close in reversed(daily) if start<=stamp<end);periods['month'].append(record('month',start.strftime('%Y-%m'),start,end,close))
    return dict(config=dict(timezone='UTC',direction_neutral_pct=.05,direction_body_min_share=60),raw_candles=dict(columns=['time','open','high','low','close','volume','early_close'],rows=raw),
        trend_study=dict(units={u:dict(p90_range_pct=123.) for u in ('native','hour','day','month')},periods={u:dict(columns=list(COLUMNS),rows=rows) for u,rows in periods.items()}))


class CandlePriorityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.data=fixture();cls.context=PriorityContext(cls.data);cls.base=cls.context.build()

    def test_known_weekday_and_clock_edges_are_ranked_with_explicit_counts(self):
        study=self.base;self.assertEqual(study['scopes']['weekday']['best'],dict(up='0',down='3'));self.assertEqual(study['scopes']['hour']['best'],dict(up='12',down='13'))
        r=study['scopes']['weekday']['rows']['up'][0];self.assertTrue(r['eligible']);self.assertEqual(r['train']['rate_pct'],100);self.assertEqual(r['validation_status'],'aligned');self.assertGreater(r['train']['matched_lift_pp'],0)

    def test_newer_observations_cannot_change_training_rank_or_training_percentile(self):
        options=dict(shape='p90');before=PriorityContext(self.data).build(options);changed=copy.deepcopy(self.data);cut=before['split_date']
        for r in changed['raw_candles']['rows']:
            if r[0][:10]>=cut:r[4]=200-r[4];r[2]=150.;r[3]=50.1
        for table in changed['trend_study']['periods'].values():
            c={key:i for i,key in enumerate(table['columns'])}
            for r in table['rows']:
                if r[c['time']][:10]>=cut:r[c['close']]=200-r[c['close']];r[c['high']]=150.;r[c['low']]=50.1
        after=PriorityContext(changed).build(options)
        for scope in before['scopes']:
            a=before['scopes'][scope];b=after['scopes'][scope];self.assertEqual(a['best'],b['best']);self.assertEqual(a['p90_train_pct'],b['p90_train_pct'])
            for side in ('up','down'):
                self.assertEqual([(r['key'],r['train'],r['eligible']) for r in a['rows'][side]],[(r['key'],r['train'],r['eligible']) for r in b['rows'][side]])
        self.assertEqual(after['scopes']['hour']['rows']['up'][0]['validation_status'],'not_aligned')

    def test_same_year_comparator_removes_a_general_bullish_market_bias(self):
        data=copy.deepcopy(self.data);table=data['trend_study']['periods']['day'];c={key:i for i,key in enumerate(table['columns'])}
        for r in table['rows']:r[c['close']]=102.;r[c['high']]=102.1;r[c['low']]=99.9
        result=PriorityContext(data).build();self.assertIsNone(result['scopes']['weekday']['best']['up'])
        self.assertTrue(all(r['train']['matched_lift_pp']==0 for r in result['scopes']['weekday']['rows']['up']))

    def test_quality_exclusions_preserve_original_data_and_evidence(self):
        data=copy.deepcopy(self.data);table=data['trend_study']['periods']['day'];table['rows'][5][table['columns'].index('high')]=300.
        snapshot=json.dumps(data);context=PriorityContext(data);a=context.build();self.assertEqual(a['scopes']['weekday']['quality']['excluded_large'],1);self.assertEqual(snapshot,json.dumps(data))
        key=str((pd.Timestamp(table['rows'][5][1]).dayofweek-5)%7);proof=context.evidence({},'weekday',key);self.assertEqual(sum(r['exclusion']=='large_range' for r in proof),1)
        b=context.build(dict(exclude_large=False));self.assertEqual(b['scopes']['weekday']['quality']['included'],a['scopes']['weekday']['quality']['included']+1)

    def test_crossing_month_is_excluded_from_both_selection_and_validation(self):
        result=self.context.build(dict(month_basis='month'));scope=result['scopes']['month'];self.assertEqual(scope['quality']['boundary'],1)
        self.assertIsNone(scope['best']['up']);self.assertIsNone(scope['best']['down'])
        for row in scope['rows']['up']:self.assertGreaterEqual(row['full']['n'],row['train']['n']+row['validation']['n'])

    def test_invalid_settings_and_insufficient_newer_sample_are_explicit(self):
        for q in [dict(train_pct=True),dict(train_pct=100),dict(min_n=0),dict(min_stable_pct=float('nan')),dict(exclude_large=1),dict(move_threshold_pct=0)]:
            with self.assertRaises(ValueError):validate(q)
        result=self.context.build(dict(min_validation_n=100000));self.assertTrue(all(r['validation_status']=='insufficient' for r in result['scopes']['hour']['rows']['up']))

    def test_repeated_clock_evidence_is_ordered_by_actual_time(self):
        data=copy.deepcopy(self.data);table=data['trend_study']['periods']['hour'];c={key:i for i,key in enumerate(table['columns'])};template=table['rows'][0];rows=[]
        for offset in ('+03:30','+04:30'):
            r=list(template);r[c['key']]=r[c['time']]='2018-09-21T23:00:00'+offset;r[c['end_time']]='2018-09-22T00:00:00'+offset;rows.append(r)
        table['rows']=rows;proof=PriorityContext(data).evidence({},'hour','23')
        self.assertEqual([r['time'][-6:] for r in proof],['+04:30','+03:30'])

    def test_python_and_javascript_match_all_options_evidence_and_rank_order(self):
        queries=[{},dict(model='band',shape='range',train_pct=60),dict(shape='p90',month_basis='month',min_n=1,min_years=1,min_year_n=1,require_ci=False),dict(exclude_large=False,min_lift_pp=0,min_stable_pct=0,min_median_pct=.1)]
        with tempfile.TemporaryDirectory() as temp:
            request=Path(temp)/'request.json';output=Path(temp)/'result.json';request.write_text(json.dumps(dict(data=self.data,queries=queries)),encoding='utf-8')
            script="const fs=require('node:fs'),C=require(process.argv[1]),r=JSON.parse(fs.readFileSync(process.argv[2],'utf8')),c=new C.Context(r.data);fs.writeFileSync(process.argv[3],JSON.stringify({results:r.queries.map(q=>c.build(q)),evidence:c.evidence({},'hour','12')}));"
            p=subprocess.run(['node','-e',script,str(Path('candle_ui/priorities.js').resolve()),str(request),str(output)],capture_output=True,text=True);self.assertEqual(p.returncode,0,p.stderr);actual=json.loads(output.read_text(encoding='utf-8'))
        def compare(a,b,where='root'):
            if isinstance(b,dict):
                self.assertEqual(set(a),set(b),where)
                for key,v in b.items():compare(a[key],v,where+'.'+key)
            elif isinstance(b,list):
                self.assertEqual(len(a),len(b),where)
                for i,(x,y) in enumerate(zip(a,b)):compare(x,y,where+f'[{i}]')
            elif isinstance(b,(int,float)) and not isinstance(b,bool):self.assertTrue(np.isclose(a,b,rtol=1e-10,atol=1e-10),f'{where}: {a} != {b}')
            else:self.assertEqual(a,b,where)
        for i,q in enumerate(queries):compare(actual['results'][i],self.context.build(q))
        compare(actual['evidence'],self.context.evidence({},'hour','12'))


if __name__=='__main__':unittest.main()
