"""Account-value reconciliation and shared monthly report integration."""
import copy
import csv
import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from monthly_equity import capital_from_months, result_monthly_equity, result_months
from monthly_dashboard import monthly_dashboard_html
from reporting_job import ReportJob


class MonthlyEquityTests(unittest.TestCase):
    def result(self):
        return dict(strategy_name='any_strategy', initial_balance=1000., final_balance=1045., total_profit=45.,
                    total_profit_percent=4.5, monthly_returns=[.1, -.05],
                    monthly_return_months=['2025-01', '2025-02'],
                    backtest_start='2025-01-01', backtest_end_exclusive='2025-03-01',
                    score=1., closed_trades=0)

    def test_cash_uses_compounded_account_returns_instead_of_trade_profit(self):
        source = self.result()
        source['monthly_closed_trade_profit'] = [999, -999]
        original = copy.deepcopy(source)
        first, second = result_monthly_equity(source)
        self.assertAlmostEqual(first['opening_equity'], 1000)
        self.assertAlmostEqual(first['closing_equity'], 1100)
        self.assertAlmostEqual(first['net_profit'], 100)
        self.assertAlmostEqual(second['opening_equity'], 1100)
        self.assertAlmostEqual(second['closing_equity'], 1045)
        self.assertAlmostEqual(second['net_profit'], -55)
        self.assertAlmostEqual(second['cumulative_profit'], 45)
        self.assertAlmostEqual(second['cumulative_return_percent'], 4.5)
        self.assertEqual([first['outcome'], second['outcome']], ['PROFIT', 'LOSS'])
        self.assertEqual(source, original)

    def test_sparse_labels_keep_missing_calendar_month_and_break_cash_chain(self):
        source = self.result()
        source.update(monthly_return_months=['2025-01', '2025-03'], backtest_end_exclusive='2025-04-01')
        rows = result_monthly_equity(source)
        self.assertEqual([r['month'] for r in rows], ['2025-01', '2025-02', '2025-03'])
        self.assertEqual([r['outcome'] for r in rows], ['PROFIT', 'UNKNOWN', 'LOSS'])
        self.assertAlmostEqual(rows[0]['closing_equity'], 1100)
        self.assertIsNone(rows[1]['net_return_percent'])
        self.assertIsNone(rows[1]['closing_equity'])
        self.assertIsNone(rows[2]['closing_equity'])

    def test_inconsistent_final_balance_never_produces_a_false_cash_curve(self):
        source = self.result()
        source['final_balance'] = 5000
        rows = result_monthly_equity(source)
        self.assertTrue(all(r['capital_status']=='UNRECONCILED' for r in rows))
        self.assertTrue(all(r['closing_equity'] is None and r['net_profit'] is None for r in rows))
        self.assertEqual([r['net_return_percent'] for r in rows], [10., -5.])
        self.assertIn('تطبیق ندارد', monthly_dashboard_html(rows, source))

    def test_partial_months_unknown_initial_balance_and_real_zero_stay_distinct(self):
        source = dict(backtest_start='2025-01-15', backtest_end_exclusive='2025-03-10',
                      monthly_returns=[0, .02, float('nan')])
        rows = result_monthly_equity(source)
        self.assertEqual([r['partial_month'] for r in rows], [True, False, True])
        self.assertEqual([r['outcome'] for r in rows], ['FLAT', 'PROFIT', 'UNKNOWN'])
        self.assertTrue(all(r['closing_equity'] is None for r in rows))
        self.assertEqual(result_monthly_equity({'monthly_returns': [0]}, {'balance': 0})[0]['closing_equity'], 0.)

    def test_generic_monthly_results_support_fraction_or_percent_without_dates(self):
        rows = result_monthly_equity(dict(monthly_results=[dict(month='2025-01', return_fraction=.1),
                     dict(month='2025-02', net_return_percent=-5)]), {'balance': 1000})
        self.assertAlmostEqual(rows[-1]['closing_equity'], 1045)
        undated = result_months(dict(monthly_returns=[.1]))
        self.assertEqual(undated[0]['month'], 'Observed month 1')

    def test_html_escapes_plugin_names_and_month_labels(self):
        rows = capital_from_months([dict(month='<script>alert(1)</script>', net_return_percent=1)], 1000)
        page = monthly_dashboard_html(rows, {'strategy_name': '<img src=x onerror=alert(1)>'})
        self.assertNotIn('<script>', page)
        self.assertNotIn('<img src=x', page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn('viewBox="0 0 820 330"', page)

    def test_csv_html_and_both_native_excel_charts_agree(self):
        source = self.result()
        original = copy.deepcopy(source)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ReportJob(root).publish_result(source, {})
            with (root/'monthly/monthly_equity.csv').open(encoding='utf8', newline='') as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 2)
            self.assertAlmostEqual(float(rows[1]['net_profit']), -55)
            self.assertIn('1,045.00', (root/'monthly_dashboard.html').read_text(encoding='utf8'))
            book = load_workbook(root/'run_report.xlsx')
            try:
                self.assertEqual(book.sheetnames[0], 'Dashboard')
                self.assertEqual(len(book['Dashboard']._charts), 2)
                monthly = book['Monthly Capital']
                self.assertAlmostEqual(monthly['F3'].value, 1045)
                bars, curve = book['Dashboard']._charts
                self.assertEqual(bars.series[0].val.numRef.f, "'Monthly Capital'!$H$2:$H$3")
                self.assertEqual(curve.series[0].val.numRef.f, "'Monthly Capital'!$P$2:$P$4")
                self.assertEqual(bars.y_axis.numFmt.formatCode, '0.0"%"')
                self.assertEqual([p.spPr.solidFill.srgbClr for p in bars.series[0].dPt], ['167D68', 'C0504D'])
                self.assertEqual(book['Monthly Report']['B7'].value, '=IF(ISNUMBER(\'Monthly Capital\'!F3),\'Monthly Capital\'!F3,"n.a.")')
            finally:
                book.close()
            coverage = json.loads((root/'chart_coverage.json').read_text())
            self.assertEqual({r['chart'] for r in coverage if r['status']=='GENERATED'},
                             {'monthly_returns', 'monthly_capital', 'charts_equity',
                              'charts_monthly_return', 'charts_monthly_profit', 'charts_month_end_drawdown'})
            artifacts = json.loads((root/'artifact_manifest.json').read_text())['artifacts']
            self.assertIn('monthly/monthly_equity.csv', [r['path'] for r in artifacts])
            self.assertIn('monthly_dashboard.html', [r['path'] for r in artifacts])
        self.assertEqual(source, original)

    def test_csv_only_mode_still_has_both_offline_html_charts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ReportJob(root).publish_result(self.result(), {}, excel=False)
            self.assertFalse((root/'run_report.xlsx').exists())
            self.assertEqual((root/'monthly_dashboard.html').read_text(encoding='utf8').count('<svg '), 2)
            self.assertTrue((root/'monthly/monthly_equity.csv').is_file())


if __name__ == '__main__':
    unittest.main()
