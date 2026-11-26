"""Behavioral coverage for budget allocation, interactions and reusable workers."""
import contextlib
import copy
import csv
from datetime import datetime, timedelta
import io
import itertools
import json
import math
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import optimize
from optimizer_blocks import plan_block, update_block
from optimizer_candidates import SmartCandidateGenerator
from optimizer_learning import learn_interactions, interaction_importance
from optimizer_performance import CampaignWorkers

ROOT = Path(__file__).resolve().parents[1]


class AdaptiveSearchTests(unittest.TestCase):
    def test_cost_allocation_prefers_productive_groups_and_revisits_every_group(self):
        previous, chosen = {}, []
        groups = {'productive': ['x'], 'expensive': ['y']}
        for cycle in range(1, 41):
            plan = plan_block(groups, previous, cycle=cycle)
            group = plan['group']
            chosen.append(group)
            plan.update(candidate_ids=['probe'], reference_utility=.4)
            duration, utility = (1., .7) if group == 'productive' else (10., .42)
            records = [dict(candidate_id='probe', result={'utility': utility, 'closed_trades': 10,
                'total_profit_percent': 5., 'maximum_drawdown': -1.}, objective_score=1., duration=duration)]
            with patch('optimizer_blocks.profit_evidence', side_effect=lambda r: r['utility']):
                previous = update_block(plan, records, cycle)
            self.assertEqual(plan['global_fraction'], .4)
        self.assertGreater(chosen.count('productive'), chosen.count('expensive'))
        self.assertTrue(all('expensive' in chosen[i:i+5] for i in range(0, 35)))
        self.assertTrue(all('productive' in chosen[i:i+5] for i in range(0, 35)))

    def test_unknown_comparisons_stay_unknown_and_completed_update_is_idempotent(self):
        plan = plan_block({'a': ['x']}, cycle=1)
        plan.update(candidate_ids=['unobserved'], reference_utility=.4)
        original = copy.deepcopy(plan)
        result = update_block(plan, [], 1)
        self.assertEqual(plan, original)
        self.assertIsNone(result['outcome']['mean_gain'])
        self.assertEqual(result['allocation']['groups']['a']['observations'], 0)
        self.assertEqual(result['observed_finalists'], 0)
        self.assertEqual(update_block(result, [], 1), result)

    def test_pruned_unselected_winner_cannot_inflate_allocation_reward(self):
        plan = plan_block({'a': ['x']}, cycle=1)
        plan.update(candidate_ids=['probe'], reference_utility=.4)
        rows = [dict(candidate_id=k, result={'utility': u, 'closed_trades': 10,
                    'total_profit_percent': 5., 'maximum_drawdown': -1.}, objective_score=1., duration=1.)
                for k, u in [('probe', .4), ('lucky', 1.), ('ref', .4)]]
        with patch('optimizer_blocks.profit_evidence', side_effect=lambda r: r['utility']):
            result = update_block(plan, rows, 1)
        self.assertEqual(result['outcome']['mean_gain'], 0.)
        self.assertEqual(result['outcome']['group_service_seconds'], 1.)

    @staticmethod
    def interaction_rows(additive=False):
        grid = {'a': [False, True], 'b': [False, True], 'nuisance': list(range(64))}
        rows = [dict(candidate_id=f'c000001-{i:06d}', params=dict(a=a, b=b, nuisance=n),
                     learning_score=(float(a) + float(b)) if additive else float(a == b))
                for i, (a, b, n) in enumerate(itertools.product(grid['a'], grid['b'], grid['nuisance']))]
        return grid, rows

    def test_pure_interaction_is_found_despite_zero_main_effects(self):
        grid, rows = self.interaction_rows()
        report = learn_interactions(rows, grid)
        pair = next(p for p in report['pairs'] if p['parameters'] == ['a', 'b'])
        self.assertGreater(pair['strength'], .7)
        self.assertEqual(report, learn_interactions(rows, grid))
        self.assertLessEqual(report['pairs_tested'], 96)
        self.assertLessEqual(report['samples'], 2048)
        importance = interaction_importance({k: {'weight': 1/3} for k in grid}, report)
        self.assertGreater(importance['a']['weight'], importance['nuisance']['weight'])
        self.assertAlmostEqual(sum(v['weight'] for v in importance.values()), 1.)

    def test_additive_labels_and_duplicate_rows_do_not_manufacture_pair_evidence(self):
        grid, rows = self.interaction_rows(additive=True)
        report = learn_interactions(rows, grid)
        self.assertFalse(any(p['parameters'] == ['a', 'b'] for p in report['pairs']))
        repeated = [dict(params={'a': True, 'b': False, 'nuisance': 0}, learning_score=1.)] * 200
        self.assertEqual(learn_interactions(repeated, grid)['samples'], 1)
        self.assertFalse(learn_interactions(repeated, grid)['pairs'])

    def test_pair_mutations_preserve_local_scope_and_legacy_rng(self):
        adapter = SimpleNamespace(module=SimpleNamespace(), default_values=lambda tune: {'a': False, 'b': False},
                                  validate_candidate=lambda params: True, canonicalize_candidate=lambda p,b: p)
        grid = {'a': [False, True], 'b': [False, True]}
        pair = dict(parameters=['a', 'b'], strength=1.)
        generator = SmartCandidateGenerator(grid, strategy_adapter=adapter, parameter_interactions=[pair], seed=4)
        self.assertTrue(any(len(generator._coupled_mutation_keys(['a'])) == 2 for _ in range(20)))
        generator.mutable_keys = ('a',)
        self.assertTrue(all(generator._coupled_mutation_keys(['a']) == ['a'] for _ in range(20)))
        first = SmartCandidateGenerator(grid, strategy_adapter=adapter, seed=42)
        second = SmartCandidateGenerator(grid, strategy_adapter=adapter, seed=42, parameter_interactions=[])
        self.assertEqual(first.generate(4), second.generate(4))

    def test_legacy_resume_keeps_rotation_and_disables_new_interaction_policy(self):
        args = optimize.build_parser().parse_args([])
        optimize._restore_auto_resume_args(args, dict(config={'strategy': 'ma_strategy:ma_strategy'}, optimizer_features={}))
        self.assertEqual(args._search_learning_version, 0)
        args = optimize.build_parser().parse_args([])
        optimize._restore_auto_resume_args(args, dict(config={'strategy': 'ma_strategy:ma_strategy'},
            optimizer_features={'search_learning_version': 1}))
        self.assertEqual(args._search_learning_version, 1)
        options = {option for action in optimize.build_parser()._actions for option in action.option_strings}
        self.assertFalse(options.intersection({'--auto-block-policy', '--auto-interactions', '--auto-persistent-workers'}))

    @patch('ma_strategy.validate_parameter_grid', lambda grid: None)
    def test_auto_improvements_keep_the_existing_budget_and_resume_once(self):
        args = optimize.build_parser().parse_args([
            '--auto', '--auto-block-search', '--auto-tests', '8', '--auto-validation-top', '2',
            '--auto-stress-top', '1', '--auto-final-top', '1', '--auto-cycles', '1',
            '--auto-stress-start', '0', '--auto-validation-start', '20', '--auto-discovery-start', '30',
            '--auto-end', '60', '--workers', '1', '--excel-top', '0', '--log-every', '0'])
        def strategy(tune, start, end):
            monthly = .06 + tune['x'] / 1000
            return dict(score=80., closed_trades=120, liquidations=0, maximum_drawdown=-5.,
                        total_profit=100., total_profit_percent=100*((1+monthly)**12-1),
                        monthly_returns=[monthly]*12, calendar_months=12,
                        monthly_observed_months=12, monthly_full_months=12)
        with tempfile.TemporaryDirectory(dir=ROOT/'outputs/_tmp') as directory:
            args.output_dir = directory
            with patch('optimize._init_worker'), patch('optimize.ma_strategy', side_effect=strategy), \
                 contextlib.redirect_stdout(io.StringIO()):
                optimize.run_auto_optimization(args, grid={'x': list(range(20))})
                state = json.loads((Path(directory)/'auto_state.json').read_text())
                plan = state['block_search']
                with optimize._open_csv_text(optimize._resolve_csv_path(
                        Path(directory)/'cycles/cycle_000001/final_results.csv')) as handle:
                    final = list(csv.DictReader(handle))
                ids = {r['candidate_id'] for r in final}
                self.assertEqual(len(final), 1)
                self.assertFalse(any('reference' in cid for cid in ids))
                with optimize._open_csv_text(optimize._resolve_csv_path(
                        Path(directory)/'cycles/cycle_000001/discovery_results.csv')) as handle:
                    self.assertEqual(len(list(csv.DictReader(handle))), 8)
                audit_cost = sum(r.get('evaluations_executed', 0) for name, r in state['compute_budget'].items()
                                 if ':robustness_' in name)
                self.assertLessEqual(audit_cost, 50)
                self.assertEqual(state['total_evaluations'], 12 + audit_cost)
                args.resume = True
                optimize.run_auto_optimization(args, grid={'x': list(range(20))})
                resumed = json.loads((Path(directory)/'auto_state.json').read_text())
            self.assertEqual(resumed['block_search'], plan)
            self.assertEqual(resumed['total_evaluations'], state['total_evaluations'])
            self.assertFalse((Path(directory)/'SEARCH_DECISIONS.md').exists())
            self.assertFalse((Path(directory)/'parameter_interactions.json').exists())

    @patch('ma_strategy.validate_parameter_grid', lambda grid: None)
    def test_normal_smart_learns_from_all_outcomes_without_changing_test_budget(self):
        args = optimize.build_parser().parse_args(['--mode', 'smart', '--tests', '96', '--batch-size', '16',
            '--workers', '1', '--excel-top', '0', '--log-every', '0', '--start', '0', '--end', '60'])
        observed = []
        class RecordingGenerator(SmartCandidateGenerator):
            def learn_from(self, records, iteration=1):
                super().learn_from(records, iteration)
                observed.append((len(records), dict(self.parameter_importance),
                                 any(r['objective_score'] < 0 for r in records)))
        def strategy(tune, start, end):
            monthly = .002 + tune['x'] * .003
            return dict(score=80., closed_trades=120, liquidations=0, maximum_drawdown=-5.,
                total_profit=100., total_profit_percent=100*((1+monthly)**12-1),
                monthly_returns=[monthly]*12, calendar_months=12,
                monthly_observed_months=12, monthly_full_months=12)
        with tempfile.TemporaryDirectory(dir=ROOT/'outputs/_tmp') as directory:
            args.output_dir = directory
            with patch('optimize._init_worker'), patch('optimize.ma_strategy', side_effect=strategy) as evaluate, \
                 patch('optimize.SmartCandidateGenerator', RecordingGenerator), contextlib.redirect_stdout(io.StringIO()):
                optimize.run_optimization(args, grid={'x': list(range(32)), 'noise': list(range(32))})
            self.assertEqual(evaluate.call_count, 96)
            with (Path(directory)/'optimization_results.csv').open(newline='', encoding='utf-8') as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 96)
            self.assertEqual(len({(r['x'], r['noise']) for r in rows}), 96)
            self.assertEqual(json.loads((Path(directory)/'parameter_profile.json').read_text())['search_learning_version'], 1)
        self.assertEqual(observed[-1][0], 80)
        self.assertTrue(observed[-1][2])
        self.assertGreater(observed[-1][1]['x'], observed[-1][1]['noise'])

    def test_existing_smart_generator_learns_hidden_pairs_directly(self):
        grid, rows = self.interaction_rows()
        adapter = SimpleNamespace(module=SimpleNamespace(), default_values=lambda tune: {k:v[0] for k,v in grid.items()},
                                  validate_candidate=lambda params: True, canonicalize_candidate=lambda p,b: p)
        generator = SmartCandidateGenerator(grid, strategy_adapter=adapter)
        generator.learn_from(rows)
        self.assertTrue(any(p['parameters'] == ['a', 'b'] for p in generator.parameter_interactions))


class PersistentWorkerTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'outputs/_tmp').mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT/'outputs/_tmp')
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)/'candles.csv'
        with self.data.open('w', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['Open time', 'Close time', 'Open', 'High', 'Low', 'Close', 'Volume'])
            for i in range(900):
                stamp = datetime(2025, 1, 1) + timedelta(minutes=15*i)
                price = 100 + math.sin(i/12) * 3 + i/200
                writer.writerow([stamp.isoformat(), (stamp+timedelta(minutes=15)-timedelta(milliseconds=1)).isoformat(),
                                 price, price+1, price-1, price+.1, 100.])
        env = patch.dict(os.environ, {'BTE_DATA_FILE': str(self.data), 'BTE_TIMEFRAME': '15m'})
        env.start()
        self.addCleanup(env.stop)

    def test_reused_process_matches_serial_across_ranges_warmup_and_monthly_capture(self):
        manager = CampaignWorkers()
        self.addCleanup(manager.close)
        for start, end, warmup, detail in [(0, 300, 0, False), (100, 500, 100, True), (0, 300, 0, False)]:
            initargs = (start, end, {}, True, True, 'example', detail, warmup, None)
            context = (json.dumps(initargs, sort_keys=True), initargs)
            tasks = [('a', {'period': 2}), ('b', {'period': 5})]
            actual = list(manager.evaluate(optimize._evaluate_persistent_auto_task, tasks, context, 1, 1))
            for cid, params, metrics, _, error, began, finished in actual:
                expected = optimize._evaluate_candidate(cid, params, {}, start, end, True, 'example', detail, warmup)
                self.assertIsNone(error)
                self.assertIsNone(expected[4])
                for key in ('score', 'closed_trades', 'total_profit', 'maximum_drawdown', 'total_fees', 'monthly_returns'):
                    self.assertEqual(metrics.get(key), expected[2].get(key), key)
                self.assertTrue(began and finished)
        self.assertEqual(manager.report['pools_created'], 1)
        self.assertEqual(len(manager.report['worker_pids']), 1)
        self.assertEqual(manager.report['worker_tasks'], 6)
        self.assertEqual(manager.report['context_activations'], 3)
        manager.close()
        self.assertIsNone(manager.pool)

    def test_indicator_cache_budget_and_eviction_preserve_computed_values(self):
        import numpy as np
        import ma_strategy as ma
        with patch.object(ma, '_INDICATOR_CACHE', {kind: type(bucket)() for kind, bucket in ma._INDICATOR_CACHE.items()}), \
             patch.object(ma, '_INDICATOR_CACHE_LRU', type(ma._INDICATOR_CACHE_LRU)()), \
             patch.object(ma, '_INDICATOR_CACHE_MAX_BYTES', 128):
            before = ma.optimizer_cache_info()
            a = ma._get_cached_indicator('ema', 'range-a', 'v2-full', lambda: np.arange(16, dtype=float))
            again = ma._get_cached_indicator('ema', 'range-a', 'v2-full', lambda: self.fail('cache hit rebuilt'))
            self.assertIs(a, again)
            b = ma._get_cached_indicator('ma', 'range-b', 'v2-full', lambda: np.arange(16, dtype=float)+1)
            np.testing.assert_array_equal(a, np.arange(16, dtype=float))
            np.testing.assert_array_equal(b, np.arange(16, dtype=float)+1)
            after = ma.optimizer_cache_info()
            self.assertLessEqual(after['indicator_payload_bytes'], 128)
            self.assertEqual(after['indicator_cache_hits'] - before['indicator_cache_hits'], 1)
            self.assertGreater(after['indicator_cache_evictions'] - before['indicator_cache_evictions'], 0)

    def test_reused_worker_clears_previous_risk_stop_policy(self):
        manager = CampaignWorkers()
        self.addCleanup(manager.close)
        observations = []
        for limit in (1e-8, None):
            # This fixture's first candles rise; enter on its descending leg
            # so the risk-stop branch actually receives a drawdown observation.
            initargs = (25, 125, {}, True, True, 'example', False, 0, limit)
            context = (json.dumps(initargs, sort_keys=True), initargs)
            result = list(manager.evaluate(optimize._evaluate_persistent_auto_task,
                [('one', {'period': 3})], context, 1, 1))[0]
            self.assertIsNone(result[4])
            observations.append(result[2])
        self.assertEqual(observations[0].get('evaluation_status'), 'EARLY_REJECTED')
        self.assertNotIn(observations[1].get('evaluation_status'), ('EARLY_REJECTED', 'HARD_REJECTED'))
        self.assertEqual(observations[1]['closed_trades'], 1)

    def test_scalar_list_cache_is_bounded_without_rescanning_candles_on_hit(self):
        import ma_strategy as ma
        with patch.object(ma, '_INDICATOR_CACHE', {kind: type(bucket)() for kind, bucket in ma._INDICATOR_CACHE.items()}), \
             patch.object(ma, '_INDICATOR_CACHE_LRU', type(ma._INDICATOR_CACHE_LRU)()), \
             patch.object(ma, '_INDICATOR_CACHE_MAX_BYTES', 1024):
            values = ma._get_cached_indicator('ma', 'range', 'one', lambda: list(range(16)))
            with patch.object(ma, '_indicator_bytes', side_effect=AssertionError('rescanned candles')):
                self.assertIs(ma._get_cached_indicator('ma', 'range', 'one', lambda: []), values)
                self.assertGreater(ma.optimizer_cache_info()['indicator_payload_bytes'], 0)
            ma._get_cached_indicator('ema', 'range', 'two', lambda: list(range(16)))
            self.assertLessEqual(ma.optimizer_cache_info()['indicator_payload_bytes'], 1024)
            self.assertNotIn(('range', 'one'), ma._INDICATOR_CACHE['ma'])

    def test_optional_cache_diagnostic_failure_cannot_fail_an_evaluation(self):
        evaluation = ('one', {}, {'score': 1., 'closed_trades': 1}, .01, None, 'start', 'end')
        module = SimpleNamespace(optimizer_cache_info=lambda: (_ for _ in ()).throw(ValueError('diagnostic')))
        with patch.object(optimize, '_PERSISTENT_WORKER_CONTEXT', None, create=True), \
             patch.object(optimize, '_init_worker'), \
             patch.object(optimize, '_adapter_from_spec', return_value=SimpleNamespace(module=module)), \
             patch.object(optimize, '_evaluate_auto_task', return_value=evaluation):
            actual, telemetry = optimize._evaluate_persistent_auto_task(
                (('context', (0, 100, {}, True, True, 'example', False, 0, None)), ('one', {})))
        self.assertEqual(actual, evaluation)
        self.assertEqual(telemetry['cache_telemetry_errors'], 1)


if __name__ == '__main__':
    unittest.main()
