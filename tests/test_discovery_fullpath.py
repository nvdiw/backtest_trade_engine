"""Frozen recall criteria and real native checkpoint plumbing; no policy registration."""
import copy
from dataclasses import asdict, FrozenInstanceError
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from discovery_benchmark import (RecallCriteria, exact_recall, fullpath_metrics,
    robust_region_recall, signature)
from tools.benchmark_discovery import FullPathExperiment, fullpath_study


def finalist(period, status='ACCEPT'):
    params={'period':period}
    return dict(signature=signature(params),params=params,robust_score=100-period,
                temporal_status=status,temporal_eligible=True,temporal_complete=True)


def observed(rows,seconds=100):
    return dict(finalists=rows,stage_signatures={s:[r['signature'] for r in rows]
                for s in ('validation','walk_forward','final')},
                compute=dict(worker_seconds=seconds,evaluations=int(seconds),
                             discovery_worker_seconds=seconds),sources={},coverage_regions={})


class FullPathRecallTests(unittest.TestCase):
    def test_criteria_immutable_and_exact_frozen_numbers(self):
        criteria=RecallCriteria()
        self.assertEqual((criteria.finalist_recall,criteria.robust_region_recall,
                         criteria.top_region_miss_rate,criteria.worker_reduction),(.95,.95,.05,.15))
        with self.assertRaises(FrozenInstanceError): criteria.finalist_recall=.7

    def test_empty_baseline_is_not_perfect_recall(self):
        self.assertIsNone(exact_recall([],['a']))
        self.assertEqual(exact_recall(['a','b','b'],['a']),.5)
        self.assertIsNone(robust_region_recall([],[],{})['recall'])

    def test_generic_neighbor_recovers_region_but_not_exact_tuple(self):
        left,right=[finalist(1)],[finalist(2)]
        metrics=fullpath_metrics(observed(left),observed(right,80),{'period':list(range(1,21))})
        self.assertEqual(metrics['finalist_recall'],0)
        self.assertEqual(metrics['robust_region_recall'],1)
        self.assertEqual(metrics['status'],'REJECT')

    def test_unaccepted_neighbor_does_not_recover_robust_region(self):
        metrics=fullpath_metrics(observed([finalist(1)]),observed([finalist(2,'WATCH')],80),{'period':list(range(1,21))})
        self.assertEqual(metrics['robust_region_recall'],0)
        self.assertEqual(metrics['top_region_miss_rate'],1)

    def test_region_anchors_do_not_chain_distant_points(self):
        result=robust_region_recall([finalist(1),finalist(3),finalist(5)],[finalist(1)],{'period':list(range(1,21))})
        self.assertEqual(result['regions'],2)
        self.assertEqual(result['recall'],.5)

    def test_categorical_neighbors_are_not_merged(self):
        left=finalist(1);right=finalist(2)
        left['params']={'mode':'a'};right['params']={'mode':'b'}
        self.assertEqual(robust_region_recall([left],[right],{'mode':list('abcdefghijkl')})['recall'],0)

    def test_missing_or_incomplete_temporal_labels_stay_unknown(self):
        left,right=finalist(1),finalist(1,None)
        metrics=fullpath_metrics(observed([left]),observed([right],80),{'period':[1,2]})
        self.assertGreater(metrics['unknown_outcome_fraction'],0)
        self.assertIsNone(metrics['robust_region_recall'])
        self.assertEqual(metrics['status'],'KEEP_EXPERIMENTAL')
        right.update(temporal_status='WATCH',temporal_complete=False)
        metrics=fullpath_metrics(observed([left]),observed([right],80),{'period':[1,2]})
        self.assertEqual(metrics['experimental_temporal_unknown'],1)
        self.assertEqual(metrics['status'],'KEEP_EXPERIMENTAL')

    def test_known_noneligible_finalist_is_not_an_unknown_temporal_failure(self):
        row=finalist(1,None);row['temporal_eligible']=False
        metrics=fullpath_metrics(observed([row]),observed([row],80),{'period':[1,2]})
        self.assertEqual(metrics['unknown_outcome_fraction'],0)
        self.assertIsNone(metrics['robust_region_recall'])
        self.assertEqual(metrics['status'],'KEEP_EXPERIMENTAL')

    def test_compute_charges_temporal_resolution(self):
        rows=[finalist(1)]
        metrics=fullpath_metrics(observed(rows,100),observed(rows,90),{})
        self.assertEqual(metrics['status'],'REJECT')
        self.assertIn('full-path worker saving below frozen target',metrics['reasons'])
        self.assertEqual(fullpath_metrics(observed(rows,100),observed(rows,80),{})['status'],'ADOPT')

    def test_default_off_no_production_registration(self):
        source=Path('optimize.py').read_text(encoding='utf-8')
        self.assertNotIn('FullPathExperiment',source)
        self.assertNotIn('fullpath_metrics',source)
        self.assertFalse(fullpath_metrics(observed([finalist(1)]),observed([finalist(1)],80),{})['production_enabled'])

    def test_fingerprint_and_criteria_guard_before_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            manifest={'criteria':asdict(RecallCriteria()),'source_sha256':'fixture'}
            runner=FullPathExperiment(temp,manifest)
            changed=copy.deepcopy(manifest);changed['criteria']['finalist_recall']=.9
            with self.assertRaisesRegex(ValueError,'fingerprint/criteria mismatch'): FullPathExperiment(temp,changed)
            changed=copy.deepcopy(manifest);changed['source_sha256']='changed'
            with self.assertRaises(ValueError): FullPathExperiment(temp,changed)
            self.assertEqual(runner.budget['evaluations'],0)

    def test_rung_omission_preserves_first_boundary_and_replacement_is_complementary(self):
        with tempfile.TemporaryDirectory() as temp:
            runner=FullPathExperiment(temp,{'criteria':asdict(RecallCriteria())})
            runner.native_ranges=lambda *args:[(60,90),(30,90)]
            runner.policy='omit_rung2';self.assertEqual(runner._ranges(0,90,2),[(60,90)])
            runner.policy='replace_rung2';self.assertEqual(runner._ranges(0,90,2),[(60,90),(30,60)])
            runner.policy='baseline';self.assertEqual(runner._ranges(0,90,2),[(60,90),(30,90)])

    def test_cap_and_adaptive_use_only_rung_evidence_and_preserve_floor(self):
        from types import SimpleNamespace
        for policy,grid,expected in [('cap80',{'period':list(range(1,31))},True),
                                      ('adaptive',{'period':list(range(1,31))},False),('adaptive',{},True)]:
            with tempfile.TemporaryDirectory() as temp:
                root=Path(temp);runner=FullPathExperiment(root,{'criteria':asdict(RecallCriteria())})
                runner.campaign=root;runner.policy=policy;runner.selections={}
                rows=[dict(candidate_id=str(i),params={'period':i+1},objective_score=float(i)) for i in range(30)]
                runner.snapshots={'1':{'discovery_rung_01':rows}}
                captured=[]
                def native(*args): captured.extend(args[3]);return [],False
                runner.native_stage=native
                runner._stage(SimpleNamespace(seed=42),1,'discovery_rung_02',rows[-10:],0,10,{},root,
                              {'config':{'parameter_grid':grid}},root/'state.json')
                self.assertEqual(runner.selections['1']['triggered'],expected)
                self.assertEqual(len(captured),8 if expected else 10)
                if expected: self.assertGreaterEqual(runner.selections['1']['random_reserved'],2)
                captured.clear()
                runner._stage(SimpleNamespace(seed=42),1,'discovery_rung_02',rows[-8:] if expected else rows[-10:],0,10,{},root,
                              {'config':{'parameter_grid':grid}},root/'state.json')
                self.assertEqual(len(captured),8 if expected else 10)  # Resume does not cap twice.

    def test_cap_without_native_rungs_is_generic_and_never_expands_budget(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);runner=FullPathExperiment(root,{'criteria':asdict(RecallCriteria())})
            runner.campaign=root;runner.policy='cap80';runner.selections={};runner.snapshots={}
            rows=[dict(candidate_id=str(i),params={'period':i+1}) for i in range(10)]
            import optimize
            optimize._write_candidate_plan(root/'discovery_pool_candidates.json',1,'discovery_pool',rows)
            captured=[]
            def native(*args):captured.extend(args[3]);return [],False
            runner.native_stage=native
            state={'config':{'parameter_grid':{'period':list(range(1,11))}},'optimizer_features':{'halving_rungs':0}}
            runner._stage(SimpleNamespace(seed=42),1,'discovery',rows,0,10,{},root,state,root/'state.json')
            first=copy.deepcopy(captured);captured.clear()
            runner._stage(SimpleNamespace(seed=42),1,'discovery',first,0,10,{},root,state,root/'state.json')
            self.assertEqual(captured,first)
            self.assertEqual(len(first),8)
            self.assertEqual(runner.selections['1']['evidence_stage'],'initial_pool')

    def test_native_checkpoint_interrupt_resume_and_complete_stage_reuse(self):
        from tests.test_example_strategy import write_fixture
        from optimizer_temporal import extended_path
        with tempfile.TemporaryDirectory(dir=extended_path(tempfile.gettempdir())) as temp:
            root=Path(temp);data=root/'candles.csv';write_fixture(data)
            argv=['--strategy','example','--auto','--profile','focused','--data-file',str(data),
                '--timeframe','1m','--date-policy','fixed','--auto-stress-start','0',
                '--auto-validation-start','4','--auto-discovery-start','8','--auto-end','20',
                '--auto-tests','64','--auto-validation-top','16','--auto-stress-top','8',
                '--auto-walk-forward-top','6','--auto-final-top','4','--auto-cycles','1',
                '--workers','1','--excel-top','0','--log-every','0']
            manifest={'criteria':asdict(RecallCriteria()),'arguments':argv}
            runner=FullPathExperiment(root/'interrupted',manifest)
            runner.interrupt_after=2
            with self.assertRaises(KeyboardInterrupt): runner.run_campaign('baseline',argv)
            self.assertEqual(runner.budget['evaluations'],2)
            restored=FullPathExperiment(root/'interrupted',manifest)
            resumed=restored.run_campaign('baseline',argv)
            fresh=FullPathExperiment(root/'fresh',manifest).run_campaign('baseline',argv)
            def semantic(campaign):
                cycles=copy.deepcopy(campaign['cycles'])
                for c in cycles:
                    c.pop('compute');c.pop('rung_information')
                return cycles
            self.assertEqual(semantic(resumed),semantic(fresh))
            walk=root/'fresh/baseline/cycles/cycle_000001/walk_forward_summary.json'
            if walk.exists():
                self.assertIn('walk_forward',fresh['cycles'][0]['stage_signatures'])
                self.assertEqual(len(fresh['cycles'][0]['stage_signatures']['walk_forward']),
                                 len(json.loads(walk.read_text())['records']))
            cached=restored.run_campaign('baseline',argv)
            self.assertEqual(cached['actual_new_evaluations'],0)
            self.assertEqual(semantic(cached),semantic(resumed))
            omitted=restored.run_campaign('omit_rung2',argv,root/'interrupted/baseline')
            self.assertNotIn('discovery_rung_02',omitted['cycles'][0]['stage_signatures'])
            import optimize
            original_pool=optimize._read_candidate_plan(root/'interrupted/baseline/cycles/cycle_000001/discovery_pool_candidates.json')
            copied_pool=optimize._read_candidate_plan(root/'interrupted/omit_rung2/cycles/cycle_000001/discovery_pool_candidates.json')
            self.assertEqual(original_pool,copied_pool)

    def test_ma_pulse_fullpath_entry_uses_generic_metadata(self):
        from strategy_adapter import resolve_strategy
        for name,profile in [('ma','focused'),('pulse','quality')]:
            adapter=resolve_strategy(name)
            self.assertTrue(adapter.discovered_profiles('15m')[profile])
            with self.assertRaisesRegex(ValueError,'multiple cycles'):
                fullpath_study(name,'unused','15m','unused',profile,cycles=1)


if __name__=='__main__':
    unittest.main()
