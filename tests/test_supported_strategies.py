"""Repository strategy surface; custom import-based plugins remain supported."""
from pathlib import Path
import unittest
from strategy_adapter import resolve_strategy

from strategies.registry import discover_strategies
SUPPORTED = tuple(discover_strategies())


class SupportedStrategiesTests(unittest.TestCase):
    def test_exact_builtins_and_removed_names(self):
        root = Path(__file__).resolve().parents[1]
        packages = discover_strategies()
        for name in SUPPORTED:
            adapter = resolve_strategy(name)
            self.assertEqual(Path(adapter.module.__file__).resolve().parent, packages[name]['directory'])
            self.assertTrue(callable(adapter.module.create_strategy))
            self.assertTrue(callable(adapter.module.prepare_backtest))
        for spec in ('rsi', 'rsi_strategy', 'rsi_strategy:rsi_strategy',
                     'ema_cross', 'ema_cross_strategy', 'ema_cross_strategy:ema_cross_strategy'):
            with self.subTest(spec=spec), self.assertRaises(ModuleNotFoundError):
                resolve_strategy(spec)

    def test_every_profile_belongs_to_a_supported_strategy_and_validates(self):
        from parameter_profiles import read_profile
        root = Path(__file__).resolve().parents[1]
        registered = set()
        for name in SUPPORTED:
            adapter = resolve_strategy(name)
            for timeframe in ('1m', '15m'):
                for profile in adapter.profile_sources():
                    path = adapter.profile_source(profile, timeframe)
                    adapter.validate_profile(read_profile(adapter.profile_sources(), profile, timeframe),
                                             profile_name=profile)
                    registered.add(path.resolve())
        self.assertEqual(registered, {p.resolve() for plugin in discover_strategies().values()
                                     for p in (plugin['directory'] / 'profiles').glob('*.json')})
