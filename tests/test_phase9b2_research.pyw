"""Explicit research test runner; no addition to production .py fingerprint."""
import copy
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
loader=importlib.machinery.SourceFileLoader('phase9b2_cli_test',str(ROOT/'tools/history/research_phase9b2.pyw'))
spec=importlib.util.spec_from_loader(loader.name,loader)
t=importlib.util.module_from_spec(spec);sys.modules[spec.name]=t;loader.exec_module(t)
p=t.p


def candidate(identifier='c1'):
    return dict(candidate_id=identifier,strategy='ma',effective_parameters={'x':1},
        selection_data_end='2024-01-01',region_data_end='2024-01-01',selection_windows=[['2023-01-01','2024-01-01']],
        provenance_verified=True,code_compatibility_verified=True,region_class='MIXED',center_score=2.,center_percentile=.8,
        region_robustness_score=.5,region_pass_rate=.9,region_median_percentile=.7,region_fragility_score=.1,
        sample_policy=dict(mode='duration',minimum_per_month=2.5,directional_per_month=1.25),
        risk_policy=dict(max_drawdown=40,max_liquidations=0))


def blocks():return [dict(oos_block_id='A',start='2024-02-01',end='2024-05-01',input_start='2024-01-20'),
                     dict(oos_block_id='B',start='2024-06-01',end='2024-09-01',input_start='2024-05-20')]


BOUNDS=['2018-01-01','2026-09-01']


class IndependentTests(unittest.TestCase):
    def test_manifest_stable_and_freeze_refuses_mutation_without_rewrite(self):
        value=[candidate()]
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'cohort.json';key=p.freeze(path,value);before=(path.read_bytes(),path.stat().st_mtime_ns)
            self.assertEqual(key,p.freeze(path,copy.deepcopy(value)))
            changed=copy.deepcopy(value);changed[0]['region_class']='BROAD_REGION'
            with self.assertRaises(ValueError):p.freeze(path,changed)
            self.assertEqual(before,(path.read_bytes(),path.stat().st_mtime_ns))

    def test_selection_and_feature_warmup_overlap_rejected(self):
        bad=blocks();bad[0]['input_start']='2023-12-31'
        with self.assertRaises(ValueError):p.validate_blocks([candidate()],bad,BOUNDS)

    def test_oos_blocks_overlap_rejected_including_warmup(self):
        bad=blocks();bad[1]['input_start']='2024-04-30'
        with self.assertRaises(ValueError):p.validate_blocks([candidate()],bad,BOUNDS)

    def test_future_region_label_leakage_rejected(self):
        bad=candidate();bad['region_data_end']='2024-04-01'
        with self.assertRaises(ValueError):p.validate_blocks([bad],blocks(),BOUNDS)

    def test_missing_snapshot_provenance_and_compatibility_rejected(self):
        for field in ('provenance_verified','code_compatibility_verified'):
            bad=candidate();bad[field]=False
            with self.assertRaises(ValueError):p.validate_blocks([bad],blocks(),BOUNDS)

    def test_historical_is_not_forward_and_missing_coverage_stops_before_worker(self):
        old=dict(oos_block_id='earlier',start='2022-01-01',end='2022-04-01')
        self.assertEqual(p.block_kind(candidate(),old,BOUNDS),'NONOVERLAPPING_HISTORICAL')
        calls=[]
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):p.evaluate_pairs(folder,[candidate()],blocks(),['2018-01-01','2024-03-01'],{},
                lambda *args:calls.append(args))
            self.assertEqual(calls,[]);self.assertEqual(list(Path(folder).iterdir()),[])

    def test_duplicate_ids_do_not_inflate_effective_configurations(self):
        self.assertEqual(len(p.deduplicate([candidate('a'),candidate('b')])),1)
        other=candidate('c');other['effective_parameters']={'x':2}
        self.assertEqual(len(p.deduplicate([candidate(),other])),2)

    def test_pair_identity_pins_environment_labels_blocks_and_effective_params(self):
        row=candidate();block=blocks()[0]
        key=p.pair_identity(row,block,{'code':'a'},'cohort','blocks')
        self.assertEqual(key,p.pair_identity(candidate('alias'),block,{'code':'a'},'cohort','blocks'))
        self.assertNotEqual(key,p.pair_identity(row,block,{'code':'b'},'cohort','blocks'))
        self.assertNotEqual(key,p.pair_identity(row,block,{'code':'a'},'changed-labels','blocks'))

    def test_completion_resume_zero_evaluations_and_production_isolation(self):
        calls=[];frozen=[candidate('a'),candidate('alias')]
        observed=dict(objective_score=1,result=dict(total_profit_percent=2,maximum_drawdown=-3,closed_trades=20,
            long_trades=10,short_trades=10,long_profit=1,short_profit=1,liquidations=0))
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);production=root/'production.json';production.write_text('{"hof":[1],"best_params":{"x":1}}')
            evaluator=lambda *args:(calls.append(args) or copy.deepcopy(observed))
            rows,cost=p.evaluate_pairs(root/'research',frozen,blocks(),BOUNDS,{'code':'a'},evaluator)
            files={str(path):(path.read_bytes(),path.stat().st_mtime_ns) for path in root.rglob('*') if path.is_file()}
            repeated,again=p.evaluate_pairs(root/'research',frozen,blocks(),BOUNDS,{'code':'a'},evaluator)
            self.assertEqual(rows,repeated);self.assertEqual(cost['new_evaluations'],2);self.assertEqual(again['new_evaluations'],0)
            self.assertEqual(len(calls),2);self.assertEqual(again['evaluations_reused'],2)
            self.assertEqual(files,{str(path):(path.read_bytes(),path.stat().st_mtime_ns) for path in root.rglob('*') if path.is_file()})
            with self.assertRaises(ValueError):p.evaluate_pairs(root/'research',frozen,blocks(),BOUNDS,{'code':'b'},evaluator)

    def test_sample_categories_censor_execution_and_risk_separate(self):
        row=candidate();block=blocks()[0];policy=row['sample_policy']
        for count,expected in [(0,'INSUFFICIENT'),(4,'MARGINAL'),(20,'SUFFICIENT')]:
            observation=dict(result=dict(closed_trades=count,long_trades=count/2,short_trades=count/2,long_profit=1,short_profit=1))
            self.assertEqual(p.classify(observation,policy,{},block),expected)
        self.assertEqual(p.classify({'error':'failed'},policy,{},block),'EXECUTION_FAILED')
        self.assertEqual(p.classify({'result':{'evaluation_censored':True}},policy,{},block),'CENSORED')
        value=p.oos_record(row,block,dict(objective_score=-1,result=dict(total_profit_percent=-10,maximum_drawdown=-50,
            closed_trades=20,long_trades=10,short_trades=10,long_profit=-5,short_profit=-5,liquidations=1)))
        self.assertEqual(value['sufficiency'],'SUFFICIENT');self.assertEqual(value['risk_status'],'FAILED')
        self.assertEqual(value['economic_status'],'NEGATIVE');self.assertEqual(value['region_class'],'MIXED')

    def test_predeclared_combinations_and_small_n_filtering(self):
        scores=p.predictors(candidate());self.assertAlmostEqual(scores['product'],.4)
        self.assertAlmostEqual(scores['harmonic'],2*.8*.5/1.3)
        rows=[dict(pair_identity=str(i),sufficiency='MARGINAL',configuration_identity=str(i),oos_block_id='A',
                   center_score=i,oos_percentile=i/19) for i in range(20)]
        result=p.correlations(rows)['pooled_unique_configurations']['center_score']
        self.assertEqual(result['paired_n'],0);self.assertIsNone(result['rho'])
        for row in rows:row['sufficiency']='SUFFICIENT'
        self.assertEqual(p.correlations(rows)['A']['center_score']['rho'],1)
        repeated=[dict(row,pair_identity='b'+row['pair_identity'],oos_block_id='B') for row in rows]
        self.assertEqual(p.correlations(rows+repeated)['pooled_unique_configurations']['center_score']['paired_n'],20)

    def test_live_campaign_exclusion_and_research_file_hash_isolation(self):
        old=t.ROOT
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);t.ROOT=root
            try:
                for name,status in [('archive','completed'),('live','running')]:
                    path=root/'outputs'/name;path.mkdir(parents=True)
                    (path/'auto_state.json').write_text(json.dumps(dict(status=status)))
                (root/'runtime.py').write_text('x=1\n')
                before=t.source_snapshot();code=t.fingerprint_code(root,root=root)
                (root/'research.pyw').write_text('x=2\n')
                (root/'outputs/live/auto_state.json').write_text(json.dumps(dict(status='running',cycle=20)))
                self.assertEqual(before,t.source_snapshot());self.assertEqual(code,t.fingerprint_code(root,root=root))
            finally:t.ROOT=old


if __name__=='__main__':unittest.main()
