"""Exact Smart/Grid winners start fresh Auto campaigns without old score leakage."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import optimize
from campaign_evolution import evolution_command
from campaign_transfer import prepare_transfer, read_json
from strategy_adapter import resolve_strategy
from tests.test_research_strategies import candles


class StandardSearchEvolutionTests(unittest.TestCase):
    def source(self, root, strategy='trend_pullback', mode='smart'):
        source = root / 'source'
        source.mkdir()
        adapter = resolve_strategy(strategy)
        switches = ({'long_enabled': False, 'short_enabled': True} if strategy == 'ma'
                    else {'enable_long': False, 'enable_short': True})
        sizing = {'long_leverage': 5, 'short_leverage': 8}
        if strategy == 'pulse':
            sizing.update(long_trade_amount_percent=.2, short_trade_amount_percent=.2)
        winner = adapter.default_values({**sizing, **switches})
        config = dict(strategy=strategy, resolved_strategy=adapter.identifier, mode=mode, auto=False,
                      date_policy='fixed', start='2026-01-01', end='2026-09-01',
                      data_file=str(root / 'data.csv'), timeframe='15m', auto_tests=99999)
        (source / 'campaign_config.json').write_text(json.dumps(config), encoding='utf-8')
        (source / 'best_params.json').write_text(json.dumps(winner), encoding='utf-8')
        return source, adapter, winner

    def test_all_five_strategies_keep_exact_winner_and_use_independent_auto_dates(self):
        for strategy in ('ma', 'pulse', 'trend_pullback', 'bb_reversion', 'squeeze_breakout'):
            for mode in ('smart', 'grid'):
                with self.subTest(strategy=strategy, mode=mode), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    source, adapter, winner = self.source(root, strategy, mode)
                    before = {p.name: p.read_bytes() for p in source.iterdir()}
                    target = root / 'auto'
                    with contextlib.redirect_stdout(io.StringIO()):
                        command = evolution_command([str(source), '--strategy', strategy, '--auto',
                            '--output-dir', str(target), '--cycles', '2'], optimize.build_parser())
                    args = optimize.build_parser().parse_args(command)
                    self.assertTrue(args.auto and args.auto_block_search)
                    self.assertEqual(args.auto_cycles, 2)
                    self.assertEqual(args.date_policy, 'auto')
                    self.assertNotEqual(args.auto_tests, 99999)
                    self.assertNotEqual(args.auto_end, '2026-09-01')
                    base = read_json(target / 'evolution_base.json')
                    grid = read_json(target / 'evolution_grid.json')
                    self.assertEqual(base['long_leverage'], 5)
                    self.assertEqual(base['short_leverage'], 8)
                    config = dict(strategy=adapter.identifier, base_tune=base)
                    transfer = prepare_transfer(source, config, {}, grid, adapter, {})
                    proposal = transfer['proposals'][0]
                    self.assertEqual(proposal['long_leverage'], 5)
                    self.assertEqual(proposal['short_leverage'], 8)
                    key = 'long_enabled' if strategy == 'ma' else 'enable_long'
                    self.assertEqual(grid[key], [False])
                    self.assertEqual(transfer['history'], [])
                    self.assertEqual(transfer['summary']['training_samples'], 0)
                    self.assertEqual(transfer['summary']['source_kind'], mode)
                    self.assertEqual(read_json(target / 'evolution.json')['source_end'], '2026-09-01')
                    self.assertEqual(before, {p.name: p.read_bytes() for p in source.iterdir()})

    def test_invalid_sources_and_overrides_fail_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, _, _ = self.source(root)
            target = root / 'auto'
            for extra, message in ((['--strategy', 'pulse'], 'strategy must match'),
                                   (['--base-source', 'config'], 'owns its winner'),
                                   (['--autopilot'], 'new Auto experiment'),
                                   (['--profile', 'missing'], 'Unknown evolution profile')):
                with self.assertRaisesRegex(ValueError, message):
                    evolution_command([str(source), '--output-dir', str(target), *extra], optimize.build_parser())
                self.assertFalse(target.exists())
            grid = root / 'grid.json'
            grid.write_text(json.dumps({'long_leverage': [1., 2.]}))
            with self.assertRaisesRegex(ValueError, 'excludes winner value'):
                evolution_command([str(source), '--output-dir', str(target), '--param-grid', str(grid)], optimize.build_parser())
            self.assertFalse(target.exists())
            adapter = resolve_strategy('trend_pullback')
            with self.assertRaisesRegex(ValueError, 'fixed baseline; use evolve'):
                prepare_transfer(source, {'base_tune': {}}, {}, {'long_leverage': [5.]}, adapter, {})
            (source / 'best_params.json').unlink()
            with self.assertRaisesRegex(ValueError, 'no best_params.json'):
                evolution_command([str(source), '--output-dir', str(target)], optimize.build_parser())
            self.assertFalse(target.exists())

    def test_side_override_is_deliberate_and_other_side_stays_at_winner(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, adapter, winner = self.source(root)
            target = root / 'auto'
            with contextlib.redirect_stdout(io.StringIO()):
                evolution_command([str(source), '--output-dir', str(target),
                    '--trade-side', 'both', '--optimize-side', 'short'], optimize.build_parser())
            grid, base = read_json(target / 'evolution_grid.json'), read_json(target / 'evolution_base.json')
            self.assertTrue(base['enable_long'] and base['enable_short'])
            self.assertTrue(all(len(values) == 1 for key, values in grid.items() if not key.startswith('short_')))
            self.assertEqual(grid['long_leverage'], [winner['long_leverage']])
            seed = prepare_transfer(source, {'base_tune': base}, {}, grid, adapter, {})['proposals'][0]
            self.assertEqual(seed['long_leverage'], winner['long_leverage'])
            self.assertEqual(seed['short_leverage'], winner['short_leverage'])

    def test_real_smart_and_grid_winners_are_retested_and_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / 'data.csv'
            candles(1100).to_csv(data, index=False)
            grid_path = root / 'grid.json'
            grid_path.write_text(json.dumps({'long_leverage': [2., 3., 5.], 'short_leverage': [2., 5., 8.]}))
            for mode in ('smart', 'grid'):
                source, target = root / mode, root / (mode + '_auto')
                with contextlib.redirect_stdout(io.StringIO()):
                    optimize.main(['--strategy', 'trend_pullback', '--mode', mode, '--tests', '4',
                        '--param-grid', str(grid_path), '--start', '300', '--end', '1000',
                        '--data-file', str(data), '--timeframe', '15m', '--workers', '1',
                        '--excel-top', '0', '--min-trades', '0', '--output-dir', str(source)])
                winner = read_json(source / 'best_params.json')
                self.assertIsNotNone(winner)
                before = {str(p.relative_to(source)): p.read_bytes() for p in source.rglob('*') if p.is_file()}
                search_space = ['--param-grid', str(grid_path)] if mode == 'smart' else []
                with contextlib.redirect_stdout(io.StringIO()):
                    optimize.main(['evolve', str(source), '--strategy', 'trend_pullback', '--auto',
                        '--output-dir', str(target), *search_space,
                        '--date-policy', 'fixed', '--auto-stress-start', '200',
                        '--auto-validation-start', '400', '--auto-discovery-start', '600', '--auto-end', '1000',
                        '--auto-tests', '4', '--auto-validation-top', '2', '--auto-stress-top', '2',
                        '--auto-final-top', '1', '--auto-walk-forward-folds', '0',
                        '--auto-discovery-first-months', '0', '--auto-min-trades-per-day', '0',
                        '--min-trades', '0', '--excel-top', '0', '--workers', '1', '--cycles', '1'])
                state = read_json(target / 'auto_state.json')
                transfer = read_json(target / 'transfer_seed.json.gz')
                plan = optimize._read_candidate_plan(target / 'cycles/cycle_000001/discovery_candidates.json')
                self.assertEqual(state['cycles_completed'], 1)
                if mode == 'grid':
                    self.assertGreater(len(state['config']['parameter_grid']), 2)
                self.assertEqual(state['campaign_transfer']['source_kind'], mode)
                self.assertEqual(transfer['history'], [])
                seed = transfer['proposals'][0]
                self.assertEqual(seed['long_leverage'], winner['long_leverage'])
                self.assertEqual(seed['short_leverage'], winner['short_leverage'])
                self.assertIn(seed, [row['params'] for row in plan])
                self.assertTrue((target / 'cycles/cycle_000001/discovery_results.csv').exists() or
                                (target / 'cycles/cycle_000001/discovery_results.csv.gz').exists())
                with contextlib.redirect_stdout(io.StringIO()):
                    optimize.main(['resume', str(target), '--cycles', '2', '--workers', '1'])
                self.assertEqual(read_json(target / 'auto_state.json')['cycles_completed'], 2)
                self.assertEqual(before, {str(p.relative_to(source)): p.read_bytes()
                                         for p in source.rglob('*') if p.is_file()})


if __name__ == '__main__':
    unittest.main()
