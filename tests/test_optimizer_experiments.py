import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from optimizer_experiments import compare_methods, sensitivity_neighbors, sensitivity_summary, run_sensitivity
from search_progress import update_search_progress


class ExperimentTests(unittest.TestCase):
    def test_equal_budget_shared_warmup_isolated_audits_and_resume(self):
        pools = [[{'x':i} for i in range(64)], [{'x':i} for i in range(64,160)]]
        calls, audits = [], []
        def evaluate(params):
            calls.append(params)
            label = .5+params['x']/1000 if params['x']%2 else 0
            return dict(label=label, eligible=label>0, objective_score=label if label else None,
                        result={'total_profit_percent':label}, error=None)
        def audit(params):
            audits.append(params)
            return dict(eligible=False,result={'total_profit_percent':-99})
        features=dict(surrogate_min_samples=32,surrogate_trees=2,surrogate_max_samples=1000,learning_target='profit-evidence')
        with tempfile.TemporaryDirectory() as directory:
            result=compare_methods(pools,evaluate,{'x':list(range(160))},features,directory,42,32,64,{},audit)
            self.assertEqual(len(calls),192)
            self.assertEqual(len(audits),3)
            self.assertTrue(all(v['total_backtests']==65 for v in result.values()))
            warmups=[]
            for method in result:
                saved=json.loads((Path(directory)/(method+'.json')).read_text())
                warmups.append([row['params'] for row in saved['rows'][:32]])
                self.assertTrue(all(row['label']>=0 for row in saved['rows']))
            self.assertEqual(warmups[0],warmups[1]); self.assertEqual(warmups[1],warmups[2])
            self.assertEqual(result['two_stage']['two_stage_batches'],1)
            compare_methods(pools,evaluate,{'x':list(range(160))},features,directory,42,32,64,{},audit)
            self.assertEqual(len(calls),192); self.assertEqual(len(audits),3)
            with self.assertRaises(ValueError):
                compare_methods(pools,evaluate,{'x':list(range(160))},features,directory,43,32,64,{},audit)

    def test_interrupted_comparison_resumes_without_repeating_saved_results(self):
        calls=[]
        def evaluate(params):
            if len(calls)==3:
                raise KeyboardInterrupt()
            calls.append(params)
            return dict(label=0,eligible=False,objective_score=None,result={},error=None)
        pools=[[{'x':i} for i in range(10)]]
        features=dict(surrogate_min_samples=4,surrogate_trees=2)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(KeyboardInterrupt):
                compare_methods(pools,evaluate,{'x':list(range(10))},features,directory,42,5,5,{})
            count_before=len(calls)
            def resume(params):
                calls.append(params)
                return dict(label=0,eligible=False,objective_score=None,result={},error=None)
            compare_methods(pools,resume,{'x':list(range(10))},features,directory,42,5,5,{})
            self.assertEqual(count_before,3)
            self.assertEqual(len(calls),15)

    def test_stagnation_boost_is_bounded_resumable_and_resets_on_improvement(self):
        state={'config':{'ranges':{'final':[0,100]}}}
        def row(value):
            return [dict(robust_score=1,decision='ACCEPT',stage_metrics={'final':{'total_profit_percent':value}})]
        for cycle in range(1,102):
            update_search_progress(state,row(2),cycle,10,100)
        progress=state['search_progress']
        self.assertEqual(progress['random_boost'],.2)
        self.assertEqual(len(progress['history']),50)
        self.assertEqual(progress['windows']['20']['seconds_per_accepted_candidate'],10)
        update_search_progress(state,row(2),101,10,100)
        self.assertEqual(progress['stalled_cycles'],100)
        update_search_progress(state,row(3),102,10,100)
        self.assertEqual(state['search_progress']['random_boost'],0)
        state['config']['ranges']['final']=[100,200]
        update_search_progress(state,row(1),103,10,100)
        self.assertEqual(len(state['search_progress']['history']),1)

    def test_measured_neighbors_respect_bounds_and_detect_fragility(self):
        adapter=SimpleNamespace(module=SimpleNamespace(ALLOW_CONTINUOUS_REFINEMENT=True),
            canonicalize_candidate=lambda p,b:p, validate_candidate=lambda p:all(v>=0 for v in p.values()))
        center={'x':10,'y':10,'z':10};grid={key:[0,10,20] for key in center}
        neighbors=sensitivity_neighbors(center,grid,adapter,{})
        self.assertEqual(len(neighbors),6)
        self.assertTrue(all(sum(row['params'][k]!=center[k] for k in center)==1 for row in neighbors))
        calls=[]
        def evaluate(params):
            calls.append(params)
            return dict(result={'total_profit_percent':10 if params==center else -5},eligible=True,error=None)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'sensitivity.json'
            result=run_sensitivity(center,neighbors,evaluate,path,{})
            self.assertEqual(result['summary']['status'],'fragile')
            run_sensitivity(center,neighbors,evaluate,path,{})
            self.assertEqual(len(calls),7)
        unknown=sensitivity_summary({'result':{'total_profit_percent':10}},[{'error':'failed'}]*6)
        self.assertEqual(unknown['status'],'insufficient_evidence')

    def test_losing_baseline_is_not_presented_as_a_stable_success(self):
        center=dict(eligible=True,result={'total_profit_percent':-1})
        neighbors=[dict(eligible=True,result={'total_profit_percent':-1}) for _ in range(5)]
        report=sensitivity_summary(center,neighbors)
        self.assertEqual(report['status'],'baseline_not_viable')
        self.assertFalse(report['center_profitable'])

    def test_out_of_grid_center_does_not_create_a_large_clamped_jump(self):
        adapter=SimpleNamespace(module=SimpleNamespace(ALLOW_CONTINUOUS_REFINEMENT=True),
            canonicalize_candidate=lambda p,b:p, validate_candidate=lambda p:True)
        self.assertEqual(sensitivity_neighbors({'x':100},{'x':[0,10]},adapter,{},.05),[])


if __name__=='__main__':
    unittest.main()
