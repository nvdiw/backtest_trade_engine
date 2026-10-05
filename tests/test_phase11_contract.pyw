"""An unseen native plugin receives the modern output contract without aliases."""
import contextlib
import csv
import hashlib
import io
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import pandas as pd
from openpyxl import load_workbook
import optimize
from optimization_analytics import build_report, parameter_analysis
from optimization_ranking import AnalysisConfig
from strategy_adapter import resolve_strategy
from strategy_preflight import preflight, validate_result

ROOT=Path(__file__).resolve().parents[1]
SPEC='tests.fixtures.generic_contract_probe:run'
REQUIRED={'Dashboard','Top Candidates','Optimization Progress','Stage Funnel',
          'Parameter Analysis','Runtime Performance','Diagnostics','All Results'}

def args(root,strategy=SPEC,workers=1):
    return ['--strategy',strategy,'--auto','--output-dir',str(root/'campaign'),
        '--data-file',str(root/'candles.csv'),'--timeframe','1m','--date-policy','fixed',
        '--auto-stress-start','0','--auto-stress-end','200','--auto-validation-start','200',
        '--auto-discovery-start','400','--auto-end','800','--auto-tests','6',
        '--auto-validation-top','3','--auto-stress-top','2','--auto-final-top','1',
        '--auto-walk-forward-folds','0','--auto-cycles','1','--workers',str(workers),
        '--excel-top','5','--log-every','10','--runtime-events',str(root/'events.jsonl'),
        '--profile-optimize',str(root/'campaign/optimizer_performance.json')]

def data(root):
    from tests.test_pulse_strategy import candles
    candles(850).to_csv(root/'candles.csv',index=False)

def hashes(root):
    from strategy_output import open_csv
    observations=[]
    for path in sorted(root.glob('cycles/cycle_*/*_results.csv*')):
        with open_csv(path) as stream:
            for row in csv.DictReader(stream):
                # The two isolated campaigns use byte-identical candle files
                # at different paths. Normalize only this provenance value.
                for key in ('result_json','extra_metrics_json'):
                    if row.get(key):
                        payload=json.loads(row[key]);payload.pop('data_file',None)
                        row[key]=json.dumps(payload,sort_keys=True)
                observations.append({key:value for key,value in row.items() if key not in
                    ('duration_s','evaluation_timestamp','evaluation_started_at','evaluation_finished_at')})
    return sorted(observations,key=lambda row:(row['stage'],row['candidate_id']))

class Phase11Tests(unittest.TestCase):
    def test_unseen_plugin_and_canonical_inactive_parameter(self):
        adapter=resolve_strategy(SPEC)
        self.assertEqual(adapter.identifier,SPEC)
        self.assertEqual(adapter.canonicalize_candidate({'period':5,'active':False,'style':'late'},
                          adapter.default_values())['period'],3)
        self.assertEqual(adapter.discovered_profiles()['focused']['style'],['early','late'])

    def test_profile_and_method_preflight(self):
        result=preflight(SPEC)
        self.assertFalse(result['smoke_executed'])
        self.assertIn('style',result['parameters'])
        with self.assertRaisesRegex(ValueError,'period'):
            resolve_strategy(SPEC).validate_profile({'period':[99]})
        with self.assertRaisesRegex(TypeError,'on_candle'):
            preflight('tests.fixtures.author_strategy:run')

    def test_preflight_smoke_is_deterministic_and_isolated(self):
        from strategy_preflight import main
        import os
        before=dict(os.environ)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data(root)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['--strategy',SPEC,'--profile','focused','--smoke',
                    '--data-file',str(root/'candles.csv'),'--timeframe','1m','--start','0','--end','20']),0)
            self.assertEqual(set(p.name for p in root.iterdir()),{'candles.csv'})
        self.assertEqual(before,dict(os.environ))

    def test_required_and_optional_result_contract(self):
        import numpy as np
        self.assertEqual(validate_result({'score':np.float64(1),'closed_trades':np.int64(0)},SPEC)['win_rate'],'NA')
        for result in ({'score':1,'closed_trades':0}, {'score':-100,'closed_trades':5,'unknown_metric':'safe'}):
            availability=validate_result(result,SPEC)
            self.assertEqual(availability['win_rate'],'NA')
        for result in ({}, {'score':float('nan'),'closed_trades':1}, {'score':1,'closed_trades':-1}):
            with self.assertRaises(ValueError): validate_result(result,SPEC)

    def test_worker_error_has_same_structured_contract_with_progress_disabled(self):
        from live_progress import StageConsole
        from optimizer_progress import StageProgress
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp,contextlib.redirect_stderr(io.StringIO()) as stderr:
            events=Path(temp)/'events.jsonl'
            console=StageConsole(SimpleNamespace(log_every=0,runtime_events=events),'discovery',1,0,2)
            record=dict(candidate_id='unseen',error='RuntimeError: probe failure',result=None)
            evidence=StageProgress(0,None);evidence.observe(record)
            console.completed(record,1,evidence,False,None)
            self.assertIn('probe failure',stderr.getvalue())
            rows=[json.loads(line) for line in events.read_text().splitlines()]
            errors=[row for row in rows if row['type']=='ERROR']
            self.assertEqual(len(errors),1)
            self.assertEqual(errors[0]['candidate_id'],'unseen')
            self.assertEqual(errors[0]['error'],record['error'])
            self.assertEqual(sum(row['type']=='EVALUATION_COMPLETED' for row in rows),1)
            self.assertNotIn('\x1b',events.read_text())

    def test_strategy_programming_errors_are_execution_errors(self):
        from strategy_contract import StrategyDecision
        adapter=resolve_strategy(SPEC)
        for error in (RuntimeError('probe failure'),ValueError('unsupported strategy action: invalid')):
            with patch.object(optimize,'_adapter_from_spec',return_value=type('Broken',(),{
                        'evaluate':lambda self,**kwargs: (_ for _ in ()).throw(error)})()):
                record=optimize._evaluate_candidate(1,{}, {},0,20,strategy_spec=SPEC)
            self.assertIsNone(record[2])
            self.assertIn(type(error).__name__,record[-1])
        with self.assertRaisesRegex(ValueError,'unsupported strategy action'):
            StrategyDecision('invalid')

    def test_missing_required_metrics_fail_before_economic_gating(self):
        adapter=resolve_strategy(SPEC)
        with patch.object(adapter.module,'prepare_backtest',return_value=type('Job',(),{'run':lambda self,strategy:{'score':1}})()):
            with self.assertRaisesRegex(ValueError,'Strategy contract error.*closed_trades'):
                adapter.evaluate(tune={},start=0,end=20)

    def test_invalid_trade_counts_are_worker_errors_nonfinite_score_policy_unchanged(self):
        adapter=resolve_strategy(SPEC)
        for trades in (None, float('nan'), float('inf'), -1, 1.5):
            job=type('Job',(),{'run':lambda self,strategy:{'score':1,'closed_trades':trades}})()
            with patch.object(adapter.module,'prepare_backtest',return_value=job):
                record=optimize._evaluate_candidate(1,{}, {},0,20,strategy_spec=SPEC)
            self.assertIsNone(record[2]);self.assertIn('Strategy contract error',record[-1])
        job=type('Job',(),{'run':lambda self,strategy:{'score':float('-inf'),'closed_trades':0}})()
        with patch.object(adapter.module,'prepare_backtest',return_value=job):
            self.assertEqual(adapter.evaluate(tune={},start=0,end=20)['score'],float('-inf'))

    def test_activity_default_ownership_preserves_pulse_policy(self):
        from types import SimpleNamespace
        from optimization_dates import apply_activity_defaults
        for timeframe, expected in [('1m',10.),('15m',0.),('5m',0.)]:
            args=SimpleNamespace(auto=True,resume=False,_detected_timeframe=timeframe,auto_min_trades_per_day=3.)
            apply_activity_defaults(args,[],'pulse_strategy:pulse_strategy')
            self.assertEqual(args.auto_min_trades_per_day,expected)
            args.auto_min_trades_per_day=3.
            apply_activity_defaults(args,['--auto-min-trades-per-day=3'],'pulse_strategy:pulse_strategy')
            self.assertEqual(args.auto_min_trades_per_day,3.)
        args=SimpleNamespace(auto=True,resume=False,_detected_timeframe='1m',auto_min_trades_per_day=3.)
        apply_activity_defaults(args,[],SPEC)
        self.assertEqual(args.auto_min_trades_per_day,3.)

    def test_boolean_categorical_dynamic_parameter_tables(self):
        from tests.test_optimization_analytics import AnalyticsTests
        rows=[AnalyticsTests().row(candidate_id=str(i),configuration_id=str(i),cohort_id='one',eligible=True,
            parameters_json=json.dumps(dict(flag=i%2==0,category='a' if i%3 else 'b',period=2+i%4))) for i in range(24)]
        frame=pd.DataFrame(rows)
        before=frame.copy(deep=True)
        importance,analysis=parameter_analysis(frame,['flag','category','period'],AnalysisConfig())
        self.assertEqual(set(analysis.parameter),{'flag','category','period'})
        self.assertIn('grouped_variance_descriptive',set(importance.method))
        categories=analysis[analysis.parameter.eq('category')]
        self.assertEqual(set(categories.parameter_value),{'"a"','"b"'})
        self.assertTrue(categories.stable.isna().all())
        pd.testing.assert_frame_equal(frame,before)

    def test_missing_optional_metrics_workbook_and_nonfinite(self):
        from tests.test_optimization_analytics import AnalyticsTests
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); factory=AnalyticsTests()
            row=factory.row(score=-1,closed_trades=0,profit_factor=float('inf'),total_profit_percent=-20)
            for key in ('long_trades','short_trades','long_profit','short_profit'):
                row.pop(key,None)
            factory.campaign(root,[row])
            report=build_report(root,excel=True)
            book=load_workbook(report/'report/optimization_report.xlsx')
            self.assertTrue(REQUIRED.issubset(book.sheetnames))
            self.assertEqual(book.sheetnames[0],'Dashboard')
            self.assertEqual(book['Long vs Short']['A2'].value,'NA — no compatible observations recorded.')
            self.assertTrue(book['All Results'].auto_filter.ref)
            self.assertEqual(book['All Results'].freeze_panes,'A2')
            book.close()

    def test_new_plugin_full_pipeline_resume_and_spawn(self):
        generic=['optimize.py','optimization_analytics.py','analytics_dashboard.py','live_progress.py','strategy_adapter.py']
        frozen={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in generic}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); serial=root/'serial'; parallel=root/'parallel'
            serial.mkdir(); parallel.mkdir();data(serial);data(parallel)
            logs=io.StringIO(); rng=random.getstate()
            with contextlib.redirect_stdout(logs): optimize.main(args(serial))
            self.assertEqual(random.getstate(),rng)
            self.assertIn('MAGNAL OPTIMIZER',logs.getvalue())
            self.assertIn('OPTIMIZATION COMMAND COMPLETE',logs.getvalue())
            events=[json.loads(line) for line in (serial/'events.jsonl').read_text().splitlines()]
            self.assertTrue({'RUN_STARTED','STAGE_STARTED','PROGRESS','STAGE_COMPLETED','RUN_COMPLETED'}.issubset({e['type'] for e in events}))
            output=serial/'campaign';before=hashes(output)
            adapter=resolve_strategy(SPEC)
            with patch.object(adapter.module,'prepare_backtest',side_effect=AssertionError('resume reevaluated')),contextlib.redirect_stdout(io.StringIO()):
                optimize.main(['resume',str(output),'--cycles','1','-w','1'])
            self.assertEqual(before,hashes(output))
            result=subprocess.run([sys.executable,str(ROOT/'optimize.py'),*args(parallel,workers=2)],
                                  cwd=ROOT,capture_output=True,text=True,timeout=120)
            self.assertEqual(result.returncode,0,result.stdout[-2000:]+result.stderr[-2000:])
            self.assertEqual(before,hashes(parallel/'campaign'))
            books=sorted(output.glob('analytics_runs/*/report/optimization_report.xlsx'))
            self.assertTrue(books)
            book=load_workbook(books[0]);self.assertTrue(REQUIRED.issubset(book.sheetnames));book.close()
            self.assertTrue((output/'optimizer_performance.json').is_file())
            self.assertTrue((output/'best_params.json').is_file())
        self.assertEqual(frozen,{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in generic})

    def test_grid_uses_modern_parent_events(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data(root)
            with contextlib.redirect_stdout(io.StringIO()):
                optimize.main(['--strategy','example','--mode','grid','--profile','focused',
                    '--data-file',str(root/'candles.csv'),'--timeframe','1m','--date-policy','fixed',
                    '--start','0','--end','20','--workers','1','--excel-top','0',
                    '--output-dir',str(root/'grid'),'--runtime-events',str(root/'events.jsonl'),
                    '--profile-optimize',str(root/'grid/optimizer_performance.json')])
            events=[json.loads(line) for line in (root/'events.jsonl').read_text().splitlines()]
            self.assertTrue({'RUN_STARTED','STAGE_STARTED','PROGRESS','NEW_BEST','STAGE_COMPLETED','RUN_COMPLETED'}.issubset({e['type'] for e in events}))
            report=json.loads((root/'grid/optimizer_performance.json').read_text())
            self.assertEqual(report['strategy'],'example_strategy:run')
            self.assertEqual(report['new_evaluations'],4)
            from optimization_persistence import load_candidates
            frame,metadata,keys=load_candidates(root/'grid',AnalysisConfig())
            self.assertEqual(frame.candidate_id.tolist(),['test-1','test-2','test-3','test-4'])
            self.assertEqual(set(frame.stage),{'grid'})
            with (root/'grid/all_evaluations.csv').open() as stream:
                self.assertEqual(len(list(csv.DictReader(stream))),4)

if __name__=='__main__': unittest.main()
