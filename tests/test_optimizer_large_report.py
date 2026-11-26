"""Regression from the 5,000-trial BTC report's mixed-score scatter data."""
from types import SimpleNamespace
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from analytics_dashboard import chart_tables


class LargeReportScoreTests(unittest.TestCase):
    def snapshot(self, scores):
        rows = [dict(candidate_id=f'c{i}', configuration_id=f'p{i}', cohort_id='same-window',
                     stage='smart', objective_score=score, total_profit_percent=10.,
                     maximum_drawdown=-5., closed_trades=100) for i, score in enumerate(scores)]
        return SimpleNamespace(all_results=pd.DataFrame(rows), top_candidates=pd.DataFrame({'candidate_id': ['c0']}),
            runtime={}, progress=pd.DataFrame(), stages=pd.DataFrame(), monthly=pd.DataFrame(), directions=pd.DataFrame())

    def test_large_scatter_can_sort_finite_scores_with_rejected_blank_rows(self):
        snapshot = self.snapshot([10., '', '9.5', None, 'nan', 'inf', '-inf', 'invalid'] * 251)
        points = chart_tables(snapshot)['candidate_risk_reward']
        self.assertGreater(len(points), 2000)
        leaders = points.sort_values('objective_score', ascending=False).head(20)
        self.assertEqual(leaders.objective_score.tolist(), [10.] * 20)
        self.assertEqual(points.objective_score.notna().sum(), 502)

    def test_chart_normalization_preserves_source_results_and_persisted_winner(self):
        snapshot = self.snapshot([10., '', '9.5'])
        original = snapshot.all_results.copy(deep=True)
        points = chart_tables(snapshot)['candidate_risk_reward']
        assert_frame_equal(snapshot.all_results, original)
        self.assertTrue(points.loc[0, 'hof'])
        self.assertTrue(pd.isna(points.loc[1, 'objective_score']))
        self.assertEqual(snapshot.all_results.loc[1, 'objective_score'], '')

    def test_plugins_without_an_objective_column_keep_their_supported_chart_schema(self):
        snapshot = self.snapshot([10., ''])
        snapshot.all_results = snapshot.all_results.drop(columns='objective_score')
        points = chart_tables(snapshot)['candidate_risk_reward']
        self.assertEqual(len(points), 2)
        self.assertNotIn('objective_score', points)


if __name__ == '__main__':
    unittest.main()
