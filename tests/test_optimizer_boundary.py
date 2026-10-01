"""Production plugin path and structural guards for the optimizer boundary."""
import ast
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest

import optimize
from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy


class OptimizerBoundaryTests(unittest.TestCase):
    def test_new_plugin_profile_to_native_preparation_and_best_params_resume(self):
        module = ModuleType('boundary_fixture')
        calls = dict(validate=0, canonicalize=0, prepare=0)
        def build(tune=None):
            return {**dict(span=1, active=True, token=7, long_token=None), **(tune or {})}
        def validate(params):
            calls['validate'] += 1
            return params.get('span', 1) > 0
        def canonicalize(params, baseline):
            calls['canonicalize'] += 1
            return {**params, 'span': params['span'] if params['active'] else baseline['span']}
        def prepare(config, **options):
            calls['prepare'] += 1
            self.assertTrue(options['optimize'])
            self.assertIn(config['long_token'], (1, 7))
            return SimpleNamespace(run=lambda strategy: dict(score=config['span'], closed_trades=2,
                total_profit_percent=config['span'], maximum_drawdown=-1, plugin_observation='kept'))
        def demo(**kwargs):
            raise AssertionError('native preparation contract should be used')
        module.demo = demo
        module.build_strategy_config = module.build_runtime_config = build
        module.create_strategy = lambda config: SimpleNamespace(config=config)
        module.prepare_backtest = prepare
        module.is_valid_candidate = validate
        module.canonicalize_candidate = canonicalize
        module.CANONICAL_PARAMETER_DOMAINS = {'span': [1, 2], 'active': [False, True], 'long_token': [1, 7]}
        sys.modules[module.__name__] = module
        try:
            with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
                root = Path(temp)
                profile = root / 'profile.json'
                profile.write_text(json.dumps(module.CANONICAL_PARAMETER_DOMAINS))
                module.OPTIMIZER_PROFILE_SOURCES = {'focused': profile}
                adapter = resolve_strategy('boundary_fixture:demo')
                grid = adapter.discovered_profiles()['focused']
                generator = SmartCandidateGenerator(grid, strategy_adapter=adapter, seed=42)
                self.assertEqual(generator.baseline['long_token'], 1)  # Not inherited from token=7.
                args = optimize.build_parser().parse_args(['--strategy', 'boundary_fixture:demo',
                    '--mode', 'smart', '--tests', '3', '--start', '0', '--end', '10',
                    '--workers', '1', '--excel-top', '0', '--log-every', '0',
                    '--output-dir', str(root / 'run')])
                optimize.run_optimization(args)
                params = adapter.load_tune(root / 'run/best_params.json')
                self.assertTrue(adapter.validate_candidate(params))
                self.assertEqual(adapter.build_config(params), adapter.default_values(params))
                self.assertGreater(calls['canonicalize'], 0)
                self.assertGreater(calls['validate'], 0)
                self.assertEqual(calls['prepare'], 3)
                args.resume = True
                optimize.run_optimization(args)
                self.assertEqual(calls['prepare'], 3)
        finally:
            sys.modules.pop(module.__name__, None)

    def test_generic_modules_do_not_import_or_branch_on_named_strategies(self):
        root = Path(__file__).resolve().parents[1]
        names = {'ma', 'pulse', 'rsi', 'example', 'ma_strategy', 'pulse_strategy',
                 'rsi_strategy', 'example_strategy'}
        names |= {name + ':' + name for name in tuple(names) if name.endswith('_strategy')}
        modules = ('optimize', 'optimizer_candidates', 'optimizer_policy', 'optimizer_blocks',
                   'campaign_search_space', 'campaign_transfer', 'directional_focus', 'directional_focus_campaign',
                   'strategy_adapter')
        for name in modules:
            tree = ast.parse((root / (name + '.py')).read_text(encoding='utf-8'))
            if name == 'strategy_adapter':
                # Public name/alias resolution is explicitly a compatibility
                # boundary; adapter capability dispatch must remain generic.
                tree.body = [node for node in tree.body if not
                             (isinstance(node, ast.FunctionDef) and node.name == 'resolve_strategy')]
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    imported = ([node.module] if isinstance(node, ast.ImportFrom)
                                else [alias.name for alias in node.names])
                    self.assertFalse(any(value and value.split('.')[0].removesuffix('_config') in names
                                         for value in imported), (name, node.lineno))
                if isinstance(node, ast.Compare):
                    constants = [child.value for child in ast.walk(node) if isinstance(child, ast.Constant)
                                 and isinstance(child.value, str)]
                    self.assertFalse(names.intersection(constants), (name, node.lineno))


if __name__ == '__main__':
    unittest.main()
