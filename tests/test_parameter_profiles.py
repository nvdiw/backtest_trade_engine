"""Profile authority and changed-experiment boundary regressions."""
import contextlib
import io
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch

import optimize
from campaign_transfer import prepare_transfer
from optimizer_candidates import SmartCandidateGenerator
from parameter_profiles import fingerprint, representable
from strategy_adapter import resolve_strategy, load_grid_source


class ProfileContractTests(unittest.TestCase):
    def test_imports_do_not_read_profiles_and_paths_work_from_other_cwd(self):
        root = Path(__file__).resolve().parents[1]
        code = f'''
import sys
sys.path.insert(0, {str(root)!r})
import parameter_profiles
original = parameter_profiles.read_profile
def blocked(*a, **k):
    raise AssertionError('profile read during import')
parameter_profiles.read_profile = blocked
import ma_strategy, pulse_strategy, example_strategy, rsi_strategy
parameter_profiles.read_profile = original
from strategy_adapter import resolve_strategy
assert resolve_strategy('pulse').discovered_profiles()['focused']
'''
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run([sys.executable, '-c', code], cwd=temp, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_best_params_roundtrip_and_conditional_representative(self):
        for name in ('ma', 'pulse', 'example_strategy', 'rsi'):
            adapter = resolve_strategy(name)
            generator = SmartCandidateGenerator(adapter.discovered_profiles()['focused'], strategy_adapter=adapter)
            candidate = generator.generate(1)[0]
            before = adapter.default_values(candidate)
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp)/'best_params.json'
                path.write_text(json.dumps(before))
                self.assertEqual(adapter.default_values(adapter.load_tune(path)), before)
        adapter = resolve_strategy('ma')
        grid = {'atr_filter': [False], 'entry_atr_threshold': [.7, 1.5]}
        generator = SmartCandidateGenerator(grid, strategy_adapter=adapter)
        self.assertEqual(len(generator.generate(10)), 1)

    def test_registered_json_authority_and_shared_loader(self):
        for strategy, name, parameter, options in (
            ('ma', 'focused', 'long_ema_16_period', [5, 10]),
            ('pulse', 'focused', 'long_breakout_lookback_bars', [15, 20]),
            ('pulse', 'full', 'long_leverage', [2., 5.]),
        ):
            adapter = resolve_strategy(strategy)
            with self.subTest(strategy=strategy, name=name), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / 'profile.json'
                with patch.object(adapter.module, 'OPTIMIZER_PROFILE_SOURCES', {name: path}):
                    for value in options:
                        path.write_text(json.dumps({parameter: [value]}))
                        self.assertEqual(adapter.discovered_profiles()[name], {parameter: [value]})

    def test_timeframe_sources_and_roundtrip_all_profiles(self):
        adapter = resolve_strategy('pulse')
        self.assertTrue(str(adapter.profile_source('quality', '1m')).endswith('pulse_quality_1m.json'))
        self.assertTrue(str(adapter.profile_source('quality', '15m')).endswith('pulse_quality_15m.json'))
        self.assertNotEqual(adapter.discovered_profiles('1m')['quality'], adapter.discovered_profiles('15m')['quality'])
        for strategy in ('ma', 'pulse', 'example_strategy', 'rsi'):
            adapter = resolve_strategy(strategy)
            for name, grid in adapter.discovered_profiles().items():
                with self.subTest(strategy=strategy, name=name), tempfile.TemporaryDirectory() as temp:
                    path = Path(temp)/'saved.json'
                    path.write_text(json.dumps(grid))
                    self.assertEqual(load_grid_source(path, strategy_adapter=adapter)['full'], grid)

    def test_invalid_name_value_missing_file_and_schema(self):
        adapter = resolve_strategy('pulse')
        for grid in ({'typo': [1]}, {'long_leverage': [999]}):
            with self.assertRaises(ValueError):
                adapter.validate_profile(grid)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'grid.json'
            with patch.object(adapter.module, 'OPTIMIZER_PROFILE_SOURCES', {'focused': path}):
                with self.assertRaisesRegex(FileNotFoundError, 'pulse_strategy.*focused.*grid.json'):
                    adapter.discovered_profiles()
                for payload in ('{broken', '{"long_leverage": 5}', '{"long_leverage": []}'):
                    path.write_text(payload)
                    with self.assertRaises(ValueError):
                        adapter.discovered_profiles()
                with self.assertRaisesRegex(ValueError, 'available profiles: focused'):
                    adapter.profile_source('abc')

    def test_custom_grid_overrides_registered_profile_and_validates(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'custom.json'
            for grid, valid in (({'long_leverage': [5.]}, True), ({'long_leverage': [99.]}, False)):
                path.write_text(json.dumps(grid))
                args = optimize.build_parser().parse_args(['--strategy', 'pulse', '--profile', 'quality', '--param-grid', str(path)])
                if valid:
                    self.assertEqual(optimize._profiles_from_args(args), {'quality': grid})
                    self.assertEqual(args._profile_metadata['quality']['fingerprint'], fingerprint(grid))
                else:
                    with self.assertRaises(ValueError):
                        optimize._profiles_from_args(args)


class SeedProfileBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root/'active.json'
        self.module = types.ModuleType('profile_contract_fixture')
        self.module.TIMEFRAME = '1m'
        self.module.OPTIMIZER_PROFILE_SOURCES = {'focused': self.path}
        self.module.CANONICAL_PARAMETER_DOMAINS = {'leverage': [2, 5], 'x': [1, 2, 3, 10, 20], 'cooldown': [5, 10]}
        self.module.build_strategy_config = lambda tune=None: dict(leverage=2, x=1, cooldown=5, **{}) | dict(tune or {})
        self.calls = []
        def strategy(tune, start, end):
            self.calls.append(dict(tune))
            return dict(score=tune['x'], total_profit=tune['x'], total_profit_percent=tune['x'],
                        closed_trades=100, maximum_drawdown=-1, win_rate=60)
        self.module.strategy = strategy
        sys.modules[self.module.__name__] = self.module
        self.addCleanup(sys.modules.pop, self.module.__name__, None)
        self.adapter = resolve_strategy(self.module.__name__ + ':strategy')

    def args(self, output, seed=None):
        args = optimize.build_parser().parse_args([
            '--strategy', self.adapter.identifier, '--profile', 'focused', '--auto', '--auto-tests', '8',
            '--auto-validation-top', '4', '--auto-stress-top', '4', '--auto-final-top', '4',
            '--auto-cycles', '1', '--auto-stress-start', '0', '--auto-validation-start', '20',
            '--auto-discovery-start', '30', '--auto-end', '40', '--workers', '1', '--excel-top', '0',
            '--min-trades', '0', '--auto-walk-forward-folds', '0', '--output-dir', str(output)])
        args.seed_campaign = str(seed) if seed else None
        return args

    def test_v1_v2_every_evaluation_and_resume_fingerprint(self):
        v1, v2 = self.root/'v1', self.root/'v2'
        self.path.write_text(json.dumps({'leverage': [2], 'x': [1, 2]}))
        with contextlib.redirect_stdout(io.StringIO()):
            optimize.run_auto_optimization(self.args(v1))
        self.assertTrue(self.calls)
        self.assertTrue(all(p['leverage'] == 2 for p in self.calls))
        old = json.loads((v1/'auto_state.json').read_text())
        self.assertEqual(old['config']['active_profile']['fingerprint'], fingerprint({'leverage': [2], 'x': [1, 2]}))
        with contextlib.redirect_stdout(io.StringIO()):
            optimize.run_auto_optimization(self.args(v1))  # unchanged resume
        self.path.write_text(json.dumps({'leverage': [5], 'x': [1, 2, 3], 'cooldown': [5, 10]}))
        with self.assertRaisesRegex(ValueError, 'fingerprint changed.*seed-campaign'):
            optimize.run_auto_optimization(self.args(v1))
        self.calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            optimize.run_auto_optimization(self.args(v2, v1))
        self.assertTrue(self.calls)
        self.assertTrue(all(p['leverage'] == 5 for p in self.calls))
        self.assertEqual({p['cooldown'] for p in self.calls}, {5, 10})
        self.assertIn(3, {p['x'] for p in self.calls})
        state = json.loads((v2/'auto_state.json').read_text())
        self.assertNotEqual(state['config']['active_profile']['fingerprint'], old['config']['active_profile']['fingerprint'])
        self.assertEqual(state['campaign_transfer']['mode'], 'retest_proposals')
        for path in (v2/'cycles').glob('cycle_*/*_candidates.json'):
            rows = optimize._read_candidate_plan(path)
            self.assertTrue(all(row['params']['leverage'] == 5 for row in rows))

    def test_transfer_mutation_surrogate_and_removed_parameter(self):
        source = self.root/'source'; source.mkdir()
        previous = dict(strategy=self.adapter.identifier, timeframe='1m', data_file=None,
                        parameter_grid={'leverage': [2], 'x': [1, 2], 'cooldown': [5, 10]}, base_tune={'cooldown': 10})
        (source/'auto_state.json').write_text(json.dumps({'config': previous}))
        (source/'hall_of_fame.json').write_text(json.dumps([{'params': {'leverage': 2, 'x': 2, 'cooldown': 10}}]))
        (source/'parameter_importance.json').write_text(json.dumps({'leverage': {'weight': 100}, 'cooldown': {'weight': 100}}))
        for xs in ([1, 2, 3], [10, 20], [2]):
            grid = {'leverage': [5], 'x': xs}
            self.assertTrue(representable({'leverage': 5, 'x': xs[0], 'cooldown': 5}, grid, {'cooldown': 5}))
            self.assertFalse(representable({'leverage': 5, 'x': xs[0], 'cooldown': 10}, grid, {'cooldown': 5}))
            config = dict(previous, parameter_grid=grid, base_tune={'cooldown': 5})
            transfer = prepare_transfer(source, config, {}, grid, self.adapter, {})
            self.assertTrue(transfer['proposals'])
            self.assertNotIn('cooldown', transfer['source_importance'])
            self.assertNotIn('leverage', transfer['source_importance'])
            generator = SmartCandidateGenerator(grid, strategy_adapter=self.adapter, continuous_refinement=True,
                                                baseline_params=config['base_tune'])
            self.assertNotIn('leverage', generator.mutable_keys)
            elite = [{'params': {'leverage': 2, 'x': 2, 'cooldown': 10}}]
            pool = generator.generate_auto(20, elites=elite)
            self.assertTrue(pool)
            self.assertTrue(all(representable(p, grid) for p in transfer['proposals'] + pool))
            self.assertEqual({p['x'] for p in pool}, set(xs))
            history = [{'candidate_id': str(i), 'params': p, 'learning_score': float(i), 'learning_source': 'test'}
                       for i, p in enumerate(pool * 8)]
            selected, metadata = optimize._select_surrogate_candidates(pool, history, max(1, len(pool)-1), tuple(grid), grid,
                {'surrogate_min_samples': 2, 'surrogate_trees': 8, 'surrogate_max_samples': 100}, 42)
            if len(pool) > 1:
                self.assertTrue(metadata['enabled'])
            for params in selected:
                self.adapter.evaluate(tune={**config['base_tune'], **params}, start=0, end=10)
            self.assertTrue(all(p['leverage'] == 5 and p['cooldown'] == 5 for p in self.calls))
