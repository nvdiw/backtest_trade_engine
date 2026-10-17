"""Native chart labels preserve the units of the underlying engine evidence."""
import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference

from reporting_job import ReportJob
from excel_charts import add_report_chart


def title_text(title):
    return ''.join(run.t for paragraph in title.tx.rich.p for run in paragraph.r)


class ExcelChartDetailsTests(unittest.TestCase):
    def test_percentage_labels_use_excel_format_code_and_bars_include_zero(self):
        book = Workbook()
        source = book.active
        source.append(['Direction', 'Win rate'])
        source.append(['Long', 54.3])
        source.append(['Short', 58.5])
        plot = BarChart()
        plot.add_data(Reference(source, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        plot.y_axis.numFmt = '0.00"%"'
        add_report_chart(book, plot, x_title='Trade direction', y_title='Winning closed trades (%)')
        self.assertEqual(plot.dLbls.numFmt, '0.00"%"')
        self.assertEqual(plot.y_axis.scaling.min, 0.)
        self.assertIn('Winning closed trades', title_text(plot.y_axis.title))
        book.close()

    def test_monthly_axes_and_source_values_have_explicit_units_without_crowded_labels(self):
        result = dict(strategy_name='Unknown external plugin', initial_balance=1000., final_balance=1045.,
                      monthly_return_months=['2025-01', '2025-02'], monthly_returns=[.1, -.05],
                      backtest_start='2025-01-01', backtest_end_exclusive='2025-03-01')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ReportJob(root).publish_result(result, {})
            book = load_workbook(root / 'run_report.xlsx')
            try:
                bars, curve = book['Dashboard']._charts
                self.assertIn('UTC', title_text(bars.x_axis.title))
                self.assertIn('YYYY-MM', title_text(bars.x_axis.title))
                self.assertEqual(title_text(bars.y_axis.title), 'Net return (%)')
                self.assertIn('account currency', title_text(curve.y_axis.title))
                self.assertIn('opening equity', title_text(curve.x_axis.title))
                self.assertEqual(bars.series[0].tx.v, 'Net monthly return (%)')
                self.assertEqual(book['Monthly Capital']['H2'].value, 10.)
                self.assertEqual(bars.y_axis.numFmt.formatCode, '0.0"%"')
                self.assertFalse(curve.dLbls.showVal)
                self.assertFalse(curve.dLbls.showCatName)
                self.assertFalse(curve.dLbls.showSerName)
                self.assertFalse(curve.dLbls.dLbl)
                self.assertEqual(curve.series[0].marker.symbol, 'circle')
                self.assertIn('end exclusive', book['Dashboard']['A4'].value)
            finally:
                book.close()

    def test_long_histories_label_sparse_months_and_keep_all_source_observations(self):
        returns = [.01] * 36
        result = dict(initial_balance=1000., final_balance=1000 * 1.01 ** 36,
                      monthly_returns=returns, backtest_start='2023-01-01',
                      backtest_end_exclusive='2026-01-01')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ReportJob(root).publish_result(result, {})
            book = load_workbook(root / 'run_report.xlsx')
            try:
                bars, curve = book['Dashboard']._charts
                self.assertLessEqual(len(bars.dLbls.dLbl), 15)
                self.assertEqual(bars.series[0].val.numRef.f, "'Monthly Capital'!$H$2:$H$37")
                self.assertEqual(curve.series[0].val.numRef.f, "'Monthly Capital'!$P$2:$P$38")
                self.assertFalse(curve.dLbls.showVal)
                self.assertEqual(len(curve.series[0].cat.strRef.strCache.pt), 37)
            finally:
                book.close()

    def test_custom_plugin_fields_are_preserved_without_inventing_chart_series(self):
        source = dict(strategy_name='External custom signals', monthly_returns=[],
                      custom_signal_count=17, diagnostics={'unknown_feature': {'value': 42}})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ReportJob(root).publish_result(source, {})
            self.assertEqual(json.loads((root / 'result.json').read_text()), source)
            book = load_workbook(root / 'run_report.xlsx')
            try:
                entries = dict(book['Plugin Data'].iter_rows(min_row=2, values_only=True))
                self.assertEqual(entries['custom_signal_count'], 17)
                self.assertEqual(json.loads(entries['diagnostics'])['unknown_feature']['value'], 42)
                self.assertFalse(book['Dashboard']._charts)
            finally:
                book.close()


if __name__ == '__main__':
    unittest.main()
