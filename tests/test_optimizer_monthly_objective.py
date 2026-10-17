import copy
import csv
import io
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import optimize
from optimizer_objective import (
    OBJECTIVE_POLICY, assert_objective_policy, objective_breakdown,
    score_months, monthly_net_return, objective_columns,
)


def observation(months=(.01, .01, .01, .01), **overrides):
    return dict(score=80., total_profit_percent=100 * (math.prod(1 + x for x in months) - 1),
                maximum_drawdown=-2., closed_trades=40, liquidations=0,
                monthly_returns=list(months), calendar_months=len(months),
                monthly_observed_months=len(months), monthly_full_months=len(months)) | overrides


class MonthlyObjectiveTests(unittest.TestCase):
    def details(self, result):
        return objective_breakdown(result, result['score'])

    def test_monthly_and_objective_exports_have_unique_column_names(self):
        for fields in (optimize._result_fieldnames(('x',)), optimize._auto_stage_fieldnames(('x',))):
            self.assertEqual(len(fields), len(set(fields)))

    def test_user_example_compares_annual_and_monthly_base_rates(self):
        annual = self.details(observation((.01,) * 12, score=500.))
        monthly = self.details(observation((.01,), score=60.))
        self.assertEqual(annual['objective_raw_base_score'], 500.)
        self.assertAlmostEqual(annual['objective_base_score'], 500 / 12)
        self.assertEqual(monthly['objective_base_score'], 60.)
        self.assertEqual(annual['objective_score_unit'], 'continuous_monthly_search')
        self.assertLess(annual['objective_base_score'], monthly['objective_base_score'])

    def test_equal_per_month_base_is_equal_for_one_four_and_twelve_months(self):
        for count in (1, 4, 12):
            with self.subTest(count=count):
                details = self.details(observation((.01,) * count, score=60. * count,
                                                   closed_trades=10 * count))
                self.assertEqual(details['objective_base_score'], 60.)
                self.assertAlmostEqual(details['monthly_net_return_percent'], 1.)

    def test_longer_track_record_adds_evidence_without_accumulating_monthly_gains(self):
        four = self.details(observation((.01,) * 4, closed_trades=40))
        twelve = self.details(observation((.01,) * 12, closed_trades=120))
        self.assertGreater(twelve['monthly_consistency_bonus'], four['monthly_consistency_bonus'])
        self.assertAlmostEqual(four['monthly_profit_strength'], twelve['monthly_profit_strength'])
        self.assertAlmostEqual(four['monthly_magnitude_bonus'], twelve['monthly_magnitude_bonus'])
        self.assertGreater(twelve['monthly_total_bonus'], four['monthly_total_bonus'])

    def test_one_month_ten_percent_and_above_get_more_credit_than_one_or_two(self):
        cases = [self.details(observation((profit,), score=60., closed_trades=10))
                 for profit in (.01, .02, .10, .12, .20)]
        rewards = [row['monthly_magnitude_bonus'] for row in cases]
        scores = [row['objective_score'] for row in cases]
        self.assertEqual(rewards, sorted(set(rewards)))
        self.assertEqual(scores, sorted(set(scores)))
        self.assertGreater(rewards[2] - rewards[1], 10.)
        self.assertEqual(cases[0]['monthly_consistency_bonus'], 0.)
        self.assertAlmostEqual(cases[2]['monthly_profit_magnitude'], .5)
        self.assertAlmostEqual(cases[2]['monthly_magnitude_support'], .25)

    def test_consistency_weight_doubled_and_magnitude_reward_is_separate(self):
        row = self.details(observation())
        strength = row['monthly_profit_strength']
        self.assertAlmostEqual(row['monthly_ratio_bonus'], 120 * row['monthly_reliability_score'] / 100 * strength)
        self.assertEqual(row['monthly_all_positive_bonus'], 0.)
        self.assertGreater(row['monthly_magnitude_bonus'], 0.)
        self.assertAlmostEqual(row['monthly_total_bonus'],
                               row['monthly_consistency_bonus'] + row['monthly_magnitude_bonus']
                               + row['monthly_target_bonus'] + row['monthly_worst_profit_bonus'])

    def test_magnitude_mean_counts_flat_and_losing_months_and_has_no_ten_percent_cliff(self):
        row = self.details(observation((.10, .02, 0., -.01)))
        self.assertAlmostEqual(row['monthly_profit_magnitude'], (.5 + 1 / 6) / 4)
        left, right = [self.details(observation((value,)))['monthly_magnitude_bonus']
                       for value in (.10 - 1e-9, .10 + 1e-9)]
        self.assertGreater(right, left)
        self.assertLess(right - left, .0001)

    def test_high_monthly_profits_remain_bounded_and_do_not_accumulate_with_duration(self):
        four = self.details(observation((.10,) * 4, score=240.))
        twelve = self.details(observation((.10,) * 12, score=720., closed_trades=120))
        self.assertGreater(twelve['objective_score'], four['objective_score'])
        for row in (four, twelve, self.details(observation((10.,) * 4))):
            self.assertLessEqual(row['monthly_consistency_bonus'], 160.)
            self.assertLessEqual(row['monthly_magnitude_bonus'], 120.)
            self.assertLessEqual(row['monthly_total_bonus'], 560.)
            self.assertLessEqual(row['objective_score'], 100.)

    def test_magnitude_support_rejects_missing_evidence_and_limits_short_samples(self):
        single = self.details(observation((.10,), closed_trades=10))
        full = self.details(observation((.10,) * 4))
        sparse = self.details(observation((.10,) * 4, closed_trades=1))
        self.assertLess(single['monthly_magnitude_bonus'], full['monthly_magnitude_bonus'])
        self.assertLess(sparse['monthly_magnitude_bonus'], full['monthly_magnitude_bonus'])
        for result in (observation(liquidations=1), observation(closed_trades=0),
                       observation(calendar_months=5, monthly_full_months=5),
                       observation((.10,), monthly_full_months=0),
                       observation((.10, .10, .10, -.50))):
            with self.subTest(result=result):
                self.assertEqual(self.details(result)['monthly_magnitude_bonus'], 0.)

    def test_repeated_gains_outrank_one_lucky_month_at_the_same_total_return(self):
        spike = (1.1 ** 4 / 1.01 ** 3) - 1
        stable = self.details(observation((.10,) * 4))
        concentrated = self.details(observation((spike, .01, .01, .01)))
        self.assertAlmostEqual(stable['monthly_net_return_percent'], concentrated['monthly_net_return_percent'])
        self.assertGreater(stable['monthly_magnitude_bonus'], concentrated['monthly_magnitude_bonus'])
        self.assertGreater(stable['objective_score'], concentrated['objective_score'])

    def test_new_bonus_is_reported_in_csv_columns_and_json(self):
        result = observation((.10,) * 4)
        row = objective_columns(result, result['score'])
        self.assertGreater(row['monthly_magnitude_bonus'], 0.)
        self.assertAlmostEqual(row['monthly_total_bonus'],
                               json.loads(row['objective_breakdown_json'])['monthly_total_bonus'])

    def test_duration_accounts_for_full_flat_missing_and_partial_months(self):
        self.assertEqual(score_months(observation((.01,) * 12, backtest_days=365.)), 12.)
        self.assertEqual(score_months(observation((0.,) * 12)), 12.)
        self.assertEqual(score_months(observation(calendar_months=12, monthly_full_months=12)), 12.)
        partial = observation((.01,), monthly_full_months=0, backtest_days=15.)
        self.assertEqual(score_months(partial), 1.)
        self.assertAlmostEqual(score_months(dict(backtest_days=91.3125)), 3.)

    def test_duration_without_series_still_normalizes_base(self):
        result = dict(score=500., backtest_days=365.25)
        details = self.details(result)
        self.assertAlmostEqual(details['objective_base_score'], 500 / 12)
        self.assertAlmostEqual(details['objective_score'], 500 / 12)
        self.assertEqual(details['monthly_consistency_bonus'], 0.)

    def test_monthly_return_uses_compounding_and_handles_bankruptcy(self):
        self.assertAlmostEqual(monthly_net_return(dict(total_profit_percent=21., calendar_months=2)), 10.)
        self.assertEqual(monthly_net_return(dict(total_profit_percent=-100., calendar_months=12)), -100.)
        self.assertIsNone(monthly_net_return({}))

    def test_auto_does_not_normalize_monthly_objective_twice(self):
        for count in (1, 4, 12):
            result = observation((.01,) * count, score=60. * count, closed_trades=10 * count)
            score = optimize._objective_score(result)
            candles = count * optimize._ACTIVE_CANDLES_PER_YEAR / 12
            self.assertEqual(optimize._comparable_objective_score(score, candles, result), score)
        self.assertAlmostEqual(optimize._comparable_objective_score(500., optimize._ACTIVE_CANDLES_PER_YEAR, {}), 500 / 12)
        self.assertIsNone(optimize._comparable_objective_score(None, 100, {}))

    def test_missing_duration_fallback_is_independent_of_candle_timeframe(self):
        for minutes in (1, 5, 15, 60):
            per_year = 365.25 * 24 * 60 / minutes
            with self.subTest(minutes=minutes), patch.object(optimize, '_ACTIVE_CANDLES_PER_YEAR', per_year):
                self.assertAlmostEqual(optimize._comparable_objective_score(500., per_year, {}), 500 / 12)
                self.assertEqual(optimize._comparable_objective_score(60., per_year / 24, {}), 60.)

    def test_validation_compares_monthly_rates_not_annual_totals(self):
        train = dict(score=720., calendar_months=12, monthly_full_months=12)
        validation = dict(score=60., calendar_months=1, monthly_full_months=1)
        self.assertEqual(optimize._robust_validation_score(train, validation, .5,
            train_candles=35064, validation_candles=2922), 60.)

    def test_profit_learning_rewards_longer_evidence_at_same_monthly_return(self):
        from optimizer_evidence import profit_evidence
        monthly = observation((.01,) * 4, closed_trades=100)
        annual = observation((.01,) * 12, closed_trades=100)
        self.assertGreater(profit_evidence(annual), profit_evidence(monthly))

    def test_all_positive_months_outweigh_larger_spiky_raw_score(self):
        stable = observation()
        lucky = observation((-.01, -.01, -.01, .073), score=90.)
        self.assertGreater(lucky['score'], stable['score'])
        self.assertGreater(optimize._objective_score(stable), optimize._objective_score(lucky))
        details = self.details(stable)
        self.assertEqual(details['monthly_all_positive_bonus'], 0.)
        self.assertLess(details['monthly_consistency_bonus'], 1.)
        self.assertLess(details['objective_score'], 0.)

    def test_ratio_and_perfect_bonus_increase_with_positive_month_count(self):
        bonuses = [self.details(observation(months, total_profit_percent=4.))['monthly_consistency_bonus']
                   for months in ((.07, -.01, -.01, -.01), (.04, .02, -.01, -.01),
                                  (.02, .02, .01, -.01), (.01,) * 4)]
        self.assertEqual(bonuses, sorted(bonuses))
        self.assertEqual(len(set(bonuses)), 4)
        self.assertGreater(bonuses[-1] - bonuses[-2], 0.)

    def test_flat_months_stay_in_denominator_and_block_perfect_bonus(self):
        details = self.details(observation((.04, 0., 0., 0.)))
        self.assertEqual(details['monthly_positive_ratio'], .25)
        self.assertFalse(details['monthly_all_positive'])
        self.assertEqual(details['monthly_all_positive_bonus'], 0.)

    def test_tiny_profits_do_not_get_large_bonus(self):
        tiny = self.details(observation((1e-9,) * 4))
        self.assertLess(tiny['monthly_consistency_bonus'], .0001)

    def test_sparse_and_short_samples_get_less_credit(self):
        dense = self.details(observation())
        sparse = self.details(observation(closed_trades=2))
        short = self.details(observation((.01, .01)))
        single = self.details(observation((.04,)))
        self.assertLess(sparse['monthly_consistency_bonus'], dense['monthly_consistency_bonus'])
        self.assertLess(short['monthly_consistency_bonus'], dense['monthly_consistency_bonus'])
        self.assertEqual(single['monthly_consistency_bonus'], 0.)

    def test_partial_months_are_not_four_complete_months(self):
        details = self.details(observation(monthly_full_months=2))
        self.assertAlmostEqual(details['monthly_evidence_support'], 1 / 3)
        self.assertEqual(details['monthly_all_positive_bonus'], 0.)

    def test_missing_months_cannot_get_consistency_bonus(self):
        details = self.details(observation(calendar_months=5, monthly_full_months=5))
        self.assertEqual(details['monthly_status'], 'missing_months')
        self.assertEqual(details['monthly_consistency_bonus'], 0.)
        self.assertEqual(details['monthly_positive_ratio'], .8)

    def test_negative_total_return_cannot_get_positive_objective(self):
        result = observation((.01, .01, .01, -.10), score=1000.)
        details = self.details(result)
        self.assertEqual(details['monthly_consistency_bonus'], 0.)
        self.assertGreaterEqual(details['economic_score_penalty'], 0.)
        self.assertGreater(details['monthly_tail_penalty'], 0.)
        self.assertLessEqual(optimize._objective_score(result), 0.)

    def test_liquidations_get_no_monthly_reward(self):
        self.assertEqual(self.details(observation(liquidations=1))['monthly_consistency_bonus'], 0.)

    def test_monthly_no_trades_invalid_and_hard_risk_gates_stay_authoritative(self):
        inactive = observation(closed_trades=0)
        self.assertEqual(optimize._objective_score(inactive), -4000.)
        self.assertEqual(self.details(inactive)['monthly_consistency_bonus'], 0.)
        self.assertEqual(optimize._objective_score(inactive, min_trades=1), -math.inf)
        self.assertEqual(optimize._objective_score(observation(closed_trades=0, score=-1e6)), -1e6 / 4)
        self.assertEqual(optimize._objective_score(observation(), min_trades=50), -math.inf)
        self.assertEqual(optimize._objective_score(observation(maximum_drawdown=-20), max_drawdown=10), -math.inf)
        with patch('evaluation_termination.hard_rejected', return_value=True):
            self.assertEqual(optimize._objective_score(observation(score=1000.)), -math.inf)

    def test_invalid_series_and_coverage_fail_closed(self):
        for overrides in (dict(monthly_returns=[float('nan')] * 4),
                          dict(monthly_returns=[float('inf')] * 4),
                          dict(monthly_returns=[None] * 4), dict(monthly_returns='bad'),
                          dict(monthly_returns=[-1.1] * 4), dict(calendar_months=3),
                          dict(monthly_full_months=-1), dict(monthly_observed_months=3),
                          dict(calendar_months=float('nan'))):
            with self.subTest(overrides=overrides):
                details = self.details(observation(**overrides))
                self.assertEqual(optimize._objective_score(observation(**overrides)), -math.inf)
                json.dumps(details, allow_nan=False)

    def test_missing_monthly_series_is_neutral_for_custom_strategies(self):
        self.assertEqual(optimize._objective_score(dict(score=42.)), 42.)
        self.assertEqual(optimize._objective_score(dict(score=42., monthly_returns=[])), 42.)

    def test_worst_month_downside_and_concentration_are_separate_penalties(self):
        smooth = self.details(observation(total_profit_percent=4.))
        concentrated = self.details(observation((.037, .001, .001, .001), total_profit_percent=4.))
        losing = self.details(observation((.04, .02, -.005, -.015), total_profit_percent=4.))
        self.assertEqual(smooth['monthly_concentration_penalty'], 0.)
        self.assertGreater(concentrated['monthly_concentration_penalty'], 5.)
        self.assertGreater(losing['monthly_downside_penalty'], 0.)
        self.assertGreater(losing['monthly_worst_month_penalty'], 0.)
        self.assertLess(concentrated['objective_score'], smooth['objective_score'])

    def test_low_support_never_erases_downside_penalties(self):
        months = (.05, -.01, .01, -.02)
        dense = self.details(observation(months))
        sparse = self.details(observation(months, closed_trades=1))
        for field in ('monthly_downside_penalty', 'monthly_worst_month_penalty',
                      'monthly_concentration_penalty'):
            self.assertEqual(dense[field], sparse[field])

    def test_breakdown_reconciles_without_mutating_financial_metrics(self):
        result = observation((.05, -.01, .01, -.02))
        original = copy.deepcopy(result)
        details = self.details(result)
        expected = (details['objective_raw_contribution'] + details['monthly_total_bonus']
                    - sum(details[key] for key in ('monthly_downside_penalty',
                        'monthly_floor_shortfall_penalty', 'monthly_tail_penalty', 'monthly_bad_ratio_penalty',
                        'monthly_worst_month_penalty', 'monthly_concentration_penalty',
                        'absolute_drawdown_penalty', 'economic_score_penalty', 'nonpositive_return_penalty')))
        self.assertAlmostEqual(expected, details['qualification_score'])
        self.assertAlmostEqual(optimize._objective_score(result), 100 * math.tanh(details['objective_search_signal'] / 100))
        self.assertEqual(result, original)

    def test_frequency_policy_penalty_is_preserved(self):
        result = observation(backtest_days=120., research_quality_policy=dict(
            minimum_per_day=.01, preferred_min=.5, preferred_max=5., extreme_max=10., max_drawdown=10.))
        self.assertLess(self.details(result)['objective_base_score'], result['score'])
        result['closed_trades'] = 1
        self.assertEqual(optimize._objective_score(result), -math.inf)

    def test_old_objective_checkpoint_cannot_mix_scores(self):
        for config in ({}, {'objective_policy': 'monthly-consistency-v1'},
                       {'objective_policy': 'monthly-consistency-v2'},
                       {'objective_policy': 'monthly-consistency-v3'},
                       {'objective_policy': 'monthly-targets-v4'}, {'objective_policy': 'other'}):
            with self.assertRaisesRegex(ValueError, 'NEW --output-dir'):
                assert_objective_policy(config)
        assert_objective_policy({'objective_policy': OBJECTIVE_POLICY})

    def test_legacy_report_does_not_relabel_old_scores_as_new_objective(self):
        record = dict(candidate_id='legacy', params={}, cycle=1, robust_score=10.,
                      stage_metrics={'final': observation()})
        summary = optimize._candidate_summary(record, 1, 'params.json', state={'config': {}})
        self.assertEqual(summary['objective_policy'], 'legacy-unversioned')
        self.assertEqual(summary['stage_objective_breakdowns'], {})
        row = optimize._flatten_hall_record(record, (), 1, state={'config': {}})
        self.assertNotIn('monthly_consistency_bonus', row)


@patch('ma_strategy.validate_parameter_grid', lambda grid: None)
class MonthlySearchIntegrationTests(unittest.TestCase):
    @staticmethod
    def reliability_strategy(tune, start, end):
        if tune['x'] == 1:
            return observation((.08,) * 30 + (-.01,) * 6, score=10., closed_trades=360)
        return observation((.20,) * 12 + (-.01,) * 24, score=1e9, closed_trades=360)

    def test_smart_and_auto_prefer_thirty_over_twelve_positive_months(self):
        commands = [
            ['--mode', 'smart', '--tests', '2', '--batch-size', '2', '--elite-size', '1',
             '--start', '0', '--end', '40'],
            ['--auto', '--auto-tests', '2', '--auto-validation-top', '2',
             '--auto-stress-top', '2', '--auto-final-top', '1', '--auto-cycles', '1',
             '--auto-stress-start', '0', '--auto-validation-start', '20',
             '--auto-discovery-start', '30', '--auto-end', '40'],
        ]
        for command in commands:
            args = optimize.build_parser().parse_args(command + [
                '--workers', '1', '--log-every', '0', '--excel-top', '0'])
            with self.subTest(mode=command[0]), tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
                args.output_dir = temp
                runner = optimize.run_auto_optimization if command[0] == '--auto' else optimize.run_optimization
                with patch('optimize._init_worker'), patch('optimize.ma_strategy', self.reliability_strategy):
                    best = runner(args, grid={'x': [1, 2]})
                self.assertEqual(best['params']['x'], 1)
                path = ('cycles/cycle_000001/discovery_results.csv' if command[0] == '--auto'
                        else 'optimization_results.csv')
                with optimize._open_csv_text(optimize._resolve_csv_path(Path(temp) / path)) as stream:
                    rows = list(csv.DictReader(stream))
                good = next(row for row in rows if row['x'] == '1')
                bad = next(row for row in rows if row['x'] == '2')
                self.assertGreater(float(good['monthly_reliability_score']), 20 * float(bad['monthly_reliability_score']))
                self.assertGreater(float(good['objective_score']), 0.)
                self.assertLess(float(bad['objective_score']), 0.)

    @staticmethod
    def fake_strategy(tune, start, end):
        if tune['x'] == 1:
            return observation()
        return observation((-.01, -.01, -.01, .073), score=91. - tune['x'])

    @staticmethod
    def magnitude_strategy(tune, start, end):
        # One full month has no consistency reward. Only the new magnitude
        # component can overturn the weak candidate's higher raw score.
        return observation((.01 if tune['x'] == 1 else .12,),
                           score=82. - tune['x'], closed_trades=10)

    def test_smart_selects_stronger_single_month_despite_lower_raw_score(self):
        args = optimize.build_parser().parse_args([
            '--mode', 'smart', '--tests', '2', '--batch-size', '2', '--elite-size', '1',
            '--workers', '1', '--start', '0', '--end', '10', '--excel-top', '0', '--log-every', '0'])
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            args.output_dir = temp
            with patch('optimize._init_worker'), patch('optimize.ma_strategy', self.magnitude_strategy):
                best = optimize.run_optimization(args, grid={'x': [1, 2]})
            self.assertEqual(best['params']['x'], 2)
            summary = json.loads((Path(temp) / 'optimization_summary.json').read_text(encoding='utf-8'))
            self.assertGreater(summary['best_objective_breakdown']['monthly_magnitude_bonus'], 15.)
            self.assertEqual(summary['best_objective_breakdown']['monthly_consistency_bonus'], 0.)

    def test_auto_selects_stronger_single_month_and_exports_new_reward(self):
        args = optimize.build_parser().parse_args([
            '--auto', '--auto-tests', '2', '--auto-validation-top', '2',
            '--auto-stress-top', '2', '--auto-final-top', '1', '--auto-cycles', '1',
            '--auto-stress-start', '0', '--auto-validation-start', '20',
            '--auto-discovery-start', '30', '--auto-end', '40',
            '--workers', '1', '--log-every', '0', '--excel-top', '0'])
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            args.output_dir = temp
            with patch('optimize._init_worker'), patch('optimize.ma_strategy', self.magnitude_strategy):
                best = optimize.run_auto_optimization(args, grid={'x': [1, 2]})
            self.assertEqual(best['params']['x'], 2)
            state = json.loads((Path(temp) / 'auto_state.json').read_text(encoding='utf-8'))
            self.assertEqual(state['config']['objective_policy'], OBJECTIVE_POLICY)
            csv_path = optimize._resolve_csv_path(Path(temp) / 'cycles/cycle_000001/discovery_results.csv')
            with optimize._open_csv_text(csv_path) as stream:
                rows = list(csv.DictReader(stream))
            high = next(row for row in rows if row['x'] == '2')
            self.assertGreater(float(high['monthly_magnitude_bonus']), 15.)
            self.assertEqual(float(high['monthly_consistency_bonus']), 0.)
            self.assertEqual(float(high['score']), 80.)

    def test_smart_uses_monthly_objective_for_elites_best_and_csv(self):
        args = optimize.build_parser().parse_args([
            '--mode', 'smart', '--tests', '4', '--batch-size', '2', '--elite-size', '1',
            '--workers', '1', '--start', '0', '--end', '10', '--excel-top', '0', '--log-every', '0'])
        seen_elites = []

        def generate(count, elites, **kwargs):
            seen_elites.append(copy.deepcopy(elites))
            return [{'x': value} for value in ((1, 2) if len(seen_elites) == 1 else (3, 4))]

        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            args.output_dir = temp
            with patch('optimize._init_worker'), patch('optimize.ma_strategy', self.fake_strategy), \
                    patch.object(optimize.SmartCandidateGenerator, 'generate', side_effect=generate):
                best = optimize.run_optimization(args, grid={'x': [1, 2, 3, 4]})
            self.assertEqual(best['params']['x'], 1)
            self.assertEqual(seen_elites[1][0]['params']['x'], 1)
            with (Path(temp) / 'optimization_results.csv').open(encoding='utf-8') as stream:
                rows = list(csv.DictReader(stream))
            first = next(row for row in rows if row['x'] == '1')
            details = json.loads(first['objective_breakdown_json'])
            self.assertAlmostEqual(float(first['objective_score']), details['objective_score'])
            self.assertEqual(first['objective_normalization_months'], '4.0')
            self.assertEqual(first['objective_score_unit'], 'continuous_monthly_search')
            self.assertEqual(float(first['objective_base_score']), 20.)
            self.assertEqual(first['score'], '80.0')
            summary = json.loads((Path(temp) / 'optimization_summary.json').read_text(encoding='utf-8'))
            self.assertTrue(summary['best_objective_breakdown']['monthly_all_positive'])
            self.assertEqual(summary['objective_policy'], OBJECTIVE_POLICY)
            # Identical current-version resume remains valid and does no replay.
            args.resume = True
            with patch('optimize._init_worker'), patch('optimize.ma_strategy') as replay:
                optimize.run_optimization(args, grid={'x': [1, 2, 3, 4]})
            replay.assert_not_called()

    def test_auto_funnel_selects_monthly_winner_and_versions_state(self):
        args = optimize.build_parser().parse_args([
            '--auto', '--auto-tests', '4', '--auto-validation-top', '3',
            '--auto-stress-top', '2', '--auto-final-top', '1', '--auto-cycles', '1',
            '--auto-stress-start', '0', '--auto-validation-start', '20',
            '--auto-discovery-start', '30', '--auto-end', '40',
            '--workers', '1', '--log-every', '0', '--excel-top', '0'])
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            args.output_dir = temp
            with patch('optimize._init_worker'), patch('optimize.ma_strategy', self.fake_strategy):
                best = optimize.run_auto_optimization(args, grid={'x': [1, 2, 3, 4]})
            self.assertEqual(best['params']['x'], 1)
            state_path = Path(temp) / 'auto_state.json'
            state = json.loads(state_path.read_text(encoding='utf-8'))
            self.assertEqual(state['config']['objective_policy'], OBJECTIVE_POLICY)
            csv_path = optimize._resolve_csv_path(Path(temp) / 'cycles/cycle_000001/discovery_results.csv')
            with optimize._open_csv_text(csv_path) as stream:
                rows = list(csv.DictReader(stream))
            stable = next(row for row in rows if row['x'] == '1')
            self.assertGreater(float(stable['monthly_consistency_bonus']), 0.)
            self.assertLess(float(stable['objective_score']), 0.)
            self.assertEqual(float(stable['time_normalized_score']), float(stable['objective_score']))
            self.assertEqual(stable['objective_score_unit'], 'continuous_monthly_search')
            args.resume = True
            state['config'].pop('objective_policy')
            state_path.write_text(json.dumps(state), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'NEW --output-dir'):
                optimize.run_auto_optimization(args, grid={'x': [1, 2, 3, 4]})


if __name__ == '__main__':
    unittest.main()
