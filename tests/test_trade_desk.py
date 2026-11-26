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

    @unittest.skipUnless(shutil.which('node'), 'Node is optional for JavaScript developer checks')
    def test_native_utc_report_dates_never_shift_to_previous_day(self):
        script = """
const assert = require('node:assert/strict');
const time = require('./engine_ui/assets/time.js');
assert.equal(time.shortDate('2025-11-01 00:00:00.000000'),'2025-11-01');
assert.equal(time.shortDate('2026-11-01 00:00:00.000000'),'2026-11-01');
assert.equal(time.shortDate('2025-11-01T03:30:00+03:30'),'2025-11-01');
assert.equal(time.dateInput('2025-11-01 00:00:00.000000'),'2025-11-01T00:00:00');
assert.equal(time.dateInput(new Date('2025-11-01T00:00:00Z')),'2025-11-01T00:00:00');
assert.equal(time.shortDate('2025-11-01'),'2025-11-01');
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
                    args = build_parser('example').parse_args(plan['command'][4:])
                    self.assertFalse(args.show_chart)
                    self.assertTrue(args.no_chart)
                else:
                    args = optimizer_parser().parse_args(plan['command'][3:])
                    self.assertEqual(args.mode, mode)
                    self.assertEqual(args.date_policy, 'fixed')
                    self.assertEqual(plan['grid_size'], '4')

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
        original = self.manager.plan(self.request(overrides={'period':4}))
        original['command'][0:4] = [sys.executable,'-u','-m','strategies.example']
        env = os.environ.copy()
        env['PYTHONPATH'] = str(ROOT)
        with patch.dict(os.environ,env), patch.object(self.manager,'plan',return_value=original):
            run = self.manager.start(self.request())
            finished = self.wait_done(run['id'])
        detail = self.manager.detail(run['id'])
        self.assertEqual(finished['status'],'completed',detail['log'])
        directory = Path(run['directory'])
        self.assertTrue(directory.is_relative_to(self.root / 'outputs/example/ui'))
        self.assertEqual(json.loads((directory/'input_params.json').read_text()),{'period':4})
        self.assertTrue((directory/'result.json').is_file())
        self.assertTrue((directory/'console.log').is_file())
        self.assertIn('closed_trades',detail['metrics'])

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
