"""Folder discovery, compatibility, and strategy-neutral chart contracts."""
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np

from chart_contract import ChartPanel, ChartSpec
from chart_renderer import chart_payload
from strategies.registry import discover_strategies
from strategy_adapter import resolve_strategy


class PackageContractTests(unittest.TestCase):
    def test_packages_share_legacy_module_identity_and_stable_workspace_ids(self):
        plugins = discover_strategies()
        self.assertTrue({'ma', 'pulse', 'example', 'trend_pullback', 'bb_reversion', 'squeeze_breakout'} <= plugins.keys())
        for name, plugin in plugins.items():
            with self.subTest(name=name):
                entry, legacy = plugin['entrypoint'], plugin.get('legacy_entrypoint', plugin['entrypoint'])
                adapter = resolve_strategy(entry)
                self.assertEqual(adapter.identifier, legacy)
                self.assertIs(adapter.module, resolve_strategy(name).module)
                self.assertIs(adapter.module, importlib.import_module(entry.split(':')[0]))
                if 'legacy_entrypoint' in plugin:
                    self.assertIs(adapter.module, importlib.import_module(legacy.split(':')[0]))
                self.assertEqual(Path(adapter.module.__file__).parent, plugin['directory'])
                self.assertTrue((plugin['directory']/'__main__.py').is_file())
                for profile in adapter.profile_sources():
                    self.assertEqual(adapter.profile_source(profile, adapter.timeframe).parent,
                                     plugin['directory']/'profiles')

    def test_new_folder_descriptor_is_discovered_without_adapter_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)/'custom'
            folder.mkdir()
            entry = 'tests.fixtures.author_strategy:run'
            (folder/'strategy.json').write_text(json.dumps({'name':'novel', 'entrypoint':entry}))
            discovered = discover_strategies(directory)
            self.assertEqual(discovered['novel']['entrypoint'], entry)
            with patch('strategies.registry.discover_strategies', return_value=discovered):
                adapter = resolve_strategy('novel')
                self.assertEqual(adapter.identifier, entry)
                self.assertTrue(callable(adapter.function))

    def test_chart_accepts_unknown_series_and_independent_panel_scales(self):
        n = 8
        market = {key+'_prices':np.ones(n)*100 for key in ('open','high','low','close')}
        market.update(open_times=['2025-01-01']*n, close_times=['2025-01-01']*n)
        state = {'chart_data':[[i,1000,1000] for i in range(n)]}
        spec = ChartSpec({'custom_price_signal':np.ones(n)*101}, (
            ChartPanel('Custom bounded signal', {'oscillator_x':np.arange(n)}, (0, 10)),
            ChartPanel('Independent quantity', {'quantity_x':np.ones(n)*10000})))
        payload = chart_payload(market, spec, state, [], {'strategy_name':'Unknown plugin'}, {})
        self.assertEqual(payload['panels'][2]['limits'], [0, 10])
        self.assertIsNone(payload['panels'][3]['limits'])
        self.assertIn('oscillator_x', payload['indicators'])
        with self.assertRaisesRegex(ValueError, 'candle count'):
            chart_payload(market, ChartSpec({'invalid':np.ones(n-1)}), state, [], {}, {})
        with self.assertRaisesRegex(ValueError, 'outside'):
            chart_payload(market, spec, state, [{'bar':n}], {}, {})

    def test_shared_indicators_keep_calculation_methods_explicit(self):
        from indicators import Indicator, ema_unrounded, atr_sma, atr_wilder, bollinger
        close = np.linspace(100, 102, 60) + np.sin(np.arange(60)/4)
        legacy, modern = Indicator(close).get_EMA(10), ema_unrounded(close, 10)
        self.assertIsNone(legacy[0])
        self.assertNotEqual(legacy[9], modern[9])
        for method in (atr_sma, atr_wilder):
            whole = method(close+1, close-1, close, 14)
            part = method(close[:30]+1, close[:30]-1, close[:30], 14)
            np.testing.assert_allclose(whole[:30], part, equal_nan=True)
        middle, upper, _ = bollinger(close, 20, 2)
        self.assertAlmostEqual(upper[19]-middle[19], np.std(close[:20], ddof=0)*2)


if __name__ == '__main__':
    unittest.main()
