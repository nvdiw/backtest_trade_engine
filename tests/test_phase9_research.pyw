import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import runpy
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/research/phase9_research/bootstrap.pyw'))

from optimizer_learning import _apply_funnel_learning_scores
from phase9_research.evidence import (classify_stage,target_comparison,rejected_sample,
                                         rejected_audit_metrics,paired_correlation)
from phase9_research.regions import (ParameterSpace,ResearchStore,region_summary,region_fingerprint,
                               interaction_analysis,hof_diversity)
from optimizer_experiments import signature


def record(cid,score=1,profit=1,**extra):
    return dict(candidate_id=cid,params={'x':int(cid)},objective_score=score,
                result=dict(total_profit_percent=profit,maximum_drawdown=-2,closed_trades=100,liquidations=0),
                eligible=score is not None,**extra)


class EvidenceTests(unittest.TestCase):
    def test_missing_and_bottom_are_distinct_except_legacy(self):
        stages=dict(discovery=[record('1',1),record('2',2),record('3',3)],
                    validation=[record('1',1,-1),record('3',3)])
        before=copy.deepcopy(stages)
        rows=target_comparison(stages,dict(validation={'1','3'}),completed={'validation'})
        self.assertEqual(rows[1]['evidence']['validation']['category'],'NOT_PROMOTED')
        self.assertEqual(rows[0]['evidence']['validation']['category'],'OBSERVED_BAD')
        self.assertIsNone(rows[1]['evidence']['validation']['percentile'])
        self.assertEqual(rows[0]['evidence']['validation']['percentile'],0)
        self.assertAlmostEqual(rows[1]['observed_only'],.5)
        self.assertAlmostEqual(rows[1]['current'],.35*.5)
        self.assertEqual(stages,before)
        legacy=copy.deepcopy(stages['discovery']);_apply_funnel_learning_scores(legacy,stages)
        self.assertEqual([r['current'] for r in rows],[r['learning_score'] for r in legacy])

    def test_failures_samples_and_censoring_do_not_become_economic_losses(self):
        failed=record('1',None,error='worker died')
        self.assertEqual(classify_stage(failed),'EXECUTION_FAILED')
        small=record('2',None,profit=30,learning_source='insufficient_directional_trades')
        self.assertEqual(classify_stage(small),'INSUFFICIENT_SAMPLE')
        censored=record('3',None,profit=50)
        censored['result'].update(evaluation_status='EARLY_REJECTED',evaluation_censored=True)
        self.assertEqual(classify_stage(censored),'CENSORED')
        rows=target_comparison(dict(discovery=[record(str(i),i) for i in (1,2,3)],validation=[failed,small,censored]))
        self.assertEqual(rows[0]['observed_weight'],.35)
        self.assertEqual(rows[1]['observed_weight'],.35)
        self.assertEqual(rows[2]['evidence']['validation']['policy_label'],0)
        self.assertLess(rows[2]['observed_only'],1)
        self.assertEqual(classify_stage(None,planned=False,stage_complete=False),'NOT_EVALUATED')
        self.assertEqual(classify_stage(None,planned=True,stage_complete=True),'NOT_EVALUATED')

    def test_empty_stage_is_explicit(self):
        rows=target_comparison(dict(discovery=[record('1')],validation=[]),dict(validation=set()),{'validation'})
        self.assertEqual(rows[0]['evidence']['validation']['category'],'NOT_PROMOTED')

    def test_walk_forward_gate_error_is_not_worker_failure(self):
        aggregate=record('1',None,error='candidate failed one or more walk-forward folds')
        self.assertEqual(classify_stage(aggregate),'NOT_EVALUATED')
        aggregate['research_fold_evidence']=['OBSERVED_GOOD','INSUFFICIENT_SAMPLE']
        self.assertEqual(classify_stage(aggregate),'INSUFFICIENT_SAMPLE')
        aggregate['research_fold_evidence']=['OBSERVED_GOOD','OBSERVED_BAD']
        self.assertEqual(classify_stage(aggregate),'OBSERVED_BAD')
        aggregate['research_fold_evidence']=['EXECUTION_FAILED']
        self.assertEqual(classify_stage(aggregate),'EXECUTION_FAILED')

    def test_profit_overlay_held_constant_and_censored_discovery_excluded(self):
        stages=dict(discovery=[record('1',1),record('2',2)],validation=[record('2',1)])
        rows=target_comparison(stages,profit_overlay=True)
        self.assertAlmostEqual(rows[0]['observed_only'],rows[0]['observed_funnel']*.35+
                               (rows[0]['current']-rows[0]['current_funnel']*.35))
        censored=record('3',None)
        censored['result'].update(evaluation_status='EARLY_REJECTED',evaluation_censored=True)
        self.assertIsNone(target_comparison(dict(discovery=[censored]))[0]['observed_only'])

    def test_rejected_sampling_and_correct_denominator(self):
        rows=[record(str(i)) for i in range(12)]; original=copy.deepcopy(rows)
        self.assertEqual(rejected_sample(rows,{'1','2'},4,11),rejected_sample(list(reversed(rows)),{'1','2'},4,11))
        self.assertFalse({'1','2'} & {r['candidate_id'] for r in rejected_sample(rows,{'1','2'},4,11)})
        measured=rejected_audit_metrics([record('1'),record('2',None,error='error')],10,[record('3')])
        self.assertEqual(measured['audited_valid_count'],1)
        self.assertAlmostEqual(measured['estimated_counterfactual_recall'],1/11)
        self.assertEqual(rows,original)
        self.assertIsNone(paired_correlation([dict(x=1,y=1)],'x','y')['spearman'])
        insufficient=record('4',None,learning_source='insufficient_directional_trades')
        measured=rejected_audit_metrics([record('1'),insufficient],10,[record('3')])
        self.assertEqual(measured['audited_valid_count'],2)
        self.assertEqual(measured['rejected_pass_rate'],.5)


def space(grid=None,canonical=None,domains=None):
    adapter=SimpleNamespace(default_values=lambda p:dict(p),canonicalize_candidate=canonical or (lambda p,b:p),
                            validate_candidate=lambda p:True,module=SimpleNamespace(CANONICAL_PARAMETER_DOMAINS=domains or {}))
    return ParameterSpace(grid or dict(x=[0,10,20],y=[0,10,20],z=[0,10,20]),adapter,{})


class RegionTests(unittest.TestCase):
    def test_distance_ordered_categorical_and_refined(self):
        s=space(dict(x=[10,12,14,16,18],b=[False,True],c=['red','blue']))
        a=dict(x=14,b=False,c='red');b=dict(x=18,b=True,c='blue')
        self.assertEqual(s.distance(a,a),0)
        self.assertEqual(s.distance(a,b),4)
        self.assertEqual(s.distance(a,b),s.distance(b,a))
        self.assertEqual(s.axis_distance('x',14,16),1)
        self.assertEqual(s.axis_distance('x',14,15),.5)
        self.assertEqual(s.axis_distance('x',20,22),1)
        self.assertEqual(s.axis_distance('b',False,True),1)
        self.assertEqual(s.axis_distance('c','red','blue'),1)
        # Search profile has gaps but distance follows full strategy domain.
        s=space(dict(x=[10,18]),domains={'x':[10,12,14,16,18]})
        self.assertEqual(s.axis_distance('x',10,18),4)

    def test_effective_inactive_and_fixed_parameters(self):
        def canonical(p,b):
            return {**p,'x':0 if not p['enabled'] else p['x']}
        s=space(dict(x=[0,10,20],enabled=[False,True],fixed=[9]),canonical)
        a=dict(x=10,enabled=False,fixed=9);b=dict(x=20,enabled=False,fixed=9)
        self.assertEqual(s.distance(a,b),0)
        neighbors=s.neighbors(a,20,11)
        self.assertTrue(all(n['parameters']!=['x'] for n in neighbors))
        self.assertTrue(all(n['params']['fixed']==9 for n in neighbors))

    def test_neighbors_unique_canonical_deterministic_bounded(self):
        s=space();center=dict(x=10,y=10,z=10)
        a=s.neighbors(center,12,11);b=s.neighbors(center,12,11)
        self.assertEqual(a,b);self.assertLessEqual(len(a),12)
        self.assertEqual(len(a),len({signature(n['params']) for n in a}))
        self.assertTrue(all(s.canonical(n['params'])==n['params'] for n in a))
        self.assertTrue(any(len(n['parameters'])==2 for n in a))
        self.assertTrue(any(n['radius']==1 for n in a))
        self.assertNotIn(signature(center),{signature(n['params']) for n in a})

    def test_radius_two_and_profile_gaps(self):
        s=space(dict(x=[0,10,20,30,40]))
        n=s.neighbors({'x':20},10,11)
        self.assertEqual({r['distance'] for r in n},{1,2})
        s=space(dict(x=[10,18]),domains={'x':[10,12,14,16,18]})
        self.assertEqual(s.neighbors({'x':10},20),[])

    def test_native_strategy_inactive_directions_and_inheritance(self):
        from strategy_adapter import resolve_strategy
        for strategy,key,disabled in [('ma','long_entry_score_threshold',{'long_enabled':False}),
                                      ('pulse','long_stop_atr_mult',{'enable_long':False})]:
            adapter=resolve_strategy(strategy)
            baseline=adapter.default_values(disabled)
            domains=adapter.module.CANONICAL_PARAMETER_DOMAINS
            s=ParameterSpace({key:domains[key]},adapter,baseline)
            a=s.canonical({key:domains[key][0]});b=s.canonical({key:domains[key][-1]})
            self.assertEqual(s.distance(a,b),0)
            self.assertEqual(s.neighbors(a,20),[])

    def test_fingerprint_pins_every_environment_component(self):
        a=region_fingerprint('s','p',{'x':1},{'data':'d','code':'c','windows':[1,2]})
        b=region_fingerprint('s','p',{'x':1},{'windows':[1,2],'code':'c','data':'d'})
        self.assertEqual(a,b)
        self.assertNotEqual(a,region_fingerprint('s','p',{'x':1},{'data':'d','code':'other','windows':[1,2]}))

    def test_store_resume_reuse_interrupt_and_manifest_mismatch(self):
        calls=[]
        def evaluate(p,w):
            calls.append(p);return {'duration':1,'score':p['x']}
        with tempfile.TemporaryDirectory() as directory:
            manifest=dict(environment={'code':'a'},plans='frozen')
            store=ResearchStore(directory,manifest)
            first=store.evaluate({'x':1},[1,2],evaluate)
            resumed=ResearchStore(directory,manifest)
            self.assertEqual(resumed.evaluate({'x':1},[1,2],evaluate),first)
            self.assertEqual(len(calls),1)
            def interrupt(p,w):
                raise KeyboardInterrupt()
            with self.assertRaises(KeyboardInterrupt):
                resumed.evaluate({'x':2},[1,2],interrupt)
            self.assertEqual(len(ResearchStore(directory,manifest).rows),1)
            resumed.evaluate({'x':2},[1,2],evaluate)
            self.assertEqual(len(calls),2)
            with self.assertRaises(ValueError):
                ResearchStore(directory,dict(environment={'code':'b'},plans='frozen'))

    def test_explicit_reanalysis_reuse_pins_evaluation_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            old=ResearchStore(root/'old',dict(environment=dict(code_sha256='same',research_code_sha256='old')))
            params={'x':1};window=[1,2]
            old.put(old.key(params,window),dict(params=params,range_start=1,range_end=2,duration=1))
            new=ResearchStore(root/'new',dict(environment=dict(code_sha256='same',research_code_sha256='new')))
            self.assertEqual(new.import_observations(root/'old'),1)
            self.assertEqual(new.import_observations(root/'old'),0)
            changed=ResearchStore(root/'changed',dict(environment=dict(code_sha256='different',research_code_sha256='new')))
            with self.assertRaises(ValueError):
                changed.import_observations(root/'old')

    def landscape(self,plateau):
        s=space();center=dict(x=10,y=10,z=10);neighbors=s.neighbors(center,12,11)
        windows={};percentiles={stage:{} for stage in ('validation','final')}
        for p in [center]+[n['params'] for n in neighbors]:
            key=signature(p);score=.95 if p==center else .9 if plateau else .1
            windows[key]={stage:dict(objective_score=score,eligible=True,
                result=dict(total_profit_percent=10 if plateau or p==center else -10,maximum_drawdown=-2,closed_trades=100))
                for stage in percentiles}
            for stage in percentiles:
                percentiles[stage][key]=score
        return region_summary(center,neighbors,windows,percentiles)

    def test_sharp_peak_and_broad_plateau(self):
        peak=self.landscape(False);plateau=self.landscape(True)
        self.assertEqual(peak['interpretation'],'ISOLATED_PEAK')
        self.assertEqual(plateau['interpretation'],'BROAD_REGION')
        self.assertEqual(peak['region_fragility_score'],1)
        self.assertEqual(plateau['region_fragility_score'],0)
        self.assertGreater(plateau['region_robustness_score'],peak['region_robustness_score'])
        self.assertEqual(plateau['region_robustness_score'],__import__('math').prod(plateau['robustness_components'].values()))

    def test_joint_ridge_collapse(self):
        center={'x':10,'y':10};rows=[]
        for p,keys,score in [({'x':20,'y':10},['x'],.89),({'x':10,'y':20},['y'],.89),({'x':20,'y':20},['x','y'],.1)]:
            rows.append(dict(params=p,parameters=keys,score=score,center_params=center,distance=len(keys)))
        interaction=interaction_analysis(.9,rows)[0]
        self.assertAlmostEqual(interaction['expected_independent_delta'],-.02)
        self.assertAlmostEqual(interaction['interaction_residual'],-.78)

    def test_no_production_mutation(self):
        production=dict(hof=[record('1')],best_params={'x':1},stages={'discovery':[record('1')]})
        before=copy.deepcopy(production)
        target_comparison(production['stages'])
        s=space({'x':[0,1,2]});hof_diversity(production['hof'],s)
        self.landscape(True)
        self.assertEqual(production,before)


if __name__=='__main__':
    unittest.main()
