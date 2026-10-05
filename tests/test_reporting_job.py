"""Self-contained contract checks; no local benchmark output or plugin registry."""
import copy
import csv
import io
import json
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from openpyxl import load_workbook

from live_progress import LiveProgress
from reporting_contract import SUMMARY_COLUMNS, metric_rows
from reporting_job import ReportJob


class TTY(io.StringIO):
    def isatty(self):
        return True


class ReportingJobTests(unittest.TestCase):
    def test_unknown_plugins_share_csv_and_workbook_layout_without_data_loss(self):
        payloads = [
            dict(strategy_name='new_minimal_plugin', score=1., closed_trades=0,
                 arbitrary={'unicode': 'روند', 'array': [1, 2]}),
            dict(strategy_name='long_only', score=2., closed_trades=10,
                 long_profit=15., monthly_results=[dict(month='2025-01', net_return_percent=2., custom='x')]),
            dict(strategy_name='short_only', score=3., closed_trades=10,
                 short_profit=-5., monthly_returns=[.01, -.02], profit_factor=float('inf')),
        ]
        original = copy.deepcopy(payloads)
        state = random.getstate()
        with tempfile.TemporaryDirectory() as temp:
            layouts, headers = [], []
            for index, result in enumerate(payloads):
                root = Path(temp)/str(index)
                ReportJob(root).publish_result(result, {'period': index})
                with (root/'run_summary.csv').open(encoding='utf-8', newline='') as handle:
                    reader = csv.DictReader(handle)
                    headers.append(reader.fieldnames)
                    row = next(reader)
                self.assertEqual(tuple(headers[-1]), SUMMARY_COLUMNS)
                self.assertEqual(float(row['score']), result['score'])
                extra = json.loads(row['plugin_metrics_json'])
                if index == 0:
                    self.assertEqual(extra['arbitrary'], result['arbitrary'])
                    availability = json.loads((root/'output_contract.json').read_text())['metrics']
                    self.assertEqual(next(r for r in availability if r['metric']=='total_profit')['status'], 'UNAVAILABLE')
                book = load_workbook(root/'run_report.xlsx')
                try:
                    layouts.append([(s.title, [c.value for c in s[1]]) for s in book])
                    coverage = json.loads((root/'chart_coverage.json').read_text())
                    self.assertEqual(sum(len(s._charts) for s in book),
                                     sum(r['status']=='GENERATED' for r in coverage))
                    if index == 1:
                        self.assertEqual(coverage[0]['status'], 'GENERATED')
                        self.assertEqual(coverage[1]['status'], 'GENERATED')
                        self.assertIn('net_return_percent', book['Monthly Performance']['D1'].value)
                finally:
                    book.close()
                manifest = json.loads((root/'artifact_manifest.json').read_text())
                self.assertIn('run_report.xlsx', [a['path'] for a in manifest['artifacts']])
                self.assertNotIn('\x1b', (root/'job.log').read_text())
            self.assertTrue(all(layout == layouts[0] for layout in layouts))
        self.assertEqual(payloads, original)
        self.assertEqual(random.getstate(), state)

    def test_status_distinguishes_zero_missing_invalid_and_unbounded(self):
        rows = {r['metric']: r for r in metric_rows(dict(total_profit=0., wins=-1,
                   win_rate='wrong', closed_trades=np.int64(0), profit_factor=float('inf')))}
        self.assertEqual(rows['total_profit']['status'], 'AVAILABLE')
        self.assertEqual(rows['maximum_drawdown']['status'], 'UNAVAILABLE')
        self.assertEqual(rows['wins']['status'], 'INVALID')
        self.assertEqual(rows['win_rate']['status'], 'INVALID')
        self.assertEqual(rows['closed_trades']['status'], 'AVAILABLE')
        self.assertEqual(rows['profit_factor']['status'], 'UNBOUNDED')

    def test_disabled_console_still_records_events_and_phase_heartbeat_is_truthful(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'events.jsonl'
            stream = TTY()
            p = LiveProgress(enabled=False, stream=stream, events_path=path)
            p.emit('ERROR', 'plugin failed', candidate_id='candidate-1')
            self.assertEqual(stream.getvalue(), '')
            event = json.loads(path.read_text())
            self.assertEqual(event['candidate_id'], 'candidate-1')
            self.assertEqual(event['schema_version'], 1)
            p.enabled = True
            p.phase('Saving XLSX')
            p.emit('HEARTBEAT', '[Saving XLSX] working | elapsed 1s')
            self.assertIn('Saving XLSX', p._status)
            self.assertNotIn('waiting for workers', p._status)
            self.assertNotIn('\x1b', path.read_text())

    def test_color_and_narrow_terminal_keep_plain_file_evidence(self):
        stream = TTY()
        p = LiveProgress(stream=stream, color='always')
        with patch('live_progress.shutil.get_terminal_size', return_value=os.terminal_size((20, 24))):
            p.emit('PROGRESS', 'x'*100+'\nsecond line')
        self.assertEqual(p._lines, 2)
        self.assertNotIn('x'*20, stream.getvalue())
        self.assertIn('\x1b[36m', stream.getvalue())
        with patch.dict(os.environ, {'NO_COLOR': ''}):
            self.assertEqual(LiveProgress(stream=TTY()).styled('warning', 'WARNING'), 'warning')
        self.assertEqual(LiveProgress(stream=io.StringIO()).styled('warning', 'WARNING'), 'warning')

    def test_optional_metric_validation_and_public_cli(self):
        from reporting_job import main
        from strategy_preflight import validate_result
        with self.assertRaisesRegex(ValueError, 'invalid report metric win_rate'):
            validate_result(dict(score=1., closed_trades=0, win_rate='bad'), 'unknown:run')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/'input.json'
            source.write_text(json.dumps(dict(score=1., closed_trades=0)))
            self.assertEqual(main(['--result',str(source),'--output-dir',str(root/'report')]), 0)
            self.assertTrue((root/'report/run_report.xlsx').is_file())

    def test_atomic_workbook_failure_leaves_existing_workbook_and_no_temporary_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            job = ReportJob(root)
            job.publish_result(dict(score=1., closed_trades=0), {})
            before = (root/'run_report.xlsx').read_bytes()
            with patch('openpyxl.workbook.workbook.Workbook.save', side_effect=OSError('disk failure')):
                with self.assertRaisesRegex(OSError, 'disk failure'):
                    job.publish_result(dict(score=2., closed_trades=0), {})
            self.assertEqual((root/'run_report.xlsx').read_bytes(), before)
            self.assertFalse(list(root.glob('*.tmp*')))
            self.assertFalse((root/'artifact_manifest.json').exists())
            self.assertFalse((root/'report_index.html').exists())

    def test_quiet_stage_records_all_evaluations(self):
        from types import SimpleNamespace
        from live_progress import StageConsole
        from optimizer_progress import StageProgress
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'events.jsonl'
            console = StageConsole(SimpleNamespace(log_every=0, runtime_events=path), 'validation', 2, 0, 1)
            evidence = StageProgress(0, None)
            for count in (1, 2):
                record = dict(candidate_id='c'+str(count), result=dict(score=1., closed_trades=0))
                evidence.observe(record)
                console.completed(record, count, evidence, False, 1.)
            console.finish(2)
            events = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([e['candidate_id'] for e in events if e['type']=='EVALUATION_COMPLETED'], ['c1','c2'])
            self.assertEqual(events[-1]['type'], 'STAGE_COMPLETED')

    def test_analytics_contract_in_clean_environment_with_different_plugin_metrics(self):
        from tests.test_optimization_analytics import AnalyticsTests
        from optimization_analytics import build_report
        from analytics_dashboard import CORE_RESULT_COLUMNS
        helper = AnalyticsTests()
        headers = []
        with tempfile.TemporaryDirectory() as temp:
            for index in range(2):
                root = Path(temp)/str(index)
                root.mkdir()
                helper.campaign(root, [helper.row(**({'new_plugin_scalar': 42} if index else {}))])
                output = build_report(root)
                with (output/'analysis/job_results.csv').open(encoding='utf-8') as handle:
                    reader = csv.DictReader(handle)
                    headers.append(reader.fieldnames)
                    row = next(reader)
                self.assertEqual(headers[-1], [*CORE_RESULT_COLUMNS, 'additional_scalar_metrics_json'])
                if index:
                    self.assertEqual(json.loads(row['additional_scalar_metrics_json'])['new_plugin_scalar'], 42)
                book = load_workbook(output/'report/optimization_report.xlsx')
                try:
                    self.assertEqual([c.value for c in book['All Results'][1]], headers[-1])
                    coverage = json.loads((output/'chart_coverage.json').read_text())
                    self.assertEqual(len(coverage), 11)
                    self.assertTrue(all(r['reason'] for r in coverage if r['status']=='UNAVAILABLE'))
                    self.assertEqual(sum(r['status']=='GENERATED' for r in coverage),
                                     sum(len(s._charts) for s in book))
                    self.assertIn('Chart Coverage', book.sheetnames)
                    self.assertIn('No persisted optimizer finalists', book['Top Candidates']['B2'].value)
                    self.assertTrue((output/'report_index.html').exists())
                finally:
                    book.close()
            self.assertEqual(headers[0], headers[1])


if __name__ == '__main__':
    unittest.main()
