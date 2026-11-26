import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import warnings
from unittest.mock import patch

import numpy as np
import pandas as pd

import optimize
from market_data import MarketDataSource, clear_market_data_cache
from optimization_dates import apply_activity_defaults
from pulse_daily import DailySession
from pulse_strategy import pulse_strategy
from pulse_strategy_config import build_strategy_config
from strategy_adapter import resolve_strategy
from tests.test_pulse_strategy import candles
from tests.test_strategy_plugins import _write_minute_candles
from trade_engine import TradeEngine


class TimeframeContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        clear_market_data_cache()
        TradeEngine.load_market_data.cache_clear()
        self.temp.cleanup()

    def write_frame(self, minutes, rows=100, frame=None):
        frame = candles(rows) if frame is None else frame.copy()
        frame['Open time'] = pd.date_range('2025-01-01', periods=len(frame), freq=pd.Timedelta(minutes=minutes))
        frame['Close time'] = frame['Open time'] + pd.Timedelta(minutes=minutes) - pd.Timedelta(milliseconds=1)
        path = self.root / f'candles_{minutes}.csv'
        frame.to_csv(path, index=False)
        return path

    def test_pulse_bar_execution_and_pnl_invariant_when_only_clock_changes(self):
        outcomes = []
        for minutes in (1, 3, 5, 15, 60):
            with self.subTest(minutes=minutes):
                path = self.write_frame(minutes)
                result = pulse_strategy({'optimize':True,'breakout_lookback_bars':20,'max_hold_bars':3,
                                         'fee_rate':0.,'slippage_rate':0.}, 0, 100,
                                        data_file=path, timeframe='auto', trace=True)
                entry = next(e for e in result['events'] if e['kind']=='entry')
                exit_event = next(e for e in result['events'] if e['kind']=='exit')
                self.assertEqual((entry['bar'], exit_event['bar']), (22,25))
                self.assertEqual(result['long_average_duration_minutes'], 3*minutes)
                outcomes.append((result['total_profit'], result['closed_trades'], entry['quantity']))
        self.assertEqual(outcomes, [outcomes[0]] * len(outcomes))

    def test_day_denominator_scales_with_actual_interval(self):
        for minutes in (1, 5, 15, 60):
            interval = pd.Timedelta(minutes=minutes).value
            daily = DailySession(build_strategy_config(), interval)
            for index in range(1440 // minutes):
                daily.begin(index*interval, 1000)
                daily.observe(1000)
            self.assertEqual(daily.metrics()['daily_complete_days'], 1)

    def test_shared_loader_rejects_wrong_close_duration_for_all_strategies(self):
        path = self.write_frame(1)
        frame = pd.read_csv(path)
        frame['Close time'] = pd.to_datetime(frame['Open time']) + pd.Timedelta(minutes=15) - pd.Timedelta(milliseconds=1)
        frame.to_csv(path, index=False)
        for strategy in ('ma','pulse'):
            with self.assertRaisesRegex(ValueError, 'Close time'):
                resolve_strategy(strategy).function({'optimize':True}, 0, 100, data_file=path, timeframe='auto')

    def test_early_close_normalizes_without_changing_strategy_results_or_gaps(self):
        for strategy in ('ma', 'pulse'):
            for minutes in (1, 5, 15, 60):
                with self.subTest(strategy=strategy, minutes=minutes):
                    path = self.write_frame(minutes, rows=600)
                    frame = pd.read_csv(path)
                    for column in ('Open time', 'Close time'):
                        frame[column] = pd.to_datetime(frame[column], format='mixed')
                        frame.loc[351:, column] += pd.Timedelta(minutes=minutes * 5)
                    frame.to_csv(path, index=False)
                    function = resolve_strategy(strategy).function
                    baseline = function({'optimize': True}, 300, 600, data_file=path, timeframe='auto')
                    expected = MarketDataSource(path, 'auto').load(300, 600)
                    frame.loc[350, 'Close time'] = frame.loc[350, 'Open time'] + pd.Timedelta(seconds=1.646)
                    frame.to_csv(path, index=False)
                    clear_market_data_cache(); TradeEngine.load_market_data.cache_clear()
                    notice = io.StringIO()
                    with contextlib.redirect_stdout(notice):
                        actual = MarketDataSource(path, 'auto').load(300, 600)
                    self.assertIn('1 nonstandard candle close timestamps', notice.getvalue())
                    self.assertEqual(actual['close_times'], expected['close_times'])
                    for key in ('open_time_ns', 'open_prices', 'high_prices', 'low_prices', 'close_prices', 'volume_prices'):
                        np.testing.assert_array_equal(actual[key], expected[key])
                    with warnings.catch_warnings():
                        warnings.simplefilter('ignore', UserWarning)
                        result = function({'optimize': True}, 300, 600, data_file=path, timeframe='auto')
                    for key in ('total_profit', 'closed_trades'):
                        self.assertEqual(result[key], baseline[key])
                    clear_market_data_cache(); TradeEngine.load_market_data.cache_clear()

    def test_invalid_close_times_are_not_repaired(self):
        for offset in (-1, 0, 60, 61, None):
            with self.subTest(offset=offset):
                path = self.write_frame(1)
                frame = pd.read_csv(path)
                frame.loc[10, 'Close time'] = (None if offset is None else str(
                    pd.Timestamp(frame.loc[10, 'Open time']) + pd.Timedelta(seconds=offset)))
                frame.to_csv(path, index=False)
                with self.assertRaisesRegex(ValueError, 'Close time.*CSV row 12'):
                    MarketDataSource(path, 'auto').load(0, 100)
                clear_market_data_cache()

    def test_mixed_iso_timezones_and_precise_subminute_bounds(self):
        path = self.root/'times.csv'
        pd.DataFrame({'Open time':['2025-01-01T03:30:00+03:30','2025-01-01 00:00:30.000000Z',
                                  '2025-01-01T00:01:00+00:00']}).to_csv(path,index=False)
        source = MarketDataSource(path, '30s')
        self.assertEqual(source.interval(), pd.Timedelta(seconds=30))
        self.assertEqual(source.resolve_index('2025-01-01T03:30:30+03:30'), 1)
        self.assertEqual(source.resolve_index(source.format_bound(1)), 1)
        self.assertEqual(source.format_bound(1), '2025-01-01 00:00:30')
        with self.assertRaises(ValueError):
            MarketDataSource(path, 'NaT')

    def test_auto_and_explicit_use_same_profiles_and_daily_gate(self):
        for minutes in (1,15):
            path = self.write_frame(minutes)
            profiles = []
            for spelling in ('auto', f'{minutes}m'):
                args = SimpleNamespace(strategy='pulse', data_file=str(path), timeframe=spelling,
                                       auto=True,resume=False,_detected_timeframe=f'{minutes}m',
                                       auto_min_trades_per_day=0)
                with patch.dict('os.environ', {'BTE_DATA_FILE':str(path),'BTE_TIMEFRAME':spelling}):
                    profiles.append(optimize._profiles_from_args(SimpleNamespace(strategy='pulse',data_file=str(path),timeframe=spelling)))
                apply_activity_defaults(args, [], 'pulse_strategy:pulse_strategy')
                self.assertEqual(args.auto_min_trades_per_day, 10 if minutes==1 else 0)
                args.auto_min_trades_per_day=2
                apply_activity_defaults(args, ['--auto-min-trades-per-day=2'], 'pulse_strategy:pulse_strategy')
                self.assertEqual(args.auto_min_trades_per_day, 2)
                args.resume=True
                apply_activity_defaults(args, [], 'pulse_strategy:pulse_strategy')
                self.assertEqual(args.auto_min_trades_per_day, 2)
            self.assertEqual(profiles[0], profiles[1])

    def test_normalization_and_daily_trade_gate_represent_same_elapsed_day(self):
        for minutes in (1,5,15,60):
            with patch.object(optimize, '_ACTIVE_CANDLES_PER_YEAR', 365.25*1440/minutes):
                self.assertEqual(optimize.daily_trade_requirement(
                    {'optimizer_features':{'minimum_trades_per_day':3}}, 1440//minutes), 3)
                self.assertAlmostEqual(optimize._time_normalized_score(2,1440//minutes), 730.5)

    def test_backtest_command_writes_reports_and_retains_source(self):
        for strategy, minutes in (('pulse',1),('ma',15)):
            source=self.root/f'{strategy}_source';source.mkdir()
            params=source/'best_params.json';params.write_text('{}')
            path=self.write_frame(minutes,rows=600)
            (source/'campaign_config.json').write_text(json.dumps(dict(
                strategy=strategy,data_file=str(path),timeframe='auto',start=300,end=600)))
            output=self.root/f'{strategy}_backtest'
            before={p.name:p.read_bytes() for p in source.iterdir()}
            with contextlib.redirect_stdout(io.StringIO()):
                result=optimize.main(['backtest',str(source),'--output-dir',str(output),'--no-chart'])
            for name in ('result.json','params.json','run.log','run_summary.csv',
                         'trades/data_orders.csv','trades/data_orders.xlsx','monthly/monthly_data_orders.csv'):
                self.assertTrue((output/name).is_file(),name)
            report=json.loads((output/'result.json').read_text())
            self.assertEqual(report['timeframe'],f'{minutes}m')
            self.assertFalse(json.loads((output/'params.json').read_text()).get('optimize', False))
            self.assertEqual(before,{p.name:p.read_bytes() for p in source.iterdir()})
            if strategy=='pulse':
                self.assertTrue((output/'daily_report.csv').is_file())
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                optimize.main(['backtest',str(source),'--output-dir',str(source)])

    def test_backtest_dry_run_does_not_write_and_wrong_timeframe_fails(self):
        path=self.write_frame(5)
        params=self.root/'params.json';params.write_text('{}')
        output=self.root/'preview'
        common=['backtest',str(params),'--strategy','pulse','--data-file',str(path),'--output-dir',str(output)]
        with contextlib.redirect_stdout(io.StringIO()):
            optimize.main(common+['--dry-run'])
        self.assertFalse(output.exists())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            optimize.main(common+['--timeframe','1m'])
        self.assertFalse(output.exists())

    def test_optimizer_reports_and_direct_replay_across_timeframes(self):
        source = self.root/'wave.csv'
        _write_minute_candles(source, 1000)
        frame = pd.read_csv(source)
        params = self.root/'base.json'; params.write_text('{}')
        for strategy in ('pulse','ma'):
            for minutes in (1,5,15,60):
                with self.subTest(strategy=strategy, minutes=minutes):
                    path = self.write_frame(minutes, frame=frame)
                    interrupted = pd.read_csv(path)
                    interrupted.loc[350, 'Close time'] = str(
                        pd.Timestamp(interrupted.loc[350, 'Open time']) + pd.Timedelta(seconds=1.646))
                    interrupted.to_csv(path, index=False)
                    clear_market_data_cache(); TradeEngine.load_market_data.cache_clear()
                    key = 'breakout_lookback_bars' if strategy=='pulse' else 'long_ema_16_period'
                    grid=self.root/f'{strategy}_grid.json'; grid.write_text(json.dumps({key:[14,20]}))
                    output=self.root/f'{strategy}_{minutes}'
                    args=['--strategy',strategy,'--mode','grid','--param-grid',str(grid),'--params-file',str(params),
                          '--data-file',str(path),'--timeframe','auto','--date-policy','fixed',
                          '--start','300','--end','900','--excel-top','2','-w',
                          '2' if minutes in (5,60) else '1','--output-dir',str(output)]
                    with contextlib.redirect_stdout(io.StringIO()):
                        optimize.main(args)
                    summary=json.loads((output/'optimization_summary.json').read_text())
                    qualified = (output/'best_params.json').is_file()
                    if qualified:
                        best=json.loads((output/'best_params.json').read_text())
                    else:
                        self.assertEqual(summary['status'], 'no_qualified_candidate')
                        self.assertIsNone(summary['recommended_params_file'])
                        best=json.loads((output/'top_results.json').read_text())[0]['params']
                    result=resolve_strategy(strategy).function({**best,'optimize':True},300,900,
                                                               data_file=path,timeframe='auto')
                    from strategy_output import dumps
                    recorded = pd.read_csv(output/'optimization_results.csv')
                    payloads = [json.loads(value) for value in recorded['result_json']]
                    matching = next(value for value in payloads
                                    if value['total_profit_percent'] == result['total_profit_percent'])
                    self.assertEqual(set(matching), set(result))
                    self.assertEqual(matching['monthly_returns'], json.loads(dumps(result['monthly_returns'])))
                    # A shared Pulse dimension expands into independent long
                    # and short axes. Every actual evaluation must be exported.
                    self.assertEqual(len(pd.read_csv(output/'all_evaluations.csv')),len(recorded))
                    if strategy == 'pulse':
                        self.assertIn('diagnostics', matching)
                        self.assertIn('daily_results', matching)
                    metrics = summary['best_metrics'] if qualified else matching
                    for metric in ('total_profit_percent','closed_trades','maximum_drawdown'):
                        self.assertAlmostEqual(metrics[metric],result[metric])
                    self.assertEqual(metrics['timeframe'], '1h' if minutes==60 else f'{minutes}m')
                    self.assertTrue((output/'optimization_results.xlsx').is_file())
                    self.assertTrue((output/'research_manifest.json').is_file())
