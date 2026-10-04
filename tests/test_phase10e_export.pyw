"""Export-only parity, bounded presentation and failure safety."""
import gzip
import importlib.machinery
import importlib.util
import io
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pandas as pd
from openpyxl import Workbook, load_workbook
from analytics_dashboard import write_table
from analytics_export import export_gzip_csv, atomic_export_path, GzipCSVWriter
from report_style import style_report

class ExportTests(unittest.TestCase):
    def frame(self):
        return pd.DataFrame(dict(candidate_id=['c1','c2','c3'],total_profit_percent=[12.5,-1.2,float('nan')],
            maximum_drawdown=[-3.,-4.,float('inf')],score=[12.,5.,float('-inf')],
            sample_count=[12,4,0],enabled=[True,False,True],text=['فارسی','line\nquote"',None]))

    def test_gzip_payload_matches_pandas(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'a.csv.gz';b=Path(tmp)/'b.csv.gz'
            frame=self.frame();frame.to_csv(a,index=False,compression={'method':'gzip','compresslevel':3})
            export_gzip_csv(frame,b)
            self.assertEqual(gzip.decompress(a.read_bytes()),gzip.decompress(b.read_bytes()))

    def test_stream_unicode_and_bounded_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'data.gz';writer=GzipCSVWriter(path,block_size=4)
            for _ in range(100):writer.write('سلام\n')
            writer.close();writer.close()
            self.assertFalse(writer.thread.is_alive())
            self.assertEqual(writer.queue.maxsize,2)
            self.assertEqual(gzip.decompress(path.read_bytes()).decode(),'سلام\n'*100)

    def test_consumer_error_propagates(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(OSError):
                with GzipCSVWriter(Path(tmp)/'missing'/'a.gz',block_size=1) as writer:
                    writer.write('abc')
            self.assertFalse(writer.thread.is_alive())

    def test_atomic_failure_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'report.xlsx';path.write_bytes(b'previous')
            with self.assertRaises(ValueError):
                with atomic_export_path(path) as temporary:
                    temporary.write_bytes(b'incomplete');raise ValueError('failed sheet')
            self.assertEqual(path.read_bytes(),b'previous')
            self.assertEqual(list(Path(tmp).iterdir()),[path])

    def test_atomic_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'report.xlsx'
            with atomic_export_path(path) as temporary:temporary.write_bytes(b'complete')
            self.assertEqual(path.read_bytes(),b'complete')

    def test_default_formats_and_scalar_types(self):
        sheet=write_table(Workbook(),'Data',self.frame())
        self.assertEqual(sheet['B2'].value,12.5)
        self.assertEqual(sheet['B2'].number_format,'0.00"%"')
        self.assertEqual(sheet['E2'].number_format,'#,##0')
        self.assertEqual(sheet['F2'].data_type,'b')
        self.assertIsNone(sheet['B4'].value)
        self.assertIsNone(sheet['C4'].value)

    def test_final_formats_do_not_leak_between_columns(self):
        book=Workbook();sheet=write_table(book,'Data',self.frame(),final_formats=True)
        style_report(book,preformatted_sheets=('Data',))
        self.assertEqual(sheet['B2'].number_format,'0.00"%";[Red]-0.00"%"')
        self.assertEqual(sheet['D2'].number_format,'#,##0.00;[Red]-#,##0.00')
        self.assertEqual(sheet['E2'].number_format,'#,##0')
        self.assertEqual(sheet['F2'].number_format,'General')
        sheet['B2'].number_format='0'
        self.assertEqual(sheet['D2'].number_format,'#,##0.00;[Red]-#,##0.00')

    def test_single_pass_matches_two_pass_style_contract(self):
        frame=self.frame()
        before=Workbook();after=Workbook()
        old=write_table(before,'Data',frame)
        new=write_table(after,'Data',frame,final_formats=True)
        style_report(before);style_report(after,preformatted_sheets=('Data',))
        for old_row,new_row in zip(old,new):
            for a,b in zip(old_row,new_row):
                self.assertEqual((a.value,a.data_type,a.number_format),
                                 (b.value,b.data_type,b.number_format))

    def test_failed_csv_preserves_previous_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'candidate.csv.gz';path.write_bytes(b'previous')
            with patch.object(pd.DataFrame,'to_csv',side_effect=ValueError('bad report')):
                with self.assertRaises(ValueError):export_gzip_csv(self.frame(),path)
            self.assertEqual(path.read_bytes(),b'previous')
            self.assertEqual(list(Path(tmp).iterdir()),[path])

    def test_width_preserves_original_bounded_policy(self):
        frame=pd.DataFrame(dict(text=[None,0,False,'Unicode فارسی']+['tiny']*46+['x'*1000]))
        sheet=write_table(Workbook(),'Data',frame)
        self.assertEqual(sheet.column_dimensions['A'].width,16)

    def test_width_uses_excel_decoded_scalar(self):
        sheet=write_table(Workbook(),'Data',pd.DataFrame({'text':[b'x'*20]}))
        self.assertEqual(sheet.column_dimensions['A'].width,22)

    def test_large_sheet_full_rows_tables_filters_and_reopen(self):
        frame=pd.DataFrame(dict(candidate_id=[f'c{i}' for i in range(2100)],score=range(2100)))
        with tempfile.TemporaryDirectory() as tmp:
            book=Workbook();sheet=write_table(book,'All Results',frame,final_formats=True)
            style_report(book,preformatted_sheets=('All Results',))
            path=Path(tmp)/'large.xlsx';book.save(path);reopened=load_workbook(path)
            actual=reopened['All Results'];self.assertEqual(actual.max_row,2101)
            self.assertEqual(actual['A2101'].value,'c2099');self.assertEqual(actual.freeze_panes,'A2')
            self.assertEqual(actual.auto_filter.ref,'A1:B2101')
            self.assertEqual(next(iter(actual.tables.values())).ref,'A1:B2101')
            self.assertTrue(actual.conditional_formatting)
            reopened.close()

    def test_timing_sections_nonnegative(self):
        book=Workbook();write_table(book,'Data',self.frame())
        timing=book._export_timings[0]
        for name in ('prepare_seconds','write_and_number_format_seconds','width_seconds',
                     'table_seconds','conditional_formatting_seconds','total_seconds'):
            self.assertGreaterEqual(timing[name],0)
        self.assertEqual(timing['rows'],3)

    def test_report_reverification_isolated_zero_backtests(self):
        import json
        import tests.test_optimization_analytics as fixtures
        from optimization_analytics import build_report
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);factory=fixtures.AnalyticsTests()
            factory.campaign(root,[factory.row()])
            (root/'hall_of_fame.json').write_text('[]')
            (root/'best_params.json').write_text('{"x":1}')
            sources={path:path.read_bytes() for path in root.rglob('*') if path.is_file()}
            with patch('backtest_runner.BacktestRunner.run',side_effect=AssertionError('report executed a backtest')) as run:
                first=build_report(root);second=build_report(root)
                run.assert_not_called()
            self.assertTrue(all(path.read_bytes()==data for path,data in sources.items()))
            self.assertEqual((first/'analysis/candidate_rankings.csv').read_bytes(),
                             (second/'analysis/candidate_rankings.csv').read_bytes())
            timing=json.loads((second/'xlsx_performance.json').read_text())
            for key in ('xlsx_total_seconds','xlsx_prepare_seconds','xlsx_write_seconds',
                        'xlsx_style_seconds','xlsx_chart_seconds','xlsx_width_seconds','xlsx_save_seconds'):
                self.assertGreaterEqual(timing[key],0)
            self.assertEqual(timing['xlsx_rows'],1)

    def test_reporting_rng_and_frame_unchanged(self):
        frame=self.frame();before=frame.copy(deep=True);state=random.getstate()
        write_table(Workbook(),'Data',frame)
        self.assertEqual(random.getstate(),state);pd.testing.assert_frame_equal(frame,before)

    def test_real_progress_is_bounded(self):
        from live_progress import LiveProgress
        stream=io.StringIO();progress=LiveProgress(stream=stream)
        write_table(Workbook(),'All Results',pd.DataFrame({'x':range(4100)}),progress=progress)
        output=stream.getvalue();self.assertIn('4,100/4,100',output)
        self.assertLess(len(output.splitlines()),10)

if __name__=='__main__':unittest.main()
