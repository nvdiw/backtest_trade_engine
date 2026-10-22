"""Readable front views retain all raw evidence and hidden chart sources."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook

from backtest_workbook_layout import trade_result_view
from reporting_job import ReportJob


class BacktestWorkbookLayoutTests(unittest.TestCase):
    def data(self):
        return dict(strategy_name='Any plugin', initial_balance=1000, final_balance=1045,
            total_profit=45, total_profit_percent=4.5, closed_trades=2, realized_profit=45,
            long_profit=200, short_profit=-155, maximum_drawdown=-8, custom_data={'keep':[1,2]},
            monthly_returns=[.1,-.05], backtest_start='2025-01-01', backtest_end_exclusive='2025-03-01')

    def journal(self):
        return [dict(type='LONG',side='LONG',close_time='2025-01-31',profit=200),
                dict(type='SHORT',side='SHORT',close_time='2025-02-28',profit=-155)]

    def test_core_tabs_are_first_and_technical_evidence_is_recoverable(self):
        result=self.data()
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            ReportJob(root).publish_result(result, {'optional':False}, trade_rows=self.journal())
            book=load_workbook(root/'run_report.xlsx')
            try:
                visible=[s.title for s in book if s.sheet_state=='visible']
                self.assertEqual(visible,['Dashboard','Monthly Report','Performance','Parameters','Charts'])
                self.assertEqual(book.sheetnames[:5],visible)
                self.assertEqual(book.active.title,'Dashboard')
                self.assertEqual(book['Monthly Capital'].sheet_state,'hidden')
                self.assertEqual(book['Monthly Direction'].sheet_state,'hidden')
                raw=dict(book['Plugin Data'].iter_rows(min_row=2,values_only=True))
                self.assertEqual(json.loads(raw['custom_data']),result['custom_data'])
                self.assertEqual(dict(book['Parameters'].iter_rows(min_row=2,values_only=True)),{'optional':False})
                self.assertEqual(book['Dashboard'].max_column,15)
                self.assertEqual(len(book['Dashboard']._charts),2)
                self.assertEqual(book['Dashboard']['F2'].hyperlink.target,"#'Monthly Report'!A1")
                self.assertEqual(book['Dashboard']['B8'].value,1000)
                self.assertEqual(book['Dashboard']['D8'].value,1045)
            finally:
                book.close()
            self.assertEqual(json.loads((root/'result.json').read_text()),result)

    def test_monthly_units_and_pnl_bases_are_linked_separately(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            ReportJob(root).publish_result(self.data(),{},trade_rows=self.journal())
            book=load_workbook(root/'run_report.xlsx')
            try:
                sheet=book['Monthly Report']
                self.assertEqual(sheet['D6'].value,'=IF(ISNUMBER(\'Monthly Capital\'!H2),\'Monthly Capital\'!H2/100,"n.a.")')
                self.assertEqual(sheet['G6'].value,'=IF(ISNUMBER(\'Monthly Direction\'!B3),\'Monthly Direction\'!B3,"n.a.")')
                self.assertEqual(sheet['D6'].number_format,'0.00%;[Red](0.00%);"–"')
                self.assertEqual(sheet['I6'].value,1)
                self.assertEqual(book['Monthly Capital']['G2'].value,100)
                self.assertEqual(book['Monthly Direction']['B3'].value,200)
                self.assertEqual(sheet.auto_filter.ref,'A5:I7')
            finally:
                book.close()

    def test_hidden_data_stays_plotted_in_native_excel(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            ReportJob(root).publish_result(self.data(),{},trade_rows=self.journal())
            with ZipFile(root/'run_report.xlsx') as archive:
                ns={'c':'http://schemas.openxmlformats.org/drawingml/2006/chart'}
                for name in ('xl/charts/chart1.xml','xl/charts/chart2.xml'):
                    xml=ET.fromstring(archive.read(name))
                    self.assertEqual(xml.find('.//c:plotVisOnly',ns).get('val'),'0')
                    self.assertEqual(len(xml.findall('.//c:ser',ns)),3)
                    self.assertTrue(xml.findall('.//c:numCache/c:pt',ns))

    def test_unknown_direction_values_are_not_displayed_as_zero(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            ReportJob(root).publish_result(self.data(),{})
            book=load_workbook(root/'run_report.xlsx')
            try:
                self.assertEqual(book['Monthly Report']['E6'].value,'n.a.')
                self.assertEqual(book['Monthly Report']['I6'].value,'n.a.')
                self.assertEqual(book['Dashboard']['D12'].value,'n.a.')
                self.assertEqual(book['Metrics'].sheet_state,'hidden')
            finally:
                book.close()

    def test_trade_view_never_invents_account_drawdown_from_realized_profits(self):
        summary=dict(balance_before=1000,balance_after=1045,profit=45,profit_percent=4.5)
        self.assertIsNone(trade_result_view(summary,{},2)['maximum_drawdown'])
        result=trade_result_view(summary,{'Performance':{'Maximum drawdown %':-8},
            'Monthly scoring':{'annual_equivalent_return_percent':12}},2)
        self.assertEqual(result['maximum_drawdown'],-8)
        self.assertEqual(result['annual_equivalent_return_percent'],12)


if __name__=='__main__':
    unittest.main()
