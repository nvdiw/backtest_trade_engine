"""Office-visible chart data preserves MTM/closed P&L and missing-data semantics."""
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

from backtest_chart_dashboard import add_backtest_chart_dashboard
from monthly_directional import directional_months
from monthly_equity import capital_from_months


class BacktestChartDashboardTests(unittest.TestCase):
    def build(self, *, trades=True, initial=1000):
        capital = capital_from_months([
            dict(month='2025-01', return_fraction=.1),
            dict(month='2025-02', return_fraction=-.05)], initial)
        journal = [dict(type='LONG', profit=200, close_time='2025-01-31'),
                   dict(type='SHORT', profit=-155, close_time='2025-02-28')]
        direction, reason = directional_months(capital, journal if trades else None)
        book = Workbook()
        book.active.title = 'Dashboard'
        coverage = add_backtest_chart_dashboard(book, capital, direction, {}, reason)
        return book, coverage

    def test_four_panels_have_live_sources_and_complete_first_paint_caches(self):
        book, coverage = self.build()
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'report.xlsx'
            book.save(target)
            loaded = load_workbook(target)
            try:
                charts = loaded['Charts']._charts
                self.assertEqual([(c.anchor._from.col, c.anchor._from.row) for c in charts],
                                 [(0, 5), (13, 5), (0, 28), (13, 28)])
                self.assertEqual([len(c.series) for c in charts], [3, 1, 3, 1])
                self.assertEqual(sum(r['status'] == 'GENERATED' for r in coverage), 4)
                self.assertEqual(loaded['Chart Data'].sheet_state, 'hidden')
                for chart in charts:
                    self.assertFalse(chart.visible_cells_only)
                    self.assertFalse(chart.dLbls.showVal)
                    for series in chart.series:
                        self.assertIsNotNone(series.val.numRef.numCache)
                        self.assertTrue(series.cat.strRef.strCache.pt)
                returns = [p.v for p in charts[1].series[0].val.numRef.numCache.pt]
                self.assertEqual(returns, [.1, -.05])
                # Account change includes open P/L; never replace it with closed P/L.
                monthly = [[p.v for p in s.val.numRef.numCache.pt] for s in charts[2].series]
                self.assertEqual(monthly, [[200, 0], [0, -155], [100, -55]])
                growth = [p.v for p in charts[0].series[1].val.numRef.numCache.pt]
                self.assertEqual(growth, [1000, 1200, 1200])
                drawdowns = [p.v for p in charts[3].series[0].val.numRef.numCache.pt]
                self.assertAlmostEqual(drawdowns[-1], .05)
                self.assertEqual(loaded['Chart Data']['I4'].value, '=1-B4/J4')
                self.assertIn('excludes intramonth', loaded['Charts']['A52'].value)
            finally:
                loaded.close()

    def test_unknown_direction_is_omitted_and_unknown_equity_never_becomes_zero(self):
        book, coverage = self.build(trades=False)
        self.assertEqual([len(c.series) for c in book['Charts']._charts], [1, 1, 1, 1])
        self.assertIn('not supplied', book['Charts']['A50'].value)
        book, coverage = self.build(initial=None)
        self.assertEqual([r['status'] for r in coverage],
                         ['UNAVAILABLE', 'GENERATED', 'GENERATED', 'UNAVAILABLE'])
        self.assertIsNone(book['Chart Data']['I3'].value)
        self.assertIsNone(book['Chart Data']['B3'].value)

    def test_missing_month_does_not_hide_an_unknown_historical_peak(self):
        book = Workbook()
        capital = capital_from_months([dict(month='2025-01', return_fraction=.1),
            dict(month='2025-02', return_fraction=None),
            dict(month='2025-03', return_fraction=.2)], 1000)
        capital[2]['closing_equity'] = 1200
        add_backtest_chart_dashboard(book, capital, [], {}, 'Missing journal')
        self.assertIsNone(book['Chart Data']['I4'].value)
        self.assertIsNone(book['Chart Data']['I5'].value)


if __name__ == '__main__':
    unittest.main()
