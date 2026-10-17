"""Direction charts reconcile to the journal, not marked monthly returns."""
import copy
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from openpyxl import load_workbook
from monthly_equity import capital_from_months
from monthly_directional import directional_months
from reporting_job import ReportJob


class MonthlyDirectionalTests(unittest.TestCase):
    def setUp(self):
        self.months = capital_from_months([
            dict(month='2025-01', net_return_percent=10, observed_start='2025-01-01',
                 observed_end_exclusive='2025-02-01'),
            dict(month='2025-02', net_return_percent=-5, observed_start='2025-02-01',
                 observed_end_exclusive='2025-03-01')], 1000, 1045)
        self.trades = [dict(type='LONG_MAIN', side='LONG', profit=200,
                            close_time='2025-01-31T23:00:00Z'),
                       dict(type='SHORT_LIQ', side='SHORT', profit=-155,
                            close_time='2025-02-28 00:00:00.123456789')]
        self.result = dict(initial_balance=1000, final_balance=1045, realized_profit=45,
            long_profit=200, short_profit=-155, closed_trades=2,
            backtest_start='2025-01-01', backtest_end_exclusive='2025-03-01',
            monthly_returns=[.1, -.05])

    def test_summary_is_excluded_and_sides_add_without_recompounding(self):
        original = copy.deepcopy(self.trades)
        rows, reason = directional_months(self.months,
            self.trades+[dict(type='SUMMARY', profit=45)], result=self.result)
        self.assertFalse(reason)
        self.assertEqual([r['total_profit'] for r in rows], [200, -155])
        self.assertEqual(rows[1]['total_closed_capital'], 1045)
        self.assertEqual(rows[1]['long_attributed_capital'], 1200)
        self.assertEqual(rows[1]['short_attributed_capital'], 845)
        self.assertEqual(rows[1]['total_closed_capital'],
                         rows[1]['long_attributed_capital']+rows[1]['short_attributed_capital']-1000)
        self.assertNotEqual(rows[0]['total_profit'], self.months[0]['net_profit'])
        self.assertEqual(original, self.trades)

    def test_unknown_journal_and_true_no_trade_months_are_distinct(self):
        self.assertFalse(directional_months(self.months, None)[0])
        rows, reason = directional_months(self.months, [], result={'closed_trades': 0})
        self.assertFalse(reason)
        self.assertEqual([r['total_profit'] for r in rows], [0, 0])
        self.assertEqual(rows[-1]['total_closed_capital'], 1000)

    def test_bad_or_stale_journal_never_invents_directional_values(self):
        bad_cases = [dict(side='UNKNOWN'), dict(profit=float('nan')),
                     dict(close_time='not a date'), dict(close_time='2024-01-01')]
        for patch in bad_cases:
            trades = copy.deepcopy(self.trades)
            trades[0].update(patch)
            if patch.get('side') == 'UNKNOWN':
                trades[0]['type'] = 'CUSTOM'
            with self.subTest(patch=patch):
                rows, reason = directional_months(self.months, trades, result=self.result)
                self.assertFalse(rows)
                self.assertTrue(reason)
        for field in ('closed_trades', 'realized_profit', 'long_profit', 'short_profit'):
            result = dict(self.result, **{field: 999})
            self.assertIn(field, directional_months(self.months, self.trades, result=result)[1])

    def test_utc_and_terminal_endpoint_and_partial_month_bounds(self):
        trades = [dict(type='LONG', profit=1, close_time='2025-02-01 02:00:00+03:30'),
                  dict(type='SHORT', profit=2, close_time='2025-03-01T00:00:00Z')]
        rows, reason = directional_months(self.months, trades)
        self.assertFalse(reason)
        self.assertEqual([r['total_profit'] for r in rows], [1, 2])
        months = copy.deepcopy(self.months)
        months[0]['observed_start'] = '2025-01-31 23:00:00'
        self.assertIn('outside', directional_months(months, trades)[1])

    def test_native_excel_has_three_matching_series_caches_and_explicit_styles(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ReportJob(root).publish_result(self.result, {}, trade_rows=self.trades)
            book = load_workbook(root/'run_report.xlsx')
            try:
                bars, line = book['Dashboard']._charts
                for chart in (bars, line):
                    self.assertEqual([s.tx.v for s in chart.series], ['Total','Long','Short'])
                    self.assertFalse(chart.dLbls.showVal)
                    self.assertFalse(chart.dLbls.dLbl)
                    self.assertEqual(chart.legend.position, 'b')
                    self.assertEqual(chart.y_axis.txPr.p[0].pPr.defRPr.latin.typeface, 'Arial')
                    self.assertEqual(chart.y_axis.txPr.p[0].pPr.defRPr.sz, 1100)
                    self.assertTrue(chart.series[0].val.numRef.numCache.pt)
                self.assertEqual([p.v for p in bars.series[0].val.numRef.numCache.pt], [200, -155])
                self.assertEqual([p.v for p in line.series[0].val.numRef.numCache.pt], [1000, 1200, 1045])
                self.assertEqual([p.v for p in line.series[0].cat.strRef.strCache.pt],
                                 ['Start','2025-01','2025-02'])
                self.assertEqual(book['Monthly Direction']['H4'].value, '=$H$2+E4')
                self.assertEqual(book['Monthly Capital']['F2'].value, 1100)
                self.assertEqual(book['Monthly Report']['B7'].value,
                                 '=IF(ISNUMBER(\'Monthly Capital\'!F3),\'Monthly Capital\'!F3,"n.a.")')
            finally:
                book.close()
            with ZipFile(root/'run_report.xlsx') as archive:
                xml = ET.fromstring(archive.read('xl/charts/chart1.xml'))
                ns = {'c':'http://schemas.openxmlformats.org/drawingml/2006/chart'}
                self.assertEqual(xml.find('.//c:dLbls/c:showSerName', ns).get('val'), '0')
                self.assertEqual(len(xml.findall('.//c:ser', ns)), 3)

    def test_reconciliation_failure_preserves_total_account_charts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ReportJob(root).publish_result(dict(self.result, closed_trades=99), {}, trade_rows=self.trades)
            book = load_workbook(root/'run_report.xlsx')
            try:
                self.assertNotIn('Monthly Direction', book.sheetnames)
                self.assertEqual(len(book['Dashboard']._charts), 2)
                self.assertEqual(len(book['Dashboard']._charts[0].series), 1)
                self.assertTrue(any('does not reconcile' in str(c.value)
                                    for row in book['Dashboard'] for c in row))
            finally:
                book.close()


if __name__ == '__main__':
    unittest.main()
