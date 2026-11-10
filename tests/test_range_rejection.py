"""Causal rejection signals, realistic gap handling and public-engine parity."""
from collections import Counter
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config
from strategies.range_reversion.features import prepare_rejection_features
from tests.test_research_strategies import candles


class RangeRejectionTests(unittest.TestCase):
    def tune(self, **extra):
        return dict(use_rejection_entry=True, **extra)

    def example(self, side='long', **extra):
        strategy = plugin.create_strategy(build_strategy_config(self.tune(**extra)))
        strategy.market = dict(open_prices=np.array([100., 98., 98.5]),
            close_prices=np.array([100., 98.8, 100.]), low_prices=np.array([99., 97., 98.4]),
            high_prices=np.array([101., 99., 100.5]))
        strategy.f = dict(atr=np.ones(3), adx=np.full(3, 15.), rejection_mean=np.full(3, 102.),
            rejection_upper=np.full(3, 105.), rejection_lower=np.full(3, 99.),
            rejection_efficiency=np.full(3, .1), rejection_rsi=np.array([45., 40., 42.]),
            rejection_drift_atr=np.zeros(3))
        if side == 'short':
            market = strategy.market
            strategy.market = dict(open_prices=200-market['open_prices'], close_prices=200-market['close_prices'],
                low_prices=200-market['high_prices'], high_prices=200-market['low_prices'])
            strategy.f.update(rejection_mean=np.full(3, 98.), rejection_upper=np.full(3, 101.),
                              rejection_lower=np.full(3, 95.), rejection_rsi=np.array([55., 60., 58.]))
        return strategy

    def test_symmetric_confirmation_and_regime_cost_gates(self):
        for side in ('long', 'short'):
            strategy = self.example(side)
            self.assertEqual(strategy.signal_for_side(2, side)[:2], (side, 'confirmed_band_rejection'))
            strategy.f['adx'][2] = 50.
            self.assertIsNone(strategy.signal_for_side(2, side))
            strategy.f['adx'][2] = 15.
            strategy.f['rejection_efficiency'][2] = .9
            self.assertIsNone(strategy.signal_for_side(2, side))
            strategy.f['rejection_efficiency'][2] = .1
            strategy.f['rejection_drift_atr'][2] = 2.
            self.assertIsNone(strategy.signal_for_side(2, side))
            strategy.f['rejection_drift_atr'][2] = 0.
            strategy.f['rejection_mean'][2] = 100.1 if side == 'long' else 99.9
            self.assertIsNone(strategy.signal_for_side(2, side))

    def test_unconfirmed_candle_cannot_enter(self):
        strategy = self.example()
        strategy.market['open_prices'][2] = 100.2
        self.assertIsNone(strategy.signal_for_side(2, 'long'))

    def structural_example(self, side='long', **extra):
        strategy = self.example(side, use_rejection_structure=True,
            rejection_structure_lookback=1, **extra)
        strategy.f.update(rejection_structure_low=strategy.market['low_prices'].copy(),
            rejection_structure_high=strategy.market['high_prices'].copy(),
            rejection_width_growth=np.ones(3))
        return strategy

    def test_structural_stop_geometry_width_expansion_and_actual_target_cost(self):
        for side in ('long', 'short'):
            strategy = self.structural_example(side)
            signal = strategy.rejection_signal(2, side)
            self.assertIsNotNone(signal)
            self.assertAlmostEqual(signal[2]['signal_stop_distance'], 1.85)
            self.assertAlmostEqual(signal[2]['structure_stop_reference'], 98.15 if side=='long' else 101.85)
            strategy.f['rejection_width_growth'][2] = 1.6
            self.assertIsNone(strategy.rejection_signal(2, side))
            self.assertIsNone(self.structural_example(side, stop_atr_mult=1.).rejection_signal(2, side))
            # The mean is far enough away, but a small protective target is not.
            self.assertIsNone(self.structural_example(side, take_profit_r=.1).rejection_signal(2, side))
            self.assertIsNotNone(self.example(side, take_profit_r=.1).rejection_signal(2, side))

    def test_structural_next_open_uses_frozen_stop_and_known_open_only(self):
        for side in ('long', 'short'):
            for opening, target, reason in ((98., 102., 'entry_structure_distance_canceled'),
                                            (100., 100.1, 'entry_gap_canceled')):
                strategy = self.structural_example(side)
                if side=='short':
                    opening, target = 200-opening, 200-target
                strategy.market = {'open_prices': np.array([100., opening])}
                strategy.pending = dict(action='open', side=side, distance=1.85,
                    signal={'rejection_mean': target}, checks=dict(signal_atr=1.,
                        structure_stop_reference=98.15 if side=='long' else 101.85))
                strategy.diagnostics = Counter()
                self.assertEqual(list(strategy.on_open(SimpleNamespace(index=1))), [])
                self.assertIsNone(strategy.pending)
                self.assertEqual(strategy.diagnostics[reason], 1)

    def test_structural_features_are_causal_and_restart_after_gap(self):
        frame = candles()
        market = dict(warmup_offset=0, history_open_time_ns=np.arange(700)*900_000_000_000,
            **{'history_'+key+'_prices':frame[key.title()].to_numpy().copy() for key in ('low','high','close')})
        cfg = build_strategy_config(self.tune(use_rejection_structure=True, rejection_structure_lookback=3))
        full = prepare_rejection_features(market, cfg)
        prefix = prepare_rejection_features({k:v[:350] if isinstance(v,np.ndarray) else v for k,v in market.items()},cfg)
        for key in full:
            np.testing.assert_allclose(full[key][:350],prefix[key],equal_nan=True)
        self.assertAlmostEqual(full['rejection_structure_low'][300],market['history_low_prices'][298:301].min())
        market['history_open_time_ns'][400:] += 900_000_000_000
        gap = prepare_rejection_features(market,cfg)
        self.assertTrue(np.isnan(gap['rejection_structure_low'][400:402]).all())
        self.assertTrue(np.isfinite(gap['rejection_structure_low'][402]))
        self.assertTrue(np.isnan(gap['rejection_width_growth'][400:428]).all())

    def test_followthrough_waits_for_closed_break_and_conservative_reward_floor(self):
        strategy=self.structural_example(rejection_require_followthrough=True,stop_atr_mult=4.)
        self.assertIsNone(strategy.rejection_signal(2,'long'))
        for key,value in dict(open_prices=100.,close_prices=101.,low_prices=99.5,high_prices=101.5).items():
            strategy.market[key]=np.r_[strategy.market[key],value]
        for key,value in strategy.f.items():
            strategy.f[key]=np.r_[value,value[-1]]
        strategy.f['rejection_structure_low'][3]=99.5
        strategy.f['rejection_structure_high'][3]=101.5
        strategy.f['rejection_rsi'][3]=44.
        signal=strategy.rejection_signal(3,'long')
        self.assertTrue(signal[2]['followthrough_confirmed'])
        self.assertEqual(signal[2]['setup_bar'],2)
        strategy.market['close_prices'][3]=100.4
        self.assertIsNone(strategy.rejection_signal(3,'long'))
        strategy.market['close_prices'][3]=101.
        strategy.cfg=build_strategy_config({**strategy.cfg.__dict__,'use_reward_filter':True,'min_reward_r':.5})
        self.assertIsNotNone(strategy.rejection_signal(3,'long'))
        strategy.cfg=build_strategy_config({**strategy.cfg.__dict__,'rejection_reward_floor_atr':3.})
        self.assertIsNone(strategy.rejection_signal(3,'long'))

    def test_next_open_rechecks_costs_without_reading_current_high_low_close(self):
        for side in ('long', 'short'):
            strategy = self.example(side)
            strategy.market = {'open_prices': np.array([100., 101.8 if side == 'long' else 98.2])}
            strategy.pending = dict(action='open', side=side, distance=1.,
                signal={'rejection_mean': 102. if side == 'long' else 98.})
            strategy.diagnostics = Counter()
            self.assertEqual(list(strategy.on_open(SimpleNamespace(index=1))), [])
            self.assertIsNone(strategy.pending)
            self.assertEqual(strategy.diagnostics['entry_gap_canceled'], 1)

    def test_frozen_target_loss_timeout_and_directional_breakdown(self):
        strategy = self.example()
        strategy.entry_midpoint = 102.
        position = SimpleNamespace(side='long', entry_price=100., entry_index=0)
        strategy.market['close_prices'][2] = 102.1
        strategy.f['rejection_mean'][2] = 110.
        self.assertEqual(strategy.exit_reason(2, position), 'frozen_mean_exit')
        strategy.market['close_prices'][2] = 99.
        strategy.f['rejection_efficiency'][2] = .9
        strategy.f['rejection_drift_atr'][2] = -.3
        self.assertEqual(strategy.exit_reason(2, position), 'range_breakdown_exit')
        strategy.f['rejection_drift_atr'][2] = .3
        self.assertIsNone(strategy.exit_reason(2, position))
        strategy.market['close_prices'] = np.full(12, 99.)
        strategy.f = {key: np.full(12, .1 if key == 'rejection_efficiency' else 0.) for key in
                      ('rejection_efficiency', 'rejection_drift_atr')}
        strategy.f['atr'] = np.ones(12)
        self.assertEqual(strategy.exit_reason(11, position), 'stalled_reversion_exit')

    def test_indicator_prefix_prior_bands_and_gap_warmup(self):
        frame = candles()
        market = dict(warmup_offset=0, history_open_time_ns=np.arange(700)*900_000_000_000,
                      history_close_prices=frame.Close.to_numpy().copy())
        cfg = build_strategy_config(self.tune(rejection_efficiency_period=24))
        full = prepare_rejection_features(market, cfg)
        prefix = prepare_rejection_features({k: v[:350] if isinstance(v, np.ndarray) else v for k, v in market.items()}, cfg)
        for key in full:
            np.testing.assert_allclose(full[key][:350], prefix[key], equal_nan=True)
        market['history_close_prices'][400:] += 100
        changed = prepare_rejection_features(market, cfg)
        for key in ('rejection_mean', 'rejection_upper', 'rejection_lower', 'rejection_efficiency'):
            np.testing.assert_allclose(full[key][:401], changed[key][:401], equal_nan=True)
        market['history_open_time_ns'][400:] += 900_000_000_000
        gap = prepare_rejection_features(market, cfg)
        self.assertTrue(np.isnan(gap['rejection_efficiency'][400:425]).all())
        self.assertTrue(np.isfinite(gap['rejection_efficiency'][425]))

    def test_invalid_mode_risk_and_geometry_combinations(self):
        for extra in ({'leverage': 10}, {'use_oscillator_entry': True}, {'use_chop_filter': True},
            {'rejection_max_efficiency': .9}, {'rejection_close_fraction': 1.},
            {'rejection_cost_multiple': .5}, {'rejection_stall_bars': 96},
            {'bb_period': 4}, {'use_reward_filter': True, 'take_profit_r': 2., 'min_reward_r': 1.}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                build_strategy_config(self.tune(**extra))
        for extra in ({'rejection_stop_buffer_atr':0.}, {'rejection_structure_lookback':0},
                      {'rejection_width_growth_limit':.9}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                build_strategy_config(self.tune(use_rejection_structure=True,**extra))
        with self.assertRaises(ValueError):
            build_strategy_config({'use_rejection_structure':True})

    def test_real_fills_chart_frozen_target_and_optimizer_parity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root/'market.csv'
            candles().to_csv(data, index=False)
            tune = self.tune(bb_period=40, bb_std_mult=1.25, stop_atr_mult=2.,
                rejection_efficiency_period=24, rejection_max_efficiency=1.,
                rejection_escape_efficiency=1., max_mean_drift_atr=100., max_adx=100.,
                rejection_rsi_limit=49., rejection_close_fraction=.5,
                rejection_cost_multiple=1., min_target_percent=.15, rejection_stall_bars=24)
            result = plugin.run(tune, 0, 700, data_file=data, output_dir=root/'report', trace=True)
            expected = plugin.run({**tune, 'optimize': True}, 0, 700, data_file=data)
            for key in ('closed_trades', 'total_profit_percent', 'maximum_drawdown', 'final_balance'):
                self.assertEqual(result[key], expected[key], key)
            opens = {event['trade_id']: event for event in result['events'] if event['kind'] == 'open'}
            self.assertTrue(opens)
            for entry in opens.values():
                self.assertEqual(entry['bar'], entry['signal']['bar']+1)
                self.assertEqual(entry['position']['leverage'], 5.)
                self.assertGreaterEqual(entry['checks']['target_distance_percent'], entry['checks']['required_target_percent'])
            for event in result['events']:
                if event['kind'] == 'close' and event['reason'] == 'frozen_mean_exit':
                    entry = opens[event['trade_id']]
                    target = entry['checks']['frozen_reversion_mean']
                    close = event['signal']['signal_close']
                    self.assertGreaterEqual((1 if event['side'] == 'long' else -1)*(close-target), 0)
            payload = json.loads(Path(result['chart_data_file']).read_text(encoding='utf-8'))
            names = {name for panel in payload['panels'] for name in panel['series']}
            self.assertTrue({'rejection_rsi', 'rejection_efficiency', 'rejection_drift_atr'} <= names)
            self.assertTrue(any(v is not None for v in payload['overlays']['frozen_reversion_target']))

    def test_vector_masks_preserve_scalar_fills_and_financial_results(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)/'market.csv'
            candles(1200).to_csv(data, index=False)
            for mode in (0., .75):
                tune = self.tune(optimize=True, bb_period=40, bb_std_mult=1.25, stop_atr_mult=2.,
                    rejection_rsi_period=14, rejection_rsi_limit=49., max_adx=100.,
                    rejection_max_efficiency=1., rejection_escape_efficiency=1.,
                    max_mean_drift_atr=100., rejection_cost_multiple=1.,
                    min_target_percent=.15, rejection_close_fraction=.5,
                    use_reward_filter=False, min_reward_r=1., take_profit_r=mode)
                vector = plugin.run(tune, 0, 1200, data_file=data, trace=True)
                with patch.object(plugin.RangeReversionStrategy, 'prepare_rejection_masks', lambda self: None):
                    scalar = plugin.run(tune, 0, 1200, data_file=data, trace=True)
                for key in ('total_profit_percent', 'closed_trades', 'maximum_drawdown', 'final_balance'):
                    self.assertEqual(vector[key], scalar[key], (mode, key))
                events = lambda result: [(e['kind'], e['bar'], e['side'], e['price'], e['reason']) for e in result['events']]
                self.assertEqual(events(vector), events(scalar))
                self.assertGreater(vector['closed_trades'], 0)

    def test_structural_public_engine_stop_chart_and_scalar_vector_parity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root/'market.csv'
            candles(1200).to_csv(data,index=False)
            for target,follow in ((0.,False),(1.,False),(0.,True),(1.,True)):
                tune = self.tune(use_rejection_structure=True, rejection_structure_lookback=2,
                    rejection_stop_buffer_atr=.25, rejection_width_growth_limit=99.,
                    bb_period=40,bb_std_mult=1.25,stop_atr_mult=5.,
                    rejection_rsi_period=14,rejection_rsi_limit=49.,max_adx=100.,
                    rejection_max_efficiency=1.,rejection_escape_efficiency=1.,
                    max_mean_drift_atr=100.,rejection_cost_multiple=1.,
                    min_target_percent=.15,rejection_close_fraction=.5,
                    use_reward_filter=True,min_reward_r=1.,take_profit_r=target)
                tune.update(rejection_require_followthrough=follow,rejection_reward_floor_atr=1. if follow else 0.)
                vector = plugin.run({**tune,'optimize':True},0,1200,data_file=data,trace=True)
                with patch.object(plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
                    scalar = plugin.run({**tune,'optimize':True},0,1200,data_file=data,trace=True)
                keys = ('closed_trades','total_profit_percent','maximum_drawdown','final_balance')
                for key in keys:
                    self.assertEqual(vector[key],scalar[key],(target,key))
                events = lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in r['events']]
                self.assertEqual(events(vector),events(scalar))
                self.assertGreater(vector['closed_trades'],0)
                for event in vector['events']:
                    if event['kind']=='open':
                        self.assertAlmostEqual(event['result']['stop'],event['checks']['structure_stop_reference'],places=10)
                        self.assertEqual(event['position']['leverage'],5.)
                        self.assertEqual(event['bar'],event['signal']['bar']+1)
                if target==0. and follow:
                    normal = plugin.run(tune,0,1200,data_file=data,output_dir=root/'report')
                    for key in keys:
                        self.assertEqual(vector[key],normal[key],key)
                    payload=json.loads(Path(normal['chart_data_file']).read_text(encoding='utf-8'))
                    panels={key for panel in payload['panels'] for key in panel['series']}
                    self.assertIn('rejection_width_growth',panels)
                    self.assertIn('rejection_long_invalidation',payload['overlays'])


if __name__ == '__main__':
    unittest.main()
