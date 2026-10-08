"""An ordinary on-disk plugin uses public commands without optimizer edits."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from campaign_transfer import read_json
from strategy_adapter import resolve_strategy


SPEC = 'tests.fixtures.author_strategy:run'


class StrategyAuthoringTests(unittest.TestCase):
    def test_copy_example_runs_without_generic_production_edits(self):
        import importlib
        import sys
        from tests.test_example_strategy import write_fixture
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            target = Path(temp)
            (target / 'param_grids').mkdir()
            strategy = (root / 'strategies/example/strategy.py').read_text(encoding='utf-8')
            config = (root / 'strategies/example/config.py').read_text(encoding='utf-8')
            (target / 'copied_strategy.py').write_text(
                strategy.replace('strategies.example.config', 'copied_strategy_config'), encoding='utf-8')
            (target / 'copied_strategy_config.py').write_text(
                config.replace('example_focused.json', 'copied_focused.json').replace('profiles/', 'param_grids/'), encoding='utf-8')
            (target / 'param_grids/copied_focused.json').write_bytes(
                (root / 'strategies/example/profiles/example_focused.json').read_bytes())
            data = target / 'candles.csv'
            write_fixture(data)
            sys.path.insert(0, str(target))
            try:
                importlib.invalidate_caches()
                adapter = resolve_strategy('copied_strategy:run')
                self.assertEqual(adapter.identifier, 'copied_strategy:run')
                optimize.main(['--strategy', adapter.identifier, '--mode', 'grid',
                    '--profile', 'focused', '--data-file', str(data), '--timeframe', '1m',
                    '--date-policy', 'fixed', '--start', '0', '--end', '20',
                    '--workers', '1', '--excel-top', '0', '--output-dir', str(target / 'grid')])
                params = adapter.load_tune(target / 'grid/best_params.json')
                self.assertIn(params['period'], adapter.parameter_domains['period'])
                result = adapter.module.run(params, 0, 20, data_file=data, timeframe='1m',
                    optimize=True)
                self.assertEqual(result['closed_trades'], 1)
            finally:
                sys.path.remove(str(target))
                sys.modules.pop('copied_strategy', None)
                sys.modules.pop('copied_strategy_config', None)

    def test_missing_required_entrypoint_and_requested_capability_fail_actionably(self):
        with self.assertRaisesRegex(ValueError, 'strategy callable not found:.*missing'):
            resolve_strategy('tests.fixtures.author_strategy:missing')
        adapter = resolve_strategy(SPEC)
        with self.assertRaisesRegex(ValueError, 'does not declare side-scoped search support'):
            adapter.scope_search({'span': [1, 2]}, {}, trade_side='short')
        with self.assertRaisesRegex(ValueError, 'unsupported.*9'):
            adapter.validate_profile({'span': [9]}, profile_name='invalid')

    def test_dynamic_native_plugin_auto_export_resume_and_evolve(self):
        adapter = resolve_strategy(SPEC)
        module = adapter.module
        self.assertEqual(adapter.default_values(), {'span': 1, 'active': True})
        self.assertEqual(adapter.parameter_domains['span'], [1, 2, 3])
        self.assertFalse(adapter.validate_candidate({'span': 9}))
        self.assertEqual(adapter.canonicalize_candidate({'span': 3, 'active': False},
                         {'span': 1})['span'], 1)
        self.assertEqual(module.run({'span': 2})['score'], 12)
        for hook in ('optimizer_directional_keys', 'optimizer_inherited_parameter',
                     'optimizer_scope_search', 'STAGED_PHASES', 'OPTIMIZER_CAPABILITIES',
                     'required_indicator_warmup', 'preload_optimizer_data'):
            self.assertFalse(hasattr(module, hook), hook)
        self.assertIsNone(adapter.inherited_parameter('long_span'))
        self.assertEqual(adapter.warmup_candles(), 0)
        grid = adapter.discovered_profiles()['focused']
        self.assertEqual(adapter.auto_search_space(grid, {}), (grid, {}, False))
        self.assertEqual(adapter.scope_search(grid, {}), (grid, {}))
        with self.assertRaisesRegex(ValueError, 'does not declare directional search'):
            adapter.directional_keys(grid)

        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(temp)
            source, target = root/'source', root/'evolved'
            from tests.test_pulse_strategy import candles
            data = root/'candles.csv'
            candles(1100).to_csv(data, index=False)
            arguments = ['--strategy', SPEC, '--auto', '--output-dir', str(source),
                '--data-file', str(data), '--timeframe', '1m',
                '--date-policy', 'fixed', '--auto-stress-start', '200',
                '--auto-validation-start', '400', '--auto-discovery-start', '600',
                '--auto-end', '1000', '--auto-tests', '3', '--auto-validation-top', '2',
                '--auto-stress-top', '2', '--auto-final-top', '1', '--auto-cycles', '1',
                '--auto-walk-forward-folds', '0', '--workers', '1', '--excel-top', '1',
                '--log-every', '0']
            with patch.object(module, 'prepare_backtest', wraps=module.prepare_backtest) as prepared:
                optimize.main(arguments)
                self.assertGreater(prepared.call_count, 0)
                count = prepared.call_count
                optimize.main(['resume', str(source), '--cycles', '1', '-w', '1'])
                self.assertEqual(prepared.call_count, count)
                optimize.main(['resume', str(source), '--cycles', '2', '-w', '1'])
                self.assertGreater(prepared.call_count, count)
            state = read_json(source/'auto_state.json')
            self.assertEqual(state['cycles_completed'], 2)
            params = adapter.load_tune(source/'best_params.json')
            self.assertTrue(adapter.validate_candidate(params))
            self.assertEqual(module.run(params)['score'], float(params['span']) + 10)
            self.assertTrue(list(source.rglob('*.xlsx')))
            result_paths = list(source.rglob('*results.csv*'))
            self.assertTrue(result_paths)
            import gzip
            results = []
            for path in result_paths:
                opener = gzip.open if path.suffix == '.gz' else open
                with opener(path, 'rt', encoding='utf-8') as handle:
                    results.append(handle.read())
            results = ''.join(results)
            self.assertIn('author_metric', results)
            self.assertIn('portable', results)
            snapshot = {p.relative_to(source): p.read_bytes() for p in source.rglob('*') if p.is_file()}
            with patch.object(module, 'prepare_backtest', wraps=module.prepare_backtest) as prepared:
                optimize.main(['evolve', str(source), '--output-dir', str(target),
                               '--profile', 'full', '--cycles', '1', '-w', '1'])
                self.assertGreater(prepared.call_count, 0)
            evolved = read_json(target/'auto_state.json')
            self.assertEqual(evolved['config']['parameter_grid']['span'], [2, 3])
            self.assertEqual(evolved['cycles_completed'], 1)
            self.assertEqual(snapshot, {p.relative_to(source): p.read_bytes()
                                       for p in source.rglob('*') if p.is_file()})
            transfer = read_json(target/'transfer_seed.json.gz')
            self.assertTrue(transfer['proposals'])
            self.assertTrue(all(p['span'] in (2, 3) for p in transfer['proposals']))
            self.assertTrue((target/'best_params.json').is_file())


if __name__ == '__main__':
    unittest.main()
