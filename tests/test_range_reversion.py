"""Causality, fixed leverage and shared financial/reporting integration."""
from dataclasses import asdict
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

import numpy as np
from openpyxl import load_workbook

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config
from strategies._shared.features import segment_features, _CACHE
from strategies.range_reversion.features import prepare_box_features, prepare_daily_regime_features
from strategy_adapter import resolve_strategy
from tests.test_research_strategies import candles


class RangeReversionTests(unittest.TestCase):
    def tearDown(self):
        _CACHE.clear()

    def test_discovery_profiles_and_fixed_leverage(self):
        adapter = resolve_strategy('range_reversion')
        self.assertIs(adapter.module, plugin)
        self.assertEqual(adapter.default_values()['leverage'], 5)
        for name, grid in adapter.discovered_profiles().items():
            adapter.validate_profile(grid, profile_name=name)
            self.assertEqual(grid['leverage'], [5.0])
        for value in (1, 3, 10, True, float('nan')):
            with self.assertRaises(ValueError):
                build_strategy_config({'leverage': value})
        with self.assertRaises(TypeError):
            build_strategy_config({'long_leverage': 10})

    def test_invalid_signal_configuration_is_rejected(self):
        for tune in ({'bb_period': 1}, {'bb_period': True}, {'bb_std_mult': 0},
                     {'stop_atr_mult': 0}, {'take_profit_r': 2}, {'trailing_atr_mult': 1}):
            with self.subTest(tune=tune), self.assertRaises(ValueError):
                build_strategy_config(tune)

    def test_simple_reentry_is_symmetric_and_requires_remaining_target(self):
        for side in ('long', 'short'):
            strategy = plugin.create_strategy(build_strategy_config())
            prices = np.array([100., 97., 99.])
            if side == 'short':
                prices = 200 - prices
            strategy.market = {'close_prices': prices}
            strategy.f = dict(atr=np.ones(3), bb_middle=np.ones(3)*100,
                              bb_lower=np.ones(3)*98, bb_upper=np.ones(3)*102)
            signal = strategy.signal_for_side(2, side)
            self.assertEqual(signal[:2], (side, 'range_reentry'))
            strategy.market['close_prices'][2] = 100.5 if side == 'long' else 99.5
            self.assertIsNone(strategy.signal_for_side(2, side))

    def test_indicator_prefix_does_not_depend_on_future(self):
        frame = candles()
        cfg = build_strategy_config()
        full = segment_features(frame.High, frame.Low, frame.Close, frame.Volume, cfg)
        prefix = segment_features(frame.High[:350], frame.Low[:350], frame.Close[:350], frame.Volume[:350], cfg)
        for name in full:
            np.testing.assert_allclose(full[name][:350], prefix[name], equal_nan=True)

    def test_range_and_reward_filters_reject_trend_or_small_target(self):
        strategy = plugin.create_strategy(build_strategy_config({
            'use_range_filter': True, 'use_reward_filter': True, 'slope_lookback': 4,
            'min_reward_r': .5, 'stop_atr_mult': 2.0,
        }))
        strategy.market = {'close_prices': np.array([100., 100., 100., 97., 98.5])}
        strategy.f = dict(atr=np.ones(5), bb_middle=np.ones(5)*100,
                          bb_lower=np.ones(5)*98, bb_upper=np.ones(5)*102, adx=np.ones(5)*15)
        self.assertIsNotNone(strategy.signal_for_side(4, 'long'))
        strategy.f['adx'][4] = 40
        self.assertIsNone(strategy.signal_for_side(4, 'long'))
        strategy.f['adx'][4] = 15
        strategy.f['bb_middle'][0] = 98
        self.assertIsNone(strategy.signal_for_side(4, 'long'))
        strategy.f['bb_middle'][0] = 100
        strategy.market['close_prices'][4] = 99.5
        self.assertIsNone(strategy.signal_for_side(4, 'long'))

    def test_box_boundaries_exclude_current_candle_and_restart_at_gaps(self):
        frame = candles()
        market = {'warmup_offset': 0, 'history_open_time_ns': np.arange(700)*900_000_000_000}
        for key in ('high', 'low', 'close'):
            market['history_'+key+'_prices'] = frame[key.title()].to_numpy().copy()
        full = prepare_box_features(market, 48)
        prefix_market = {key: value[:350] if isinstance(value, np.ndarray) else value
                         for key, value in market.items()}
        prefix = prepare_box_features(prefix_market, 48)
        for key in full:
            np.testing.assert_allclose(full[key][:350], prefix[key], equal_nan=True)
        market['history_high_prices'][400:] += 100
        market['history_low_prices'][400:] -= 50
        changed = prepare_box_features(market, 48)
        for key in full:
            np.testing.assert_allclose(full[key][:401], changed[key][:401], equal_nan=True)
        market['history_open_time_ns'][400:] += 900_000_000_000
        after_gap = prepare_box_features(market, 48)
        self.assertTrue(np.isnan(after_gap['range_upper'][400:448]).all())

    def test_box_signal_is_symmetric_and_cancels_opening_gap(self):
        for side in ('long', 'short'):
            strategy = plugin.create_strategy(build_strategy_config({'use_box_entry': True}))
            close, opening, low, high = np.array([100., 94., 95.]), np.array([100., 94., 93.5]), np.array([99., 93., 93.]), np.array([101., 95., 95.5])
            if side == 'short':
                close, opening, low, high = 200-close, 200-opening, 200-high, 200-low
            strategy.market = dict(close_prices=close, open_prices=opening, low_prices=low, high_prices=high)
            strategy.f = dict(atr=np.ones(3), range_upper=np.ones(3)*110,
                range_lower=np.ones(3)*90, range_middle=np.ones(3)*100, range_efficiency=np.ones(3)*.1)
            self.assertEqual(strategy.signal_for_side(2, side)[:2], (side, 'box_edge_rejection'))
            strategy.f['range_efficiency'][2] = .9
            self.assertIsNone(strategy.signal_for_side(2, side))
            strategy.market['open_prices'][2] = 101 if side == 'long' else 99
            strategy.pending = dict(action='open', side=side, distance=2., signal={'range_middle': 100.})
            strategy.diagnostics = Counter()
            self.assertEqual(list(strategy.on_open(SimpleNamespace(index=2))), [])
            self.assertIsNone(strategy.pending)
            self.assertEqual(strategy.diagnostics['entry_gap_canceled'], 1)

    def test_box_model_uses_shared_execution_and_static_signal_target(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'candles.csv'
            candles().to_csv(path, index=False)
            tune = dict(optimize=True, use_box_entry=True, box_period=48,
                        max_box_efficiency=.5, min_box_width_atr=4., min_target_percent=.25)
            result = plugin.run(tune, 0, 700, data_file=path, trace=True)
            self.assertGreater(result['closed_trades'], 0)
            self.assertTrue(any(e['reason'] == 'box_midpoint_exit' for e in result['events']))
            for event in result['events']:
                if event['kind'] == 'open':
                    self.assertEqual(event['bar'], event['signal']['bar']+1)
                    self.assertEqual(event['position']['leverage'], 5)

    def test_daily_regime_uses_only_completed_days_and_resets_after_missing_bar(self):
        size = 50*96
        frame = candles(size)
        market = {'warmup_offset': 0, 'history_open_time_ns': np.arange(size)*900_000_000_000}
        for key in ('high', 'low', 'close'):
            market['history_'+key+'_prices'] = frame[key.title()].to_numpy().copy()
        full = prepare_daily_regime_features(market)
        self.assertTrue(np.isfinite(full['daily_adx']).any())
        prefix_market = {key: value[:40*96+40] if isinstance(value, np.ndarray) else value
                         for key, value in market.items()}
        prefix = prepare_daily_regime_features(prefix_market)
        for key in full:
            np.testing.assert_allclose(full[key][:40*96+40], prefix[key], equal_nan=True)
        for key in ('high', 'low', 'close'):
            market['history_'+key+'_prices'][45*96:] += 100
        changed = prepare_daily_regime_features(market)
        for key in full:
            np.testing.assert_allclose(full[key][:46*96], changed[key][:46*96], equal_nan=True)
        market['history_open_time_ns'][35*96:] += 900_000_000_000
        gap = prepare_daily_regime_features(market)
        self.assertTrue(np.isnan(gap['daily_adx'][36*96:37*96]).all())

    def test_daily_filter_rejects_trend_without_changing_entry_rule(self):
        strategy = plugin.create_strategy(build_strategy_config({'use_daily_range_filter': True}))
        strategy.market = {'close_prices': np.array([100., 97., 99.])}
        strategy.f = dict(atr=np.ones(3), bb_middle=np.ones(3)*100,
            bb_lower=np.ones(3)*98, bb_upper=np.ones(3)*102,
            daily_adx=np.ones(3)*40, daily_efficiency=np.ones(3)*.1)
        self.assertIsNone(strategy.signal_for_side(2, 'long'))
        strategy.f['daily_adx'][:] = 15
        self.assertIsNotNone(strategy.signal_for_side(2, 'long'))
        strategy.f['daily_efficiency'][:] = .8
        self.assertIsNone(strategy.signal_for_side(2, 'long'))

    def test_box_protective_target_uses_existing_engine_risk_order(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'candles.csv'
            candles().to_csv(path, index=False)
            tune = dict(optimize=True, use_box_entry=True, box_period=48,
                        max_box_efficiency=.5, min_box_width_atr=4., min_target_percent=.25,
                        use_reward_filter=True, min_reward_r=1., take_profit_r=.75)
            result = plugin.run(tune, 0, 700, data_file=path, trace=True)
            self.assertGreater(result['closed_trades'], 0)
            self.assertTrue(all(e['target'] is not None for e in result['events'] if e['kind'] == 'open'))
            self.assertTrue(any('target' in e['reason'] for e in result['events'] if e['kind'] == 'close'))

    def test_range_stop_is_outside_signal_box_and_sizing_stays_with_engine(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'candles.csv'
            candles().to_csv(path, index=False)
            tune = dict(optimize=True, use_box_entry=True, box_period=48,
                        max_box_efficiency=.5, min_box_width_atr=4., min_target_percent=.25,
                        use_reward_filter=True, min_reward_r=.5, take_profit_r=.5,
                        use_box_stop=True, box_stop_buffer_atr=1.)
            result = plugin.run(tune, 0, 700, data_file=path, trace=True)
            entries = [event for event in result['events'] if event['kind'] == 'open']
            self.assertTrue(entries)
            for event in entries:
                self.assertEqual(event['position']['leverage'], 5)
                if event['side'] == 'long':
                    self.assertLess(event['stop'], event['signal']['range_lower'])
                else:
                    self.assertGreater(event['stop'], event['signal']['range_upper'])
                self.assertGreater(event['initial_distance'], 0)
                self.assertIn('range_stop_reference', event['checks'])
            with self.assertRaises(ValueError):
                build_strategy_config({'use_box_stop': True})

    def test_box_stop_cancels_opening_gap_beyond_invalidation(self):
        for side in ('long', 'short'):
            strategy = plugin.create_strategy(build_strategy_config({'use_box_entry': True, 'use_box_stop': True}))
            strategy.market = {'open_prices': np.array([100., 89. if side == 'long' else 111.])}
            strategy.pending = dict(action='open', side=side, distance=4.,
                signal={'range_middle': 100.}, checks={'range_stop_reference': 90. if side == 'long' else 110.})
            strategy.diagnostics = Counter()
            self.assertEqual(list(strategy.on_open(SimpleNamespace(index=1))), [])
            self.assertIsNone(strategy.pending)
            self.assertEqual(strategy.diagnostics['entry_gap_beyond_range_stop'], 1)

    def test_shared_fills_costs_and_trade_timing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'candles.csv'
            candles().to_csv(path, index=False)
            result = plugin.run({'optimize': True, 'bb_std_mult': 1.5}, 0, 700,
                                data_file=path, trace=True)
            self.assertGreater(result['closed_trades'], 0)
            opens = [e for e in result['events'] if e['kind'] == 'open']
            self.assertTrue(opens)
            for event in opens:
                self.assertEqual(event['bar'], event['signal']['bar'] + 1)
                self.assertEqual(event['position']['leverage'], 5)
                self.assertEqual(event['effective_params']['leverage'], 5)
            closes = [e for e in result['events'] if e['kind'] == 'close']
            self.assertTrue(all(e['result']['total_fee'] > 0 for e in closes))
            self.assertEqual(result['entry_execution_model'], 'closed_signal_next_open')
            out = Path(directory)/'optimizer_must_not_write'
            plugin.run({'optimize': True}, 0, 700, data_file=path, output_dir=out)
            self.assertFalse(out.exists())

    def test_chart_csv_xlsx_are_shared_and_numerically_match_optimizer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root/'candles.csv'
            candles().to_csv(path, index=False)
            tune = {'bb_std_mult': 1.5}
            out = root/'reports'
            result = plugin.run(tune, 0, 700, data_file=path, output_dir=out,
                                write_excel=True, write_chart=True)
            expected = plugin.run({**tune, 'optimize': True}, 0, 700, data_file=path)
            for key in ('closed_trades', 'total_profit_percent', 'maximum_drawdown', 'final_balance'):
                self.assertEqual(result[key], expected[key], key)
            payload = json.loads(Path(result['chart_data_file']).read_text(encoding='utf-8'))
            self.assertEqual(payload['parameters']['leverage'], 5)
            self.assertEqual(len(payload['times']), 700)
            self.assertTrue(payload['events'])
            self.assertTrue(list(out.rglob('*.csv')))
            books = list(out.rglob('*.xlsx'))
            self.assertTrue(books)
            for path in books:
                book = load_workbook(path, read_only=True, data_only=True)
                self.assertGreater(len(book.sheetnames), 0)
                book.close()
            self.assertEqual(asdict(build_strategy_config())['leverage'], 5)


if __name__ == '__main__':
    unittest.main()
