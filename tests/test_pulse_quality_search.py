import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import optimize
import pulse_strategy as pulse
from optimizer_evidence import profit_evidence, apply_profit_learning, chronological_probe_indices
from strategy_adapter import load_grid_source, resolve_strategy
from tests.test_pulse_strategy import PulseTests as _PulseRunner, candles


class PulseTimeframeTests(unittest.TestCase):
    setUp = _PulseRunner.setUp
    tearDown = _PulseRunner.tearDown
    run_frame = _PulseRunner.run_frame
    events = _PulseRunner.events

    def fifteen_frame(self):
        frame = candles()
        frame['Open time'] = pd.date_range('2025-01-01', periods=len(frame), freq='15min')
        frame['Close time'] = frame['Open time'] + pd.Timedelta(minutes=15) - pd.Timedelta(milliseconds=1)
        return frame

    def test_fifteen_minute_same_bar_execution_without_false_gaps(self):
        minute = self.run_frame()
        fifteen = self.run_frame(self.fifteen_frame(), timeframe='15m')
        self.assertEqual(minute['events'], fifteen['events'])
        self.assertEqual(fifteen['timeframe'], '15m')
        self.assertEqual(fifteen['diagnostics'].get('data_gap', 0), 0)

    def test_fifteen_gap_and_unclosed_candle(self):
        frame = self.fifteen_frame()
        result = self.run_frame(frame, timeframe='15m', now=frame.loc[22, 'Open time'] + pd.Timedelta(minutes=5))
        self.assertFalse(self.events(result, 'entry'))
        frame.loc[23:, 'Open time'] += pd.Timedelta(minutes=15)
        frame.loc[23:, 'Close time'] += pd.Timedelta(minutes=15)
        result = self.run_frame(frame, timeframe='15m')
        self.assertEqual(result['diagnostics']['data_gap'], 1)
        self.assertEqual(self.events(result, 'exit')[0]['reason'], 'data_gap_exit')

    def test_adverse_entry_gap_is_rejected_for_both_sides(self):
        for mirrored in (False, True):
            frame = candles()
            if mirrored:
                original = frame.copy()
                for key in ('Open', 'Close'):
                    frame[key] = 200 - original[key]
                frame['High'], frame['Low'] = 200 - original.Low, 200 - original.High
            baseline = self.run_frame(frame)
            filtered = self.run_frame(frame, tune={'max_entry_gap_atr': .5})
            self.assertTrue(self.events(baseline, 'entry'))
            self.assertFalse(any(e['bar'] == 22 for e in self.events(filtered, 'entry')))
            self.assertTrue(any(e['bar'] == 22 and e['reason'] == 'entry_gap_filter'
                                for e in self.events(filtered, 'entry_rejected')))

    def test_timeframe_mismatch_fails(self):
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.run_frame(timeframe='15m')


class ProfitLearningTests(unittest.TestCase):
    def result(self, **overrides):
        return dict(closed_trades=200, total_profit_percent=20, maximum_drawdown=-5,
                    monthly_returns=[.02] * 12, liquidations=0) | overrides

    def test_rewards_stability_and_economic_profit(self):
        # A small positive year is useful exploration, below economic targets.
        self.assertLess(profit_evidence(self.result()), .5)
        good = profit_evidence(self.result(total_profit_percent=100 * (1.08 ** 12 - 1),
                                          monthly_returns=[.08] * 12))
        self.assertGreater(good, .5)
        self.assertLess(profit_evidence(self.result(total_profit_percent=-20)), .5)
        self.assertLess(profit_evidence(self.result(monthly_returns=[-.2, .5])), good)
        self.assertLess(profit_evidence(self.result(closed_trades=2)), good)
        self.assertEqual(profit_evidence(self.result(liquidations=1)), 0)
        self.assertEqual(profit_evidence(self.result(closed_trades=0)), 0)

    def test_funnel_uses_failures_but_ignores_execution_errors(self):
        history = [{'candidate_id': 'win', 'learning_score': .8},
                   {'candidate_id': 'loss', 'learning_score': .8},
                   {'candidate_id': 'empty'}, {'candidate_id': 'error'}]
        stages = {'discovery': [
            {'candidate_id': 'win', 'result': self.result()},
            {'candidate_id': 'loss', 'result': self.result(total_profit_percent=-30)},
            {'candidate_id': 'empty', 'result': self.result(closed_trades=0)},
            {'candidate_id': 'error', 'result': {}, 'error': 'worker failed'},
        ]}
        apply_profit_learning(history, stages, {'discovery': 1})
        self.assertGreater(history[0]['learning_score'], history[1]['learning_score'])
        self.assertEqual(history[2]['learning_score'], 0)
        self.assertNotIn('learning_score', history[3])

    def test_later_market_regime_changes_learning_without_holdout(self):
        history = [{'candidate_id': 'a', 'learning_score': .8}]
        stages = {'discovery': [{'candidate_id': 'a', 'result': self.result()}]}
        strong = apply_profit_learning(copy.deepcopy(history), stages, {'discovery': .5})[0]['learning_score']
        stages['stress'] = [{'candidate_id': 'a', 'result': self.result(total_profit_percent=-50)}]
        weak = apply_profit_learning(history, stages, {'discovery': .5, 'stress': .5})[0]['learning_score']
        self.assertLess(weak, strong)

    def test_disqualified_profit_is_not_a_positive_training_example(self):
        history = [{'candidate_id': 'a', 'learning_score': 0}]
        stages = {'discovery': [{'candidate_id': 'a', 'result': self.result(),
                                 'objective_score': None}]}
        apply_profit_learning(history, stages, {'discovery': 1})
        self.assertEqual(history[0]['learning_score'], 0)

    def test_evidence_and_zero_labels_survive_cache_round_trip(self):
        history = [{'candidate_id': 'c000001-000001', 'params': {'x': 1},
                    'learning_score': 0., 'learning_source': 'profit_evidence_v1'},
                   {'candidate_id': 'c000001-000002', 'params': {'x': 2},
                    'learning_score': .7, 'learning_source': 'profit_evidence_v1'}]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'history.json.gz'
            optimize._write_surrogate_history_cache(path, history, ('x',), 1)
            loaded, cycle = optimize._read_surrogate_history_cache(path, ('x',))
        self.assertEqual(cycle, 1)
        self.assertEqual(loaded, history)

    def test_probe_separates_whole_search_cycles(self):
        history = [{'candidate_id': f'c{cycle:06d}-{i:06d}'}
                   for cycle in range(1, 6) for i in range(10)]
        validation, fit = chronological_probe_indices(history)
        self.assertEqual(validation, list(range(40, 50)))
        self.assertTrue(set(fit).isdisjoint(validation))
        self.assertIsNone(chronological_probe_indices(history[:10]))

    def test_learning_mode_resumes_and_legacy_stays_legacy(self):
        args = optimize.build_parser().parse_args(['--auto-learning-target', 'profit-evidence'])
        state = {'config': {}, 'optimizer_features': {'learning_target': 'profit-evidence'}}
        optimize._restore_auto_resume_args(args, state)
        self.assertEqual(args.auto_learning_target, 'profit-evidence')
        optimize._restore_auto_resume_args(args, {'config': {}})
        self.assertEqual(args.auto_learning_target, 'rank')


class CampaignLauncherTests(unittest.TestCase):
    def test_both_grids_include_sizing_and_keep_costs_fixed(self):
        for timeframe in ('1m', '15m'):
            grid = pulse.optimizer_parameter_profiles(timeframe)['quality']
            pulse.validate_parameter_grid(grid)
            self.assertEqual(grid['enable_long'], [True])
            self.assertEqual(grid['enable_short'], [True])
            for key in pulse.SHARED_PARAM_GRID:
                self.assertNotIn(key, grid)
                for side in ('long', 'short'):
                    self.assertGreaterEqual(len(grid[f'{side}_{key}']), 1)
            self.assertNotIn('fee_rate', grid)
        self.assertNotEqual(pulse.optimizer_parameter_profiles('1m')['quality'], pulse.optimizer_parameter_profiles('15m')['quality'])

    def test_joint_candidates_have_independent_parameters(self):
        grid = pulse.PARAMETER_PROFILES['quality']
        for side in ('long', 'short'):
            for key in ('leverage', 'trade_amount_percent'):
                self.assertTrue(set(grid[f'{side}_{key}']).issubset(pulse.FULL_PARAM_GRID[f'{side}_{key}']))
            self.assertTrue(pulse.is_valid_candidate({f'{side}_leverage': 100.0}))
        generator = optimize.SmartCandidateGenerator(
            grid, strategy_adapter=optimize._adapter_from_spec('pulse'))
        candidates = generator.generate_auto(32)
        self.assertEqual(len(candidates), 32)
        for params in candidates:
            self.assertTrue(params['enable_long'])
            self.assertTrue(params['enable_short'])
            self.assertTrue(pulse.is_valid_candidate(params))
        self.assertTrue(any(p['long_leverage'] != p['short_leverage'] for p in candidates))
        self.assertTrue(any(p['long_breakout_lookback_bars'] != p['short_breakout_lookback_bars'] for p in candidates))

    def test_quality_json_and_timeframe_profiles_validate_without_mutation(self):
        import pulse_strategy_config as config
        before = copy.deepcopy((config.CANONICAL_PARAMETER_DOMAINS, config.FULL_PARAM_GRID))
        adapter = resolve_strategy('pulse')
        path = Path(__file__).resolve().parents[1] / 'strategies/pulse/profiles/pulse_quality_1m.json'
        profiles = load_grid_source(path, strategy_adapter=adapter)
        self.assertEqual(profiles['full'], pulse.PARAMETER_PROFILES['quality'])
        profiles['full']['long_leverage'].append(3.)
        for timeframe in ('1m', '15m'):
            adapter.validate_profiles(pulse.optimizer_parameter_profiles(timeframe))
        self.assertEqual((config.CANONICAL_PARAMETER_DOMAINS, config.FULL_PARAM_GRID), before)

    def test_cli_rejects_stale_profile_instead_of_filtering_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'stale_profile.json'
            profile = {'long_leverage': [5., 20.], 'short_leverage': [3., 5.]}
            path.write_text(json.dumps(profile))
            args = optimize.build_parser().parse_args(['--strategy', 'pulse', '--param-grid', str(path)])
            with self.assertRaises(ValueError) as error:
                optimize._profiles_from_args(args)
            for detail in ('stale_profile.json', 'long_leverage', 'unsupported: [20.0]', 'allowed: [1.0, 2.0'):
                self.assertIn(detail, str(error.exception))
            self.assertEqual(json.loads(path.read_text()), profile)

    def test_shared_alias_and_allocation_cannot_bypass_domains(self):
        for key, value in [('leverage', 20.), ('trade_amount_percent', .99),
                           ('long_trade_amount_percent', .99), ('short_leverage', 15.)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key + '.*unsupported'):
                resolve_strategy('pulse').validate_profile({key: [value]})

    def test_resume_rejects_stale_saved_grid_before_candidate_generation(self):
        with tempfile.TemporaryDirectory() as directory:
            args = optimize.build_parser().parse_args(['--strategy', 'pulse', '--output-dir', directory])
            args._parameter_profiles = {'full': {'long_leverage': [5., 10.]}}
            args._strategy_adapter = resolve_strategy('pulse')
            Path(directory, 'auto_state.json').write_text('{"config": {}}')
            with patch.object(optimize, '_restore_auto_resume_args', return_value={
                    'parameter_grid': {'short_leverage': [20., 5.]}}), patch.object(
                    optimize, 'SmartCandidateGenerator') as generator:
                with self.assertRaisesRegex(ValueError, 'saved checkpoint.*short_leverage.*unsupported'):
                    optimize.run_auto_optimization(args)
            generator.assert_not_called()



if __name__ == '__main__':
    unittest.main()
