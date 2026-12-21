"""Exercise the local desk's data, command, process and HTTP boundaries."""
import csv
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from engine_ui.catalog import Catalog, ROOT, csv_files, peek_csv, write_json
from engine_ui.jobs import JobManager
from engine_ui.server import create_server


class DeskTest(unittest.TestCase):
    def setUp(self):
        temporary = ROOT / 'outputs/_tmp'
        temporary.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix='desk_', dir=temporary)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / 'data_candle/BTCUSDT-15m-test.csv'
        self.data.parent.mkdir(parents=True)
        with self.data.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow(['Open time', 'Close time', 'Open', 'High', 'Low', 'Close', 'Volume'])
            for i in range(192):
                stamp = datetime(2025, 1, 1) + timedelta(minutes=15*i)
                writer.writerow([stamp.isoformat(), (stamp+timedelta(minutes=15)-timedelta(milliseconds=1)).isoformat(), 100+i/100, 102+i/100, 99+i/100, 101+i/100, 5])
        self.catalog = Catalog(self.root)
        self.manager = JobManager(self.catalog)
        self.addCleanup(self.manager.close)

    def request(self, **changes):
        return dict(dict(strategy='example', mode='backtest', dataset=self.catalog.data[0]['id'],
                         start='2025-01-01', end='2025-01-02', chart=False, excel=False), **changes)

    def wait_done(self, identity, timeout=30):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            record = self.manager.record(identity)
            if record['status'] not in ('starting', 'running', 'stopping'):
                return record
            time.sleep(.05)
        self.fail('Managed process did not finish')

    def test_catalog_only_lists_ohlcv_and_skips_raw_archives(self):
        raw = self.data.parent / 'raw'
        raw.mkdir()
        (raw / 'copy.csv').write_bytes(self.data.read_bytes())
        (self.data.parent / 'other.csv').write_text('foo,bar\n1,2\n')
        self.catalog.refresh()
        self.assertEqual(len(self.catalog.data), 1)
        self.assertEqual(self.catalog.data[0]['timeframe'], '15m')
        self.assertNotIn(raw / 'copy.csv', list(csv_files(self.data.parent)))
        self.assertIsNone(peek_csv(self.data.parent / 'other.csv', 'project'))

    def test_report_quality_is_visible_but_does_not_replace_actual_dates(self):
        write_json(self.data.with_suffix('.report.json'), dict(symbol='BTCUSDT',timeframe='15m',missing_candles=3,status='incomplete',first_candle='1900-01-01'))
        c = Catalog(self.root)
        self.assertEqual(c.data[0]['missing_candles'], 3)
        self.assertTrue(c.coverage(c.data[0]['id'])['first_candle'].startswith('2025-01-01'))
        self.assertTrue(JobManager(c).plan(self.request())['warnings'])

    def test_refresh_picks_up_changed_quality_report(self):
        self.assertIsNone(self.catalog.data[0]['missing_candles'])
        write_json(self.data.with_suffix('.report.json'),dict(timeframe='15m',missing_candles=8,status='incomplete'))
        self.catalog.refresh()
        self.assertEqual(self.catalog.data[0]['missing_candles'],8)

    def test_timeline_detects_exact_gaps_and_warns_only_for_overlapping_ranges(self):
        header, *rows = self.data.read_text().splitlines()
        self.data.write_text('\n'.join([header, *rows[:8], *rows[10:-1]]) + '\n')
        report = self.data.with_suffix('.report.json')
        write_json(report, dict(checked_start='2024-12-31T23:45:00Z',
                                checked_end_exclusive='2025-01-03T00:00:00Z', missing_candles=0))
        self.catalog.refresh()
        identity = self.catalog.data[0]['id']
        coverage = self.catalog.coverage(identity)
        self.assertEqual(coverage['first_candle'], '2025-01-01 00:00:00')
        self.assertEqual(coverage['end_exclusive'], '2025-01-02 23:45:00')
        timeline = coverage['timeline']
        self.assertEqual(timeline['gaps'], [
            dict(start='2024-12-31T23:45:00', end_exclusive='2025-01-01T00:00:00', candles=1),
            dict(start='2025-01-01T02:00:00', end_exclusive='2025-01-01T02:30:00', candles=2),
            dict(start='2025-01-02T23:45:00', end_exclusive='2025-01-03T00:00:00', candles=1),
        ])
        self.assertEqual(timeline['missing_candles'], 4)
        self.assertAlmostEqual(timeline['coverage_percent'], 100 * 189 / 193)
        self.assertTrue(any('شکاف داده' in warning for warning in self.manager.plan(self.request())['warnings']))
        for request in [self.request(end='2025-01-01T02:00'), self.request(start='2025-01-01T02:30')]:
            self.assertFalse(any('شکاف داده' in warning for warning in self.manager.plan(request)['warnings']))

        report.write_text('[]')
        self.catalog.refresh()
        self.assertEqual(self.catalog.coverage(identity)['timeline']['gaps'], timeline['gaps'][1:2])

    def test_read_only_manager_does_not_interrupt_existing_runs(self):
        path = self.root / 'outputs/example/ui/existing/desk_run.json'
        record = dict(id='existing',created='2025-01-01',status='running',directory=str(path.parent))
        write_json(path,record)
        JobManager(self.catalog)
        self.assertEqual(json.loads(path.read_text())['status'],'running')

    def test_params_are_scoped_and_provenance_is_preserved(self):
        path = self.root / 'best/example_demo/best_params.json'
        write_json(path, {'period': 4})
        self.catalog.refresh()
        item = self.catalog.params[0]
        plan = self.manager.plan(self.request(params=item['id']))
        self.assertEqual(plan['tune'], {'period': 4})
        self.assertEqual(len(plan['params_sha256']), 64)
        with self.assertRaisesRegex(ValueError, 'همخوانی'):
            self.manager.plan(self.request(strategy='ma',params=item['id']))
        self.assertEqual(json.loads(path.read_text()), {'period': 4})

    def test_named_traced_plan_preserves_false_settings_and_data_fingerprint(self):
        plan = self.manager.plan(self.request(strategy='ma', label='PEPE · خروج', trace=True,
            overrides={'monthly_profit_close_filter':False, 'monthly_loss_close_filter':False}))
        self.assertEqual(plan['request']['label'],'PEPE · خروج')
        self.assertIn('--trace',plan['command'])
        self.assertFalse(plan['effective_settings']['monthly_profit_close_filter'])
        self.assertEqual(plan['effective_settings']['indicator_precision'],'full')
        import hashlib
        self.assertEqual(plan['data_sha256'],hashlib.sha256(self.data.read_bytes()).hexdigest())
        for changes in ({'chart':'false'},{'excel':0},{'trace':'true'},{'label':'x'*81}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                self.manager.plan(self.request(**changes))

    def test_pressure_plan_displays_new_sizing_or_the_saved_fixed_notional(self):
        plan = self.manager.plan(self.request(strategy='pressure'))
        default = plan['effective_settings']
        self.assertEqual(default['leverage'], 5.)
        self.assertEqual(default['trade_amount_percent'], .5)
        self.assertIsNone(default['position_notional'])
        self.assertTrue(default['enable_long'])
        self.assertTrue(default['enable_short'])
        self.assertEqual(plan['input_parameters']['execution_model'], 'adaptive')
        self.assertEqual(plan['input_parameters']['long_atr_period'], 14)
        self.assertEqual(plan['input_parameters']['defaults_version'], 6)
        self.assertTrue(plan['input_parameters']['size_from_equity'])
        self.assertEqual(plan['input_parameters']['short_range_bars'], 8)
        self.assertEqual(plan['input_parameters']['long_entry_score_threshold'], 65.)
        self.assertFalse(plan['input_parameters']['resistance_filter_enabled'])
        experiment = self.manager.plan(self.request(strategy='pressure', overrides={
            'resistance_filter_enabled': True, 'resistance_action': 'wait', 'resistance_min_room_r': .1}))
        self.assertEqual(experiment['input_parameters']['resistance_action'], 'wait')
        self.assertEqual(experiment['input_parameters']['resistance_min_room_r'], .1)
        self.assertTrue(experiment['input_parameters']['resistance_filter_enabled'])

        params = self.root / 'outputs/pressure/ui/archived/params.json'
        write_json(params, {'leverage': 1., 'position_notional': 100., 'range_bars': 20})
        archived = self.manager.plan(self.request(strategy='pressure', params_path=str(params)))
        self.assertEqual(archived['effective_settings']['leverage'], 1.)
        self.assertEqual(archived['effective_settings']['position_notional'], 100.)
        self.assertEqual(archived['tune']['range_bars'], 20)

    @unittest.skipUnless(shutil.which('node'), 'Node is optional for JavaScript developer checks')
    def test_utc_dates_and_calendar_durations_are_independent_of_local_timezone(self):
        script = """
const assert = require('node:assert/strict');
const time = require('./engine_ui/assets/time.js');
assert.equal(time.shortDate('2025-11-01 00:00:00.000000'),'2025-11-01');
assert.equal(time.shortDate('2026-11-01 00:00:00.000000'),'2026-11-01');
assert.equal(time.shortDate('2025-11-01T03:30:00+03:30'),'2025-11-01');
assert.equal(time.dateInput('2025-11-01 00:00:00.000000'),'2025-11-01T00:00:00');
assert.equal(time.dateInput(new Date('2025-11-01T00:00:00Z')),'2025-11-01T00:00:00');
assert.equal(time.shortDate('2025-11-01'),'2025-11-01');
assert.deepEqual(time.durationUTC('2024-08-31','2026-10-04'), {years:2,months:1,days:4,hours:0,minutes:0});
assert.deepEqual(time.durationUTC('2024-02-29','2025-02-28'), {years:1,months:0,days:0,hours:0,minutes:0});
assert.deepEqual(time.durationUTC('2025-01-31','2025-02-28'), {years:0,months:1,days:0,hours:0,minutes:0});
assert.deepEqual(time.durationUTC('2025-01-31T12:00','2025-02-28T11:00'), {years:0,months:0,days:27,hours:23,minutes:0});
assert.deepEqual(time.durationUTC('2026-10-25T00:00Z','2026-10-25T13:15Z'), {years:0,months:0,days:0,hours:13,minutes:15});
assert.equal(time.durationUTC('2026-10-25','2026-10-24'), null);
assert.equal(time.durationUTC('','2026-10-24'), null);
"""
        for timezone in ('Asia/Tehran','America/Los_Angeles'):
            run = subprocess.run(['node','-e',script],cwd=ROOT,env={**os.environ,'TZ':timezone},
                                 capture_output=True,text=True,timeout=20)
            self.assertEqual(run.returncode,0,run.stderr)

    def comparison_fixture(self, identity, **changes):
        directory = self.root / 'outputs/example/ui' / identity
        request = self.request(label=identity)
        record = dict(id=identity,created='2025-01-01',status='completed',mode='backtest',strategy='example',
                      request=request,directory=str(directory),provenance={'data_sha256':'same-data',
                          'data_market':'futures_um','market_identity':{'market_label':'Binance USD-M Futures'}})
        result = dict(total_profit_percent=10.,maximum_drawdown=-5.,initial_balance=1000.,final_balance=1100.,
                      closed_trades=5,win_rate=40.,symbol='BTCUSDT',timeframe='15m',
                      backtest_start='2025-01-01',backtest_end_exclusive='2025-02-01',
                      indicator_model_version='ma-float64-v1',**changes)
        write_json(directory / 'desk_run.json',record)
        write_json(directory / 'result.json',result)
        write_json(directory / 'params.json',{'period':3,'balance':1000.,'leverage':5})
        monthly = directory / 'monthly/monthly_equity.csv'
        monthly.parent.mkdir()
        monthly.write_text('month,closing_equity,net_return_percent\n2025-01,1100,10\n')
        return directory

    def test_comparison_names_different_markets_and_warns(self):
        self.comparison_fixture('spot')
        second=self.comparison_fixture('um')
        first=self.root/'outputs/example/ui/spot/desk_run.json'
        record=json.loads(first.read_text())
        record['provenance'].update(data_market='spot', data_sha256='spot-data',
                                    market_identity={'market_label':'Binance Spot'})
        write_json(first,record)
        result=self.manager.compare(['spot','um'])
        self.assertEqual([run['market'] for run in result['runs']],['spot','futures_um'])
        self.assertTrue(any('بازار اجراها متفاوت' in warning for warning in result['warnings']))

    def test_comparison_rejects_hash_matched_historical_mixed_input(self):
        import hashlib
        first=self.comparison_fixture('old')
        self.comparison_fixture('clean')
        digest=hashlib.sha256(self.data.read_bytes()).hexdigest()
        write_json(self.data.with_suffix('.source.json'),dict(version=1,market='mixed',symbol='BTCUSDT',
            timeframe='15m',csv_sha256=digest))
        record=json.loads((first/'desk_run.json').read_text())
        record['provenance']={'data_path':str(self.data),'data_sha256':digest}
        write_json(first/'desk_run.json',record)
        with self.assertRaisesRegex(ValueError,'ترکیبی'):
            self.manager.compare(['old','clean'])
        # A current file cannot reclassify an old run made with different bytes.
        record['provenance']['data_sha256']='different-old-file'
        write_json(first/'desk_run.json',record)
        result=self.manager.compare(['old','clean'])
        self.assertEqual(result['runs'][0]['market'],'unknown')
        self.assertTrue(any('ثبت نشده' in warning for warning in result['warnings']))

    def test_comparison_preserves_actual_metrics_and_differences_without_retuning(self):
        first = self.comparison_fixture('first')
        second = self.comparison_fixture('second')
        write_json(second / 'params.json',{'period':4,'balance':1000.,'leverage':5})
        before = (second / 'params.json').read_bytes()
        comparison = self.manager.compare(['first','second'])
        self.assertTrue(comparison['same_data_verified'])
        self.assertEqual(comparison['runs'][0]['metrics']['maximum_drawdown'],-5.)
        self.assertAlmostEqual(comparison['runs'][0]['monthly'][0]['cumulative_return_percent'],10.)
        self.assertEqual(comparison['differences'],[{'parameter':'period','values':[3,4]}])
        self.assertEqual(before,(second / 'params.json').read_bytes())
        self.assertEqual(comparison['warnings'],[])

    def test_comparison_rejects_mixed_models_dates_and_unfinished_runs(self):
        first = self.comparison_fixture('first')
        second = self.comparison_fixture('second')
        for ids in ([],['first'],['first','first'],['first']*7,None):
            with self.subTest(ids=ids),self.assertRaises(ValueError):self.manager.compare(ids)
        original = json.loads((second/'result.json').read_text())
        for key,value in (('indicator_model_version','ma-rounded-archive-v1'),
                          ('backtest_start','2024-01-01'),('timeframe','1m')):
            write_json(second/'result.json',{**original,key:value})
            with self.subTest(key=key),self.assertRaises(ValueError):self.manager.compare(['first','second'])
        write_json(second/'result.json',original)
        record = json.loads((second/'desk_run.json').read_text())
        write_json(second/'desk_run.json',{**record,'status':'failed'})
        with self.assertRaises(ValueError):self.manager.compare(['first','second'])

    def test_unknown_parameters_fail_instead_of_silently_ignoring(self):
        with self.assertRaisesRegex(ValueError, 'ناشناخته'):
            self.manager.plan(self.request(overrides={'peroid': 3}))
        with self.assertRaises(ValueError):
            self.manager.plan(self.request(overrides={'period': 999}))

    def test_dates_and_exclusive_end_follow_the_engine(self):
        plan = self.manager.plan(self.request(start='2025-01-01T03:30:00+03:30'))
        self.assertEqual(plan['candles'], 96)
        self.assertEqual(plan['request']['start'], '2025-01-01T00:00:00+00:00')
        for changes in ({'start':'2024-01-01'}, {'end':'2025-01-04'}, {'start':'2025-01-02'}, {'end':'2025-01-01T00:15:00'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.manager.plan(self.request(**changes))

    def test_cli_plans_are_accepted_by_existing_parsers(self):
        from strategies._shared.cli import build_parser
        from optimizer_cli import build_parser as optimizer_parser
        for mode in ('backtest','smart','grid'):
            with self.subTest(mode=mode):
                plan = self.manager.plan(self.request(mode=mode, tests=4, workers=1))
                if mode == 'backtest':
                    self.assertEqual(plan['command'][3:5], ['strategies._shared.cli', 'example_strategy:run'])
                    args = build_parser('example').parse_args(plan['command'][5:])
                    self.assertFalse(args.show_chart)
                    self.assertTrue(args.no_chart)
                    self.assertFalse(args.excel)
                else:
                    args = optimizer_parser().parse_args(plan['command'][3:])
                    self.assertEqual(args.mode, mode)
                    self.assertEqual(args.date_policy, 'fixed')
                    self.assertEqual(plan['grid_size'], '4')
                    self.assertEqual(args.excel_top, 0)
                    with_excel = self.manager.plan(self.request(mode=mode, tests=4, workers=1, excel=True))
                    self.assertGreater(optimizer_parser().parse_args(with_excel['command'][3:]).excel_top, 0)

    def test_smart_budget_is_capped_by_the_profile_and_grid_uses_all_combinations(self):
        for mode, budget, expected in [('smart', 2, '2'), ('smart', 100, '4'), ('grid', 2, '4')]:
            with self.subTest(mode=mode, budget=budget):
                plan = self.manager.plan(self.request(mode=mode, tests=budget))
                self.assertEqual(plan['test_counts']['search_total'], expected)

    def test_invalid_output_names_and_preview_ids_cannot_select_other_paths(self):
        for campaign in ('../escape', 'C:\\escape', 'folder/subfolder', 'NUL', 'COM1', 42):
            with self.subTest(campaign=campaign), self.assertRaises(ValueError):
                self.manager.plan(self.request(output_campaign=campaign))
        with self.assertRaises(ValueError):
            self.manager.start(self.request(run_id='../../elsewhere'))

    def test_script_paths_and_worker_inputs_cannot_be_injected(self):
        for changes in ({'strategy':'../../something'}, {'mode':'custom'}, {'workers':0}, {'workers':1.5}, {'tests':True}, {'symbol':'BTC;whoami'}, {'params_path':str(self.data)}):
            with self.subTest(changes=changes), self.assertRaises((ValueError, TypeError)):
                self.manager.plan(self.request(**changes))

    def test_monthly_smart_and_auto_plans_freeze_calendar_windows_and_native_cli(self):
        import pandas as pd
        from market_data import MarketDataSource
        from optimizer_cli import build_parser
        coverage=self.catalog.coverage(self.catalog.data[0]['id'])
        coverage.update(first_candle='2023-01-01',end_exclusive='2026-01-01')
        times=pd.date_range('2023-01-01','2026-01-01',freq='D',inclusive='left')
        for mode in ('smart','auto','walk-forward'):
            with self.subTest(mode=mode), patch.object(self.catalog,'coverage',return_value=coverage), patch.object(MarketDataSource,'open_times',return_value=times):
                plan=self.manager.plan(self.request(mode=mode,monthly_evaluation=True,
                    start='2025-01-01',end='2026-01-01',tests=4,workers=1))
            args=build_parser().parse_args(plan['command'][3:])
            self.assertTrue(args.monthly_evaluation)
            self.assertEqual(args.excel_top, 0)
            self.assertEqual(plan['test_counts']['monthly_rounds'], 12)
            self.assertEqual(plan['test_counts']['search_total'], '48')
            self.assertEqual(plan['test_counts']['evaluation_limit'], 12)
            self.assertEqual(args.auto,mode=='auto')
            self.assertEqual(len(plan['monthly_folds']),12)
            self.assertEqual(plan['monthly_folds'][0]['validation'][1],plan['monthly_folds'][0]['test'][0])
            if mode == 'walk-forward':
                self.assertEqual(args.mode, 'walk-forward')
                self.assertEqual(args.monthly_validation_months, 0)
                self.assertEqual(plan['monthly_folds'][0]['train'], ['2024-01-01 00:00:00','2025-01-01 00:00:00'])

    def test_monthly_plan_rejects_missing_history_and_string_boolean(self):
        with self.assertRaisesRegex(ValueError,'ماه'):
            self.manager.plan(self.request(mode='smart',monthly_evaluation=True))
        with self.assertRaisesRegex(ValueError,'true'):
            self.manager.plan(self.request(mode='smart',monthly_evaluation='false'))

    def test_real_example_subprocess_freezes_params_and_generates_result(self):
        # The executable code comes from this checkout, data and artifacts from the
        # temporary output workspace. This is a real CLI call, not a mocked engine.
        env = os.environ.copy()
        env['PYTHONPATH'] = str(ROOT)
        request = self.request(label='BTC test', output_campaign='December tests', overrides={'period': 4})
        plan = self.manager.plan(request)
        with patch.dict(os.environ, env):
            run = self.manager.start(dict(plan['request'], run_id=plan['run_id']))
            finished = self.wait_done(run['id'])
        detail = self.manager.detail(run['id'])
        self.assertEqual(finished['status'],'completed',detail['log'])
        directory = Path(run['directory'])
        self.assertEqual(str(directory), plan['output_directory'])
        self.assertEqual(directory.parent, self.root / 'outputs/example/ui/December tests')
        self.assertEqual(directory.name, f"BTC-test_{run['id']}")
        with self.assertRaisesRegex(ValueError, 'پیش‌نمایش'):
            self.manager.start(dict(plan['request'], run_id=plan['run_id']))
        self.assertEqual(json.loads((directory/'input_params.json').read_text()),{'period':4})
        self.assertTrue((directory/'result.json').is_file())
        self.assertTrue((directory/'console.log').is_file())
        self.assertIn('closed_trades',detail['metrics'])
        write_json(directory / 'best_params.json', {'period': 4})
        self.catalog.refresh()
        self.assertIn(str(directory / 'best_params.json'), [item['path'] for item in self.catalog.params])

    @unittest.skipUnless(os.name == 'nt', 'Windows refuses replacement of an open JSON file')
    def test_status_write_retries_while_another_handle_reads_it(self):
        path = self.root / 'outputs/example/ui/locked/desk_run.json'
        write_json(path, {'status': 'starting'})
        with path.open('r', encoding='utf-8') as reader:
            def release_reader_after_blocked_replace(delay):
                self.assertEqual(json.load(reader), {'status': 'starting'})
                reader.close()

            with patch('engine_ui.catalog.time.sleep', side_effect=release_reader_after_blocked_replace) as retry:
                write_json(path, {'status': 'running'})
            retry.assert_called_once()
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'status': 'running'})
        self.assertEqual(list(path.parent.glob('*.tmp')), [])

    def test_status_write_failure_does_not_detach_the_engine(self):
        plan = self.manager.plan(self.request())
        plan['command'] = [sys.executable, '-c', 'print("engine finished")']

        def lock_after_start(path, record):
            if Path(path).name == 'desk_run.json' and record['status'] != 'starting':
                raise PermissionError('persistent status-file lock')
            write_json(path, record)

        with (patch.object(self.manager, 'plan', return_value=plan),
              patch('engine_ui.jobs.write_json', side_effect=lock_after_start),
              self.assertLogs('engine_ui.jobs', level='WARNING')):
            run = self.manager.start(self.request())
            self.manager.worker.join(timeout=10)
            self.assertFalse(self.manager.worker.is_alive())
        self.assertIsNone(self.manager.active_id)
        detail = self.manager.detail(run['id'])
        self.assertEqual(detail['status'], 'completed')
        self.assertEqual(detail['returncode'], 0)
        self.assertIn('engine finished', detail['log'])
        self.assertTrue(any('ذخیرهٔ وضعیت' in warning for warning in detail['warnings']))
        persisted = (Path(run['directory']) / 'desk_run.json').read_text(encoding='utf-8')
        self.assertEqual(json.loads(persisted)['status'], 'starting')

    def test_cancel_stops_owned_process_and_blocks_concurrent_run(self):
        plan = self.manager.plan(self.request())
        plan['command'] = [sys.executable,'-u','-c','import time; print("started", flush=True); time.sleep(60)']
        with patch.object(self.manager,'plan',return_value=plan):
            run = self.manager.start(self.request())
            deadline = time.monotonic()+10
            while self.manager.process is None and time.monotonic() < deadline:
                time.sleep(.02)
            with self.assertRaisesRegex(ValueError, 'حال انجام'):
                self.manager.start(self.request())
            self.manager.cancel(run['id'])
            self.assertEqual(self.wait_done(run['id'])['status'],'cancelled')

    def test_cancel_during_startup_never_launches_the_engine(self):
        with patch('engine_ui.jobs.threading.Thread'), patch('engine_ui.jobs.subprocess.Popen') as spawn:
            run = self.manager.start(self.request())
            self.assertEqual(self.manager.cancel(run['id'])['status'],'stopping')
            self.manager._run(run)
            self.assertEqual(self.manager.record(run['id'])['status'],'cancelled')
            spawn.assert_not_called()

    def test_server_auth_host_and_output_boundary(self):
        server = create_server(0,root=self.root)
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.manager.close)
        base = f'http://127.0.0.1:{server.server_port}'
        with urlopen(base+'/api/catalog') as response:
            catalog = json.load(response)
        with urlopen(base+'/') as response:
            self.assertIn('MAGNAL',response.read().decode())
        with self.assertRaises(HTTPError) as error:
            urlopen(Request(base+'/api/refresh',data=b'{}',method='POST'))
        self.assertEqual(error.exception.code,403)
        with urlopen(Request(base+'/api/plan',data=json.dumps(self.request()).encode(),headers={'X-Desk-Token':catalog['token'],'Content-Type':'application/json'},method='POST')) as response:
            self.assertEqual(json.load(response)['candles'],96)
        with self.assertRaises(ValueError):
            create_server(0,root=self.root)
        for path,headers,status in [('/api/catalog',{'Host':'example.com'},403),('/outputs/../../AGENTS.md',{},403),('/../trade_desk.py',{},403)]:
            with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                urlopen(Request(base+path,headers=headers))
            self.assertEqual(error.exception.code,status)


if __name__ == '__main__':
    unittest.main()
