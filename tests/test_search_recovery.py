import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import optimize
from optimizer_candidates import SmartCandidateGenerator
from search_progress import recovery_active, stagnation_stop_due, update_search_progress


def finalist(profit, dd=10):
    return dict(robust_score=1, decision='ACCEPT', stage_metrics={
        'final': dict(total_profit_percent=profit, maximum_drawdown=-dd)})


class SearchRecoveryTests(unittest.TestCase):
    def test_recovery_boundaries_resume_and_meaningful_reset(self):
        state = {'config': {'ranges': {'final': [0, 100]}}}
        update_search_progress(state, [finalist(10)], 1, 1, 100)
        for cycle in range(2, 102):
            progress = update_search_progress(state, [finalist(10.01)], cycle, 1, 100)
            stalled = cycle - 1
            self.assertEqual(recovery_active(progress), 50 <= stalled < 80)
            self.assertEqual(progress['stop_due'], stalled >= 100)
            state = json.loads(json.dumps(state))
        before = json.dumps(state, sort_keys=True)
        update_search_progress(state, [finalist(20)], 101, 1, 100)
        self.assertEqual(json.dumps(state, sort_keys=True), before)
        progress = update_search_progress(state, [finalist(10.2)], 102, 1, 100)
        self.assertEqual(progress['stalled_cycles'], 0)
        self.assertFalse(progress['stop_due'])

    def test_drawdown_gain_requires_profit_from_the_same_candidate(self):
        state = {'config': {}}
        update_search_progress(state, [finalist(10, 10)], 1, 1, 1)
        progress = update_search_progress(state, [finalist(10, 10), finalist(2, 1)], 2, 1, 2)
        self.assertEqual(progress['stalled_cycles'], 1)
        progress = update_search_progress(state, [finalist(9.95, 9)], 3, 1, 1)
        self.assertEqual(progress['stalled_cycles'], 0)
        self.assertEqual(progress['meaningful_final_return'], 10)
        progress = update_search_progress(state, [finalist(9.85, 8)], 4, 1, 1)
        self.assertEqual(progress['stalled_cycles'], 1)

    def test_cumulative_small_profit_gains_and_scope_change(self):
        state = {'config': {'ranges': {'final': [0, 1]}}}
        update_search_progress(state, [finalist(10)], 1, 1, 1)
        update_search_progress(state, [finalist(10.06)], 2, 1, 1)
        progress = update_search_progress(state, [finalist(10.12)], 3, 1, 1)
        self.assertEqual(progress['stalled_cycles'], 0)
        state['config']['ranges']['final'] = [1, 2]
        progress = update_search_progress(state, [finalist(1)], 4, 1, 1)
        self.assertEqual(len(progress['history']), 1)
        self.assertEqual(progress['meaningful_final_return'], 1)

    def test_stop_disabled_and_deferred_to_block_boundary(self):
        progress = {'stalled_cycles': 100}
        self.assertFalse(stagnation_stop_due(progress, 0))
        self.assertFalse(stagnation_stop_due(progress, 100, block_complete=False))
        self.assertTrue(stagnation_stop_due(progress, 100, block_complete=True))

    def test_recovery_explores_more_without_repeating_or_leaving_grid(self):
        grid = {key: list(range(20)) for key in ('a', 'b', 'c', 'd')}
        adapter = SimpleNamespace(module=SimpleNamespace(), validate_candidate=lambda p: True,
            canonicalize_candidate=lambda p, b: p, default_values=lambda p: p or {})
        elites = [dict(params={key: value for key in grid}, result={}) for value in (0, 5, 10)]
        generators = [SmartCandidateGenerator(grid, seed=42, strategy_adapter=adapter) for _ in range(2)]
        for generator, recovery in zip(generators, (False, True)):
            generator.seen.add((0, 0, 0, 0))
            samples = generator.generate_auto(1000, elites, recovery=recovery)
            self.assertEqual(len(samples), 1000)
            self.assertEqual(len({tuple(p.values()) for p in samples}), 1000)
            self.assertTrue(all(p[key] in grid[key] for p in samples for key in grid))
            self.assertNotIn((0, 0, 0, 0), [tuple(p.values()) for p in samples])
        normal, recovery = [g.generation_stats['sources']['random']['canonical_unique'] for g in generators]
        self.assertGreater(recovery, normal)

    @patch('ma_strategy.validate_parameter_grid', lambda grid: None)
    def test_auto_stop_persists_winners_and_resume_can_disable_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            args = optimize.build_parser().parse_args(['--auto', '--auto-tests', '4',
                '--auto-validation-top', '3', '--auto-stress-top', '2', '--auto-final-top', '1',
                '--auto-cycles', '5', '--auto-stress-start', '0', '--auto-validation-start', '20',
                '--auto-discovery-start', '30', '--auto-end', '40', '--workers', '1',
                '--log-every', '0', '--excel-top', '0', '--output-dir', directory,
                '--stagnation-stop-cycles', '1'])
            result = dict(score=10, total_profit=10, total_profit_percent=10,
                          closed_trades=10, maximum_drawdown=-1)
            with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                    patch('optimize.ma_strategy', return_value=result) as strategy, \
                    patch('optimize._run_random_window_audit', return_value=None):
                optimize.run_auto_optimization(args, grid={'x': list(range(100))})
                state_path = Path(directory) / 'auto_state.json'
                state = json.loads(state_path.read_text(encoding='utf-8'))
                self.assertEqual(state['cycles_completed'], 2)
                self.assertEqual(state['status'], 'stagnated')
                self.assertTrue(json.loads((Path(directory) / 'hall_of_fame.json').read_text(encoding='utf-8')))
                calls = strategy.call_count
                args.resume = True
                optimize.run_auto_optimization(args, grid={'x': list(range(100))})
                self.assertEqual(strategy.call_count, calls)
                args.stagnation_stop_cycles = 0
                args.auto_cycles = 3
                optimize.run_auto_optimization(args, grid={'x': list(range(100))})
                state = json.loads(state_path.read_text(encoding='utf-8'))
                self.assertEqual(state['cycles_completed'], 3)
                self.assertEqual(state['status'], 'completed')
                self.assertNotIn('stop_reason', state)

    def test_staged_stops_only_after_all_phases_and_carries_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            args = optimize.build_parser().parse_args(['--auto', '--staged', '--auto-cycles', '10',
                '--stage-cycles', '1', '--snapshot-cycles', '5', '--stagnation-stop-cycles', '2',
                '--output-dir', directory, '--excel-top', '0'])
            seen = []

            def phase(phase_args, grid=None):
                self.assertTrue(phase_args._stagnation_defer_stop)
                prior = phase_args._staged_search_progress.get('stalled_cycles', 0)
                seen.append(prior)
                root = Path(phase_args.output_dir)
                (root / 'auto_state.json').write_text(json.dumps(dict(cycles_completed=1,
                    search_progress={'stalled_cycles': prior + 1})), encoding='utf-8')
                (root / 'hall_of_fame.json').write_text('[]', encoding='utf-8')

            with contextlib.redirect_stdout(io.StringIO()), patch('optimize.run_auto_optimization', side_effect=phase), \
                    patch('optimize._run_random_window_audit', return_value=None):
                optimize.run_staged_optimization(args)
            state = json.loads((Path(directory) / 'staged_state.json').read_text(encoding='utf-8'))
            self.assertEqual(seen, [0, 1, 2, 3, 4])
            self.assertEqual(state['cycles_completed'], 5)
            self.assertEqual(state['phase_index'], 0)
            self.assertEqual(state['status'], 'stagnated')
            self.assertTrue((Path(directory) / 'snapshots' / 'cycles_000005' / 'manifest.json').is_file())


if __name__ == '__main__':
    unittest.main()
