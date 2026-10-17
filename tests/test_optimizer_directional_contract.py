"""Public searches must evaluate asymmetric values even from a shared grid."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd

import optimize
from optimizer_candidates import SmartCandidateGenerator, iter_grid_candidates
from strategy_adapter import resolve_strategy
from tests.test_research_strategies import candles


class IndependentSearchTests(unittest.TestCase):
    def test_every_trading_plugin_expands_shared_ranges_and_preserves_overrides(self):
        cases = [('ma', 'ema_16_period', [10, 20], 30),
                 ('pulse', 'breakout_lookback_bars', [20, 30], 45),
                 ('trend_pullback', 'fast_ema_period', [20, 30], 40),
                 ('bb_reversion', 'bb_period', [20, 30], 40),
                 ('squeeze_breakout', 'bb_period', [20, 30], 40)]
        for name, key, options, override in cases:
            with self.subTest(strategy=name):
                adapter = resolve_strategy(name)
                grid, base = adapter.materialize_search_space(
                    {key: options, 'short_' + key: [override]}, {'long_' + key: options[0]})
                self.assertEqual(grid, {'long_' + key: options, 'short_' + key: [override]})
                self.assertEqual(base['long_' + key], options[0])
                self.assertEqual(base['short_' + key], adapter.default_values()[key])
                generator = SmartCandidateGenerator(grid, baseline_params=base, strategy_adapter=adapter)
                proposals = generator.generate(10)
                self.assertEqual({p['long_' + key] for p in proposals}, set(options))
                self.assertEqual({p['short_' + key] for p in proposals}, {override})

    def test_smart_and_auto_public_exports_and_evaluations_use_independent_directions(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory)
            data = root / 'candles.csv'
            candles(700).to_csv(data, index=False)
            grid = root / 'grid.json'
            grid.write_text(json.dumps({'fast_ema_period': [20, 30]}), encoding='utf-8')
            for mode in ('smart', 'auto'):
                output = root / mode
                arguments = ['--strategy', 'trend_pullback', '--param-grid', str(grid),
                    '--data-file', str(data), '--timeframe', '15m', '--date-policy', 'fixed',
                    '--workers', '1', '--excel-top', '0', '--min-trades', '0',
                    '--output-dir', str(output)]
                if mode == 'smart':
                    arguments += ['--mode', 'smart', '--tests', '4', '--start', '0', '--end', '700']
                else:
                    arguments += ['--auto', '--auto-tests', '4', '--auto-validation-top', '4',
                        '--auto-stress-top', '4', '--auto-final-top', '4', '--auto-cycles', '1',
                        '--auto-stress-start', '2025-01-01',
                        '--auto-validation-start', '2025-01-03',
                        '--auto-discovery-start', '2025-01-05', '--auto-end', '2025-01-08',
                        '--auto-min-trades-per-day', '0', '--auto-trade-count-policy', 'fixed']
                optimize.main(arguments)
                if mode == 'smart':
                    profile = json.loads((output / 'parameter_profile.json').read_text())
                    rows = pd.read_csv(output / 'optimization_results.csv')
                else:
                    state = json.loads((output / 'auto_state.json').read_text())
                    profile = state['config']
                    rows = pd.read_csv(optimize._resolve_csv_path(
                        output / 'cycles/cycle_000001/discovery_results.csv'))
                active = profile['parameter_grid']
                self.assertEqual(active, {'long_fast_ema_period': [20, 30], 'short_fast_ema_period': [20, 30]})
                self.assertEqual(set(zip(rows.long_fast_ema_period, rows.short_fast_ema_period)),
                                 {(20, 20), (20, 30), (30, 20), (30, 30)})
                exported = json.loads((output / 'best_params.json').read_text())
                for side in ('long', 'short'):
                    self.assertIn(exported[side + '_fast_ema_period'], [20, 30])
                if mode == 'auto':
                    # A legacy checkpoint must not silently keep its coupled space
                    # or reuse scores measured before the directions were split.
                    state['config']['parameter_grid'] = {'fast_ema_period': [20, 30]}
                    (output / 'auto_state.json').write_text(json.dumps(state), encoding='utf-8')
                    args = optimize.build_parser().parse_args(arguments + ['--resume'])
                    with self.assertRaisesRegex(ValueError, 'couples long/short'):
                        optimize.run_auto_optimization(args)

    def test_pulse_mtf_parameters_are_two_independent_cartesian_dimensions(self):
        adapter = resolve_strategy('pulse')
        grid, base = adapter.materialize_search_space(
            {'signal_ema_period': [30, 50], 'max_hold_minutes': [60, 120]}, {})
        self.assertEqual(len(list(iter_grid_candidates(grid))), 16)
        self.assertEqual(set(grid), {'long_signal_ema_period', 'short_signal_ema_period',
                                     'long_max_hold_minutes', 'short_max_hold_minutes'})
        self.assertEqual(base['long_signal_ema_period'], 50)
