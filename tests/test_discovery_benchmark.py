"""Offline experiments never replace production gates or infer missing labels."""
import contextlib
import copy
import csv
import io
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from discovery_benchmark import (audit_cycle, campaign_repetition, cohort_metrics, distribution, load_campaign,
    near_duplicates, rank_correlation, region, replay, select_experiment, signature,
    source_productivity)
from tools.benchmark_discovery import window_study, write_report


def row(i, **changes):
    params = {'period': i + 1}
    return dict(candidate_id=str(i), signature=signature(params), params=params,
                source='global', score=float(i), duration=2., uncertainty=None,
                temporal_status=None, **changes)


def cycle():
    rows = [row(i) for i in range(20)]
    return dict(cycle='cycle_000001', metadata={}, grid={'period': list(range(1,21))},
        stages={'discovery_rung_01':rows, 'discovery_rung_02':rows[10:],
                'discovery':rows[10:], 'validation':rows[10:], 'final':rows[17:]})


class DiscoveryBenchmarkTests(unittest.TestCase):
    def test_worker_time_quantiles_and_funnel_accounting(self):
        a, b, c = row(0), row(1), row(2)
        b.update(signature=a['signature'], reused_from='0', duration=0)
        c.update(score=None, error='worker failed', duration=4)
        metrics = cohort_metrics([a,b,c], [a], wall_seconds=5)
        self.assertEqual((metrics['entering'],metrics['evaluations'],metrics['duplicate_reused']), (3,2,1))
        self.assertEqual(metrics['worker_seconds'],6)
        self.assertEqual(metrics['duration_seconds']['median'],3)
        self.assertAlmostEqual(metrics['duration_seconds']['p90'],3.8)
        self.assertEqual(metrics['selection_pressure'],0)
        self.assertEqual(metrics['rejected_or_ineligible'],1)
        self.assertIsNone(metrics['estimated_avoidable_evaluations'])
        self.assertIsNone(metrics['canonical_unique'])

    def test_source_productivity_unknown_robust_not_failure(self):
        stages = cycle()['stages']
        metrics = source_productivity(stages)['global']
        self.assertEqual(metrics['unique'],20)
        self.assertEqual(metrics['evaluated'],53)
        self.assertEqual(metrics['validation'],10)
        self.assertEqual(metrics['finalists'],3)
        self.assertIsNone(metrics['robust_accepted'])
        stages['final'][0]['temporal_status'] = 'ACCEPT'
        self.assertEqual(source_productivity(stages)['global']['robust_accepted'],1)

    def test_baseline_replay_keeps_observed_labels(self):
        result = replay(cycle())
        self.assertEqual(result['baseline_evaluations'],40)
        self.assertEqual(result['experiment_observed_evaluations'],40)
        self.assertEqual(result['validation_recall'],1)
        self.assertEqual(result['finalist_recall'],1)
        self.assertIsNone(result['robust_candidate_recall'])
        self.assertFalse(result['production_enabled'])
        adaptive=replay(cycle(),adaptive=True)
        self.assertEqual(adaptive['actual_fraction'],1.)
        saturated=cycle(); saturated['grid']={}
        adaptive=replay(saturated,adaptive=True)
        self.assertEqual(adaptive['actual_fraction'],.8)
        self.assertEqual(adaptive['selection']['exploration_floor'],.2)

    def test_missing_survivor_cost_and_outcome_are_unknown(self):
        result = replay(cycle(),.8)
        self.assertGreater(result['unknown_outcome_fraction'],0)
        self.assertGreater(result['unknown_next_stage_fraction'],0)
        self.assertIsNone(result['total_experiment_worker_seconds'])
        self.assertIsNone(result['total_worker_reduction_percent'])
        self.assertIsNone(result['robust_region_recall'])

    def test_skip_rung_is_conditional_survival_not_causal_recall(self):
        result = replay(cycle(), skip_stage='discovery_rung_02')
        self.assertEqual(result['experiment_observed_evaluations'],30)
        self.assertEqual(result['finalist_recall'],1)
        self.assertIn('conditional',result['scope'])

    def test_explicit_temporal_labels_enable_proxy_recall_only(self):
        data = cycle()
        data['stages']['final'][0]['temporal_status']='ACCEPT'
        result = replay(data)
        self.assertEqual(result['robust_candidate_recall'],1)
        self.assertEqual(result['robust_region_recall'],1)
        self.assertIn('proxy',result['robust_regions_scope'])

    def test_mixed_selection_deterministic_order_independent_and_random_floor(self):
        rows = cycle()['stages']['discovery_rung_01']
        chosen, meta = select_experiment(rows,10,{'period':list(range(1,21))},7)
        reordered, _ = select_experiment(list(reversed(rows)),10,{'period':list(range(1,21))},7)
        self.assertEqual(chosen,reordered)
        shuffled=sorted(rows,key=lambda r:r['candidate_id'])
        random.Random(7).shuffle(shuffled)
        self.assertEqual(chosen[:2], shuffled[:2])
        self.assertEqual(meta['random_reserved'],2)
        self.assertEqual(len({r['candidate_id'] for r in chosen}),10)
        with self.assertRaises(ValueError): select_experiment(rows,10,{},exploration_floor=0)

    def test_selection_never_reads_downstream_labels_or_mutates_pool(self):
        rows=cycle()['stages']['discovery_rung_01']
        original=copy.deepcopy(rows)
        chosen,_=select_experiment(rows,8,{})
        self.assertEqual(rows,original)
        for r in rows: r['temporal_status']='REJECT'
        after,_=select_experiment(rows,8,{})
        self.assertEqual([r['candidate_id'] for r in chosen],[r['candidate_id'] for r in after])

    def test_categorical_distance_never_interpolates(self):
        rows=[row(0),row(1)]
        rows[0]['params']={'mode':'a'}; rows[1]['params']={'mode':'b'}
        grid={'mode':list('abcdefghijklmnopqrst')}
        self.assertNotEqual(region(rows[0]['params'],grid),region(rows[1]['params'],grid))
        metrics=near_duplicates(rows,grid)
        self.assertEqual(metrics['parameter_distance']['median'],1)
        self.assertEqual(metrics['near_pairs'],0)

    def test_near_duplicate_differences_are_analytics_only(self):
        rows=[row(0),row(1)]
        original=copy.deepcopy(rows)
        metrics=near_duplicates(rows,{'period':list(range(1,21))})
        self.assertEqual(metrics['near_pairs'],1)
        self.assertEqual(metrics['parameter_differences'],[('period',1)])
        self.assertIsNone(metrics['robust_disagreement'])
        self.assertEqual(rows,original)

    def test_rank_ties_missing_and_distribution(self):
        self.assertAlmostEqual(rank_correlation([(1,3),(2,2),(3,1)]),-1)
        self.assertIsNone(rank_correlation([(None,1),(2,2)]))
        self.assertIsNone(rank_correlation([(1,1)]*3))
        self.assertIsNone(distribution([None,float('nan')])['median'])

    def test_load_only_completed_cycles_historical_identity_and_reuse(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            write_report(root/'auto_state.json', dict(cycles_completed=1,
                config={'base_tune':{'period':99},'parameter_grid':{'period':[1,2]}}))
            write_report(root/'candidate_catalog.json',[{'candidate_id':'a','decision':'ACCEPT'}])
            for n in (1,2):
                folder=root/'cycles'/f'cycle_{n:06d}'; folder.mkdir(parents=True)
                with (folder/'discovery_results.csv').open('w',newline='') as f:
                    writer=csv.DictWriter(f,fieldnames=['candidate_id','parameters_json','objective_score','duration_s'])
                    writer.writeheader()
                    writer.writerow(dict(candidate_id='a',parameters_json='{"period":1}',objective_score=4,duration_s=2))
                    writer.writerow(dict(candidate_id='b',parameters_json='{"period":1}',objective_score=4,duration_s=0))
                write_report(folder/'discovery_reuse.json',dict(aliases={'a':['b']}))
            data=load_campaign(root)
            self.assertEqual(len(data),1)
            self.assertEqual(data[0]['stages']['discovery'][0]['params'],{'period':1})
            self.assertIsNone(data[0]['stages']['discovery'][0]['temporal_status'])
            self.assertEqual(cohort_metrics(data[0]['stages']['discovery'])['evaluations'],1)

    def test_instrumentation_policy_isolation_and_information_scope(self):
        report=audit_cycle(cycle())
        self.assertEqual(report['stages']['discovery']['selection_pressure'],0)
        self.assertIn('Survivor-conditioned',report['information']['discovery']['scope'])
        self.assertTrue(all(not e['production_enabled'] for e in report['experiments']))
        # No importing or registering the offline tool in the production CLI.
        source=Path('optimize.py').read_text(encoding='utf-8')
        self.assertNotIn('discovery_benchmark',source)
        self.assertNotIn('benchmark_discovery',source)

    def test_cross_cycle_repetition_is_analytics_not_cache_authorization(self):
        first=cycle(); second=copy.deepcopy(first); second['cycle']='cycle_000002'
        metrics=campaign_repetition([first,second])
        self.assertEqual(metrics['stored_identity_same_window_repeats'],40)
        self.assertEqual(metrics['repeat_worker_seconds'],80)
        self.assertEqual(metrics['cycle_region_novelty'][1]['new_regions'],0)
        self.assertIsNone(metrics['provably_avoidable_evaluations'])

    def test_window_checkpoint_interrupt_resume_equivalent_and_fingerprint_guard(self):
        from strategy_adapter import resolve_strategy, StrategyAdapter
        from tests.test_example_strategy import write_fixture
        from tests.test_optimizer_temporal import metrics
        adapter=resolve_strategy('example')
        def evaluate(instance, **kwargs):
            return metrics(profit=kwargs['tune']['period'])
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp); data=root/'candles.csv'; write_fixture(data)
            common=dict(spec='example',data_file=data,timeframe='1m',count=3,
                        full_days=.002,validation_days=.001)
            calls=0
            def interrupted(instance, **kwargs):
                nonlocal calls
                calls+=1
                if calls==4: raise KeyboardInterrupt()
                return evaluate(instance,**kwargs)
            with patch.object(StrategyAdapter,'evaluate',interrupted):
                with self.assertRaises(KeyboardInterrupt): window_study(output_dir=root/'resumed',**common)
            self.assertEqual(sum(len(v) for v in json.loads((root/'resumed/observations.json').read_text()).values()),3)
            with patch.object(StrategyAdapter,'evaluate',evaluate) as worker:
                resumed=window_study(output_dir=root/'resumed',**common)
                fresh=window_study(output_dir=root/'fresh',**common)
            self.assertTrue(resumed['resumed'])
            def semantic_rows(folder):
                saved=json.loads((folder/'observations.json').read_text())
                for rows in saved.values():
                    for r in rows.values(): r.pop('duration')
                return saved
            self.assertEqual(semantic_rows(root/'resumed'),semantic_rows(root/'fresh'))
            self.assertEqual(resumed['manifest'],fresh['manifest'])
            with patch.object(StrategyAdapter,'evaluate',side_effect=AssertionError('cached rows must not run')):
                cached=window_study(output_dir=root/'resumed',**common)
            self.assertEqual(resumed['experiments'],cached['experiments'])
            with self.assertRaisesRegex(ValueError,'identity changed'):
                window_study(output_dir=root/'resumed',**{**common,'seed':99})

    def test_ma_pulse_use_same_generic_metadata_and_seeded_pool(self):
        from strategy_adapter import resolve_strategy
        from optimizer_candidates import SmartCandidateGenerator
        from optimizer_discovery import canonical_groups
        for name,timeframe in [('ma','15m'),('pulse','1m')]:
            adapter=resolve_strategy(name)
            grid=adapter.discovered_profiles(timeframe)['focused']
            pools=[SmartCandidateGenerator(grid,seed=42,strategy_adapter=adapter).generate(4) for _ in range(2)]
            self.assertEqual(pools[0],pools[1])
            candidates=[dict(candidate_id=str(i),params=p) for i,p in enumerate(pools[0])]
            for group in canonical_groups(candidates,adapter,{}):
                self.assertTrue(group)


if __name__ == '__main__':
    unittest.main()
