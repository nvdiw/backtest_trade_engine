"""Reporting observation contracts; synthetic mechanics are not quality evidence."""
import copy
import io
import json
from pathlib import Path
import random
import tempfile
import time
import types
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from live_progress import LiveProgress, StageConsole, duration
from optimizer_progress import StageProgress, _show_loading_progress


class UXTests(unittest.TestCase):
    def console(self, mode='normal', interval=10, total=2000):
        args = types.SimpleNamespace(log_every=interval, verbose_optimize=mode=='verbose',
                                     debug_optimize=mode=='debug')
        now = [0.]
        console = StageConsole(args, 'Discovery', total, 0, 4, clock=lambda:now[0])
        stream = io.StringIO()
        console.live.stream = stream
        return console, stream, now

    def record(self, i, score):
        return dict(candidate_id=str(i), objective_score=score,
                    result=dict(score=score, total_profit_percent=score, maximum_drawdown=-10., closed_trades=100))

    def test_duration(self):
        self.assertEqual(duration(None),'calculating...')
        self.assertEqual(duration(138),'02:18')
        self.assertEqual(duration(5091),'01:24:51')

    def test_known_total_real_percent(self):
        stream=io.StringIO(); p=LiveProgress(stream=stream)
        p.progress('files',3,4,force=True)
        self.assertIn('75.0%',stream.getvalue())

    def test_unknown_total_no_fake_percent(self):
        stream=io.StringIO(); p=LiveProgress(stream=stream)
        p.progress('rows read',3000,None,force=True)
        self.assertNotIn('%',stream.getvalue())

    def test_stage_sample_bounded(self):
        self.assertEqual(sum(LiveProgress.sample_due(i,2000) for i in range(1,2001)),10)

    def test_two_thousand_results_bounded(self):
        c,s,now=self.console(); evidence=StageProgress(0,None)
        for i in range(1,2001):
            r=self.record(i,1.); evidence.observe(r); now[0]=i*.01
            c.completed(r,i,evidence,i==1,1.)
        c.finish(2000)
        self.assertLess(len(s.getvalue().splitlines()),40)
        self.assertIn('100.0%',s.getvalue())

    def test_ties_worse_no_best_spam(self):
        c,s,now=self.console(); evidence=StageProgress(0,None)
        for i,score in enumerate([3.,3.,2.,4.],1):
            r=self.record(i,score); evidence.observe(r)
            c.completed(r,i,evidence,True,score)
        self.assertEqual(s.getvalue().count('NEW BEST'),2)

    def test_missing_score_no_best(self):
        c,s,_=self.console(); r=self.record(1,None)
        c.completed(r,1,StageProgress(0,None),True,None)
        self.assertNotIn('NEW BEST',s.getvalue())

    def test_out_of_order_count_not_candidate_number(self):
        c,s,now=self.console(total=3); e=StageProgress(0,None)
        for completed,(i,score) in enumerate([(3,2.),(1,1.),(2,3.)],1):
            now[0]=completed*6.;r=self.record(i,score);e.observe(r)
            c.completed(r,completed,e,score> (c.best_score or -1),score)
        text=s.getvalue()
        self.assertLess(text.index('1/3'),text.index('2/3'))
        self.assertLess(text.index('2/3'),text.index('3/3'))
        self.assertEqual(c.best_score,3.)

    def test_rng_and_result_isolation(self):
        c,_,_=self.console(mode='verbose'); r=self.record(1,4.); original=copy.deepcopy(r)
        random.seed(12); before=random.getstate()
        evidence=StageProgress(0,None);evidence.observe(r)
        c.completed(r,200,evidence,True,4.)
        self.assertEqual(random.getstate(),before)
        self.assertEqual(r,original)

    def test_non_tty_no_escape(self):
        stream=io.StringIO()
        with patch('sys.stdout',stream): _show_loading_progress('loading',10,10)
        self.assertNotIn('\r',stream.getvalue())
        self.assertNotIn('\x1b',stream.getvalue())

    def test_heartbeat_stops_after_context(self):
        stream=io.StringIO(); p=LiveProgress(stream=stream,heartbeat_interval=.01)
        with p.watch():
            p.phase('opaque save');time.sleep(.035)
        self.assertIn('working | elapsed',stream.getvalue())
        value=stream.getvalue(); time.sleep(.03)
        self.assertEqual(stream.getvalue(),value)

    def test_disabled_no_thread_output(self):
        stream=io.StringIO();p=LiveProgress(enabled=False,stream=stream)
        with p.watch():p.phase('quiet')
        self.assertEqual(stream.getvalue(),'')

    def test_portable_nonfinite_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'events.jsonl';p=LiveProgress(stream=io.StringIO(),events_path=path)
            p.new_best(self.record(1,float('inf')),4.,1,'Final')
            value=json.loads(path.read_text())
            self.assertIsNone(value['profit'])
            self.assertEqual(value['type'],'NEW_BEST')

    def test_error_visible_when_progress_disabled(self):
        c,_,_=self.console(interval=0);r=self.record(1,None);r['error']='worker failed'
        stream=io.StringIO()
        with patch('sys.stderr',stream): c.completed(r,1,StageProgress(0,None),False,None)
        self.assertIn('ERROR [Discovery]',stream.getvalue())

    def test_verbose_samples_bounded(self):
        c,s,_=self.console(mode='verbose');e=StageProgress(0,None)
        for i in range(1,2001):
            r=self.record(i,1.);e.observe(r);c.completed(r,i,e,False,1.)
        self.assertEqual(s.getvalue().count('SAMPLE'),10)

    def test_eta_calculating_until_measured(self):
        c,s,now=self.console(total=1)
        c.completed(self.record(1,2.),1,StageProgress(0,None),False,2.)
        self.assertIn('ETA calculating...',s.getvalue())

    def test_loading_progress_parity(self):
        from optimization_persistence import load_candidates
        from optimization_ranking import AnalysisConfig
        root=Path('outputs/phase10c/ma')
        if not root.exists():self.skipTest('real fixture unavailable')
        a,ma,ka=load_candidates(root,AnalysisConfig())
        b,mb,kb=load_candidates(root,AnalysisConfig(),progress=LiveProgress(stream=io.StringIO()))
        import pandas as pd
        pd.testing.assert_frame_equal(a,b,check_exact=True)
        self.assertEqual(ma,mb);self.assertEqual(ka,kb)

    def test_parameter_progress_parity(self):
        import pandas as pd
        from optimization_analytics import parameter_analysis
        from optimization_ranking import AnalysisConfig
        frame=pd.DataFrame([dict(cohort_id='x',configuration_id=str(i),parameters_json=json.dumps({'p':i}),
            total_profit_percent=float(i),maximum_drawdown=-1.,closed_trades=10,profit_factor=2.,
            research_robust_score=float(i),eligible=True,error='') for i in range(20)])
        p=LiveProgress(stream=io.StringIO())
        a=parameter_analysis(frame,['p'],AnalysisConfig());b=parameter_analysis(frame,['p'],AnalysisConfig(),p)
        for x,y in zip(a,b):pd.testing.assert_frame_equal(x,y,check_exact=True)
        self.assertIn('100.0%',p.stream.getvalue())

    def test_workbook_progress_preserves_every_cell_and_chart(self):
        import importlib.machinery
        import importlib.util
        from openpyxl import Workbook
        from analytics_dashboard import write_dashboard
        source=importlib.machinery.SourceFileLoader('phase10c_fixture',str(Path(__file__).with_name('test_phase10c_analytics.pyw')))
        spec=importlib.util.spec_from_loader(source.name,source);module=importlib.util.module_from_spec(spec)
        source.exec_module(module)
        snap=module.DashboardTests().snapshot()
        a,b=Workbook(),Workbook()
        write_dashboard(a,snap)
        p=LiveProgress(stream=io.StringIO());write_dashboard(b,snap,progress=p)
        self.assertEqual(a.sheetnames,b.sheetnames)
        for x,y in zip(a,b):
            self.assertEqual(list(x.values),list(y.values))
            self.assertEqual(len(x._charts),len(y._charts))
        self.assertIn('Writing sheet: All Results',p.stream.getvalue())

    def test_events_do_not_touch_production_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); production=root/'best_params.json';production.write_text('{"x":1}')
            before=production.read_bytes()
            p=LiveProgress(stream=io.StringIO(),events_path=root/'logs/events.jsonl')
            p.new_best(self.record(1,5.),5.,1,'Discovery')
            p.emit('STAGE_COMPLETED','done',stage='Discovery')
            self.assertEqual(production.read_bytes(),before)
            self.assertEqual(len((root/'logs/events.jsonl').read_text().splitlines()),2)


if __name__=='__main__':unittest.main()
