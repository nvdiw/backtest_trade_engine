"""Small counterexamples for silent optimizer correctness failures."""
import contextlib
import copy
import csv
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import optimize
from optimizer_learning import _finite_number, _record_comparable_score, _surrogate_target
from optimizer_neighborhood import execution_cost_cases, robustness_evidence
from optimizer_selection import prefer_monthly_stability
from tests.test_auto_stability import result, observation

SPEC = 'tests.fixtures.stability_native:run'


class NumericAndSelectionAuditTests(unittest.TestCase):
    def test_generated_run_scripts_do_not_change_research_code_identity(self):
        from market_data_audit import build_run_fingerprints, fingerprint_code
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / 'market.csv'
            data.write_text('data', encoding='utf-8')
            code = root / 'strategy.py'
            code.write_text('value = 1', encoding='utf-8')
            before = build_run_fingerprints(data, root, {}, code_root=root)
            generated = root / 'outputs' / 'verification' / 'run.py'
            generated.parent.mkdir(parents=True)
            generated.write_text('print(1)', encoding='utf-8')
            after = build_run_fingerprints(data, root, {}, code_root=root)
            self.assertEqual(before.code_sha256, after.code_sha256)
            explicit = fingerprint_code(generated)
            generated.write_text('print(2)', encoding='utf-8')
            self.assertNotEqual(explicit, fingerprint_code(generated))
            code.write_text('value = 2', encoding='utf-8')
            self.assertNotEqual(before.code_sha256,
                build_run_fingerprints(data, root, {}, code_root=root).code_sha256)

    def test_failed_observation_cannot_supply_selection_or_learning_score(self):
        row = dict(error='backend timed out', objective_score=90., time_normalized_score=90., learning_score=.9)
        self.assertIsNone(_record_comparable_score(row))
        self.assertIsNone(_surrogate_target(row))
        self.assertEqual(_surrogate_target(dict(error=None, objective_score=-20.)), -20.)

    def test_unrepresentable_numeric_payload_is_unknown_not_a_campaign_crash(self):
        self.assertIsNone(_finite_number(10 ** 1000))

    def test_monthly_preference_is_not_compounded_when_applied_twice(self):
        row = dict(robust_score=80., stability_policy_version=1,
                   stage_metrics={s: result() for s in optimize.AUTO_STAGE_ORDER})
        prefer_monthly_stability(row)
        once = row['robust_score']
        prefer_monthly_stability(row)
        self.assertEqual(row['robust_score'], once)
        row['pre_robustness_score'] = once
        row['robustness_audit'] = {'penalty': 7.}
        row['robust_score'] -= 7.
        prefer_monthly_stability(row)
        self.assertEqual(row['robust_score'], once - 7.)
        row['robust_score'] = -float('inf')
        prefer_monthly_stability(row)
        self.assertEqual(row['robust_score'], -float('inf'))

    def test_error_only_stage_cannot_export_a_provisional_best(self):
        self.assertIsNone(optimize._auto_stage_best([dict(error='failed', result={'score': 99}, objective_score=99)]))

    def test_equivalent_cost_environments_are_not_two_independent_stress_cases(self):
        baseline = dict(fee_rate=.0005, slippage_rate=.0001)
        declared = {'a': {'fee_rate': .0007},
                    'duplicate': {'fee_rate': .0007, 'slippage_rate': .0001},
                    'b': {'fee_rate': .001}}
        cases = execution_cost_cases(declared, baseline)
        self.assertEqual([r['name'] for r in cases], ['a', 'b'])

    def test_repeated_same_cost_case_cannot_receive_complete_pass(self):
        center = observation('base', dict(period=1, fee_rate=.0005))
        case = dict(name='a', overrides={'fee_rate': .0007})
        row = observation('cost', dict(period=1, fee_rate=.0007))
        evidence = robustness_evidence(center, [center], [(case, row), ({**case, 'name': 'duplicate'}, row)])
        self.assertNotEqual(evidence['status'], 'PASS')


class CheckpointAndCacheAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.args = optimize.build_parser().parse_args(['--strategy', SPEC, '--auto', '--workers', '1',
            '--excel-top', '0', '--log-every', '0', '--output-dir', str(self.root)])
        self.base = dict(period=1, fee_rate=.0005, slippage_rate=.0001, optimize=False)
        self.context = {'bounds': ['0', '60'], 'warmup': 0, 'monthly_detail': False, 'execution': 'same'}
        self.state = dict(cycle=1, stage='discovery', stage_completed=1, total_evaluations=1,
            config=dict(strategy=SPEC, parameter_grid={'period': [1, 2, 3]}, base_tune=self.base,
                        indicator_warmup=False, ranges={'final': [0, 100], 'discovery': [0, 60]}),
            optimizer_features={}, compute_budget={'1:discovery': {'observation_context': self.context}})
        self.folder = self.root / 'cycles' / 'cycle_000001'
        self.folder.mkdir(parents=True)
        self.candidate = dict(candidate_id='c000001-000001', params={'period': 1})

    def write_source(self, params=None, start=0, end=60):
        params = params or self.candidate['params']
        financial = result()
        row = optimize._auto_result_row(('period',), self.candidate['candidate_id'], 1, 'discovery', start, end,
            {**self.base, **params}, financial, .01, optimize._objective_score(financial), None,
            time_normalized_score=optimize._objective_score(financial), range_candles=end-start)
        with (self.folder / 'discovery_results.csv').open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=optimize._auto_stage_fieldnames(('period',)))
            writer.writeheader()
            writer.writerow(row)

    def test_cache_compares_execution_fields_outside_the_search_grid(self):
        self.write_source()
        requested = [dict(candidate_id='new', params={'period': 1, 'fee_rate': .001})]
        reused = optimize._reuse_scheduled_observations(self.args, self.state, 2, 'validation', requested,
                                                      self.context, self.base)
        self.assertNotIn('new', reused)
        same = [dict(candidate_id='same', params={'period': 1})]
        reused = optimize._reuse_scheduled_observations(self.args, self.state, 2, 'validation', same,
                                                      self.context, self.base)
        self.assertIn('same', reused)

    def test_checkpoint_must_not_relabel_a_saved_result_as_another_parameter(self):
        self.write_source()
        requested = [{**self.candidate, 'params': {'period': 2}}]
        with self.assertRaises(ValueError):
            optimize._read_auto_stage_records(self.folder / 'discovery_results.csv', requested,
                                             optimize._adapter_from_args(self.args), self.base)

    def test_grid_resume_rejects_conflicting_parameter_payloads(self):
        path = self.root / 'optimization_results.csv'
        row = optimize._result_row(('period',), 1, self.base, result(), .001, objective_score=80.)
        row['period'] = 2
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=optimize._result_fieldnames(('period',)))
            writer.writeheader()
            writer.writerow(row)
        with self.assertRaises(ValueError):
            optimize._read_resume_records(path, {'period': [1, 2, 3]}, self.base,
                                          optimize._adapter_from_args(self.args))

    def test_smart_resume_rejects_changed_evaluation_window(self):
        self.args.auto = False
        self.args.mode = 'smart'
        self.args.tests = 1
        self.args.start, self.args.end = '0', '60'
        def evaluate(cid, params, *unused, **options):
            return cid, params, result(), .001, None
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                patch('optimize._evaluate_candidate', side_effect=evaluate):
            optimize.run_optimization(self.args, grid={'period': [1, 2, 3]})
            self.args.resume = True
            with patch('optimize._evaluate_candidate', side_effect=AssertionError('completed test repeated')):
                optimize.run_optimization(self.args, grid={'period': [1, 2, 3]})
            self.args.end, self.args.resume = '70', True
            with self.assertRaises(ValueError):
                optimize.run_optimization(self.args, grid={'period': [1, 2, 3]})

    def test_history_reader_with_unknown_base_checks_candidate_keys_without_inventing_defaults(self):
        self.write_source()
        rows = optimize._read_auto_stage_records(self.folder / 'discovery_results.csv', [self.candidate])
        self.assertEqual(rows[0]['params'], self.candidate['params'])
        with self.assertRaises(ValueError):
            optimize._read_auto_stage_records(self.folder / 'discovery_results.csv',
                                             [{**self.candidate, 'params': {'period': 3}}])

    def test_checkpoint_must_not_reuse_the_same_id_on_a_different_date_range(self):
        self.write_source()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
            optimize._run_auto_stage(self.args, 1, 'discovery', [self.candidate], 0, 70, self.base,
                self.folder, self.state, self.root / 'auto_state.json')

    def test_halving_resume_remembers_candidates_already_screened_for_this_horizon(self):
        candidates = [self.candidate, dict(candidate_id='c000001-000002', params={'period': 2})]
        optimize._write_candidate_plan(self.folder / 'discovery_pool_candidates.json', 1, 'discovery_pool', candidates)
        optimize._write_candidate_plan(self.folder / 'discovery_candidates.json', 1, 'discovery', candidates[:1])
        self.state['optimizer_features']['halving_rungs'] = 1
        self.state['horizon_search'] = {'cycles': {'1': {'ranges': {'discovery': [0, 60]}}}}
        optimize._write_json(self.root / 'auto_state.json', self.state)
        with contextlib.redirect_stdout(io.StringIO()):
            seen = optimize._load_auto_seen(self.root, ('period',), [0, 60])
        self.assertEqual(seen, {(1,), (2,)})

    @patch('ma_strategy.validate_parameter_grid', lambda grid: None)
    def test_halving_four_cycle_restart_preserves_selected_plans_and_counts(self):
        from tests.test_auto_horizons import automatic_args, market_index, profitable
        def execute(name, stop=False):
            root = self.root / name
            args = automatic_args(root, cycles=4, tests=12)
            args.auto_halving_rungs = 1
            calls, interrupted = [], False
            original = optimize._evaluate_candidate
            def evaluate(cid, params, *positional, **options):
                nonlocal interrupted
                if stop and cid.startswith('c000002-') and not interrupted:
                    interrupted = True
                    raise KeyboardInterrupt
                calls.append((cid, str(positional[1]), str(positional[2])))
                return original(cid, params, *positional, **options)
            with patch('optimize._evaluate_candidate', side_effect=evaluate):
                optimize.run_auto_optimization(args, grid={'x': list(range(100))})
                if stop:
                    self.assertTrue(interrupted)
                    args.resume = True
                    optimize.run_auto_optimization(args, grid={'x': list(range(100))})
            return optimize._load_json(root / 'auto_state.json'), calls
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._bound_index', side_effect=market_index), \
                patch('optimize._maximum_candidate_warmup', return_value=0), patch('optimize._init_worker'), \
                patch('optimize.ma_strategy', side_effect=profitable), \
                patch('optimize._run_random_window_audit', return_value=None):
            fresh, left_calls = execute('fresh')
            resumed, right_calls = execute('resumed', stop=True)
        for cycle in range(1, 5):
            relative = Path('cycles') / f'cycle_{cycle:06d}' / 'discovery_pool_candidates.json'
            self.assertEqual(optimize._read_candidate_plan(self.root / 'fresh' / relative),
                             optimize._read_candidate_plan(self.root / 'resumed' / relative))
        self.assertEqual(fresh['total_evaluations'], resumed['total_evaluations'])
        self.assertEqual(len(left_calls), len(right_calls))

    def test_frozen_market_data_cannot_change_silently_while_a_campaign_runs(self):
        path = self.root / 'candles.csv'
        path.write_text('original data', encoding='utf-8')
        self.state['config']['data_file'] = str(path)
        self.state['temporal_fingerprints'] = {'data_sha256': optimize.fingerprint_data(path)}
        path.write_text('different data', encoding='utf-8')
        def evaluate(cid, params, *unused):
            return cid, params, result(), .001, None
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                patch('optimize._evaluate_candidate', side_effect=evaluate), self.assertRaises(ValueError):
            optimize._run_auto_stage(self.args, 1, 'discovery', [self.candidate], 0, 60, self.base,
                self.folder, self.state, self.root / 'auto_state.json')

    def test_touching_unchanged_data_is_safe_but_midstage_change_is_not_journaled(self):
        path = self.root / 'candles.csv'
        path.write_text('original', encoding='utf-8')
        self.state['config']['data_file'] = str(path)
        self.state['temporal_fingerprints'] = {'data_sha256': optimize.fingerprint_data(path)}
        optimize._verify_auto_data(self.args, self.state)
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        optimize._verify_auto_data(self.args, self.state)
        def evaluate(cid, params, *unused):
            path.write_text('mutated', encoding='utf-8')
            return cid, params, result(), .001, None
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                patch('optimize._evaluate_candidate', side_effect=evaluate), self.assertRaises(ValueError):
            optimize._run_auto_stage(self.args, 1, 'discovery', [self.candidate], 0, 60, self.base,
                self.folder, self.state, self.root / 'auto_state.json')
        with (self.folder / 'discovery_results.csv').open(newline='', encoding='utf-8') as handle:
            self.assertEqual(list(csv.DictReader(handle)), [])

    @patch('ma_strategy.validate_parameter_grid', lambda grid: None)
    def test_runtime_failure_is_recorded_as_failed_and_can_resume(self):
        from tests.test_auto_horizons import automatic_args, market_index, profitable
        args = automatic_args(self.root, cycles=1, tests=4)
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._bound_index', side_effect=market_index), \
                patch('optimize._init_worker'), patch('optimize._run_auto_stage', side_effect=RuntimeError('test fault')):
            with self.assertRaisesRegex(RuntimeError, 'test fault'):
                optimize.run_auto_optimization(args, grid={'x': list(range(10))})
        state = optimize._load_json(self.root / 'auto_state.json')
        self.assertEqual(state['status'], 'failed')
        self.assertEqual(state['failure']['type'], 'RuntimeError')
        args.resume = True
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._bound_index', side_effect=market_index), \
                patch('optimize._init_worker'), patch('optimize.ma_strategy', side_effect=profitable), \
                patch('optimize._run_random_window_audit', return_value=None):
            optimize.run_auto_optimization(args, grid={'x': list(range(10))})
        state = optimize._load_json(self.root / 'auto_state.json')
        self.assertEqual(state['status'], 'completed')
        self.assertNotIn('failure', state)

    def test_resume_rejects_an_audit_plan_whose_center_no_longer_matches_the_finalist(self):
        params = self.candidate['params']
        raw = observation(self.candidate['candidate_id'], params)
        finalist = dict(candidate_id=raw['candidate_id'], params=params, robust_score=80.,
                        stage_metrics={s: copy.deepcopy(raw['result']) for s in optimize.AUTO_STAGE_ORDER})
        policy = dict(version=1, top=5, neighbors=8, tests_per_center=10, maximum_tests=50,
                      cost_scenarios={'a': {'fee_rate': .0007}, 'b': {'fee_rate': .001}})
        self.state['robustness_policy'] = policy
        grid = self.state['config']['parameter_grid']
        plan = dict(version=1, fingerprint=optimize.fingerprint_config(dict(policy=policy, bounds=[0, 100], grid=grid, base=self.base)),
            range=[0, 100], planned_tests=0, centers=[dict(candidate_id=raw['candidate_id'], params={'period': 2}, rank=1,
            neighbors=[], costs=[], warmup=0, replay_center=False, original=self.base)])
        optimize._write_json(self.folder / 'robustness_plan.json', plan)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
            optimize._audit_auto_robustness(self.args, [finalist], [raw], grid, self.base, 1,
                self.folder, self.state, self.root / 'auto_state.json')


if __name__ == '__main__':
    unittest.main()
