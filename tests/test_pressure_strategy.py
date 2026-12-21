"""Pressure entry rules and chart evidence through the public backtest path."""
import csv
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from market_data import TAKER_BUY_BASE_VOLUME
from strategies.pressure import strategy
from strategies.pressure.config import PressureConfig, build_strategy_config
from strategies.pressure.features import (
    nearest_confirmed_level, prepare_pressure, pressure_segment, prior_directional_efficiency, relative_volume,
    prior_breakout_failures,
)
from strategy_adapter import resolve_strategy


BREAKOUT = 690
REFERENCE_TUNE = asdict(PressureConfig())


def fixture(side='long', volume=100., buy=60., open_beyond_stop=False):
    count = BREAKOUT + 4
    opened = pd.date_range('2025-01-01', periods=count, freq='15min')
    frame = pd.DataFrame({'Open time': opened,
        'Close time': opened + pd.Timedelta(minutes=15, milliseconds=-1),
        'Open': 100., 'High': 100.5, 'Low': 99.5, 'Close': 100.,
        'Volume': 100., TAKER_BUY_BASE_VOLUME: 50., 'Taker buy quote asset volume': 50_000.})
    frame.loc[BREAKOUT, ['High', 'Close', 'Volume', TAKER_BUY_BASE_VOLUME]] = [104., 102., volume, buy]
    # The next candle touches both protections after opening between the levels.
    frame.loc[BREAKOUT + 1, ['Open', 'High', 'Low']] = [99.5 if open_beyond_stop else 102., 110., 98.]
    if side == 'short':
        high, low = frame.High.copy(), frame.Low.copy()
        frame['High'], frame['Low'] = 200. - low, 200. - high
        frame['Open'], frame['Close'] = 200. - frame.Open, 200. - frame.Close
    return frame


class PressureTests(unittest.TestCase):
    def test_regime_uses_only_mature_breakouts_and_prior_prices(self):
        level = np.full(32, 100.)
        prices = np.full(32, 99.)
        prices[8:12] = 101.
        for side in (1, -1):
            values = 100. + side * (prices - 100.)
            rate = prior_breakout_failures(values, level, side, 12)
            self.assertTrue(np.isnan(rate[15]))
            self.assertEqual(rate[16], 1.)
            values[16:] = 110.
            np.testing.assert_equal(prior_breakout_failures(values, level, side, 12)[:17], rate[:17])
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            frame.to_csv(path, index=False)
            tune = dict(REFERENCE_TUNE, optimize=True, long_regime_bars=96, long_regime_min_efficiency=.05)
            result = strategy.run(tune, BREAKOUT, BREAKOUT+1, data_file=path, trace=True)
            signal, = result['signal_reviews']
            self.assertEqual(signal['regime_efficiency'], 0.)
            self.assertEqual(signal['filter_reason'], 'regime_direction_filter')
        for setting in (dict(regime_bars=2), dict(short_regime_min_efficiency=float('nan')),
                        dict(long_regime_max_failure_rate=1.1)):
            with self.assertRaises(ValueError):
                build_strategy_config(setting)

    def test_price_cache_is_content_sensitive_and_matches_uncached(self):
        frame = fixture()
        inputs = [frame[k].to_numpy().copy() for k in ('High','Low','Close','Volume',TAKER_BUY_BASE_VOLUME)]
        for delta in (0., 0., 1.):
            inputs[0][BREAKOUT-1] += delta
            for enabled in (False, True):
                cfg = dict(REFERENCE_TUNE, long_regime_bars=96 if enabled else 0)
                expected = pressure_segment(*inputs, build_strategy_config(cfg))
                observed = pressure_segment(*inputs, build_strategy_config(dict(cfg, optimize=True)))
                for key in expected:
                    np.testing.assert_equal(expected[key], observed[key], err_msg=key)

    def test_html_only_matches_optimizer_without_second_volume_run(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            fixture().to_csv(path, index=False)
            out = Path(temp) / 'report'
            tune = dict(execution_model='legacy')
            report = strategy.run(tune, 0, BREAKOUT+4, output_dir=out, data_file=path, html_only=True)
            fast = strategy.run(dict(tune, optimize=True), 0, BREAKOUT+4, data_file=path)
            self.assertTrue((out / 'chart.html').is_file())
            self.assertFalse((out / 'without_volume').exists())
            self.assertFalse((out / 'chart.png').exists())
            self.assertFalse((out / 'chart.data.json').exists())
            for key in ('closed_trades', 'total_profit', 'monthly_returns', 'maximum_drawdown'):
                self.assertEqual(report[key], fast[key])

    def test_box_and_cost_floors_are_directional_and_pre_breakout(self):
        for side in ('long', 'short'):
            frame = fixture(side)
            frame.loc[BREAKOUT, 'High' if side == 'long' else 'Low'] = 102.5 if side == 'long' else 97.5
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / 'candles.csv'
                frame.to_csv(path, index=False)
                for key, floor, reason in [('min_box_width_atr', 1.25, 'box_too_narrow'),
                                           ('min_atr_to_cost', 10., 'atr_below_cost_floor')]:
                    tune = {**REFERENCE_TUNE, 'optimize': True, f'{side}_{key}': floor}
                    result = strategy.run(tune, BREAKOUT, BREAKOUT+1, data_file=path, trace=True)
                    signal, = result['signal_reviews']
                    self.assertEqual(signal['filter_reason'], reason)
                    self.assertEqual(signal['compression_points'], 0)
                    self.assertAlmostEqual(signal['prior_normalized_atr'], .01)
                    self.assertEqual(result['closed_trades'], 0)
                    if key == 'min_atr_to_cost':
                        result = strategy.run(dict(tune, fee_rate=0., slippage_rate=0.),
                                              BREAKOUT, BREAKOUT+1, data_file=path, trace=True)
                        self.assertEqual(result['signal_reviews'][0]['compression_points'], 1)

    def test_peak_stop_respects_close_costs_and_next_bar_on_both_sides(self):
        prices = ['Open', 'High', 'Low', 'Close']
        for side in ('long', 'short'):
            for arm_close in (102.3, 101.):
                frame = fixture()
                frame.loc[BREAKOUT, 'High'] = 102.5
                frame.loc[BREAKOUT+1:BREAKOUT+3, prices] = [
                    [102., 102.2, 100.4, 100.8], [100.9, 103.5, 100.2, arm_close],
                    [arm_close, 102.45, 100.6, 101.3]]
                if side == 'short':
                    frame[prices] = 200. - frame[['Open','Low','High','Close']].to_numpy()
                    frame.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                with tempfile.TemporaryDirectory() as temp:
                    path = Path(temp) / 'candles.csv'
                    frame.to_csv(path, index=False)
                    tune = dict(REFERENCE_TUNE, optimize=True, peak_stop_arm_r=1., peak_stop_fraction=.5,
                                trail_activation_r=4., target_floor_fraction=1.,
                                long_take_profit_r=5., short_take_profit_r=5.)
                    result = strategy.run(tune, BREAKOUT, len(frame), data_file=path, trace=True)
                    if arm_close == 101.:
                        self.assertEqual(result['closed_trades'], 0)
                        continue
                    entry, exit_ = result['events']
                    self.assertEqual(exit_['reason'], 'peak_stop_exit')
                    self.assertEqual(exit_['bar'], entry['bar'] + 1)
                    direction = 1 if side == 'long' else -1
                    price = frame.loc[BREAKOUT+2, 'Close'] * (1 - direction * tune['slippage_rate'])
                    net = direction * (price - entry['price']) - tune['fee_rate'] * (price + entry['price'])
                    self.assertAlmostEqual(exit_['result']['profit'], net * .5 * entry['position']['position_size'])

    def test_stability_parameter_limits(self):
        for key, value in [('peak_stop_fraction', 1.), ('short_peak_stop_fraction', 0.),
                           ('min_box_width_atr', 6.), ('long_min_atr_to_cost', -1.),
                           ('peak_stop_arm_r', np.nan), ('side_drawdown_trigger_pct', -1.),
                           ('side_drawdown_size_factor', 0.)]:
            with self.assertRaises(ValueError):
                build_strategy_config({key: value})

    def test_drawdown_size_uses_settled_same_side_only(self):
        frame = pd.concat([fixture(), fixture('short', buy=40.), fixture()], ignore_index=True)
        frame['Open time'] = pd.date_range('2025-01-01', periods=len(frame), freq='15min')
        frame['Close time'] = frame['Open time'] + pd.Timedelta(minutes=15, milliseconds=-1)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            frame.to_csv(path, index=False)
            for equity in (False, True):
                tune = dict(optimize=True, execution_model='legacy', size_from_equity=equity,
                            side_drawdown_trigger_pct=.5, side_drawdown_size_factor=.25)
                result = strategy.run(tune, 0, len(frame), data_file=path, trace=True)
                opened = [e for e in result['events'] if e['kind'] == 'open']
                self.assertEqual([e['side'] for e in opened], ['long','short','long'])
                self.assertEqual([e.get('side_size_factor', 1.) for e in opened], [1., 1., .25])
                for event, factor in zip(opened, (1., 1., .25)):
                    base = event['result']['sizing']['account_equity'] if equity else 1000.
                    self.assertAlmostEqual(event['position']['margin'], base * .1 * factor)

    def test_context_and_taker_rules_only_use_completed_candles(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 101., 100.4, 100.45], [100.55, 100.8, 100.5, 100.7],
        ]
        frame.loc[BREAKOUT + 2, TAKER_BUY_BASE_VOLUME] = 20.
        tune = {**REFERENCE_TUNE, 'optimize': True, 'long_retest_bars': 1}
        with tempfile.TemporaryDirectory() as temp:
            data_file = Path(temp) / 'candles.csv'
            frame.to_csv(data_file, index=False)
            for overrides, reason in (
                ({'long_entry_context_bars': 12, 'long_entry_context_min_atr': .5}, 'entry_context_filter'),
                ({'long_retest_min_taker_share': .55}, 'retest_taker_flow_rejected'),
            ):
                with self.subTest(reason=reason):
                    result = strategy.run({**tune, **overrides}, BREAKOUT, len(frame), data_file=data_file, trace=True)
                    self.assertEqual(result['diagnostics'].get(reason), 1)
                    self.assertEqual(result['closed_trades'], 0)
            frame.loc[BREAKOUT + 1, TAKER_BUY_BASE_VOLUME] = 60.
            frame.to_csv(data_file, index=False)
            from market_data import clear_market_data_cache
            clear_market_data_cache()
            result = strategy.run({**tune, 'long_retest_min_taker_share': .55, 'long_adverse_flow_exit_bars': 2,
                                   'long_adverse_flow_exit_loss_r': .3}, BREAKOUT, len(frame), data_file=data_file,
                                  trace=True)
            entry, exit_ = result['events']
            self.assertEqual(entry['retest_taker_share'], .6)
            self.assertEqual(exit_['reason'], 'adverse_flow_exit')
            self.assertEqual(exit_['bar'], exit_['checks']['exit_signal_bar'] + 1)
            self.assertEqual(exit_['bar'], entry['bar'] + 1)

    def test_default_adaptive_preset_applies_and_accepts_explicit_overrides(self):
        config = build_strategy_config()
        self.assertTrue(config.enable_long and config.enable_short and config.volume_filter)
        self.assertEqual(config.defaults_version, 6)
        self.assertEqual((config.long_atr_period, config.long_range_bars, config.long_take_profit_r), (14, 12, 6.))
        self.assertEqual((config.short_atr_period, config.short_range_bars, config.short_take_profit_r), (28, 8, 3.))
        self.assertEqual((config.refinements('long').entry_score_threshold,
                          config.refinements('short').exit_score_threshold), (65., 50.))
        self.assertEqual((config.long_entry_weight_retest, config.short_entry_weight_retest), (30., 0.))
        self.assertEqual((config.long_regime_bars, config.short_regime_bars), (480, 0))
        self.assertEqual((config.side_drawdown_trigger_pct, config.side_drawdown_size_factor), (20., .1))
        prior = build_strategy_config({'defaults_version': 5})
        self.assertFalse(prior.size_from_equity)
        self.assertEqual((prior.long_take_profit_r, prior.short_range_bars, prior.short_take_profit_r,
                          prior.short_exit_score_threshold), (7., 24, 2., 75.))
        self.assertEqual((config.refinements('long').min_risk_to_cost,
                          config.refinements('long').exit_invalidation_bars), (2., 3))
        old_combined = build_strategy_config({'defaults_version': 4})
        self.assertEqual((old_combined.long_atr_period, old_combined.long_range_bars,
                          old_combined.long_take_profit_r, old_combined.short_take_profit_r), (8, 6, 5., 7.))
        self.assertEqual(old_combined.refinements('long').entry_score_threshold, 0.)
        previous = build_strategy_config({'defaults_version': 3})
        self.assertFalse(previous.enable_short)
        self.assertEqual(previous.long_take_profit_r, 4.)
        self.assertEqual((previous.refinements('long').min_risk_to_cost,
                          previous.refinements('long').exit_invalidation_bars), (2.5, 2))
        custom = build_strategy_config({'enable_short': False, 'min_breakout_atr': .25})
        self.assertFalse(custom.enable_short)
        self.assertEqual(custom.rules('long').min_breakout_atr, .25)
        self.assertEqual(custom.rules('short').min_breakout_atr, .25)

    def test_sizing_defaults_use_equity_and_keep_saved_notional_overrides(self):
        config = build_strategy_config()
        self.assertTrue(config.size_from_equity)
        self.assertEqual((config.leverage, config.trade_amount_percent, config.order_notional), (5., .50, 2500.))
        previous = build_strategy_config({'defaults_version': 2})
        self.assertEqual((previous.trade_amount_percent, previous.order_notional), (.10, 500.))
        self.assertEqual((previous.refinements('long').min_risk_to_cost,
                          previous.refinements('long').exit_invalidation_bars), (2., 4))
        custom = build_strategy_config({'balance': 2000., 'trade_amount_percent': .2, 'leverage': 3.})
        self.assertEqual(custom.order_notional, 1200.)
        for value in (0., -1., 1.01, np.nan, True):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'trade_amount_percent'):
                build_strategy_config({'trade_amount_percent': value})

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            fixture().to_csv(path, index=False)
            result = strategy.run({'optimize': True, 'execution_model': 'legacy', 'leverage': 1., 'position_notional': 100.},
                                  0, BREAKOUT + 2, data_file=path, trace=True)
            entry = result['events'][0]
            self.assertEqual(entry['position']['leverage'], 1.)
            self.assertAlmostEqual(entry['position']['position_size'] * entry['price'], 100.)
            tune = {'optimize': True, 'execution_model': 'legacy', 'enable_short': False, 'leverage': 1.,
                    'size_from_equity': True, 'trade_amount_percent': .2}
            result = strategy.run(tune, 0, BREAKOUT + 2, data_file=path, trace=True)
            entry = result['events'][0]
            self.assertAlmostEqual(entry['position']['position_size'] * entry['price'], 200.)
            result = strategy.run({**tune, 'position_notional': 100.}, 0, BREAKOUT + 2, data_file=path, trace=True)
            entry = result['events'][0]
            self.assertAlmostEqual(entry['position']['position_size'] * entry['price'], 100.)

    def test_compression_quantile_and_box_exclude_current_values(self):
        rng = np.random.default_rng(42)
        close = 100. + np.cumsum(rng.normal(0, .03, 750))
        widths = rng.uniform(.05, .2, len(close))
        args = (close + widths, close - widths, close, np.full(len(close), 100.), np.full(len(close), 60.))
        cfg = PressureConfig()
        full = pressure_segment(*args, cfg)
        t = 721
        prefix = pressure_segment(*(values[:t+1] for values in args), cfg)
        for key in full:
            np.testing.assert_array_equal(full[key][:t+1], prefix[key], err_msg=key)
        for side in ('long', 'short'):
            normalized = full[f'{side}_atr'] / close
            np.testing.assert_equal(full[f'{side}_compression_threshold'][:687], np.nan)
            self.assertAlmostEqual(full[f'{side}_prior_normalized_atr'][t], normalized[t-1])
            self.assertAlmostEqual(full[f'{side}_compression_threshold'][t], np.quantile(normalized[t-673:t-1], .25))
            self.assertEqual(full[f'{side}_range_upper'][t], max(args[0][t-12:t]))
            self.assertEqual(full[f'{side}_range_lower'][t], min(args[1][t-12:t]))

    def test_compression_requires_a_streak_of_closed_candles_and_resets(self):
        params = {**REFERENCE_TUNE, 'long_atr_period': 1, 'short_atr_period': 1,
                  'long_compression_window': 2, 'short_compression_window': 2,
                  'long_range_bars': 1, 'short_range_bars': 1}
        config = build_strategy_config(params)
        instant = build_strategy_config({**params, 'compression_confirm_bars': 1})
        self.assertEqual(strategy.required_indicator_warmup(config), 6)
        for value in (0, 2.5, True):
            with self.assertRaisesRegex(ValueError, 'compression_confirm_bars'):
                build_strategy_config({'compression_confirm_bars': value})

        widths = np.array([4., 4., 4., 3., 3.8, 2., 1.9, 1.8, 3.]) / 2
        for bar, streak, accepted in ((4, np.nan, False), (7, 2, False), (8, 3, True)):
            with self.subTest(bar=bar):
                close = np.full(len(widths), 100.)
                high, low = close + widths, close - widths
                close[bar] = high[bar] = 110.
                volume = np.full(len(widths), 100.)
                buy = np.full(len(widths), 60.)
                previous = pressure_segment(high, low, close, volume, buy, instant)
                current = pressure_segment(high, low, close, volume, buy, config)
                self.assertTrue(previous['long_entry_candidate'][bar])
                self.assertEqual(current['long_entry_candidate'][bar], accepted)
                np.testing.assert_equal(current['long_compression_streak'][bar], streak)
                if bar == 8:
                    np.testing.assert_equal(current['long_compression_streak'][6:9], [1, 2, 3])

    def test_compression_streak_warms_up_again_after_a_gap(self):
        n = 20
        market = dict(warmup_offset=0, history_open_time_ns=np.r_[np.arange(10), np.arange(11, 21)],
                      history_high_prices=np.full(n, 101.), history_low_prices=np.full(n, 99.),
                      history_close_prices=np.full(n, 100.), history_raw_base_volume=np.full(n, 100.),
                      history_taker_buy_base_volume=np.full(n, 50.))
        config = build_strategy_config({**REFERENCE_TUNE, 'long_atr_period': 1, 'short_atr_period': 1,
                                        'long_compression_window': 2, 'short_compression_window': 2,
                                        'long_range_bars': 1, 'short_range_bars': 1})
        streak = prepare_pressure(market, config, interval_ns=1)['long_compression_streak']
        np.testing.assert_equal(streak, np.tile([np.nan] * 6 + [3, 4, 5, 6], 2))

    def test_saved_params_replay_their_compression_requirement(self):
        adapter = resolve_strategy('pressure')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'params.json'
            for params, bars in (({'compression_window': 672}, 1), ({'compression_confirm_bars': 5}, 5)):
                path.write_text(json.dumps(params), encoding='utf-8')
                loaded = adapter.default_values(adapter.load_tune(path))
                self.assertEqual(loaded['compression_confirm_bars'], bars)
                self.assertEqual(loaded['execution_model'], 'legacy')
            self.assertEqual(adapter.default_values()['execution_model'], 'adaptive')
            path.write_text('{"execution_model":"adaptive","range_bars":9}', encoding='utf-8')
            archived = adapter.build_config(adapter.load_tune(path))
            self.assertTrue(archived.enable_long and archived.enable_short)
            self.assertEqual(archived.defaults_version, 1)
            self.assertEqual((archived.long_atr_period, archived.long_range_bars, archived.short_range_bars), (14, 9, 9))

    def test_adaptive_settings_can_be_selected_independently_for_each_side(self):
        config = build_strategy_config({**REFERENCE_TUNE, 'retest_bars': 4, 'retest_tolerance_atr': .35,
                                        'long_retest_bars': 8, 'short_retest_tolerance_atr': .5,
                                        'long_compression_confirm_bars': 2, 'short_exit_invalidation_atr': 1.25})
        long, short = config.rules('long'), config.rules('short')
        self.assertEqual((long.retest_bars, short.retest_bars), (8, 4))
        self.assertEqual((long.compression_confirm_bars, short.compression_confirm_bars), (2, 3))
        self.assertEqual((long.exit_invalidation_atr, short.exit_invalidation_atr), (.35, 1.25))
        values = fixture()
        features = pressure_segment(values.High.to_numpy(), values.Low.to_numpy(), values.Close.to_numpy(),
                                    values.Volume.to_numpy(), values[TAKER_BUY_BASE_VOLUME].to_numpy(), config)
        self.assertTrue(np.isfinite(features['long_compression_streak'][688]))
        self.assertTrue(np.isnan(features['short_compression_streak'][688]))

    def test_volume_is_inclusive_and_invalid_data_only_blocks_mode_b(self):
        adapter = resolve_strategy('pressure')
        self.assertEqual(adapter.timeframe, '15m')
        for name, grid in adapter.discovered_profiles().items():
            adapter.validate_profile(grid, profile_name=name)
        cases = [
            ('long', 100., 60., 'taker_buy_share_confirmed'),
            ('short', 100., 40., 'taker_buy_share_confirmed'),
            ('long', 100., 59., 'taker_buy_share_below_long_minimum'),
            ('short', 100., 41., 'taker_buy_share_above_short_maximum'),
            ('long', 0., 0., 'zero_volume'),
            ('long', -1., 0., 'invalid_base_volume'),
            ('long', 100., np.nan, 'missing_or_invalid_taker_buy_base_volume'),
            ('long', 100., 101., 'missing_or_invalid_taker_buy_base_volume'),
        ]
        with tempfile.TemporaryDirectory() as temp:
            for index, (side, volume, buy, reason) in enumerate(cases):
                with self.subTest(side=side, volume=volume, buy=buy):
                    path = Path(temp) / f'case_{index}.csv'
                    fixture(side, volume, buy).to_csv(path, index=False)
                    for enabled in (True, False):
                        result = strategy.run({'optimize': True, 'execution_model': 'legacy', 'volume_filter': enabled},
                            0, BREAKOUT + 2, data_file=path, trace=True)
                        signal, = result['signal_reviews']
                        self.assertEqual(signal['filter_reason'], reason if enabled else 'volume_filter_disabled')
                        self.assertEqual(signal['range_high'], 100.5)
                        self.assertEqual(signal['range_low'], 99.5)
                        if enabled and reason != 'taker_buy_share_confirmed':
                            self.assertEqual(result['events'], [])
                            self.assertEqual(signal['execution_reason'], 'volume_filter_rejected')
                            self.assertEqual((signal['score'], signal['required_score']), (2, 3))
                            continue
                        entry, exit_ = result['events']
                        required = 3 if enabled else 2
                        self.assertEqual((signal['score'], signal['required_score']), (required, required))
                        self.assertEqual(entry['decision']['score'], required)
                        self.assertEqual(entry['bar'], BREAKOUT + 1)
                        self.assertEqual(entry['signal_bar'], BREAKOUT)
                        stop = 99.5 if side == 'long' else 100.5
                        direction = 1 if side == 'long' else -1
                        self.assertEqual(entry['stop'], stop)
                        self.assertAlmostEqual(entry['target'], entry['price'] + 2 * direction * abs(entry['price'] - stop))
                        self.assertEqual(entry['position']['leverage'], 5.)
                        self.assertAlmostEqual(entry['position']['margin'], 100.)
                        self.assertAlmostEqual(entry['position']['position_size'] * entry['price'], 500.)
                        self.assertEqual(exit_['reason'], 'stop_exit')
                        self.assertEqual(exit_['decision']['score'], exit_['decision']['threshold'])
                        self.assertTrue(exit_['checks']['stop_and_target_touched_intrabar'])

    def test_scoped_optimizer_and_signal_rules_keep_the_other_side_independent(self):
        adapter = resolve_strategy('pressure')
        grid = adapter.discovered_profiles()['full']
        scoped, base = adapter.scope_search(grid, {'short_take_profit_r': 3.}, trade_side='both', optimize_side='long')
        self.assertTrue(base['enable_long'] and base['enable_short'])
        self.assertEqual(scoped['short_take_profit_r'], [3.])
        self.assertGreater(len(scoped['long_take_profit_r']), 1)
        with tempfile.TemporaryDirectory() as temp:
            for side, other, bars, reward, buy in (
                    ('long', 'short', 8, 3., 60.), ('short', 'long', 20, 1.5, 40.)):
                path = Path(temp) / f'{side}.csv'
                fixture(side, buy=buy).to_csv(path, index=False)
                result = strategy.run({'optimize': True, 'execution_model': 'legacy', f'{side}_range_bars': bars,
                    f'{side}_take_profit_r': reward, f'enable_{other}': False},
                    0, BREAKOUT + 2, data_file=path, trace=True)
                signal, = result['signal_reviews']
                self.assertEqual((signal['side'], signal['range_start']), (side, BREAKOUT - bars))
                entry = result['events'][0]
                self.assertAlmostEqual(abs(entry['target'] - entry['price']) /
                                       abs(entry['price'] - entry['stop']), reward)

    def test_confirmed_signal_records_open_beyond_stop_or_missing_next_bar(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            fixture(open_beyond_stop=True).to_csv(path, index=False)
            for end, reason in ((BREAKOUT + 1, 'no_next_candle'), (BREAKOUT + 2, 'entry_open_beyond_stop')):
                result = strategy.run({'optimize': True, 'execution_model': 'legacy'}, BREAKOUT, end, data_file=path, trace=True)
                signal, = result['signal_reviews']
                self.assertEqual((signal['status'], signal['execution_reason']), ('confirmed', reason))
                self.assertEqual(result['events'], [])
            gap = Path(temp) / 'gap.csv'
            fixture().drop(BREAKOUT + 1).to_csv(gap, index=False)
            result = strategy.run({'optimize': True, 'execution_model': 'legacy'}, BREAKOUT, BREAKOUT + 3, data_file=gap, trace=True)
            signal, = result['signal_reviews']
            self.assertEqual((signal['status'], signal['execution_reason']), ('confirmed', 'missing_next_candle'))
            self.assertEqual(result['events'], [])

    def test_comparison_chart_preserves_full_box_and_trade_journal_timestamps(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            fixture().to_csv(path, index=False)
            output = Path(temp) / 'run'
            result = strategy.run({'execution_model': 'legacy'}, BREAKOUT, BREAKOUT + 3, data_file=path,
                                  output_dir=output, write_excel=False)
            chart_paths = (output / 'without_volume/chart.data.json', output / 'chart.data.json')
            charts = [json.loads(p.read_text(encoding='utf-8')) for p in chart_paths]
            self.assertEqual(charts[0]['times'], charts[1]['times'])
            self.assertEqual(result['comparison']['A'], result['comparison']['B'])
            for mode, chart, chart_path in zip(('A', 'B'), charts, chart_paths):
                signal, = chart['signal_reviews']
                self.assertEqual((signal['range_start'], signal['range_end'], signal['bar']), (0, 11, 12))
                self.assertEqual(chart['candles']['high'][12], 104.)
                self.assertEqual(chart['indicators']['taker_buy_share_pct'][12], 60.)
                self.assertEqual(chart['indicators']['reference_40'][0], 40.)
                self.assertIn('long_entry_score', chart['indicators'])
                self.assertIn('short_entry_score', chart['indicators'])
                self.assertEqual(signal['compression_confirm_bars'], 3)
                self.assertGreaterEqual(signal['compression_streak'], 3)
                self.assertEqual(chart['indicators']['long_compression_streak'][12], signal['compression_streak'])
                self.assertEqual(chart['indicators']['required_compression_bars'][12], 3)
                self.assertIn('long_active_stop', chart['overlays'])
                self.assertIn('short_profit_target', chart['overlays'])
                self.assertEqual(chart['comparison']['mode'], mode)
                self.assertEqual(chart['comparison']['metrics'], result['comparison'])
                entry, exit_ = chart['events']
                self.assertEqual(entry['position']['entry_index'], entry['bar'])
                self.assertEqual(exit_['position']['entry_index'], entry['bar'])
                self.assertEqual(chart['times'][entry['bar']], signal['fill_time'])
                self.assertEqual(chart['close_times'][signal['bar']], signal['signal_time'])
                with (chart_path.parent / 'trades/data_orders.csv').open(encoding='utf-8-sig', newline='') as file:
                    trade, = (row for row in csv.DictReader(file) if row['trade_id'] == entry['trade_id'])
                self.assertEqual(entry['execution_time'], trade['open_time'])
                self.assertEqual(exit_['execution_time'], trade['close_time'])
                settlement = exit_['result']
                self.assertAlmostEqual(settlement['profit'], float(trade['profit']))
                self.assertAlmostEqual(settlement['total_fee'], float(trade['fee_paid']))
                self.assertAlmostEqual(settlement['total_fee'],
                    settlement['entry_fee'] + settlement['exit_fee'] + settlement['funding_fee'])

    def test_adaptive_retest_fill_and_stop_update_use_completed_candles(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8],  # Retest and reclaim the broken level.
            [100.9, 102.3, 100.4, 102.2],  # Price crosses the future trailing stop before its activation.
            [102., 102.05, 100.7, 101.5],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            frame.to_csv(path, index=False)
            output = Path(temp) / 'adaptive'
            result = strategy.run(REFERENCE_TUNE, BREAKOUT, BREAKOUT + 4, data_file=path, output_dir=output,
                                  write_excel=False)
            chart = json.loads((output / 'chart.data.json').read_text(encoding='utf-8'))
            self.assertEqual(result['comparison']['A'], result['comparison']['B'])
            signal = next(item for item in chart['signal_reviews'] if item['bar'] == 12)
            self.assertEqual((signal['range_start'], signal['range_end'], signal['retest_bar'], signal['fill_bar']),
                             (0, 11, 13, 14))
            entry, exit_ = chart['events']
            self.assertEqual((entry['retest_bar'], entry['bar'], exit_['bar']), (13, 14, 15))
            self.assertEqual(chart['times'][entry['bar']], signal['fill_time'])
            self.assertEqual(chart['close_times'][entry['retest_bar']], signal['retest_time'])
            self.assertAlmostEqual(entry['stop'], 99.75)
            self.assertAlmostEqual(entry['target'], entry['price'] + 1.5 * (entry['price'] - entry['stop']))
            self.assertEqual(exit_['reason'], 'trailing_stop_exit')
            self.assertEqual(exit_['stop'], entry['price'])
            self.assertEqual(chart['overlays']['long_active_stop'][14:16], [entry['stop'], exit_['stop']])
            self.assertIn('box_quality_limit', chart['indicators'])

    def test_adaptive_setup_rejections_and_open_exit(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8],
            [100.9, 101.2, 100.05, 100.10],  # Failure closes through the band but stays above SL.
            [100.12, 100.25, 99.3, 99.5],  # Queued exit at the open precedes this bar's intrabar stop touch.
        ]
        weak = frame.copy()
        weak.loc[BREAKOUT, 'Close'] = 100.55
        too_wide = frame.copy()
        too_wide.loc[BREAKOUT + 2, prices] = [104., 104.5, 103.5, 104.1]
        unretested = frame.copy()
        unretested.loc[BREAKOUT + 1, prices] = [102., 102.4, 101.5, 102.1]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            cases = [(weak, {}, 'setup_filter_rejected', 'weak_breakout'),
                     (too_wide, {}, 'entry_risk_too_wide', None),
                     (unretested, {'retest_bars': 1}, 'retest_expired', None),
                     (frame.drop(BREAKOUT + 1), {}, 'retest_data_gap', None),
                     (frame, {'max_box_width_atr': .9}, 'setup_filter_rejected', 'box_too_wide')]
            for candles, params, reason, filter_reason in cases:
                with self.subTest(reason=reason, filter_reason=filter_reason):
                    candles.to_csv(path, index=False)
                    result = strategy.run({**REFERENCE_TUNE, 'optimize': True, **params}, BREAKOUT, len(candles),
                                          data_file=path, trace=True)
                    signal = result['signal_reviews'][0]
                    self.assertEqual(signal['execution_reason'], reason)
                    if filter_reason:
                        self.assertEqual(signal['filter_reason'], filter_reason)
                    self.assertIsNone(signal['fill_bar'])
            mirrored = frame.copy()
            mirrored[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
            mirrored.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
            for candles, side in ((frame, 'long'), (mirrored, 'short')):
                candles.to_csv(path, index=False)
                result = strategy.run({**REFERENCE_TUNE, 'optimize': True}, BREAKOUT, BREAKOUT + 4, data_file=path, trace=True)
                entry, exit_ = result['events']
                self.assertEqual(entry['side'], side)
                self.assertEqual((entry['bar'], exit_['checks']['exit_signal_bar'], exit_['bar']), (2, 2, 3))
                self.assertEqual(exit_['reason'], 'failed_breakout_exit')
                self.assertEqual(exit_['checks']['execution_phase'], 'open')

    def test_stronger_directional_retest_and_fee_adjusted_stop(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 102.3, 100.4, 102.2], [102., 102.05, 100.7, 101.5],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            frame.to_csv(path, index=False)
            rejected = strategy.run({**REFERENCE_TUNE, 'optimize': True, 'long_min_retest_reclaim_atr': .4, 'long_retest_bars': 1},
                                    BREAKOUT, BREAKOUT + 4, data_file=path, trace=True)
            signal = rejected['signal_reviews'][0]
            self.assertEqual(signal['execution_reason'], 'retest_insufficient_reclaim')
            self.assertEqual(signal['min_retest_reclaim_atr'], .4)
            for side in ('long', 'short'):
                data = frame.copy()
                if side == 'short':
                    data[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
                    data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                data.to_csv(path, index=False)
                result = strategy.run({**REFERENCE_TUNE, 'optimize': True, f'{side}_net_breakeven_trail': True,
                                       'funding_rate_per_8h': .00005},
                                      BREAKOUT, BREAKOUT + 4, data_file=path, trace=True)
                entry, exit_ = result['events']
                self.assertEqual(exit_['bar'], entry['bar'] + 1)
                self.assertEqual(exit_['reason'], 'trailing_stop_exit')
                self.assertGreater((exit_['stop'] - entry['price']) * (1 if side == 'long' else -1), 0.)
                self.assertAlmostEqual(exit_['result']['profit'], 0., places=10)

    def test_fill_guards_and_time_exit_use_distinct_opening_phases(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 102.3, 100.4, 102.2], [102., 102.05, 100.7, 101.5],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            frame.to_csv(path, index=False)
            for overrides, reason in (({'long_max_open_extension_atr': .35}, 'entry_overextended'),
                                      ({'long_min_risk_to_cost': 20.}, 'entry_cost_too_high')):
                with self.subTest(reason=reason):
                    result = strategy.run({**REFERENCE_TUNE, 'optimize': True, **overrides}, BREAKOUT, len(frame),
                                          data_file=path, trace=True)
                    self.assertEqual(result['signal_reviews'][0]['execution_reason'], reason)
                    self.assertIsNone(result['signal_reviews'][0]['fill_bar'])
            result = strategy.run({**REFERENCE_TUNE, 'optimize': True, 'long_max_hold_bars': 1}, BREAKOUT, len(frame),
                                  data_file=path, trace=True)
            entry, exit_ = result['events']
            self.assertEqual(exit_['reason'], 'time_limit_exit')
            self.assertEqual(exit_['checks']['exit_signal_bar'], entry['bar'])
            self.assertEqual(exit_['bar'], entry['bar'] + 1)
            self.assertEqual(exit_['checks']['execution_phase'], 'open')

    def test_failed_breakout_exit_requires_consecutive_closes(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 101.2, 100.05, 100.10], [100.12, 100.8, 100.1, 100.65],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            frame.to_csv(path, index=False)
            for required, expected_open in ((1, 0), (2, 1)):
                result = strategy.run({**REFERENCE_TUNE, 'optimize': True, 'long_exit_invalidation_bars': required},
                                      BREAKOUT, len(frame), data_file=path, trace=True)
                self.assertEqual(result['open_positions'], expected_open)

    def test_counter_direction_retest_waits_for_a_later_confirming_close(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 101.45, 100.6, 101.2], [101.18, 101.6, 100.8, 101.2],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                data = frame.copy()
                if side == 'short':
                    data[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
                    data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                data.to_csv(path, index=False)
                result = strategy.run({**REFERENCE_TUNE, 'optimize': True, f'{side}_retest_follow_through_bars': 1},
                                      BREAKOUT, BREAKOUT + 4, data_file=path, trace=True)
                signal = result['signal_reviews'][0]
                self.assertEqual(signal['side'], side)
                self.assertEqual([signal[k] for k in ('retest_bar','follow_through_bar','fill_bar')], [1, 2, 3])
                self.assertEqual(result['events'][0]['follow_through_time'], signal['follow_through_time'])
                high_volatility = strategy.run({**REFERENCE_TUNE, 'optimize': True, f'{side}_retest_follow_through_bars': 1,
                                                f'{side}_refinement_max_atr_percent': .3},
                                               BREAKOUT, BREAKOUT + 4, data_file=path, trace=True)
                signal = high_volatility['signal_reviews'][0]
                self.assertFalse(signal['refinement_eligible'])
                self.assertEqual(signal['fill_bar'], signal['retest_bar'] + 1)
            frame.loc[BREAKOUT + 2, 'Close'] = 100.7
            frame.to_csv(path, index=False)
            result = strategy.run({**REFERENCE_TUNE, 'optimize': True, 'long_retest_follow_through_bars': 1},
                                  BREAKOUT, BREAKOUT + 4, data_file=path, trace=True)
            self.assertEqual(result['signal_reviews'][0]['execution_reason'], 'retest_follow_through_expired')
            self.assertFalse(result['events'])

    def test_early_failure_needs_two_closed_candles_back_inside_before_next_open(self):
        frame = fixture()
        frame.loc[len(frame)] = frame.iloc[-1]
        frame.loc[BREAKOUT + 4, ['Open time', 'Close time']] += pd.Timedelta(minutes=15)
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 4, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 101.15, 100.15, 100.35],
            [100.34, 100.6, 100.12, 100.25], [100.26, 100.4, 99.3, 99.5],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                data = frame.copy()
                if side == 'short':
                    data[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
                    data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                data.to_csv(path, index=False)
                result = strategy.run({**REFERENCE_TUNE, 'optimize': True, 'exit_invalidation_bars': 4,
                                       f'{side}_early_failure_window_bars': 3},
                                      BREAKOUT, BREAKOUT + 5, data_file=path, trace=True)
                entry, exit_ = result['events']
                self.assertEqual(exit_['reason'], 'early_retest_failure_exit')
                self.assertEqual(exit_['checks']['back_inside_closes'], 2)
                self.assertEqual(exit_['checks']['exit_signal_bar'], entry['bar'] + 1)
                self.assertEqual(exit_['bar'], entry['bar'] + 2)
                self.assertEqual(exit_['checks']['execution_phase'], 'open')

    def test_retest_retention_uses_the_breakout_distance_and_original_deadline(self):
        frame = fixture()
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT, 'High'] = 102.5
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 102.4, 100.4, 101.3], [101.28, 102., 100.55, 101.6],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                data = frame.copy()
                if side == 'short':
                    data[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
                    data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                data.to_csv(path, index=False)
                tune = {**REFERENCE_TUNE, 'optimize': True, f'{side}_min_retest_retention': .4}
                for deadline in (1, 2):
                    with self.subTest(side=side, deadline=deadline):
                        result = strategy.run({**tune, f'{side}_retest_bars': deadline}, BREAKOUT, len(data),
                                              data_file=path, trace=True)
                        signal = result['signal_reviews'][0]
                        self.assertEqual(signal['retest_retention_min'], .4)
                        if deadline == 1:
                            self.assertAlmostEqual(signal['retest_retention_ratio'], .2)
                            self.assertEqual(signal['execution_reason'], 'retest_breakout_not_held')
                            self.assertFalse(result['events'])
                        else:
                            self.assertAlmostEqual(signal['retest_retention_ratio'], .8 / 1.5)
                            self.assertEqual(signal['fill_bar'], signal['retest_retention_bar'] + 1)
                            decision = result['events'][0]['decision']
                            self.assertEqual(decision['score'], decision['threshold'])
                            self.assertEqual(decision['components'][-1]['code'], 'retest_retention')

    def test_countertrend_efficiency_excludes_the_breakout_and_restarts_after_a_gap(self):
        close = np.array([100., 98., 97., 200., 201., 202., 203., 204.])
        times = np.array([0, 1, 2, 3, 5, 6, 7, 8])
        market = {'history_open_time_ns': times, 'warmup_offset': 0, 'history_close_prices': close,
                  'history_high_prices': close + .5, 'history_low_prices': close - .5,
                  'history_raw_base_volume': np.ones(len(close)),
                  'history_taker_buy_base_volume': np.full(len(close), .5)}
        config = build_strategy_config({'long_countertrend_retest_min_retention': .45,
                                        'long_countertrend_lookback_bars': 2,
                                        'short_countertrend_retest_min_retention': 0.})
        features = prepare_pressure(market, config, interval_ns=1)
        ratio = features['long_countertrend_efficiency']
        np.testing.assert_array_equal(ratio, [np.nan, np.nan, np.nan, -1., np.nan, np.nan, np.nan, 1.])
        np.testing.assert_array_equal(prior_directional_efficiency(np.ones(4), 2), [np.nan, np.nan, np.nan, 0.])
        self.assertNotIn('short_countertrend_efficiency', features)
        with self.assertRaisesRegex(ValueError, 'requires adaptive'):
            build_strategy_config({'execution_model': 'legacy', 'countertrend_retest_min_retention': .45})

    def test_15m_countertrend_retest_can_wait_or_reject_on_either_side(self):
        frame = fixture()
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT, 'High'] = 102.5
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 102.4, 100.4, 101.3], [101.28, 102., 100.55, 101.6],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                for opposing in (False, True):
                    data = frame.copy()
                    data.loc[:BREAKOUT - 25, prices] += 2. if opposing else -2.
                    if side == 'short':
                        data[prices] = 200. - data[['Open', 'Low', 'High', 'Close']].to_numpy()
                        data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                    data.to_csv(path, index=False)
                    for deadline in (1, 2):
                        with self.subTest(side=side, opposing=opposing, deadline=deadline):
                            tune = {**REFERENCE_TUNE, 'optimize': True, f'{side}_retest_bars': deadline,
                                    f'{side}_countertrend_retest_min_retention': .4, f'{side}_atr_period': 1,
                                    f'{side}_compression_percentile': 100.}
                            result = strategy.run(tune, BREAKOUT, len(data), data_file=path, trace=True)
                            signal = result['signal_reviews'][0]
                            direction = 1 if side == 'long' else -1
                            self.assertAlmostEqual(signal['countertrend_efficiency'], -direction if opposing else direction)
                            if opposing and deadline == 1:
                                self.assertEqual(signal['execution_reason'], strategy.COUNTERTREND_REJECTION)
                                self.assertEqual(signal['status'], 'rejected_countertrend')
                                self.assertAlmostEqual(signal['countertrend_retest_retention'], .2)
                                self.assertFalse(result['events'])
                            else:
                                entry = result['events'][0]
                                self.assertEqual(entry['bar'], 3 if opposing else 2)
                                self.assertEqual(entry['bar'], signal['retest_bar'] + 1)
                                if opposing:
                                    self.assertEqual(signal['countertrend_retest_blocked_attempts'], 1)
                                    self.assertEqual(entry['countertrend_retest_bar'], 2)
                                    self.assertEqual(entry['decision']['components'][-1]['code'],
                                                     'countertrend_retest_retention')
                                else:
                                    self.assertNotIn('countertrend_retest_min_retention', signal)

    def test_profit_lock_uses_only_completed_candles_and_cannot_override_initial_stop(self):
        frame = fixture()
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT, 'High'] = 102.5
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 103.5, 100.2, 102.3], [102.2, 102.45, 101., 101.3],
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                for arm_close in (102.3, 101.05, 99.0):
                    with self.subTest(side=side, arm_close=arm_close):
                        data = frame.copy()
                        data.loc[BREAKOUT + 2, 'Close'] = arm_close
                        if arm_close == 99.0:
                            data.loc[BREAKOUT + 2, 'Low'] = 98.9
                        elif arm_close == 101.05:
                            data.loc[BREAKOUT + 3, 'Open'] = 101.1
                        if side == 'short':
                            data[prices] = 200. - data[['Open', 'Low', 'High', 'Close']].to_numpy()
                            data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                        data.to_csv(path, index=False)
                        tune = {**REFERENCE_TUNE, 'optimize': True, f'{side}_profit_lock_arm_r': 1.2,
                                f'{side}_profit_lock_keep_r': .5, f'{side}_trail_activation_r': 4.,
                                f'{side}_take_profit_r': 5., f'{side}_target_floor_fraction': 1.}
                        result = strategy.run(tune, BREAKOUT, len(data), data_file=path, trace=True)
                        entry, exit_ = result['events']
                        if arm_close == 99.0:
                            self.assertEqual(exit_['reason'], 'stop_exit')
                            self.assertEqual(exit_['bar'], entry['bar'])
                            self.assertNotIn('profit_lock_price', exit_['checks'])
                        else:
                            self.assertEqual(exit_['reason'], 'profit_lock_exit')
                            self.assertEqual(exit_['bar'], entry['bar'] + 1)
                            self.assertGreaterEqual(exit_['checks']['profit_lock_progress_r'], 1.2)
                            if arm_close == 102.3:
                                expected = .5 * entry['initial_risk'] * entry['position']['position_size']
                                self.assertAlmostEqual(exit_['result']['profit'], expected, places=8)
                            else:
                                self.assertEqual(exit_['checks']['execution_phase'], 'open')

    def test_relative_volume_uses_only_the_previous_closed_window(self):
        volume = np.array([4., 8., 20., 2., np.nan, 7., 8., 9.])
        relative = relative_volume(volume, 2)
        np.testing.assert_allclose(relative, [np.nan, np.nan, 20./6, 2./14, np.nan, np.nan, np.nan, 9./7.5])
        volume[-1] = 900.
        np.testing.assert_array_equal(relative_volume(volume, 2)[:-1], relative[:-1])

    def test_weighted_entry_can_reject_a_weak_retest_or_wait_for_a_later_one(self):
        frame = fixture()
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT, 'High'] = 102.5
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 102.4, 100.4, 101.3], [101.28, 102., 100.55, 101.6],
        ]
        tune = {**REFERENCE_TUNE, 'optimize': True, 'entry_score_threshold': 40., 'entry_weight_compression': 0.,
                'entry_weight_breakout': 0., 'entry_weight_retest': 1., 'entry_weight_taker_flow': 0.,
                'entry_weight_relative_volume': 0.}
        with tempfile.TemporaryDirectory() as temp:
            data_file = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                data = frame.copy()
                if side == 'short':
                    data[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
                    data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                data.to_csv(data_file, index=False)
                for deadline in (1, 2):
                    with self.subTest(side=side, deadline=deadline):
                        result = strategy.run({**tune, f'{side}_retest_bars': deadline}, BREAKOUT, len(data),
                                              data_file=data_file, trace=True)
                        signal = result['signal_reviews'][0]
                        if deadline == 1:
                            self.assertAlmostEqual(signal['weighted_entry_score'], 20.)
                            self.assertEqual(signal['status'], 'rejected_score')
                            self.assertEqual(signal['execution_reason'], 'weighted_entry_score_below_threshold')
                            self.assertFalse(result['events'])
                        else:
                            opened = result['events'][0]
                            self.assertEqual(opened['bar'], signal['weighted_entry_score_bar'] + 1)
                            self.assertAlmostEqual(opened['decision']['score'], 100 * .8 / 1.5)
                            self.assertEqual(opened['decision']['threshold'], 40.)

    def test_relative_volume_changes_weighted_entry_only_in_the_volume_mode(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        frame.loc[BREAKOUT + 1:BREAKOUT + 3, ['Open', 'High', 'Low', 'Close']] = [
            [102., 102.2, 100.4, 100.8], [100.9, 102.4, 100.4, 101.3], [101.28, 102., 100.55, 101.6],
        ]
        tune = {**REFERENCE_TUNE, 'optimize': True, 'long_retest_bars': 1, 'entry_score_threshold': 45.,
                'entry_weight_compression': 0., 'entry_weight_breakout': 0., 'entry_weight_retest': 40.,
                'entry_weight_taker_flow': 0., 'entry_weight_relative_volume': 60.}
        with tempfile.TemporaryDirectory() as temp:
            data_file = Path(temp) / 'candles.csv'
            for volume in (50., 300.):
                frame.loc[BREAKOUT, ['Volume', TAKER_BUY_BASE_VOLUME]] = [volume, .6 * volume]
                frame.to_csv(data_file, index=False)
                for mode in (False, True):
                    with self.subTest(volume=volume, volume_filter=mode):
                        result = strategy.run({**tune, 'volume_filter': mode}, BREAKOUT, len(frame),
                                              data_file=data_file, trace=True)
                        signal = result['signal_reviews'][0]
                        self.assertEqual(bool(result['events']), mode and volume == 300.)
                        if mode:
                            self.assertAlmostEqual(signal['breakout_relative_volume'], volume / 100.)
                            self.assertIn('relative_volume', signal['weighted_entry_points'])
                        else:
                            self.assertAlmostEqual(signal['weighted_entry_score'], 20.)
                            self.assertNotIn('relative_volume', signal['weighted_entry_points'])

    def test_weighted_exit_executes_on_the_next_open_before_the_later_stop(self):
        frame = fixture().reindex(range(BREAKOUT + 5), method='ffill')
        frame.loc[BREAKOUT + 4, ['Open time', 'Close time']] += pd.Timedelta(minutes=15)
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 4, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 101.15, 100.15, 100.25],
            [100.24, 100.60, 100.12, 100.2], [100.19, 100.5, 99.3, 99.5],
        ]
        with tempfile.TemporaryDirectory() as temp:
            data_file = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                data = frame.copy()
                if side == 'short':
                    data[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
                    data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                data.to_csv(data_file, index=False)
                control = {**REFERENCE_TUNE, 'optimize': True, 'exit_invalidation_bars': 4}
                for threshold, reason in ((0., 'stop_exit'), (60., 'weighted_exit_score')):
                    with self.subTest(side=side, threshold=threshold):
                        tune = {**control, f'{side}_exit_score_threshold': threshold, 'exit_score_min_bars': 2}
                        result = strategy.run(tune, BREAKOUT, len(data), data_file=data_file, trace=True)
                        entry, exit_ = result['events']
                        self.assertEqual(exit_['reason'], reason)
                        self.assertEqual(exit_['bar'], entry['bar'] + 2)
                        if threshold:
                            self.assertEqual(exit_['checks']['exit_signal_bar'], exit_['bar'] - 1)
                            self.assertEqual(exit_['checks']['execution_phase'], 'open')
                            self.assertGreaterEqual(exit_['decision']['score'], threshold)
                            self.assertAlmostEqual(sum(x['points'] for x in exit_['decision']['components']),
                                                   exit_['decision']['score'])

    def test_room_uses_confirmed_pivots_before_the_open_and_after_the_last_gap(self):
        span = 900_000_000_000
        prices = np.array([3., 4., 7., 4., 3., 4., 6., 3., 2.])
        times = np.arange(len(prices)) * span
        market = dict(warmup_offset=5, history_high_prices=prices,
                      history_low_prices=20.-prices, history_open_time_ns=times,
                      history_open_times=list(map(str, range(len(prices)))))
        self.assertEqual(nearest_confirmed_level(market, 3, 5., 1, 10, 2, span), (7., '2'))
        self.assertEqual(nearest_confirmed_level(market, 4, 5., 1, 10, 2, span), (6., '6'))
        self.assertEqual(nearest_confirmed_level(market, 4, 15., -1, 10, 2, span), (14., '6'))
        times[5:] += span
        self.assertEqual(nearest_confirmed_level(market, 4, 5., 1, 10, 2, span), (None, None))

    def test_close_clears_room_filter_before_next_open_fill(self):
        frame = fixture().reindex(range(BREAKOUT + 7), method='ffill')
        opened = pd.date_range('2025-01-01', periods=len(frame), freq='15min')
        frame['Open time'] = opened
        frame['Close time'] = opened + pd.Timedelta(minutes=15, milliseconds=-1)
        frame.loc[BREAKOUT - 16, 'High'] = 101.05
        frame.loc[BREAKOUT, 'High'] = 102.5
        prices = ['Open', 'High', 'Low', 'Close']
        frame.loc[BREAKOUT + 1:BREAKOUT + 5, prices] = [
            [102., 102.2, 100.4, 100.8], [100.9, 101.2, 100.65, 100.96],
            [100.96, 101.24, 100.9, 101.21], [101.22, 101.31, 100.91, 101.24],
            [101.24, 101.31, 100.95, 101.2],
        ]
        base = {**REFERENCE_TUNE, 'long_atr_period': 1, 'short_atr_period': 1, 'optimize': True}
        start, end = BREAKOUT, BREAKOUT + 5
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'candles.csv'
            for side in ('long', 'short'):
                data = frame.copy()
                if side == 'short':
                    data[prices] = 200. - frame[['Open', 'Low', 'High', 'Close']].to_numpy()
                    data.loc[BREAKOUT, TAKER_BUY_BASE_VOLUME] = 40.
                data.to_csv(path, index=False)
                off = strategy.run(base, start, end, data_file=path, trace=True)
                self.assertEqual(off['events'][0]['bar'], 2)
                for action in ('reject', 'wait'):
                    result = strategy.run({**base, 'resistance_filter_enabled': True, 'resistance_action': action},
                                          start, end, data_file=path, trace=True)
                    reviewed = result['signal_reviews'][0]
                    self.assertEqual(reviewed['side'], side)
                    self.assertEqual(reviewed['resistance_check_bar'], 2)
                    self.assertAlmostEqual(reviewed['resistance_level'], 101.05 if side == 'long' else 98.95)
                    if action == 'reject':
                        self.assertEqual(reviewed['execution_reason'], 'resistance_room_rejected')
                        self.assertFalse(result['events'])
                    else:
                        self.assertEqual(reviewed['resistance_outcome'], 'delayed_fill')
                        self.assertEqual(reviewed['resistance_confirmation_bar'], 3)
                        self.assertEqual(reviewed['fill_bar'], 4)
                        self.assertEqual(result['events'][0]['bar'], 4)
            base.update(resistance_filter_enabled=True, resistance_action='wait')
            frame.to_csv(path, index=False)
            expired = strategy.run({**base, 'resistance_wait_bars': 1}, start, end, data_file=path, trace=True)
            self.assertEqual(expired['signal_reviews'][0]['execution_reason'], 'resistance_wait_expired')
            frame.loc[BREAKOUT + 4, 'Open'] = 100.99
            frame.to_csv(path, index=False)
            reopened = strategy.run(base, start, end, data_file=path, trace=True)
            self.assertEqual(reopened['signal_reviews'][0]['execution_reason'], 'resistance_reopened_at_level')


if __name__ == '__main__':
    unittest.main()
