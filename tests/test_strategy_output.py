import csv
import contextlib
import gzip
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import optimize
from strategy_output import atomic_csv, dumps, export_evaluations, result_from_row, upgrade_csv


class StrategyOutputTests(unittest.TestCase):
    def test_nonfinite_complete_checkpoint_portable_contract_plain_and_gzip(self):
        payload = dict(score=1., closed_trades=2, positive=float('inf'),
                       negative=float('-inf'), missing=float('nan'), optional=None,
                       finite=1.25, literal='inf', nested=[np.float64('inf'), float('nan')])
        expected = json.loads(dumps(payload))
        self.assertEqual(expected, dict(score=1., closed_trades=2, positive='inf',
            negative='-inf', missing='nan', optional=None, finite=1.25,
            literal='inf', nested=['inf', 'nan']))
        for suffix in ('.csv', '.csv.gz'):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as folder:
                path = Path(folder)/('discovery_results'+suffix)
                row = optimize._auto_result_row((), 'c1', 1, 'discovery', 0, 10,
                    {}, payload, .1, 1., None, range_candles=10)
                atomic_csv(path, optimize._auto_stage_fieldnames(()), [row])
                restored = optimize._read_auto_stage_records(path, [{'candidate_id':'c1','params':{}}])[0]
                self.assertEqual(restored['result'], expected)
                self.assertEqual(optimize._finite_number(restored['result']['positive']),
                                 optimize._finite_number(payload['positive']))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def payload(self):
        return dict(score=1., closed_trades=2, total_profit=3.,
                    diagnostics={'filter': 7, 'unicode': 'روند'},
                    daily_results=[{'date': '2025-01-01', 'return': .5}],
                    plugin_metric=np.float64(4.2), plugin_array=np.array([1, 2]),
                    optional=None, flag=False)

    def test_both_result_formats_preserve_arbitrary_strategy_outputs_on_resume(self):
        payload = self.payload()
        expected = json.loads(dumps(payload))
        params = {'x': 1, 'fixed': 3}
        normal = optimize._result_row(('x',), 1, params, payload, .1, 1.)
        path = self.root/'optimization_results.csv'
        atomic_csv(path, optimize._result_fieldnames(('x',)), [normal])
        restored = optimize._read_resume_records(path, {'x': [1]}, {})[0]
        self.assertEqual(restored['result'], expected)
        self.assertEqual(restored['params'], params)
        row = optimize._auto_result_row(('x',), 'c1', 1, 'discovery', 0, 10,
                                        params, payload, .1, None, None, range_candles=10)
        auto = self.root/'cycles/cycle_000001/discovery_results.csv'
        atomic_csv(auto, optimize._auto_stage_fieldnames(('x',)), [row])
        restored = optimize._read_auto_stage_records(auto, [{'candidate_id': 'c1', 'params': params}])[0]
        self.assertEqual(restored['result'], expected)
        exports = export_evaluations(self.root, combined=True)
        self.assertEqual(sum(int(item['rows']) for item in exports), 2)
        with (self.root/'all_evaluations.csv').open(encoding='utf-8', newline='') as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
            self.assertEqual(reader.fieldnames[:5], ['candidate_id', 'test_index', 'cycle', 'stage', 'evaluation_status'])
            self.assertTrue(reader.fieldnames[-1].startswith('parameter.'))
            self.assertEqual(len(reader.fieldnames), len(set(reader.fieldnames)))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['result.diagnostics.filter'], '7')
        self.assertEqual(json.loads(rows[0]['result.daily_results']), expected['daily_results'])
        self.assertEqual(rows[0]['evaluation_status'], 'REJECTED')
        self.assertEqual(export_evaluations(self.root), exports)

    def test_errors_and_empty_results_are_rows_not_missing_tests(self):
        path = self.root/'optimization_results.csv'
        rows = [optimize._result_row(('x',), 1, {'x': 1}, None, 0., error='plugin failed'),
                optimize._result_row(('x',), 2, {'x': 2}, {'closed_trades': 0}, 0.)]
        atomic_csv(path, optimize._result_fieldnames(('x',)), rows)
        exports = export_evaluations(self.root, combined=True)
        self.assertEqual(exports[0]['rows'], 2)
        self.assertEqual(exports[0]['errors'], 1)
        self.assertEqual(exports[0]['eligible'], 0)

    def test_grid_records_plugin_failure_and_resume_does_not_repeat_it(self):
        from argparse import Namespace
        args = Namespace(output_dir=str(self.root), mode='grid', tests=2, workers=1,
                         batch_size=2, chunksize=1, start='0', end='10', seed=3,
                         log_every=0, elite_size=2, resume=False)
        args._resume_base_tune = {'long_ema_16_period':10}
        def plugin(tune, start, end):
            if tune['long_ema_16_period'] == 10:
                raise ValueError('deliberate plugin failure')
            return self.payload()
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), patch('optimize.ma_strategy', plugin):
            optimize.run_optimization(args, grid={'long_ema_16_period': [10, 12]})
        args.resume = True
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), patch('optimize.ma_strategy') as strategy:
            optimize.run_optimization(args, grid={'long_ema_16_period': [10, 12]})
            strategy.assert_not_called()
        with (self.root/'optimization_results.csv').open(newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)
        self.assertIn('deliberate plugin failure', rows[0]['error'])
        self.assertEqual(json.loads(rows[1]['result_json'])['diagnostics']['filter'], 7)

    def test_old_checkpoint_extras_and_schema_extension_are_preserved(self):
        row = {'score': '1', 'custom_column': 'keep',
               'extra_metrics_json': '{"diagnostics":{"filter":2},"custom":9}'}
        self.assertEqual(result_from_row(row, ['score'])['diagnostics'], {'filter': 2})
        path = self.root/'old.csv'
        atomic_csv(path, row, [row])
        fields = upgrade_csv(path, ['score', 'result_json'])
        self.assertIn('custom_column', fields)
        with path.open(newline='') as handle:
            self.assertEqual(next(csv.DictReader(handle))['custom_column'], 'keep')

    def test_new_metrics_and_large_nested_payload_survive_incremental_export(self):
        path = self.root/'cycles/cycle_000001/discovery_results.csv'
        first = optimize._auto_result_row((), 'c1', 1, 'discovery', 0, 10, {},
            {'score': 1, 'closed_trades': 1, 'large': ['x' * 150000]}, 0., None, None)
        atomic_csv(path, optimize._auto_stage_fieldnames(()), [first])
        export_evaluations(self.root)
        second = optimize._auto_result_row((), 'c2', 1, 'discovery', 0, 10, {},
            {'score': 2, 'closed_trades': 1, 'new_metric': {'value': 9}}, 0., 2., None)
        atomic_csv(path, optimize._auto_stage_fieldnames(()), [first, second])
        entries = export_evaluations(self.root, combined=True)
        self.assertEqual(entries[0]['rows'], 2)
        with (self.root/'all_evaluations.csv').open(newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[1]['result.new_metric.value'], '9')
        self.assertEqual(len(json.loads(rows[0]['result.large'])[0]), 150000)

    def test_atomic_write_failure_does_not_destroy_previous_report(self):
        path = self.root/'report.csv'
        atomic_csv(path, ['x'], [{'x': 1}])
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            atomic_csv(path, ['x'], [{'x': 2}, {'unexpected': 3}])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_compression_replaces_stale_archive_without_losing_new_rows(self):
        path = self.root/'discovery_results.csv'
        atomic_csv(path, ['candidate_id', 'error'], [{'candidate_id': 'old', 'error': ''}])
        optimize._compress_completed_cycle_results(self.root)
        atomic_csv(path, ['candidate_id', 'error'], [
            {'candidate_id': 'old', 'error': ''}, {'candidate_id': 'new', 'error': ''}])
        optimize._compress_completed_cycle_results(self.root)
        with gzip.open(str(path) + '.gz', 'rt', newline='') as handle:
            self.assertEqual([row['candidate_id'] for row in csv.DictReader(handle)], ['old', 'new'])

    def test_trade_logger_preserves_plugin_metadata(self):
        from trade_csv_logger import TradeCSVLogger
        logger = TradeCSVLogger(write_excel=False)
        logger.rows = [dict(trade_id='plugin_1', type='LONG', profit=2,
                            metadata={'signal': {'strength': 3}})]
        path = self.root/'trades.csv'
        logger.save_csv(first_balance=100, final_balance=102, total_profit=2,
                        total_profit_percent=2, total_fee=0, start_time='2025-01-01',
                        end_time='2025-01-02', days=1, hours=0, minutes=0, file_name=str(path))
        with path.open(newline='') as handle:
            row = next(csv.DictReader(handle))
        self.assertEqual(float(row['metadata.signal.strength']), 3.)
