"""Final surface guards and the aggregate/native resume contract boundary."""
import ast
import copy
import json
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CORE=('optimize','optimizer_candidates','optimizer_policy','optimizer_blocks',
      'optimizer_defaults','optimizer_selection','optimizer_learning','optimizer_evidence',
      'optimizer_temporal','optimizer_discovery','campaign_search_space',
      'campaign_transfer','campaign_evolution','strategy_search_space',
      'backtest_runner','backtest_execution','trade_engine','strategy_output','run_reporting')
REMOVED=('rsi','ema_cross','magnal','limbian','spot_limbian')


class PlatformAuditTests(unittest.TestCase):
    def test_performance_gate_uses_medians_fingerprints_and_broad_relative_band(self):
        from tools.benchmark_regression import compare_baseline
        base=dict(identity={'fixture':1},results={'hash':'same'},timings={'work':[1.,1.,1.,1.,100.]})
        good=copy.deepcopy(base);good['timings']['work']=[1.1,1.2,1.1,1.1,99.]
        self.assertTrue(compare_baseline(good,base)['work']['passed'])
        bad=copy.deepcopy(base);bad['timings']['work']=[1.5]*5
        self.assertFalse(compare_baseline(bad,base)['work']['passed'])
        bad['identity']={'fixture':2}
        with self.assertRaisesRegex(ValueError,'Incompatible'): compare_baseline(bad,base)
        bad=copy.deepcopy(base);bad['results']['hash']='changed'
        with self.assertRaisesRegex(ValueError,'parity'): compare_baseline(bad,base)

    def test_copied_example_changes_signal_and_profile_without_core_edits(self):
        import importlib
        import sys
        import hashlib
        import contextlib
        import io
        import optimize
        from strategy_adapter import resolve_strategy
        from tests.test_example_strategy import write_fixture
        before={p:hashlib.sha256((ROOT/f'{p}.py').read_bytes()).hexdigest() for p in CORE}
        with tempfile.TemporaryDirectory() as temp,contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp);(root/'param_grids').mkdir()
            strategy=(ROOT/'strategies/example/strategy.py').read_text().replace('strategies.example.config','audit_copy_config')
            strategy=strategy.replace('context.index == 5:','context.index == 6:').replace('5 + self.config.period','6 + self.config.period')
            config=(ROOT/'strategies/example/config.py').read_text().replace('period: int = 3','period: int = 7').replace('profiles/','param_grids/')
            config=config.replace('[2, 3, 4, 5]','[6, 7]').replace('example_focused.json','audit_focused.json')
            (root/'audit_copy.py').write_text(strategy);(root/'audit_copy_config.py').write_text(config)
            (root/'param_grids/audit_focused.json').write_text(json.dumps({'period':[6,7]}))
            data=root/'candles.csv';write_fixture(data)
            sys.path.insert(0,str(root))
            try:
                importlib.invalidate_caches();adapter=resolve_strategy('audit_copy:run')
                optimize.main(['--strategy',adapter.identifier,'--mode','grid','--profile','focused',
                    '--data-file',str(data),'--timeframe','1m','--date-policy','fixed','--start','0','--end','20',
                    '--workers','1','--excel-top','0','--output-dir',str(root/'run')])
                params=adapter.load_tune(root/'run/best_params.json')
                self.assertIn(params['period'],[6,7])
                job=adapter.module.prepare_backtest(adapter.build_config(params),0,20,
                    data_file=data,timeframe='1m',optimize=True,trace=True)
                result=job.run(adapter.create(adapter.build_config(params)))
                self.assertEqual(result['closed_trades'],1)
                self.assertEqual([i for i, _, decision in job.runner.trace
                                  if decision.action == 'open'], [6])
            finally:
                sys.path.remove(str(root))
                sys.modules.pop('audit_copy',None);sys.modules.pop('audit_copy_config',None)
        self.assertEqual(before,{p:hashlib.sha256((ROOT/f'{p}.py').read_bytes()).hexdigest() for p in CORE})

    def test_supported_surface_and_no_removed_import_or_named_comparison(self):
        from strategy_adapter import resolve_strategy
        for name in ('ma','pulse','example'):
            adapter=resolve_strategy(name)
            self.assertTrue(callable(adapter.module.create_strategy))
            self.assertTrue(callable(adapter.module.prepare_backtest))
        for name in REMOVED:
            with self.assertRaises((ValueError,ImportError)): resolve_strategy(name)
        for name in CORE:
            tree=ast.parse((ROOT/f'{name}.py').read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node,(ast.Import,ast.ImportFrom)):
                    modules=[a.name for a in node.names] if isinstance(node,ast.Import) else [node.module or '']
                    self.assertFalse(any(m.split('.')[0] in {n+'_strategy' for n in REMOVED} for m in modules))
                if isinstance(node,ast.Compare):
                    self.assertFalse(any(isinstance(n,ast.Constant) and n.value in ('ma','pulse','example')
                                         for n in [node.left,*node.comparators]),(name,node.lineno))

    def test_native_signal_classes_cannot_assign_account_or_execute_ledger(self):
        for file,class_name in [('strategies/ma/strategy.py','MAStrategy'),('strategies/pulse/logic.py','PulseStrategy'),
                                ('strategies/example/strategy.py','ExampleStrategy'),
                                ('strategies/_shared/lifecycle.py','ResearchStrategy'),
                                ('strategies/trend_pullback/strategy.py','TrendPullbackStrategy'),
                                ('strategies/bb_reversion/strategy.py','BBReversionStrategy'),
                                ('strategies/squeeze_breakout/strategy.py','SqueezeBreakoutStrategy')]:
            tree=ast.parse((ROOT/file).read_text(encoding='utf-8'))
            cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==class_name)
            for node in ast.walk(cls):
                if isinstance(node,ast.Attribute) and isinstance(node.ctx,ast.Store):
                    self.assertFalse(isinstance(node.value,ast.Attribute) and node.value.attr=='account',
                                     (file,node.lineno))
                if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
                    self.assertNotIn(node.func.attr,('execute_decision','mark_account','start_account',
                        'close_long','close_short','open_long','open_short','settle_close'),(file,node.lineno))

    def test_pulse_walk_forward_resume_validates_raw_compressed_fold_evidence(self):
        import pulse_strategy as pulse
        import optimize
        from strategy_output import atomic_csv
        from tests.test_pulse_strategy import candles
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);data=root/'candles.csv';candles(300).to_csv(data,index=False)
            params={'optimize':True}
            result=pulse.pulse_strategy(params,0,300,data_file=data,timeframe='1m',write_excel=False)
            records={'fold1':[dict(candidate_id='candidate',params=params,result=result,
                                  objective_score=1.,range_candles=300)],
                     'fold2':[dict(candidate_id='candidate',params=params,result=result,
                                  objective_score=1.,range_candles=300)]}
            aggregate=optimize._aggregate_walk_forward_records(records,[dict(candidate_id='candidate',params=params)],.25)[0]['result']
            self.assertNotIn('strategy_contract_version',aggregate)
            with self.assertRaisesRegex(ValueError,'Stale Pulse'):
                pulse.validate_saved_result(params,aggregate)
            row=dict(candidate_id='candidate',cycle=1,params={},effective_params=params,
                     stage_metrics={'final':result,'walk_forward':aggregate})
            (root/'hall_of_fame.json').write_text(json.dumps([row]))
            state={'optimizer_features':{'walk_forward_folds':2}}
            folder=root/'cycles/cycle_000001';folder.mkdir(parents=True)
            def write(index,metrics,parameters=params):
                raw=dict(candidate_id='candidate',parameters_json=json.dumps(parameters),result_json=json.dumps(metrics))
                atomic_csv(folder/f'walk_forward_fold_{index:02d}_results.csv.gz',raw.keys(),[raw])
            write(1,result);write(2,result)
            pulse.validate_resume_campaign(root,{},state)
            stale=copy.deepcopy(result);stale.pop('strategy_contract_version')
            write(2,stale)
            with self.assertRaisesRegex(ValueError,'Stale Pulse'):
                pulse.validate_resume_campaign(root,{},state)
            write(2,result,{'optimize':True,'leverage':2})
            with self.assertRaisesRegex(ValueError,'mismatched'):
                pulse.validate_resume_campaign(root,{},state)
            (folder/'walk_forward_fold_02_results.csv.gz').unlink()
            with self.assertRaisesRegex(ValueError,'Missing Pulse'):
                pulse.validate_resume_campaign(root,{},state)


if __name__=='__main__': unittest.main()
