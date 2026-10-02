"""Repository strategy surface; custom import-based plugins remain supported."""
from pathlib import Path
import unittest
from strategy_adapter import resolve_strategy


class SupportedStrategiesTests(unittest.TestCase):
    def test_exact_builtins_and_removed_names(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual({p.stem for p in root.glob('*_strategy.py')},
                         {'ma_strategy', 'pulse_strategy', 'example_strategy'})
        for name in ('ma', 'pulse', 'example'):
            adapter = resolve_strategy(name)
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
        for name in ('ma', 'pulse', 'example'):
            adapter = resolve_strategy(name)
            for timeframe in ('1m', '15m'):
                for profile in adapter.profile_sources():
                    path = adapter.profile_source(profile, timeframe)
                    adapter.validate_profile(read_profile(adapter.profile_sources(), profile, timeframe),
                                             profile_name=profile)
                    registered.add(path.resolve())
        self.assertEqual(registered, {p.resolve() for p in (root / 'param_grids').glob('*.json')})
