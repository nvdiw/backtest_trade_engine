import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from campaign_search_space import upgraded_grid, lineage_state
from directional_focus import materialize_ma
from strategy_adapter import resolve_strategy
from chart_renderer import price_overlay_style
from ma_strategy_config import build_ma_strategy_config, directional_config, FULL_PARAM_GRID


class CampaignSearchSpaceTests(unittest.TestCase):
    def test_requested_periods_are_independent_and_search_uses_configured_ranges(self):
        adapter = resolve_strategy('ma')
        grid = adapter.discovered_profiles()['directional']
        # Registered search profiles may intentionally narrow legal domains.
        # The JSON profile, rather than FULL_PARAM_GRID, owns the search range.
        from parameter_profiles import read_profile
        configured = read_profile(adapter.profile_sources(), 'directional', adapter.timeframe)
        self.assertEqual(grid['short_ema_16_period'], configured['short_ema_16_period'])
        self.assertEqual(grid['short_ma_50_period'], configured['short_ma_50_period'])
        self.assertTrue(set(grid['short_ema_16_period']).issubset(FULL_PARAM_GRID['ema_16_period']))
        self.assertTrue(set(grid['short_ma_50_period']).issubset(FULL_PARAM_GRID['ma_50_period']))
        tune = dict(long_ema_16_period=16, long_ma_50_period=50,
                    short_ema_16_period=25, short_ma_50_period=65)
        cfg = build_ma_strategy_config(tune)
        self.assertEqual(directional_config(cfg, 'long').ema_16_period, 16)
        self.assertEqual(directional_config(cfg, 'long').ma_50_period, 50)
        self.assertEqual(directional_config(cfg, 'short').ema_16_period, 25)
        self.assertEqual(directional_config(cfg, 'short').ma_50_period, 65)
        self.assertTrue(adapter.validate_candidate(tune))

    def test_explicit_upgrade_uses_current_profile_without_old_union(self):
        state = {'config':dict(parameter_grid={'ema_16_period':[16,24], 'monthly_profit_close_filter':[False]},
                               base_tune={}, profile='full', parameter_grid_source=None)}
        adapter = SimpleNamespace(materialize_search_space=resolve_strategy('ma').materialize_search_space,
                                  discovered_profiles=lambda: {'full': {
            'ema_16_period':[16,24,25], 'ma_50_period':[50,65], 'monthly_profit_close_filter':[False,True]}})
        with tempfile.TemporaryDirectory() as tmp:
            grid, managed = upgraded_grid(state, tmp, adapter)
            self.assertTrue(managed)
            self.assertIn('short_ma_50_period', grid)
            self.assertIn(25, grid['short_ema_16_period'])
            self.assertEqual(grid['monthly_profit_close_filter'], [False, True])
            # The upgraded checkpoint is stable: a second resume does not fork again.
            new_state = {'config':{**state['config'], 'parameter_grid':grid}}
            self.assertEqual(upgraded_grid(new_state, tmp, adapter)[0], grid)

    def test_updated_external_grid_adds_parameters_without_importing_full_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'grid.json'
            # Use repository domains, independent of local MA domain extensions.
            path.write_text(json.dumps({'ema_16_period':[16,24], 'ma_50_period':[50,60]}))
            state = {'config':dict(parameter_grid={'ema_16_period':[16]}, base_tune={},
                                   profile='full', parameter_grid_source=str(path))}
            grid, managed = upgraded_grid(state, tmp, resolve_strategy('ma'))
            self.assertFalse(managed)
            self.assertEqual(set(grid), {'long_ema_16_period','short_ema_16_period','long_ma_50_period','short_ma_50_period'})
            self.assertIn(24, grid['short_ema_16_period'])
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                upgraded_grid(state, tmp, resolve_strategy('ma'))

    def test_cycle_sixty_continues_at_sixty_one_with_separate_counters(self):
        result = lineage_state(dict(source_cycle=60, source_total_evaluations=120000, source='previous'))
        self.assertEqual(result['cycle'], 61)
        self.assertEqual(result['cycles_completed'], 60)
        self.assertEqual(result['local_cycles_completed'], 0)
        self.assertEqual(result['inherited_evaluations'], 120000)
        self.assertNotIn('total_evaluations', result)

    def test_chart_direction_styles_stay_stable_across_order_and_period_changes(self):
        self.assertEqual(price_overlay_style('Long EMA (16)', 0), price_overlay_style('Long EMA (25)', 7))
        self.assertEqual(price_overlay_style('Long EMA (16)', 0)['linestyle'], '-')
        self.assertEqual(price_overlay_style('Short EMA (25)', 0)['linestyle'], '--')
        self.assertNotEqual(price_overlay_style('Long MA50 (50)', 1)['color'],
                            price_overlay_style('Short MA50 (65)', 1)['color'])


if __name__ == '__main__':
    unittest.main()
