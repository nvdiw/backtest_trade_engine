import json
import copy
import sys
import tempfile
import types
import unittest
from pathlib import Path

from strategy_adapter import load_grid_source, normalize_grid, resolve_strategy, validate_profile_domains


class StrategyAdapterTests(unittest.TestCase):
    def test_ma_alias_resolves_existing_strategy(self):
        adapter = resolve_strategy("ma")
        self.assertEqual(adapter.identifier, "ma_strategy:ma_strategy")
        self.assertIn("entry_score_threshold", adapter.default_values())
        self.assertGreater(adapter.warmup_candles(), 0)

    def test_optimizer_uses_one_maximum_warmup_for_the_whole_grid(self):
        module = types.ModuleType('warmup_fixture')
        module.run = lambda **kwargs: {}
        module.build_strategy_config = lambda tune=None: {'period': 7, **(tune or {})}
        module.required_indicator_warmup = lambda config: config['period'] + 1
        sys.modules[module.__name__] = module
        self.addCleanup(sys.modules.pop, module.__name__)
        adapter = resolve_strategy('warmup_fixture:run')
        self.assertEqual(adapter.maximum_optimizer_warmup({'period': [7, 14, 21]}, {}), 22)

    def test_generic_strategy_and_discovered_grid(self):
        module = types.ModuleType("temporary_demo_strategy")
        module.param_grid = {"period": [5, 10]}
        module.demo = lambda **kwargs: {"score": 1, "closed_trades": 1}
        sys.modules[module.__name__] = module
        try:
            adapter = resolve_strategy("temporary_demo_strategy:demo")
            result = adapter.evaluate(tune={"period": 5}, start=0, end=10)
            self.assertEqual(result["score"], 1)
            self.assertEqual(adapter.discovered_profiles()["full"]["period"], [5, 10])
        finally:
            sys.modules.pop(module.__name__, None)

    def test_numeric_plugin_output_survives_ranking_and_csv(self):
        import optimize
        module = types.ModuleType('numeric_plugin_fixture')
        module.run = lambda **kwargs: {'score': '8.5', 'closed_trades': '2.0', 'realized_profit': 6}
        sys.modules[module.__name__] = module
        self.addCleanup(sys.modules.pop, module.__name__)
        result = resolve_strategy(module.__name__ + ':run').evaluate(tune={}, start=0, end=3)
        self.assertEqual(optimize._objective_score(result, min_trades=2), 8.5)
        self.assertEqual(optimize._result_row((), 1, {}, result, .1)['profit_per_trade'], 3.)
        for field in ('closed_trades', 'liquidations'):
            for invalid in (-1, 2.5, True):
                self.assertEqual(optimize._objective_score({**result, field: invalid}), -float('inf'))

    def test_json_grid_can_contain_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "grid.json"
            path.write_text(json.dumps({"small": {"x": [1, 2]}}), encoding="utf-8")
            self.assertEqual(load_grid_source(path)["small"]["x"], [1, 2])

    def test_grid_rejects_empty_values(self):
        with self.assertRaises(ValueError):
            normalize_grid({"x": []})

    def test_profile_subset_is_valid_without_mutating_inputs(self):
        canonical = {'leverage': [5, 10, 20]}
        profile = {'leverage': [5, 20]}
        before = copy.deepcopy((canonical, profile))
        validate_profile_domains(profile, canonical, profile_name='narrow')
        self.assertEqual((canonical, profile), before)

    def test_profile_rejects_unsupported_values_with_domain_details(self):
        with self.assertRaises(ValueError) as error:
            validate_profile_domains({'leverage': [3, 5, 10]},
                                     {'leverage': [5, 10, 20]}, profile_name='narrow')
        for detail in ("'narrow'", "'leverage'", 'unsupported: [3]', 'allowed: [5, 10, 20]'):
            self.assertIn(detail, str(error.exception))

    def test_profile_checks_directions_independently(self):
        canonical = {side + '_leverage': [5, 10, 20] for side in ('long', 'short')}
        with self.assertRaisesRegex(ValueError, "'short_leverage'.*unsupported: \\[3\\]"):
            validate_profile_domains({'long_leverage': [5, 20], 'short_leverage': [3, 5]}, canonical)

    def test_json_and_module_loaders_validate_against_selected_strategy(self):
        module = types.ModuleType('temporary_domain_strategy')
        module.param_grid = {'leverage': [5, 10, 20]}
        module.demo = lambda **kwargs: {}
        module.profiles = {'narrow': {'leverage': [5, 20]}}
        sys.modules[module.__name__] = module
        try:
            adapter = resolve_strategy(module.__name__ + ':demo')
            before = copy.deepcopy(module.param_grid)
            loaded = load_grid_source(module.__name__ + ':profiles', strategy_adapter=adapter)
            loaded['narrow']['leverage'].append(10)
            self.assertEqual(module.profiles['narrow']['leverage'], [5, 20])
            self.assertEqual(module.param_grid, before)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'invalid.json'
                path.write_text(json.dumps({'leverage': [3, 5]}))
                with self.assertRaisesRegex(ValueError, 'invalid.json.*leverage.*unsupported'):
                    load_grid_source(path, strategy_adapter=adapter)
        finally:
            sys.modules.pop(module.__name__, None)


if __name__ == "__main__":
    unittest.main()
