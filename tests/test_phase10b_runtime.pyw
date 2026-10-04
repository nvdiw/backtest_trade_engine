"""Exact arithmetic and diagnostic isolation regression tests."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import types
import unittest
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import indicators
from indicators import Indicator
from optimizer_performance import PerformanceRecorder, diagnostic_options, run_with_diagnostics


class RuntimePerformanceTests(unittest.TestCase):
    def test_numpy_round_bit_patterns_and_scalar_types(self):
        rng=np.random.default_rng(10)
        values=list(rng.integers(0,np.iinfo(np.uint64).max,65536,dtype=np.uint64).view(np.float64))
        values += [np.float64(v) for v in (0.,-0.,1.005,1.015,1.0000005,1.0000015,np.inf,-np.inf,np.nan)]
        values += [0.,-0.,1.005,1.015,float('inf'),float('-inf'),float('nan'),1,True,np.float32(1.005)]
        with np.errstate(all='ignore'):
            for decimals,function in ((2,indicators._round_2),(6,indicators._round_6)):
                for value in values:
                    actual=function(value); expected=round(value,decimals)
                    self.assertIs(type(actual),type(expected))
                    self.assertEqual(struct.pack('d',actual),struct.pack('d',expected))

    def test_recursive_indicator_exact_parity(self):
        rng=np.random.default_rng(711)
        inputs=[rng.normal(100,40,2000),list(rng.normal(100,40,400)),
                list(map(float,rng.normal(100,40,400))), np.asarray([0.,-0.,1.005,1.015]*30),
                np.asarray([np.inf,np.nan,-np.inf,0.]*30),np.ones(100),np.arange(100,dtype=float),[],[1.,2.]]
        with np.errstate(all='ignore'):
            for prices in inputs:
                prices=np.asarray(prices) if isinstance(prices,np.ndarray) else prices
                high=[p+2 for p in prices]; low=[p-2 for p in prices]
                for period in (1,2,14,51,2001):
                    def run():
                        return (Indicator(prices).get_EMA(period),Indicator([]).get_ATR(high,low,prices,period),
                                Indicator([]).get_RSI(prices,period))
                    actual=run()
                    with patch.object(indicators,'_round_2',lambda value:round(value,2)), \
                         patch.object(indicators,'_round_6',lambda value:round(value,6)):
                        expected=run()
                    for left,right in zip(actual,expected):
                        self.assertEqual(len(left),len(right))
                        for a,b in zip(left,right):
                            self.assertIs(type(a),type(b))
                            if a is not None: self.assertEqual(struct.pack('d',a),struct.pack('d',b))

    def test_diagnostics_off_does_not_instrument_or_write(self):
        function=lambda argv:'unchanged'
        module=types.SimpleNamespace(_profiles_from_args=lambda:None)
        before=module._profiles_from_args
        self.assertEqual(run_with_diagnostics(function,[],module),'unchanged')
        self.assertIs(module._profiles_from_args,before)

    def test_diagnostic_options_and_cli_defaults(self):
        import optimize
        args=optimize.build_parser().parse_args([])
        self.assertIsNone(args.profile_optimize); self.assertFalse(args.debug_optimize)
        self.assertEqual(diagnostic_options(['--profile-optimize']),('optimizer_performance.json',False))
        self.assertEqual(diagnostic_options(['--profile-optimize=x.json']),('x.json',False))
        self.assertEqual(diagnostic_options(['--debug-optimize']),('optimizer_performance.json',True))

    def test_diagnostics_stage_counts_reuse_and_restoration(self):
        with tempfile.TemporaryDirectory() as temp:
            output=Path(temp)/'metrics.json'; campaign=Path(temp)/'auto_state.json'
            campaign.write_text('{"protected":true}')
            state={'total_evaluations':3}
            def stage(*args):
                args[8]['total_evaluations']+=1
                return [dict(candidate_id='old',duration=1.,objective_score=1.),
                        dict(candidate_id='new',duration=2.,objective_score=2.)],False
            module=types.SimpleNamespace(_run_auto_stage=stage)
            def run(argv):
                return module._run_auto_stage(types.SimpleNamespace(workers=2),1,'final',[{},{}],0,10,{},Path(temp),state,None)
            rows=run_with_diagnostics(run,['--profile-optimize',str(output)],module)
            self.assertEqual(len(rows[0]),2)
            report=json.loads(output.read_text())
            self.assertEqual(report['new_evaluations'],1)
            self.assertEqual(report['reused_candidates'],1)
            self.assertIs(module._run_auto_stage,stage)
            self.assertEqual(campaign.read_text(),'{"protected":true}')
            # Reverification observes zero new evaluations; no task is executed.
            state['total_evaluations']=4
            module._run_auto_stage=lambda *args:rows
            run_with_diagnostics(run,['--profile-optimize',str(output)],module)
            self.assertEqual(json.loads(output.read_text())['new_evaluations'],0)

    def test_reserved_and_existing_production_files_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temp,contextlib.redirect_stderr(io.StringIO()):
            for name in ('auto_state.json','best_params.json','custom_candidate_plan.json'):
                path=Path(temp)/name; path.write_text('{"protected":true}')
                run_with_diagnostics(lambda argv:None,['--profile-optimize',str(path)],types.SimpleNamespace())
                self.assertEqual(path.read_text(),'{"protected":true}')

    def test_exception_still_propagates_and_functions_restored(self):
        with tempfile.TemporaryDirectory() as temp:
            module=types.SimpleNamespace(_profiles_from_args=lambda:None)
            original=module._profiles_from_args
            def failed(argv): raise RuntimeError('worker failure')
            with self.assertRaisesRegex(RuntimeError,'worker failure'):
                run_with_diagnostics(failed,['--profile-optimize',str(Path(temp)/'metrics.json')],module)
            self.assertIs(module._profiles_from_args,original)

    def test_portable_nonfinite_round_trip(self):
        from strategy_output import dumps
        payload=dict(positive=np.float64('inf'),negative=float('-inf'),missing=None,nan=float('nan'),
                     boolean=True,finite=1.25,integer=2,nested=[{'id':'candidate-2'}])
        self.assertEqual(json.loads(dumps(payload)),dict(positive='inf',negative='-inf',missing=None,nan='nan',
                         boolean=True,finite=1.25,integer=2,nested=[{'id':'candidate-2'}]))

    def test_recent_eta_rate_and_resource_display(self):
        from optimizer_progress import StageProgress
        progress=StageProgress(0,None)
        self.assertEqual(progress.recent_rate(10,20),.5)
        self.assertEqual(progress.recent_rate(20,22),5.)
        self.assertEqual(progress.recent_rate(30,24),5.)
        text=progress.render(30,40,5.,24.,2.,workers=4,reused=3)
        self.assertIn('300.0 candidates/min',text)
        self.assertIn('workers=4 | reused=3',text)

    def test_diagnostic_flags_excluded_from_persisted_config_and_fingerprints(self):
        import optimize
        from tests.ma_parity_support import write_candles
        with tempfile.TemporaryDirectory() as temp,contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp);data=root/'candles.csv';write_candles(data)
            argv=['--auto','--strategy','ma','--auto-cycles','1','--auto-tests','2','--workers','1',
                  '--auto-validation-top','2','--auto-stress-top','1','--auto-final-top','1',
                  '--date-policy','fixed','--auto-stress-start','0','--auto-stress-end','50',
                  '--auto-validation-start','50','--auto-discovery-start','100','--auto-end','200',
                  '--data-file',str(data),'--timeframe','15m','--output-dir',str(root/'campaign')]
            captured=[]
            with patch.object(optimize,'run_auto_optimization'), \
                 patch.object(optimize,'_run_research_preflight',side_effect=lambda args,folder,config:captured.append(config.copy())):
                optimize.main(argv)
                optimize.main(argv+['--profile-optimize',str(root/'diagnostics.json'),'--debug-optimize'])
            self.assertEqual(captured[0],captured[1])
            saved=json.loads((root/'campaign/campaign_config.json').read_text())
            self.assertNotIn('profile_optimize',saved)
            self.assertNotIn('debug_optimize',saved)


if __name__=='__main__': unittest.main()
