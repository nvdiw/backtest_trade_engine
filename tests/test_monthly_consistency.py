import copy
import json
import math
import unittest

import optimize
import optimizer_objective
import strategy_scoring
from economic_targets import economic_evidence
from monthly_consistency import monthly_consistency, wilson_lower_bound
from monthly_reporting import monthly_report
from tests.test_optimizer_economic_targets import result, auto_record
from trade_engine import TradeEngine, AccountState


class MonthlyConsistencyTests(unittest.TestCase):
    def observation(self, positive, total=36):
        return result([.08] * positive + [-.01] * (total - positive))

    def test_user_example_has_a_large_separation(self):
        high, low = [monthly_consistency(self.observation(k)) for k in (30, 12)]
        self.assertAlmostEqual(high['monthly_positive_ratio'], 30 / 36)
        self.assertAlmostEqual(low['monthly_positive_ratio'], 12 / 36)
        self.assertGreater(high['monthly_reliability_score'], 20 * low['monthly_reliability_score'])
        expected = 100 * (30 / 36) ** 2 * wilson_lower_bound(30, 36)
        self.assertAlmostEqual(high['monthly_reliability_score'], expected)

    def test_more_positive_months_monotonically_increase_index(self):
        values = [monthly_consistency(self.observation(k))['monthly_reliability_score'] for k in range(37)]
        self.assertEqual(values, sorted(set(values)))
        self.assertEqual(values[0], 0.)
        self.assertLess(values[-1], 100.)

    def test_same_ratio_longer_track_record_is_better_but_bounded(self):
        evidence = [monthly_consistency(self.observation(5 * n, 6 * n)) for n in (1, 2, 6, 12, 120)]
        scores = [row['monthly_reliability_score'] for row in evidence]
        self.assertEqual(scores, sorted(set(scores)))
        self.assertLess(scores[-1], 100 * (5 / 6) ** 3)

    def test_thirty_of_thirty_six_can_qualify_and_twenty_nine_cannot(self):
        for k in (29, 30, 31, 36):
            observation = self.observation(k)
            evidence = economic_evidence(observation)
            self.assertEqual(evidence['economic_qualified'], k >= 30)
            self.assertEqual(strategy_scoring.objective_breakdown(observation, observation['score'])['qualification_score'] > 0, k >= 30)
        self.assertFalse(economic_evidence(self.observation(12))['economic_qualified'])

    def test_count_cannot_hide_small_gains_or_large_losses(self):
        for months in ([.0001] * 30 + [-.01] * 6, [.08] * 30 + [-.6] * 6,
                       [-.01] * 24 + [10.] * 12):
            observation = result(months, score=1e30)
            self.assertFalse(economic_evidence(observation)['economic_qualified'])
            self.assertLess(optimize._objective_score(observation), 0.)

    def test_missing_months_never_improve_reliability(self):
        complete = self.observation(30)
        missing = result([.08] * 30) | dict(calendar_months=36, monthly_full_months=36)
        a, b = [monthly_consistency(r) for r in (complete, missing)]
        self.assertEqual(a['monthly_positive_ratio'], b['monthly_positive_ratio'])
        self.assertLess(b['monthly_reliability_score'], a['monthly_reliability_score'])
        self.assertFalse(economic_evidence(missing)['economic_qualified'])

    def test_calendar_report_excludes_partial_months_from_full_evidence(self):
        summary, _ = monthly_report('2025-01-15', '2025-05-10', [.08] * 5)
        self.assertEqual(summary['monthly_full_observed_months'], 3)
        self.assertEqual(summary['monthly_full_positive_months'], 3)
        self.assertAlmostEqual(summary['monthly_history_coverage'], 3 / 5)
        full, _ = monthly_report('2025-01-01', '2025-06-01', [.08] * 5)
        self.assertGreater(full['monthly_reliability_score'], summary['monthly_reliability_score'])
        only_partial, _ = monthly_report('2025-01-15', '2025-01-20', [.08])
        self.assertEqual(only_partial['monthly_reliability_score'], 0.)

    def test_missing_full_calendar_observations_are_counted_conservatively(self):
        summary, _ = monthly_report('2025-01-01', '2025-05-01', [.08, .08],
                                   month_labels=['2025-01', '2025-04'])
        self.assertEqual(summary['monthly_full_observed_months'], 2)
        self.assertEqual(summary['monthly_full_positive_months'], 2)
        self.assertEqual(summary['monthly_positive_ratio'], .5)
        self.assertEqual(summary['monthly_history_coverage'], .5)

    def test_malformed_evidence_fails_closed_and_json_is_finite(self):
        for override in (dict(monthly_returns=[float('nan')] * 36), dict(calendar_months=35),
                         dict(monthly_full_positive_months=37), dict(monthly_full_observed_months=-1),
                         dict(monthly_full_observed_months=12), dict(monthly_observed_months=35)):
            evidence = monthly_consistency(self.observation(30) | override)
            self.assertFalse(evidence['monthly_consistency_available'])
            self.assertEqual(evidence['monthly_reliability_score'], 0.)
            json.dumps(evidence, allow_nan=False)

    def test_shared_engine_produces_same_objective_as_smart_and_auto(self):
        observation = self.observation(30)
        account = AccountState(balance=1000 * (1 + observation['total_profit_percent'] / 100),
            count_closed_orders=360, total_wins=300, total_losses=60,
            profits_lst=[1.] * 300 + [-1.] * 60, max_drawdown=-6.,
            total_long=180, total_short=180, total_wins_long=150, total_wins_short=150,
            long_profits=[1.] * 150 + [-1.] * 30, short_profits=[1.] * 150 + [-1.] * 30)
        engine = TradeEngine(optimize=True, verbose=False)
        metrics = engine.finalize_account(account, first_balance=1000, ending_mark_price=100,
            start_time='2023-01-01', end_time='2026-01-01', monthly_returns=observation['monthly_returns'])
        self.assertEqual(metrics['monthly_positive_months'], 30)
        self.assertTrue(metrics['economic_qualified'])
        self.assertAlmostEqual(metrics['objective_score'], optimize._objective_score(metrics))
        self.assertEqual(metrics['score_breakdown']['objective_score'], metrics['objective_score'])
        self.assertIs(optimizer_objective.objective_breakdown, strategy_scoring.objective_breakdown)
        self.assertEqual(optimize._auto_candidate_decision(auto_record(metrics))['decision'], 'ACCEPT')

    def test_recomputation_ignores_stale_cached_scores_and_leaves_observations_unchanged(self):
        observation = self.observation(12) | dict(objective_score=100., monthly_reliability_score=100.)
        original = copy.deepcopy(observation)
        self.assertLess(optimize._objective_score(observation), 0.)
        self.assertLess(strategy_scoring.objective_breakdown(observation, observation['score'])['monthly_reliability_score'], 5.)
        self.assertEqual(original, observation)

    def test_engine_preserves_monthly_counts_even_without_trades(self):
        engine = TradeEngine(optimize=True, verbose=False)
        metrics = engine.finalize_account(AccountState(balance=1000), first_balance=1000,
            ending_mark_price=100, start_time='2025-01-01', end_time='2025-05-01', monthly_returns=[.08] * 4)
        self.assertEqual(metrics['monthly_positive_months'], 4)
        self.assertEqual(metrics['score_breakdown']['monthly_positive_months'], 4)
        self.assertLess(metrics['objective_score'], 0.)
        self.assertFalse(metrics['economic_qualified'])


if __name__ == '__main__':
    unittest.main()
