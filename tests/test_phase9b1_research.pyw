"""Explicit .pyw runner preserves the production recursive .py fingerprint."""
import copy
import csv
import gzip
import json
from pathlib import Path
import tempfile
import unittest
import sys
import importlib.machinery
import importlib.util

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
loader=importlib.machinery.SourceFileLoader('phase9b1_cli',str(ROOT/'tools/history/research_phase9b1.pyw'))
spec=importlib.util.spec_from_loader('phase9b1_cli',loader)
b=importlib.util.module_from_spec(spec);sys.modules['phase9b1_cli']=b;loader.exec_module(b)
a=b.a


def row(identifier,profit=-1,**kw):
    return dict(candidate_id=str(identifier),params={'x':identifier},objective_score=1,eligible=True,
                result=dict(total_profit_percent=profit,closed_trades=100,maximum_drawdown=4,liquidations=0),**kw)


class AccumulationTests(unittest.TestCase):
    def test_public_output_guard_prevents_production_writes(self):
        import runpy
        guard=runpy.run_path(str(ROOT/'tools/history/run_phase9b1.pyw'))['ensure_output_isolation']
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'campaign';source.mkdir()
            before=list(source.iterdir())
            for target in (source,source/'research'):
                with self.assertRaises(ValueError):guard(target,[source])
            self.assertEqual(list(source.iterdir()),before)
            self.assertEqual(guard(Path(folder)/'audit',[source]),Path(folder)/'audit')

    def test_unobserved_strata_and_selected_regions_keep_unknown_bounds(self):
        import runpy
        publisher=runpy.run_path(str(ROOT/'tools/history/report_phase9b1.pyw'))
        bounds=publisher['safe_region_bounds']
        self.assertEqual(bounds(2,5,32),[2/32,29/32])
        with self.assertRaises(ValueError):bounds(6,5,32)
        report={'strata':[dict(stratum='x',population=7,sample=0,observed=0,passed=0,pass_rate=None,ci95=None)],
                'metrics':dict(ordinary_sample_invalid_under_current_code=1,estimated_candidate_false_negative_rate=.2)}
        result=publisher['safe_candidate_estimate'](report)
        self.assertIsNone(result['estimated_candidate_false_negative_rate'])
        self.assertEqual(result['missing_stratum_population'],7)

    def test_exploratory_broad_label_cannot_override_invalid_center(self):
        import runpy
        qualify=runpy.run_path(str(ROOT/'tools/history/report_phase9b1.pyw'))['qualified_stable_count']
        regions=[dict(interpretation='BROAD_REGION',viability=dict(viable=False)),
                 dict(interpretation='BROAD_REGION',viability=dict(viable=True)),
                 dict(interpretation='MIXED',viability=dict(viable=True))]
        self.assertEqual(qualify(regions),1)

    def test_viable_is_separate_from_profit_and_acceptance(self):
        self.assertTrue(a.viable(row(1),row(1))['viable'])
        self.assertFalse(a.viable(row(1),row(1))['combined_profit_pass'])
        error=row(1);error['error']='worker failed'
        self.assertFalse(a.viable(row(1),error)['viable'])
        censored=row(1);censored['result']['evaluation_censored']=True
        self.assertFalse(a.viable(row(1),censored)['viable'])
        risk=row(1);risk['result']['liquidations']=1
        self.assertFalse(a.viable(row(1),risk)['viable'])

    def test_reason_stratification_and_hard_exclusion(self):
        self.assertEqual(a.rejection_reason(row(1)),'ordinary_rank_cutoff')
        small=row(1);small['required_trades']=200
        self.assertEqual(a.rejection_reason(small),'insufficient_sample')
        small['insufficient_directions']=['long']
        self.assertEqual(a.rejection_reason(small),'directional_insufficiency')
        self.assertEqual(a.rejection_reason(row(1),risk_limit=2),'risk_rejection')
        bad=row(1);bad['result']['liquidations']=1
        self.assertEqual(a.rejection_reason(bad),'hard_risk')

    def candidates(self):
        return [dict(candidate_id=str(i),cycle=f'c{i%2}',natural_stage='discovery',params={'x':i},
            rank_band='low_rank' if i%3 else 'upper_rank',reason='ordinary_rank_cutoff') for i in range(40)]

    def test_deterministic_proportional_sampling_unique_and_isolated(self):
        rows=self.candidates();before=copy.deepcopy(rows)
        first,meta=a.stratified_sample(rows,24,11)
        second,_=a.stratified_sample(list(reversed(rows)),24,11)
        self.assertEqual(first,second);self.assertEqual(rows,before)
        self.assertEqual(len(first),24);self.assertEqual(sum(r['sample'] for r in meta['strata']),24)
        self.assertEqual(len({b.signature(r['params']) for r in first}),24)
        rows.extend([dict(rows[0]),dict(rows[1],reason='hard_risk'),dict(rows[2],reason='execution_failed')])
        selected,meta=a.stratified_sample(rows,100,11)
        self.assertEqual(len(selected),40)
        self.assertEqual(meta['excluded'],dict(hard_risk=1,execution_failed=1,canonical_duplicate=1))

    def test_exact_next_stage_mapping(self):
        self.assertEqual(a.next_stage('discovery'),'validation')
        self.assertEqual(a.next_stage('validation'),'stress')
        self.assertEqual(a.next_stage('stress'),'walk_forward')
        self.assertEqual(a.next_stage('stress',False),'final')
        self.assertIsNone(a.next_stage('final'))

    def test_nonoverlap_half_open_data_limits_and_embargo(self):
        bounds=['2018-01-01','2026-09-01'];earlier=[['2023-05-15','2026-09-01']]
        self.assertTrue(a.compatible_window(['2022-05-15','2023-05-15'],earlier,bounds))
        self.assertFalse(a.compatible_window(['2023-05-14','2023-05-16'],earlier,bounds))
        self.assertFalse(a.compatible_window(['2026-09-01','2026-10-01'],earlier,bounds))
        self.assertFalse(a.compatible_window(['2023-01-01','2023-01-01'],earlier,bounds))

    def test_pair_fingerprint_requires_compatible_frozen_selection(self):
        selection=dict(evidence_windows=[['2024-01-01','2026-09-01']],data_bounds=['2018-01-01','2026-09-01'],pair_selection='frozen')
        first=a.pair_identity({'x':1},{'code':'a'},selection,['2023-01-01','2024-01-01'])
        self.assertEqual(first,a.pair_identity({'x':1},{'code':'a'},copy.deepcopy(selection),['2023-01-01','2024-01-01']))
        self.assertNotEqual(first,a.pair_identity({'x':1},{'code':'b'},selection,['2023-01-01','2024-01-01']))
        with self.assertRaises(ValueError):a.pair_identity({'x':1},{'code':'a'},selection,['2025-01-01','2026-01-01'])

    def test_resume_zero_evaluations_no_rewrite_and_mismatch_rejection(self):
        calls=[]
        with tempfile.TemporaryDirectory() as folder:
            store=b.PinnedStore(folder,dict(environment={'code':'a'},experiment_identity='a'))
            evaluator=lambda p,w:(calls.append(p) or dict(params=p,range_start=w[0],range_end=w[1],duration=1))
            store.evaluate({'x':1},[1,2],evaluator)
            files={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in Path(folder).iterdir()}
            resumed=b.PinnedStore(folder,store.manifest)
            resumed.evaluate({'x':1},[1,2],evaluator)
            self.assertEqual(len(calls),1)
            self.assertEqual(files,{p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in Path(folder).iterdir()})
            with self.assertRaises(ValueError):b.PinnedStore(folder,dict(environment={'code':'b'},experiment_identity='a'))

    def test_frozen_plan_leakage_guard_and_region_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'plan.json.gz';production={'hof':[1],'best_params':{'x':1},'ranking':[1,2]}
            before=copy.deepcopy(production);plan={'centers':[1],'window':['2023-01-01','2024-01-01']}
            b.freeze_gzip(path,plan);original=path.read_bytes()
            b.freeze_gzip(path,copy.deepcopy(plan));self.assertEqual(path.read_bytes(),original)
            with self.assertRaises(ValueError):b.freeze_gzip(path,dict(plan,centers=[2]))
            self.assertEqual(production,before)

    def test_insufficient_constant_and_incompatible_labels_not_correlated(self):
        rows=[dict(center_score=i,region_robustness_score=0,later_percentile=i/19,
                   current_learning=i,learning_code_compatible=False) for i in range(20)]
        report=a.paired_correlations(rows)
        self.assertEqual(report['center_score']['rho'],1)
        self.assertIsNone(report['region_robustness_score']['rho'])
        self.assertEqual(report['current_learning']['paired_n'],0)
        self.assertIsNone(a.paired_correlations(rows[:19])['center_score']['rho'])


if __name__=='__main__':unittest.main()
