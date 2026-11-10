"""Exact horizon endpoints, censoring, conditional sizes and actual elapsed days."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
import pandas as pd

from candle_path import PathContext,describe_groups,options


def fixture(start='2025-01-01',end='2025-01-01 03:00',zone='UTC',missing=(),early=()):
    first=pd.Timestamp(start).tz_localize(zone,nonexistent='shift_forward',ambiguous=True)
    stop=pd.Timestamp(end).tz_localize(zone,nonexistent='shift_forward',ambiguous=True)
    times=pd.date_range(first,stop,freq='15min',inclusive='left');rows=[]
    for i,t in enumerate(times):
        if i in missing:continue
        close=100+i/10;rows.append([t.isoformat(),100.,max(100.,close)+1,99.,close,1.,int(i in early)])
    grouped={}
    for row in rows:grouped.setdefault(row[0][:10],[]).append(row)
    columns=['key','time','end_time','open','high','low','close','candles','expected_candles','complete'];days=[]
    for key,values in grouped.items():
        begin=pd.Timestamp(key).tz_localize(zone,nonexistent='shift_forward',ambiguous=True)
        end=(pd.Timestamp(key)+pd.Timedelta(days=1)).tz_localize(zone,nonexistent='shift_forward',ambiguous=True)
        expected=int((end-begin).total_seconds()/900)
        days.append([key,begin.isoformat(),end.isoformat(),values[0][1],max(r[2] for r in values),min(r[3] for r in values),values[-1][4],len(values),expected,len(values)==expected])
    return dict(config=dict(timezone=zone,direction_neutral_pct=.05),raw_candles=dict(rows=rows),trend_study=dict(periods=dict(day=dict(columns=columns,rows=days))))


def native_member(data,index=0):
    r=data['raw_candles']['rows'][index]
    return dict(key=r[0],time=r[0],end_time=None,open=r[1],high=r[2],low=r[3],close=r[4],complete=True,included=True)


def day_members(data):
    t=data['trend_study']['periods']['day'];return [dict(zip(t['columns'],r),included=True) for r in t['rows']]


class CandlePathTests(unittest.TestCase):
    def test_conditional_sizes_keep_sign_and_empty_direction_is_not_zero(self):
        groups=describe_groups([.5,1.5,-1,-5,0],['up','up','down','down','neutral'])
        self.assertEqual(groups['up']['n'],2);self.assertEqual(groups['up']['mean_return_pct'],1)
        self.assertAlmostEqual(groups['up']['p10_return_pct'],.6)
        self.assertEqual(groups['down']['mean_return_pct'],-3);self.assertEqual(groups['down']['mean_abs_return_pct'],3)
        self.assertIsNone(describe_groups([1],['up'])['down']['median_return_pct'])

    def test_forward_uses_close_at_exact_horizon_not_next_open_or_next_bar(self):
        data=fixture();result=PathContext(data).analyze([native_member(data)],'native')
        values=[r['magnitude']['all']['mean_return_pct'] for r in result['forward']]
        np.testing.assert_allclose(values,[0,.1,.3,.7],atol=1e-12)
        self.assertTrue(all(r['n']==1 for r in result['forward']))

    def test_missing_windows_and_global_end_are_not_shifted_or_counted_as_failures(self):
        data=fixture(end='2025-01-01 01:15',missing=(2,));result=PathContext(data).analyze([native_member(data)],'native')
        self.assertEqual([r['n'] for r in result['forward']],[1,1,0,0])
        self.assertEqual(result['forward'][2]['status_counts']['missing_candles'],1)
        self.assertEqual(result['forward'][3]['status_counts']['after_end'],1)
        self.assertIsNone(result['forward'][2]['rates_pct']['up'])

    def test_after_close_reference_uses_known_close_and_retains_end_censoring(self):
        data=fixture();member=native_member(data,1);result=PathContext(data).analyze([member],'native',settings=dict(anchor='end'))
        evidence=result['evidence'][0];self.assertEqual(evidence['anchor_price'],100.1)
        self.assertAlmostEqual(evidence['return_pct'],(100.2/100.1-1)*100)
        last=PathContext(data).analyze([native_member(data,-1)],'native',settings=dict(anchor='end'))
        self.assertEqual(last['unique_anchors'],1);self.assertTrue(all(r['status_counts']['after_end']==1 for r in last['forward']))

    def test_clock_anchor_deduplicates_native_observations_on_the_same_day(self):
        data=fixture(end='2025-01-02');members=[native_member(data,i) for i in range(4)]
        result=PathContext(data).analyze(members,'native',settings=dict(anchor='clock',hour=17))
        self.assertEqual((result['unique_anchors'],result['duplicate_anchor_requests']),(1,3))
        self.assertEqual(result['daily']['requested_days'],1);self.assertEqual(result['daily']['eligible_days'],1)

    def test_dst_elapsed_profiles_have_one_day_one_vote_and_real_durations(self):
        fall=fixture('2018-09-21','2018-09-22','Asia/Tehran');spring=fixture('2018-03-22','2018-03-23','Asia/Tehran')
        data=json.loads(json.dumps(spring));data['raw_candles']['rows']+=fall['raw_candles']['rows'];data['trend_study']['periods']['day']['rows']+=fall['trend_study']['periods']['day']['rows']
        result=PathContext(data).analyze(day_members(data));points={r['elapsed_minutes']:r for r in result['daily']['points']}
        self.assertEqual((result['daily']['eligible_days'],points[1380]['n'],points[1440]['n'],points[1500]['n']),(2,2,1,1))
        repeated=PathContext(fall).analyze(day_members(fall),settings=dict(anchor='clock',hour=23))
        self.assertEqual(repeated['unique_anchors'],2)
        self.assertEqual(repeated['forward'][-1]['status_counts'],dict(valid=1,after_end=1,missing_candles=0,early_close=0))

    def test_partial_and_early_close_days_are_disclosed_and_excluded_from_profile(self):
        data=fixture(end='2025-01-04',missing=(100,),early=(200,));result=PathContext(data).analyze(day_members(data))
        self.assertEqual(result['daily']['status_counts'],dict(valid=1,partial_day=1,missing_day=0,early_close=1))
        self.assertTrue(all(p['n']==1 for p in result['daily']['points']))
        flagged=fixture(early=(0,));r=PathContext(flagged).analyze([native_member(flagged)],'native')
        self.assertTrue(all(f['status_counts']['early_close']==1 for f in r['forward']))
        empty=PathContext(data).analyze([]);self.assertEqual(empty['daily']['points'],[]);self.assertIsNone(empty['forward'][0]['rates_pct']['up'])

    def test_cohort_boundary_may_be_crossed_but_applied_data_boundary_may_not(self):
        data=fixture(end='2025-01-02 01:00');members=day_members(data)[:1]
        result=PathContext(data).analyze(members,settings=dict(anchor='clock',hour=23,minute=45))
        self.assertEqual(result['forward'][1]['n'],1)
        cropped=fixture(end='2025-01-02');result=PathContext(cropped).analyze(day_members(cropped),settings=dict(anchor='clock',hour=23,minute=45))
        self.assertEqual(result['forward'][1]['status_counts']['after_end'],1)
        with self.assertRaises(ValueError):options(dict(horizons=[45]))

    def test_offline_path_engine_matches_python_for_quality_and_dst_cases(self):
        cases=[]
        for data in [fixture(),fixture(end='2025-01-01 01:15',missing=(2,)),fixture(early=(0,)),fixture(end='2025-01-04',missing=(100,),early=(200,)),fixture('2018-09-21','2018-09-22','Asia/Tehran'),fixture('2018-03-22','2018-03-23','Asia/Tehran')]:
            for opts in [dict(anchor='start'),dict(anchor='end'),dict(anchor='clock',hour=23),dict(horizons=[])]:cases.append(dict(data=data,members=day_members(data),unit='day',model='band',options=opts))
        with tempfile.TemporaryDirectory() as temp:
            request=Path(temp)/'request.json';output=Path(temp)/'output.json';request.write_text(json.dumps(cases),encoding='utf-8')
            script="const fs=require('node:fs'),P=require(process.argv[1]);const a=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));fs.writeFileSync(process.argv[3],JSON.stringify(a.map(c=>new P.Context(c.data).analyze(c.members,c.unit,c.model,c.options))));"
            process=subprocess.run(['node','-e',script,str(Path('candle_ui/path.js').resolve()),str(request),str(output)],capture_output=True,text=True);self.assertEqual(process.returncode,0,process.stderr)
            actual=json.loads(output.read_text(encoding='utf-8'))
        def compare(a,b,key='root'):
            if isinstance(b,dict):
                self.assertEqual(set(a),set(b),key)
                for k,v in b.items():compare(a[k],v,key+'.'+k)
            elif isinstance(b,list):
                self.assertEqual(len(a),len(b),key)
                for i,(x,y) in enumerate(zip(a,b)):compare(x,y,key+f'[{i}]')
            elif isinstance(b,(int,float)) and not isinstance(b,bool):self.assertTrue(np.isclose(a,b,rtol=1e-10,atol=1e-10),f'{key}: {a} != {b}')
            else:self.assertEqual(a,b,key)
        for i,c in enumerate(cases):compare(actual[i],PathContext(c['data']).analyze(c['members'],c['unit'],c['model'],c['options']))


if __name__=='__main__':unittest.main()
