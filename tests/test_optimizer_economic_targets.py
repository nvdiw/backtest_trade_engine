import copy
from dataclasses import replace
import json
import math
import tempfile
import unittest
from pathlib import Path

import optimize
from optimizer_evidence import profit_evidence
from optimizer_targets import DEFAULT_TARGETS, EconomicTargets, economic_evidence
from optimizer_objective import objective_breakdown


def result(monthly=.08, count=12, dd=5., score=80., trades=None):
    months = [monthly] * count if isinstance(monthly, (int, float)) else list(monthly)
    count = len(months)
    return dict(score=score, monthly_returns=months, calendar_months=count,
        monthly_full_months=count, monthly_observed_months=count,
        total_profit_percent=100 * (math.prod(1 + r for r in months) - 1),
        maximum_drawdown=-dd, closed_trades=trades if trades is not None else 10 * count,
        liquidations=0, long_trades=60, short_trades=60, long_profit=50., short_profit=50.)


def auto_record(metrics):
    return dict(candidate_id='a', params={}, robust_score=95., recency_score=90.,
        stage_consistency_score=95., worst_stage_percentile=.9,
        stage_metrics={s: copy.deepcopy(metrics) for s in optimize.AUTO_STAGE_ORDER})


class EconomicTargetTests(unittest.TestCase):
    def test_annual_target_and_monthly_equivalents_are_compounded(self):
        row = economic_evidence(result(.05))
        self.assertAlmostEqual(row['required_monthly_return_percent'], 5.494414652879204)
        self.assertAlmostEqual(row['annual_equivalent_return_percent'], 79.58563260221293)
        self.assertFalse(row['economic_target_met'])

    def test_small_positive_returns_never_qualify_even_with_enormous_raw_score(self):
        for monthly in (.0001, .01, .02, .03, .04, .05):
            with self.subTest(monthly=monthly):
                observation = result(monthly, score=1e12, dd=.01)
                details = objective_breakdown(observation, observation['score'])
                self.assertLess(details['qualification_score'], 0.)
                self.assertFalse(details['economic_qualified'])
                self.assertLessEqual(details['objective_raw_contribution'], 10.)
                self.assertLess(profit_evidence(observation), .5)

    def test_three_to_four_percent_in_a_year_is_not_high_score(self):
        for annual in (.03, .04):
            observation = result(math.expm1(math.log1p(annual) / 12), score=1e12)
            self.assertLess(optimize._objective_score(observation), -70.)

    def test_stable_six_and_eight_percent_pass_but_eight_is_more_valuable(self):
        six, eight = result(.06), result(.08)
        self.assertTrue(economic_evidence(six)['economic_qualified'])
        self.assertTrue(economic_evidence(eight)['economic_qualified'])
        self.assertGreater(optimize._objective_score(eight), optimize._objective_score(six))
        self.assertGreater(optimize._objective_score(six), 0.)

    def test_stable_floor_beats_lower_annual_growth_with_a_near_zero_quarter(self):
        steady, uneven = result(.06), result([.08] * 9 + [.0001] * 3)
        self.assertTrue(economic_evidence(uneven)['economic_qualified'])
        self.assertGreater(steady['total_profit_percent'], uneven['total_profit_percent'])
        self.assertGreater(optimize._objective_score(steady), optimize._objective_score(uneven))

    def test_no_raw_score_can_overturn_a_qualified_economic_candidate(self):
        weak, strong = result(.03, score=1e300), result(.08, score=-1e300)
        self.assertGreater(optimize._objective_score(strong), optimize._objective_score(weak))

    def test_eleven_losing_months_and_one_thousand_percent_lose_to_stable_five(self):
        spike = result([-.01] * 11 + [10.], score=1e12, dd=12.)
        stable = result(.05, score=0.)
        self.assertGreater(spike['total_profit_percent'], 800.)
        self.assertLess(economic_evidence(spike)['robust_monthly_return_percent'], 0.)
        self.assertLess(optimize._objective_score(spike), optimize._objective_score(stable))
        self.assertFalse(economic_evidence(spike)['economic_target_met'])

    def test_three_hundred_percent_with_sixty_percent_drawdown_cannot_qualify(self):
        risky = result(math.expm1(math.log(4.) / 12), dd=60., score=1e12)
        steady = result(.08, dd=5.)
        self.assertAlmostEqual(risky['total_profit_percent'], 300.)
        self.assertFalse(economic_evidence(risky)['economic_qualified'])
        self.assertLess(optimize._objective_score(risky), 0.)
        self.assertGreater(optimize._objective_score(steady), optimize._objective_score(risky))
        self.assertEqual(optimize._auto_candidate_decision(auto_record(risky))['decision'], 'REJECT')

    def test_drawdown_penalty_never_shrinks_when_drawdown_increases(self):
        observations = [result([.08, -.01, .08, .08] * 3, dd=v) for v in (1, 5, 10, 20, 40, 60)]
        breakdown = [objective_breakdown(r, r['score']) for r in observations]
        for field in ('monthly_downside_penalty', 'monthly_worst_month_penalty'):
            self.assertEqual(len(set(r[field] for r in breakdown)), 1)
        scores = [r['objective_score'] for r in breakdown]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_average_growth_does_not_hide_too_few_target_months(self):
        observation = result([.04] * 4 + [.15] * 8)
        evidence = economic_evidence(observation)
        self.assertGreater(evidence['annual_equivalent_return_percent'], 90.)
        self.assertLess(evidence['monthly_floor_met_ratio'], .75)
        self.assertFalse(evidence['economic_target_met'])

    def test_more_than_one_sixth_nonpositive_months_blocks_qualification(self):
        for value in (0., -.001):
            observation = result([.08] * 9 + [value] * 3)
            self.assertFalse(economic_evidence(observation)['economic_target_met'])
            self.assertLess(objective_breakdown(observation, observation['score'])['qualification_score'], 0.)

    def test_short_or_sparse_result_is_guidance_not_qualified(self):
        for observation in (result(.08, count=1), result(.08, count=3), result(.08, trades=2)):
            evidence = economic_evidence(observation)
            self.assertTrue(evidence['economic_target_met'])
            self.assertFalse(evidence['economic_qualified'])
            self.assertLess(objective_breakdown(observation, observation['score'])['qualification_score'], 0.)

    def test_inactivity_cannot_beat_small_positive_exploration_candidates(self):
        inactive = result(0., score=0., trades=0)
        weak_but_active = result(.01, score=0.)
        self.assertLess(optimize._objective_score(inactive), optimize._objective_score(weak_but_active))
        self.assertLess(optimize._objective_score(dict(score=0., closed_trades=0)),
                        optimize._objective_score(weak_but_active))

    def test_longer_history_gets_bounded_evidence_credit_at_same_monthly_rate(self):
        four, twelve = result(.08, count=4, score=240.), result(.08, count=12, score=720.)
        self.assertGreater(optimize._objective_score(twelve), optimize._objective_score(four))
        self.assertLess(optimize._objective_score(twelve), 100.)

    def test_missing_and_invalid_observations_cannot_be_accepted(self):
        for overrides in ({'monthly_returns': None}, {'monthly_returns': [float('nan')] * 12},
                          {'calendar_months': 13, 'monthly_full_months': 13},
                          {'monthly_full_months': 11}, {'maximum_drawdown': float('inf')}):
            observation = result() | overrides
            self.assertFalse(economic_evidence(observation)['economic_qualified'])
            self.assertNotEqual(optimize._auto_candidate_decision(auto_record(observation))['decision'], 'ACCEPT')

    def test_auto_cannot_turn_best_in_a_weak_batch_into_accept(self):
        row = auto_record(result(.03))
        decision = optimize._auto_candidate_decision(row)
        self.assertEqual(decision['decision'], 'WATCH')
        self.assertTrue(any('annual_return_below_target' in text for text in decision['decision_reasons']))
        self.assertEqual(optimize._auto_candidate_decision(auto_record(result(.08)))['decision'], 'ACCEPT')

    def test_latest_validation_target_is_required_even_if_final_is_strong(self):
        row = auto_record(result(.08))
        row['stage_metrics']['validation'] = result(.03)
        self.assertEqual(optimize._auto_candidate_decision(row)['decision'], 'WATCH')

    def test_percentile_aggregation_is_not_positive_when_all_candidates_miss_target(self):
        stages = {s: [dict(candidate_id='a', params={}, result=result(.03),
                           objective_score=-20., time_normalized_score=-20.)]
                  for s in ('discovery', 'validation', 'stress', 'final')}
        combined = optimize._combine_auto_stage_records(stages)[0]
        self.assertTrue(math.isfinite(combined['robust_score']))
        self.assertNotEqual(combined['decision'], 'ACCEPT')

    def test_financial_observations_are_not_rewritten_and_json_is_finite(self):
        observation = result([.08] * 11 + [-.01])
        original = copy.deepcopy(observation)
        details = objective_breakdown(observation, observation['score'])
        json.dumps(details, allow_nan=False)
        self.assertEqual(observation, original)
        expected = details['objective_raw_contribution'] + details['monthly_total_bonus'] - sum(
            details[k] for k in ('monthly_downside_penalty', 'monthly_worst_month_penalty',
            'monthly_floor_shortfall_penalty', 'monthly_tail_penalty', 'monthly_bad_ratio_penalty',
            'monthly_concentration_penalty', 'absolute_drawdown_penalty', 'economic_score_penalty',
            'nonpositive_return_penalty'))
        self.assertAlmostEqual(expected, details['qualification_score'])
        self.assertAlmostEqual(details['objective_score'], 100 * math.tanh(details['objective_search_signal'] / 100))

    def test_manifest_marks_low_profit_best_as_search_seed(self):
        with tempfile.TemporaryDirectory() as temp:
            optimize._write_best_params_manifest(temp, status='final', selection_basis='test', metrics=result(.03))
            saved = json.loads((Path(temp) / 'best_params_manifest.json').read_text())
        self.assertFalse(saved['meets_economic_targets'])
        self.assertIn('search seed', saved['instruction'])

    def test_robust_validation_cannot_approve_strong_validation_after_weak_training(self):
        self.assertLess(optimize._robust_validation_score(result(.03), result(.08)), 0.)
        self.assertGreater(optimize._robust_validation_score(result(.08), result(.08)), 0.)

    def test_training_fallback_after_failed_validation_is_not_qualified(self):
        best = dict(index=1, params={}, result=result(.08), duration=.1)
        cases = [dict(validation_warning='no finalist passed validation constraints'),
                 dict(best_robust_score=-2., best_training_metrics=result(.03))]
        for metadata in cases:
            with self.subTest(metadata=metadata), tempfile.TemporaryDirectory() as temp:
                optimize._write_best_files(temp, best, 'smart', 1, 1, .1, 1, metadata, final=True)
                summary = json.loads((Path(temp) / 'optimization_summary.json').read_text())
                manifest = json.loads((Path(temp) / 'best_params_manifest.json').read_text())
            self.assertEqual(summary['status'], 'validation_not_qualified')
            self.assertIsNone(summary['economically_qualified_params_file'])
            self.assertFalse(manifest['economic_selection_qualified'])
            self.assertIn('requested validation', manifest['instruction'])

    def test_targets_validate_and_different_target_can_be_reviewed_explicitly(self):
        for values in ({'minimum_annual_return_percent': -1}, {'monthly_target_percent': 4.},
                       {'minimum_floor_month_ratio': 0.}, {'minimum_positive_month_ratio': 0.},
                       {'minimum_positive_month_ratio': float('nan')},
                       {'maximum_drawdown_percent': float('nan')}):
            with self.assertRaises(ValueError):
                EconomicTargets(**values)
        self.assertFalse(economic_evidence(result(.05))['economic_target_met'])
        self.assertTrue(economic_evidence(result(.05), replace(DEFAULT_TARGETS, minimum_annual_return_percent=75.))['economic_target_met'])


if __name__ == '__main__':
    unittest.main()
