"""Signals, causal indicators, real fills, chart evidence and public optimization."""
import contextlib
import importlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd

from backtest_execution import BacktestExecution
from backtest_runner import BacktestRunner, ExecutionPolicy
from market_data import clear_market_data_cache
from research_features import segment_features, _CACHE
from research_logic import ResearchStrategy
from research_strategy_config import TrendPullbackConfig, BBReversionConfig, SqueezeBreakoutConfig
from strategy_adapter import resolve_strategy
from trade_engine import TradeEngine

NAMES = ('trend_pullback', 'bb_reversion', 'squeeze_breakout')


def candles(count=700):
    i = np.arange(count)
    close = 100 + .012 * i + 3 * np.sin(i / 8) + .5 * np.sin(i / 2)
    opens = np.r_[close[0], close[:-1]]
    times = pd.date_range('2025-01-01', periods=count, freq='15min')
    return pd.DataFrame({'Open time': times, 'Close time': times + pd.Timedelta(minutes=15) - pd.Timedelta(milliseconds=1),
        'Open': opens, 'High': np.maximum(opens, close) + .15, 'Low': np.minimum(opens, close) - .15,
        'Close': close, 'Volume': 100 + 20 * np.sin(i / 5)})


def squeeze_candles(side='long'):
    frame = candles(150)
    close = np.r_[np.full(60, 100.), 106., 108., np.full(88, 110.)]
    opens = np.r_[close[0], close[:-1]]
    frame['Open'], frame['Close'] = opens, close
    frame['High'], frame['Low'] = np.maximum(opens, close) + .2, np.minimum(opens, close) - .2
    frame['Volume'] = 100.
    if side == 'short':
        high, low = frame.High.copy(), frame.Low.copy()
        frame['Open'], frame['Close'] = 200 - frame.Open, 200 - frame.Close
        frame['High'], frame['Low'] = 200 - low, 200 - high
    return frame


class ResearchTests(unittest.TestCase):
    def tearDown(self):
        clear_market_data_cache()
        TradeEngine.load_market_data.cache_clear()
        _CACHE.clear()

    def test_indicators_have_no_future_dependency_and_flat_rsi_adx_are_defined(self):
        frame = candles()
        for cfg in (TrendPullbackConfig(), BBReversionConfig(), SqueezeBreakoutConfig()):
            full = segment_features(frame.High, frame.Low, frame.Close, frame.Volume, cfg)
            prefix = segment_features(frame.High[:350], frame.Low[:350], frame.Close[:350], frame.Volume[:350], cfg)
            for key in full:
                np.testing.assert_allclose(full[key][:350], prefix[key], equal_nan=True, err_msg=key)
        flat = segment_features(np.ones(80) * 101, np.ones(80) * 99,
                                np.ones(80) * 100, np.ones(80), BBReversionConfig())
        self.assertEqual(flat['rsi'][-1], 50)
        self.assertEqual(flat['adx'][-1], 0)
        # Population standard deviation, matching the Bollinger definition.
        expected = frame.Close[:20].std(ddof=0) * 2
        self.assertAlmostEqual(flat['bb_upper'][-1], 100)
        values = segment_features(frame.High, frame.Low, frame.Close, frame.Volume, BBReversionConfig())
        self.assertAlmostEqual(values['bb_upper'][19] - values['bb_middle'][19], expected)

    def test_public_profiles_configs_and_adapter(self):
        for name in NAMES:
            adapter = resolve_strategy(name)
            self.assertEqual(adapter.timeframe, '15m')
            for profile, grid in adapter.discovered_profiles().items():
                adapter.validate_profile(grid, profile_name=profile)
            for bad in ({'atr_period': True}, {'balance': float('nan')}, {'fee_rate': -1},
                        {'risk_per_trade': 2}, {'stop_atr_mult': 0}, {'enable_long': 1},
                        {'trade_amount_percent': 0}, {'trade_amount_percent': -.1},
                        {'trade_amount_percent': 1.01}, {'trade_amount_percent': True},
                        {'trade_amount_percent': float('nan')}, {'trade_amount_percent': float('inf')},
                        {'unknown': 1}):
                with self.assertRaises((TypeError, ValueError)):
                    adapter.build_config(bad)
            self.assertTrue(adapter.validate_candidate({}))
            self.assertGreater(adapter.warmup_candles(), 0)
        with self.assertRaises(ValueError):
            resolve_strategy('trend_pullback').build_config({'fast_ema_period': 100, 'slow_ema_period': 50})

    def test_profiles_search_all_signal_exit_sizing_and_direction_decisions(self):
        for name in NAMES:
            with self.subTest(strategy=name):
                adapter = resolve_strategy(name)
                profiles = adapter.discovered_profiles()
                domains = adapter.parameter_domains
                decisions = {key: values for key, values in domains.items()
                             if key.startswith(('long_', 'short_', 'enable_'))}
                self.assertEqual(profiles['full'], decisions)
                self.assertEqual(set(profiles['focused']), set(decisions))
                defaults = adapter.candidate_defaults(profiles['full'], {})
                for key, values in decisions.items():
                    self.assertIn(defaults[key], values, key)
                    self.assertGreaterEqual(len(values), 2 if key.startswith('enable_') else 8, key)
                    self.assertEqual(len(values), len(set(values)), key)
                    self.assertGreaterEqual(len(profiles['focused'][key]), 2, key)
                    # Each endpoint is a valid config when other fields keep defaults.
                    for value in (values[0], values[-1]):
                        adapter.build_config({key: value})
                for key in ('enable_long', 'enable_short'):
                    self.assertEqual(profiles['focused'][key], [False, True])
                for switches in ({'enable_long': True, 'enable_short': False},
                                 {'enable_long': False, 'enable_short': True}):
                    self.assertTrue(adapter.validate_candidate(switches))

    def test_squeeze_long_short_next_open_no_same_signal_bar_fill(self):
        plugin = importlib.import_module('squeeze_breakout_strategy')
        for side in ('long', 'short'):
            with self.subTest(side=side), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'candles.csv'
                frame = squeeze_candles(side); frame.to_csv(path, index=False)
                result = plugin.run({'optimize': True, 'min_volume_ratio': 0.}, 0, len(frame),
                                    data_file=path, trace=True)
                entry = next(e for e in result['events'] if e['kind'] == 'open')
                self.assertEqual(entry['side'], side)
                self.assertEqual(entry['signal']['bar'], 60)
                self.assertEqual(entry['bar'], 61)
                self.assertEqual(entry['execution_time'], '2025-01-01 15:15:00.000000')
                self.assertAlmostEqual(entry['price'], frame.Open.iloc[61] * (1 + .0001 if side == 'long' else 1 - .0001))
                self.assertGreater(result['closed_trades'], 0)

    def test_actual_chart_contains_every_candle_indicator_event_and_costs_and_replays(self):
        tunes = {'trend_pullback': dict(fast_ema_period=10, slow_ema_period=50, pullback_tolerance_atr=.5),
                 'bb_reversion': dict(bb_std_mult=1.5, rsi_extreme=40., max_adx=30.),
                 'squeeze_breakout': dict(min_volume_ratio=0.)}
        for name in NAMES:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                frame = squeeze_candles() if name == 'squeeze_breakout' else candles()
                if name != 'squeeze_breakout':
                    i = np.arange(len(frame))
                    close = (100 + .1 * i + np.random.default_rng(17).normal(0, .7, len(i)).cumsum()
                             if name == 'trend_pullback' else
                             100 + np.random.default_rng(17).normal(0, 1, len(i)).cumsum())
                    opens = np.r_[close[0], close[:-1]]
                    frame['Open'], frame['Close'] = opens, close
                    frame['High'], frame['Low'] = np.maximum(opens, close) + .15, np.minimum(opens, close) - .15
                path = root / 'candles.csv'; frame.to_csv(path, index=False)
                plugin = importlib.import_module(name + '_strategy')
                actual = plugin.run(tunes[name], 0, len(frame), data_file=path,
                    output_dir=root / 'run', write_excel=False, plot_max_candles=100)
                evidence = json.loads(Path(actual['chart_data_file']).read_text(encoding='utf-8'))
                self.assertEqual(len(evidence['times']), len(frame))
                self.assertEqual(len(evidence['equity']), len(frame))
                self.assertTrue(evidence['events'], 'fixture must exercise actual fills')
                self.assertEqual(evidence['parameters']['risk_per_trade'], .005)
                self.assertIn('active_stop', evidence['overlays'])
                self.assertIn('profit_target', evidence['overlays'])
                self.assertGreater(Path(actual['chart_file']).stat().st_size, 10000)
                text = Path(actual['chart_html_file']).read_text(encoding='utf-8')
                for label in ('Execution events', 'Parameters', 'Full metrics', 'Volume', 'ATR', 'chart-data'):
                    self.assertTrue(label in text, f'Missing chart section: {label}')
                for event in evidence['events']:
                    self.assertIn('EXECUTION DETAILS', event['tooltip'])
                    self.assertIn('Trade ID', event['tooltip'])
                    self.assertIsInstance(event['free_balance'], (int, float))
                    if event['kind'] == 'open':
                        for line in event['tooltip'].splitlines():
                            if line.startswith(('Capital used', 'Balance before', 'Free balance')):
                                self.assertNotIn('N/A', line)
                    if event['kind'] == 'close':
                        self.assertIn('total_fee', event['result'])
                        self.assertIn('profit', event['result'])
                expected = plugin.run({**tunes[name], 'optimize': True}, 0, len(frame), data_file=path)
                for key in ('closed_trades', 'total_profit_percent', 'maximum_drawdown', 'final_balance'):
                    self.assertEqual(actual[key], expected[key])

    def test_recursive_warmup_replay_is_independent_of_optimizer_hint(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'; candles().to_csv(path, index=False)
            for name in NAMES:
                plugin = importlib.import_module(name + '_strategy')
                a = plugin.run({'optimize': True}, 300, 650, data_file=path, trace=True)
                b = plugin.run({'optimize': True}, 300, 650, data_file=path, trace=True, indicator_warmup_candles=5000)
                self.assertEqual(a, b)

    def test_15m_is_required_and_optimizer_workers_do_not_write_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frame = candles(200); path = root / 'candles.csv'; frame.to_csv(path, index=False)
            for name in NAMES:
                plugin = importlib.import_module(name + '_strategy')
                out = root / name
                with self.assertRaises(ValueError):
                    plugin.run({'optimize': True}, 0, 200, data_file=path, timeframe='1m')
                plugin.run({'optimize': True}, 0, 200, data_file=path, output_dir=out)
                self.assertFalse(out.exists())

    def test_generic_optimize_and_exported_parameters_replay_for_all_plugins(self):
        import optimize
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory); data = root / 'candles.csv'; candles(350).to_csv(data, index=False)
            for name in NAMES:
                out = root / name
                optimize.main(['--strategy', name, '--mode', 'smart', '--tests', '4', '--profile', 'focused',
                    '--data-file', str(data), '--timeframe', '15m', '--date-policy', 'fixed',
                    '--start', '0', '--end', '350', '--workers', '2', '--excel-top', '0', '--output-dir', str(out)])
                adapter = resolve_strategy(name)
                params = adapter.load_tune(out / 'best_params.json')
                self.assertTrue(adapter.validate_candidate(params))
                for side in ('long', 'short'):
                    self.assertIsNotNone(params[side + '_leverage'])
                    self.assertIsNotNone(params[side + '_trade_amount_percent'])
                with patch.object(adapter.module, 'DATA_FILE', data):
                    result = adapter.evaluate(tune=params, start=0, end=350)
                self.assertIn('score', result)
                self.assertEqual(result['timeframe'], '15m')

    def test_auto_campaign_export_and_resume_for_all_plugins(self):
        import optimize
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory); data = root / 'candles.csv'; candles(1100).to_csv(data, index=False)
            for name in NAMES:
                out = root / name
                optimize.main(['--strategy', name, '--auto', '--profile', 'focused',
                    '--data-file', str(data), '--timeframe', '15m', '--date-policy', 'fixed',
                    '--auto-stress-start', '0', '--auto-validation-start', '250',
                    '--auto-discovery-start', '500', '--auto-end', '1000',
                    '--auto-tests', '3', '--auto-validation-top', '2', '--auto-stress-top', '2',
                    '--auto-final-top', '1', '--auto-cycles', '1', '--auto-walk-forward-folds', '0',
                    '--workers', '1', '--excel-top', '0', '--log-every', '0', '--output-dir', str(out)])
                adapter = resolve_strategy(name)
                params = adapter.load_tune(out / 'best_params.json')
                self.assertTrue(adapter.validate_candidate(params))
                state = json.loads((out / 'auto_state.json').read_text(encoding='utf-8'))
                self.assertEqual(state['cycles_completed'], 1)
                with patch.object(adapter.module, 'prepare_backtest', wraps=adapter.module.prepare_backtest) as prepared:
                    optimize.main(['resume', str(out), '--cycles', '1', '-w', '1'])
                    self.assertEqual(prepared.call_count, 0)
                    optimize.main(['resume', str(out), '--cycles', '2', '-w', '1'])
                    self.assertGreater(prepared.call_count, 0)

    def test_signal_rules_and_direction_switches_for_trend_and_reversion(self):
        from strategy_contract import StrategyContext
        engine = BacktestExecution(optimize=True, verbose=False); engine.start_account(1000)
        for name in ('trend_pullback', 'bb_reversion'):
            plugin = importlib.import_module(name + '_strategy')
            for side in ('long', 'short'):
                cfg = plugin.build_strategy_config()
                strategy = plugin.create_strategy(cfg)
                if name == 'trend_pullback':
                    close = np.array([100., 99.9, 102.])
                    f = dict(atr=np.ones(3), fast_ema=np.array([100., 100., 100.5]),
                             slow_ema=np.array([98., 98.2, 98.4]), rsi=np.array([55., 50., 60.]))
                    market = dict(close_prices=close, low_prices=close - .1, high_prices=close + .1)
                    if side == 'short':
                        market = dict(close_prices=200 - close, low_prices=200 - close - .1, high_prices=200 - close + .1)
                        f.update(fast_ema=200-f['fast_ema'], slow_ema=200-f['slow_ema'], rsi=100-f['rsi'])
                else:
                    close = np.array([100., 97., 99.])
                    f = dict(atr=np.ones(3), bb_lower=np.full(3, 98.), bb_upper=np.full(3, 102.),
                             bb_middle=np.full(3, 100.), rsi=np.array([40., 30., 45.]), adx=np.full(3, 20.))
                    market = dict(close_prices=close)
                    if side == 'short':
                        market = dict(close_prices=200-close)
                        f['rsi'] = 100-f['rsi']
                market.update(open_prices=market['close_prices'], close_times=['t0', 't1', 't2'])
                features = dict(indicators=f, market=market, chart_state={}, record=False, trace=True)
                strategy.on_start(features)
                self.assertEqual(strategy.signal(2)[0], side)
                self.assertIsNone(strategy.signal(0))
                disabled = plugin.create_strategy(plugin.build_strategy_config({'enable_' + side: False}))
                disabled.on_start(features)
                list(disabled.on_candle(StrategyContext(2, 't2', engine.account_snapshot, ())))
                self.assertIsNone(disabled.pending)


class LifecycleTests(unittest.TestCase):
    def run_bars(self, *, double_touch=False, gap=False, trailing=False, config=None, side='long'):
        frame = squeeze_candles().iloc[:70].copy()
        frame[['Open', 'Close']] = 100.
        frame['High'], frame['Low'] = 100.2, 99.8
        if double_touch:
            frame.loc[31, ['High', 'Low']] = [106., 97.]
        if gap:
            frame.loc[32:, ['Open time', 'Close time']] += pd.Timedelta(minutes=15)
        if trailing:
            frame.loc[32:, ['Open', 'Close', 'High', 'Low']] = [103., 104., 104.2, 102.8]
        class Forced(ResearchStrategy):
            def signal(self, i):
                return (side, 'fixture', {}) if i == 30 else None
        market = {key + '_prices': frame[label].to_numpy() for key, label in (
            ('open', 'Open'), ('high', 'High'), ('low', 'Low'), ('close', 'Close'), ('volume', 'Volume'))}
        market.update(open_times=frame['Open time'].astype(str).tolist(), close_times=frame['Close time'].astype(str).tolist(),
                      open_time_ns=pd.to_datetime(frame['Open time']).dt.as_unit('ns').array.asi8)
        cfg = config or TrendPullbackConfig(optimize=True, take_profit_r=0. if trailing else 2., trailing_atr_mult=1. if trailing else 0., max_hold_bars=4)
        engine = BacktestExecution(first_balance=1000, optimize=True, verbose=False, fee_rate=0,
                                   slippage_rate=0, funding_rate_per_8h=0)
        engine.start_account(1000)
        runner = BacktestRunner(engine, market, policy=ExecutionPolicy(phased_execution=True,
            exit_on_data_gap=True, interval_ns=pd.Timedelta(minutes=15).value), trace=True)
        strategy = Forced(cfg)
        result = runner.run(strategy, features=dict(indicators={'atr': np.ones(70)}, market=market,
            chart_state=engine.create_chart_state(optimize=False), record=True, trace=True))
        return result, runner, strategy

    def test_margin_allocation_and_leverage_change_actual_fills_for_all_plugins_and_sides(self):
        for name in NAMES:
            adapter = resolve_strategy(name)
            for side in ('long', 'short'):
                for amount, leverage in ((.01, 1.), (.01, 3.), (.1, 3.)):
                    with self.subTest(strategy=name, side=side, amount=amount, leverage=leverage):
                        cfg = adapter.build_config(dict(optimize=True, risk_per_trade=.02,
                            max_gross_exposure=5., trade_amount_percent=amount, leverage=leverage,
                            trailing_atr_mult=0., max_hold_bars=4))
                        result, _, _ = self.run_bars(config=cfg, side=side)
                        entry = next(e for e in result['events'] if e['kind'] == 'open')
                        position = entry['position']
                        self.assertEqual(entry['side'], side)
                        self.assertEqual(position['leverage'], leverage)
                        self.assertAlmostEqual(position['margin'], 1000 * amount)
                        self.assertAlmostEqual(position['position_size'], 1000 * amount * leverage / 100)
                        self.assertAlmostEqual(entry['result']['sizing']['account_equity'], 1000)
                disabled = adapter.build_config({'optimize': True, 'enable_' + side: False})
                result, _, _ = self.run_bars(config=disabled, side=side)
                self.assertFalse(any(e['kind'] == 'open' for e in result['events']))

    def test_stop_wins_collision_and_records_actual_intrabar_fill(self):
        result, _, strategy = self.run_bars(double_touch=True)
        events = result['events']
        self.assertEqual([e['kind'] for e in events], ['open', 'close'])
        self.assertEqual(events[-1]['reason'], 'stop_exit')
        self.assertEqual(events[-1]['price'], 98.)
        self.assertEqual(events[-1]['bar'], 31)
        self.assertEqual(len(strategy.chart['long_close_points']), 1)

    def test_time_exit_is_queued_at_close_and_fills_next_open(self):
        result, _, _ = self.run_bars()
        exit = result['events'][-1]
        self.assertEqual(exit['reason'], 'time_exit')
        self.assertEqual(exit['signal']['bar'], 34)
        self.assertEqual(exit['bar'], 35)

    def test_data_gap_closes_position_and_cancels_pending(self):
        result, _, _ = self.run_bars(gap=True)
        self.assertEqual(result['events'][-1]['reason'], 'data_gap_exit')
        self.assertEqual(result['events'][-1]['bar'], 32)

    def test_trailing_update_is_effective_on_the_following_bar(self):
        result, runner, strategy = self.run_bars(trailing=True)
        updates = [(i, d) for i, _, d in runner.trace if d.action == 'update_stop']
        self.assertTrue(updates)
        self.assertEqual(updates[0][0], 32)
        self.assertEqual(strategy.stop_line[32], 98.)
        self.assertEqual(strategy.stop_line[33], 103.)
        self.assertEqual(result['events'][-1]['reason'], 'trailing_stop_exit')


if __name__ == '__main__':
    unittest.main()
