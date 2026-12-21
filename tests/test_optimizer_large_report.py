"""Large optimizer reports retain candidate rows without building scatter data."""
from types import SimpleNamespace
import unittest

import pandas as pd

from analytics_dashboard import chart_tables


class LargeReportChartSourcesTests(unittest.TestCase):
    def test_scatter_source_is_omitted_and_candidate_rows_are_retained(self):
        scores = [10., '', '9.5', None, 'nan', 'inf', '-inf', 'invalid'] * 251
        rows = [dict(candidate_id=f'c{i}', configuration_id=f'p{i}', cohort_id='same-window',
                     stage='smart', objective_score=score, total_profit_percent=10.,
                     maximum_drawdown=-5., closed_trades=100) for i, score in enumerate(scores)]
        snapshot = SimpleNamespace(all_results=pd.DataFrame(rows),
            runtime={}, progress=pd.DataFrame(), stages=pd.DataFrame(), monthly=pd.DataFrame(), directions=pd.DataFrame())
        sources = chart_tables(snapshot)
        self.assertNotIn('candidate_risk_reward', sources)
        self.assertIs(sources['job_results'], snapshot.all_results)
        self.assertEqual(sources['job_results'].objective_score.tolist(), scores)


if __name__ == '__main__':
    unittest.main()
