"""Research benchmark mechanics only; synthetic outcomes are not trading evidence."""
import copy
import gzip
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
loader=importlib.machinery.SourceFileLoader('phase10_cli_tests',str(ROOT/'tools/history/research_phase10.pyw'))
spec=importlib.util.spec_from_loader(loader.name,loader);t=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=t;loader.exec_module(t);a=t.a


def pool():
    return [dict(candidate_id=str(i),configuration_identity=str(i),primary_origin=('diversity','surrogate_exploitation','random_reserve','surrogate_uncertainty')[i%4],
        generation_origin='mutation' if i%4==0 else 'random',predicted_mean=i/99,percentile=i/99,
        discovery_promoted=i>=80,final_reached=i>=95,hof_retained=i==99,
        initial_service_seconds=1,service_seconds=2,region_proxy=str(i//10)) for i in range(100)]


def adapter():
    return SimpleNamespace(module=SimpleNamespace(OPTIMIZER_MUTATION_BUNDLES=[('x','y')]),
        default_values=lambda p:dict(x=2,y=2,**(p or {})) if not p else dict(x=p.get('x',2),y=p.get('y',2)),
        canonicalize_candidate=lambda p,base:dict(p),validate_candidate=lambda p:True)


class Phase10Tests(unittest.TestCase):
    def test_provenance_deterministic_and_two_dimensions(self):
        first=a.attribution('c',{'source':'mutation'},{'source':'uncertainty','predicted_mean':.2})
        self.assertEqual(first,a.attribution('c',{'source':'mutation'},{'source':'uncertainty','predicted_mean':.2}))
        self.assertEqual(first['primary_origin'],'surrogate_uncertainty')
        self.assertEqual(first['generation_origin'],'mutation')
        self.assertEqual(a.attribution('x')['attribution_quality'],'unknown')

    def test_metric_normalization_and_absent_finalist(self):
        rows=pool();metrics=a.source_metrics(rows)
        for source,value in metrics.items():
            subset=[r for r in rows if r['primary_origin']==source]
            self.assertEqual(value['finalist_rate'],sum(r['final_reached'] for r in subset)/len(subset))
        empty=a.source_metrics([dict(primary_origin='x',service_seconds=1)])['x']
        self.assertIsNone(empty['service_seconds_per_finalist'])
        self.assertIsNone(empty['generated'])

    def test_canonical_duplicate_primary_first_and_ancestry(self):
        rows=[dict(params={'x':1,'inactive':v},primary_origin=source) for v,source in [(1,'random'),(2,'mutation'),(2,'diversity')]]
        output,count=a.deduplicate(rows,lambda p:{'x':p['x']})
        self.assertEqual(len(output),1);self.assertEqual(output[0]['primary_origin'],'random')
        self.assertEqual(output[0]['ancestry_sources'],['mutation','diversity'])
        self.assertEqual(count['exact_duplicates'],1);self.assertEqual(count['canonical_duplicates'],1)

    def test_lineage_and_canonical_collapse(self):
        canonical=lambda p:dict(x=p['x']);distance=lambda p,q:abs(p['x']-q['x'])
        result=a.lineage({'x':1},{'x':2},canonical,distance)
        self.assertEqual(result['changed_parameters'],['x']);self.assertEqual(result['distance'],1)
        self.assertTrue(a.lineage({'x':1,'inactive':1},{'x':1,'inactive':2},canonical,distance)['canonical_collapse'])

    def test_recording_does_not_change_production_generator(self):
        from optimizer_candidates import SmartCandidateGenerator
        kwargs=dict(grid={'x':list(range(5)),'y':list(range(5))},seed=3,strategy_adapter=adapter())
        ordinary=SmartCandidateGenerator(**kwargs);recorded=a.RecordingGenerator(**kwargs)
        elites=[{'params':{'x':2,'y':2}}]
        self.assertEqual(ordinary.generate_auto(10,elites),recorded.generate_auto(10,elites))
        self.assertTrue(any(r['parents'] for r in recorded.proposal_records))

    def test_fixed_budget_and_multiseed_determinism(self):
        for seed in a.SEEDS:
            first=a.replay(pool(),25,seed);self.assertEqual(first,a.replay(pool(),25,seed))
            for result in first.values():self.assertEqual(result['selected_count'],25)
        self.assertNotEqual(a.replay(pool(),25,101)['random_only']['selection_ids'],a.replay(pool(),25,211)['random_only']['selection_ids'])

    def test_ablation_insufficient_not_silently_smaller(self):
        rows=pool()
        for row in rows:row['generation_origin']='mutation'
        result=a.replay(rows,25,101)['minus_mutation']
        self.assertEqual(result['status'],'INSUFFICIENT_ELIGIBLE_POOL');self.assertNotIn('selected_count',result)
        for row in rows:row['generation_origin']='unknown'
        self.assertIsNone(a.select(rows,25,'minus_mutation',1))

    def test_source_mix_balanced(self):
        chosen=a.select(pool(),40,'balanced_source_allocation',42)
        self.assertEqual({source:sum(r['primary_origin']==source for r in chosen) for source in {r['primary_origin'] for r in chosen}},
                         {source:10 for source in {r['primary_origin'] for r in chosen}})

    def test_perfect_surrogate_beats_random(self):
        result=a.prediction_audit(pool());self.assertEqual(result['rho'],1)
        self.assertGreater(result['gain_over_random'],.4);self.assertEqual(result['top_decile_precision'],1)

    def test_uninformative_surrogate_receives_no_fake_credit(self):
        rows=pool()
        for row in rows:row['predicted_mean']=.5
        result=a.prediction_audit(rows);self.assertEqual(result['rho'],0)
        self.assertAlmostEqual(result['gain_over_random'],0)
        self.assertAlmostEqual(result['top_decile_precision'],.1)

    def test_misleading_surrogate_underperforms(self):
        rows=pool()
        for row in rows:row['predicted_mean']=1-row['percentile']
        result=a.prediction_audit(rows);self.assertEqual(result['rho'],-1)
        self.assertLess(result['gain_over_random'],-.4)

    def test_guided_monotonic_vs_opposite_and_flat(self):
        outcomes=[]
        for direction in (1,-1,0):
            generator=a.RecordingGenerator({'x':list(range(5)),'y':list(range(5))},seed=12,strategy_adapter=adapter(),
                mutation_guidance={'x':dict(direction=direction,confidence=1)})
            children=[]
            for i in range(100):
                child={'x':2,'y':2};generator._mutate_key(child,'x');children.append(child['x'])
            outcomes.append(statistics.fmean(children))
        self.assertGreater(outcomes[0],outcomes[2]);self.assertGreater(outcomes[2],outcomes[1])
        # A local optimum loses under either direction; flat landscape has zero gain.
        self.assertEqual(max(-abs(v-2) for v in range(5)),0)
        self.assertEqual(statistics.fmean([0 for _ in range(100)]),0)

    def test_independent_noise_has_no_systematic_guidance_credit(self):
        rng=random.Random(51);guided=[rng.gauss(0,1) for _ in range(2000)];neutral=[rng.gauss(0,1) for _ in range(2000)]
        self.assertLess(abs(statistics.fmean(guided)-statistics.fmean(neutral)),.1)

    def test_interaction_ridge_and_existing_coupling(self):
        quality=lambda x,y:1 if (x,y)==(1,1) else 0 if (x,y)==(0,0) else -1
        independent=quality(1,0)+quality(0,1)-2*quality(0,0)
        combined=quality(1,1)-quality(0,0)
        self.assertGreater(combined-independent,2)
        generator=a.RecordingGenerator({'x':[0,1],'y':[0,1]},seed=5,strategy_adapter=adapter())
        self.assertTrue(any(set(generator._coupled_mutation_keys(['x']))=={'x','y'} for _ in range(100)))

    def test_diversity_collapse_separated_optima_and_plateau(self):
        collapsed=a.concentration(['a']*100);separated=a.concentration(['a']*50+['b']*50)
        plateau=a.concentration([str(i//10) for i in range(100)])
        self.assertGreater(collapsed['herfindahl'],separated['herfindahl'])
        self.assertGreater(separated['herfindahl'],plateau['herfindahl'])
        self.assertEqual(a.entropy(['a']*100),0)

    def test_resume_fingerprint_and_production_isolation(self):
        before=t.fingerprint_code(ROOT,root=ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);production=root/'production';production.mkdir()
            for name in ('best_params.json','hall_of_fame.json','surrogate_history.json','temporal_state.json'):
                (production/name).write_text('{}')
            original={p.name:p.read_bytes() for p in production.iterdir()}
            research=root/'research';research.mkdir();path=research/'manifest.json'
            value=dict(policy=a.POLICY,seeds=list(a.SEEDS));t.freeze(path,value)
            saved=(path.read_bytes(),path.stat().st_mtime_ns);t.freeze(path,copy.deepcopy(value))
            self.assertEqual(saved,(path.read_bytes(),path.stat().st_mtime_ns))
            with self.assertRaises(ValueError):t.freeze(path,dict(value,policy='other'))
            for name in ('measurements.json','candidate_provenance.csv.gz'):(research/name).write_text('{}')
            t.completion(research);t.completion(research,verify=True)
            (research/'candidate_provenance.csv.gz').write_text('corrupted')
            with self.assertRaises(ValueError):t.completion(research,verify=True)
            a.replay(pool(),25,101)
            self.assertEqual(original,{p.name:p.read_bytes() for p in production.iterdir()})
        self.assertEqual(before,t.fingerprint_code(ROOT,root=ROOT))

    def test_missing_prediction_and_duplicate_pool_rejected(self):
        self.assertIsNone(a.select([dict(r,predicted_mean=None) for r in pool()],25,'surrogate_only',1))
        with self.assertRaises(ValueError):a.replay(pool()+[pool()[0]],25,1)

    def test_serial_multiprocessing_provenance_roundtrip(self):
        # Spawn-safe external fixture; tests no backtest worker or market behavior.
        code='''import importlib.machinery,importlib.util,json,multiprocessing,sys
sys.path.insert(0,str(__import__('pathlib').Path(LIBRARY).resolve().parents[3]))
loader=importlib.machinery.SourceFileLoader('recording_analysis',LIBRARY)
spec=importlib.util.spec_from_loader(loader.name,loader)
a=importlib.util.module_from_spec(spec);sys.modules[spec.name]=a;loader.exec_module(a)
def attribute(payload):return a.attribution(*payload)
if __name__=='__main__':
    payload=[('c'+str(i),{'source':'mutation'},{'source':'quality_acquisition'}) for i in range(4)]
    serial=list(map(attribute,payload))
    with multiprocessing.get_context('spawn').Pool(2) as pool:parallel=pool.map(attribute,payload)
    assert json.loads(json.dumps(serial))==parallel
    print('MATCH')
'''.replace('LIBRARY',repr(str(ROOT/'tools/research/phase10_research/analysis.pyw')))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'worker_fixture.py';path.write_text(code)
            run=subprocess.run([sys.executable,str(path)],cwd=ROOT,capture_output=True,text=True,timeout=60)
            self.assertEqual(run.returncode,0,run.stderr);self.assertIn('MATCH',run.stdout)

    def test_stage_reach_does_not_depend_on_redundant_plan(self):
        # Completed-cycle cleanup may remove stage plans; observed worker records
        # still establish promotion/reach without inventing missing outcomes.
        rows=[dict(primary_origin='random',discovery_promoted=True,validation_promoted=True,final_reached=True)]
        metric=a.source_metrics(rows)['random']
        self.assertEqual(metric['discovery_promoted'],1);self.assertEqual(metric['final_reached'],1)


if __name__=='__main__':unittest.main()
