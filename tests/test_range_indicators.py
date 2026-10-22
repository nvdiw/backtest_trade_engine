"""Numerical indicator references, causality and actual chart integration."""
import json
import math
from pathlib import Path
import tempfile
import unittest
from collections import Counter
from types import SimpleNamespace

import numpy as np

from indicators import stochastic_oscillator, choppiness_index
from strategies.range_reversion.config import build_strategy_config
from strategies.range_reversion.features import prepare_oscillator_features
from strategies.range_reversion import strategy as plugin
from tests.test_research_strategies import candles


class RangeIndicatorTests(unittest.TestCase):
    def test_stochastic_matches_hand_calculated_windows_and_smoothing(self):
        high, low, close = [11, 13, 12, 14, 15, 13], [9, 10, 8, 11, 10, 9], [10, 12, 9, 13, 12, 10]
        # Raw three-bar values: 20, 250/3, 400/7, 100/6.
        raw = [20., 100*5/6, 100*4/7, 100/6]
        k, d = stochastic_oscillator(high, low, close, 3, 2, 2)
        expected_k = [(raw[i]+raw[i+1])/2 for i in range(3)]
        np.testing.assert_allclose(k[3:], expected_k)
        np.testing.assert_allclose(d[4:], [(expected_k[0]+expected_k[1])/2, (expected_k[1]+expected_k[2])/2])
        self.assertTrue(np.isnan(k[:3]).all())
        self.assertTrue(np.isnan(d[:4]).all())

    def test_choppiness_matches_true_range_reference_and_flat_conventions(self):
        high, low, close = [11, 13, 12, 14], [9, 10, 8, 11], [10, 12, 9, 13]
        # TR = 2, 3, 4, 5; last three sum=12, highest-lowest=6.
        actual = choppiness_index(high, low, close, 3)
        self.assertAlmostEqual(actual[-1], 100*math.log10(12/6)/math.log10(3))
        self.assertTrue(np.isnan(actual[:2]).all())
        flat = np.ones(12)*100
        k, d = stochastic_oscillator(flat, flat, flat, 3, 2, 2)
        np.testing.assert_allclose(k[3:], 50)
        np.testing.assert_allclose(d[4:], 50)
        np.testing.assert_allclose(choppiness_index(flat, flat, flat, 3)[2:], 100)
        self.assertEqual(len(choppiness_index([], [], [], 3)), 0)
        for function in (stochastic_oscillator, choppiness_index):
            with self.assertRaises(ValueError):
                function(high, low, close, True)

    def test_feature_prefix_and_gap_restart(self):
        frame = candles()
        market = dict(warmup_offset=0, history_open_time_ns=np.arange(700)*900_000_000_000)
        for key in ('high', 'low', 'close'):
            market['history_'+key+'_prices'] = frame[key.title()].to_numpy()
        cfg = build_strategy_config({'use_oscillator_entry': True})
        full = prepare_oscillator_features(market, cfg)
        prefix = prepare_oscillator_features({k: v[:350] if isinstance(v, np.ndarray) else v for k, v in market.items()}, cfg)
        for key in full:
            np.testing.assert_allclose(full[key][:350], prefix[key], equal_nan=True)
        market['history_open_time_ns'][400:] += 900_000_000_000
        gap = prepare_oscillator_features(market, cfg)
        self.assertTrue(np.isnan(gap['choppiness'][400:495]).all())
        self.assertTrue(np.isnan(gap['stoch_d'][400:417]).all())
        self.assertTrue(np.isfinite(gap['choppiness'][495]))

    def test_symmetric_oscillator_turn_and_choppiness_gate(self):
        for side in ('long', 'short'):
            strategy = plugin.create_strategy(build_strategy_config({
                'use_oscillator_entry': True, 'use_chop_filter': True}))
            strategy.market = {'close_prices': np.array([100., 96., 97.] if side == 'long' else [100., 104., 103.])}
            strategy.f = dict(atr=np.ones(3), bb_middle=np.full(3, 100.),
                entry_lower=np.full(3, 98.), entry_upper=np.full(3, 102.),
                stoch_k=np.array([40., 10., 20.] if side == 'long' else [60., 90., 80.]),
                stoch_d=np.array([40., 15., 18.] if side == 'long' else [60., 85., 82.]),
                choppiness=np.full(3, 55.))
            self.assertEqual(strategy.signal_for_side(2, side)[:2], (side, 'stochastic_range_turn'))
            strategy.f['choppiness'][-1] = 30.
            self.assertIsNone(strategy.signal_for_side(2, side))

    def test_opening_gap_cancels_oscillator_entry_without_future_candle_access(self):
        for side in ('long', 'short'):
            strategy = plugin.create_strategy(build_strategy_config({'use_oscillator_entry': True}))
            # Only the known opening is exposed, deliberately no current H/L/C.
            strategy.market = {'open_prices': np.array([100., 101. if side == 'long' else 99.])}
            strategy.pending = dict(action='open', side=side, distance=2., signal={'bb_middle': 100.})
            strategy.diagnostics = Counter()
            self.assertEqual(list(strategy.on_open(SimpleNamespace(index=1))), [])
            self.assertIsNone(strategy.pending)
            self.assertEqual(strategy.diagnostics['entry_gap_canceled'], 1)

    def test_invalid_new_mode_combinations_are_rejected(self):
        for tune in ({'use_chop_filter': True}, {'stoch_extreme': 50.}, {'chop_period': 1},
            {'use_oscillator_entry': True, 'use_box_entry': True},
            {'use_oscillator_entry': True, 'use_range_filter': True}):
            with self.subTest(tune=tune), self.assertRaises(ValueError):
                build_strategy_config(tune)

    def test_oscillator_chart_contains_real_series_and_financial_parity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root/'candles.csv'
            candles().to_csv(data, index=False)
            tune = dict(use_oscillator_entry=True, use_chop_filter=True, min_choppiness=20.,
                chop_period=48, bb_period=60, stoch_period=14, stoch_smooth=1,
                entry_band_fraction=.25, min_target_percent=.15)
            result = plugin.run(tune, 0, 700, data_file=data, output_dir=root/'report', trace=True)
            expected = plugin.run({**tune, 'optimize': True}, 0, 700, data_file=data)
            for key in ('closed_trades', 'total_profit_percent', 'maximum_drawdown', 'final_balance'):
                self.assertEqual(result[key], expected[key], key)
            self.assertGreater(result['closed_trades'], 0)
            payload = json.loads(Path(result['chart_data_file']).read_text(encoding='utf-8'))
            panels = {panel['title']: panel['series'] for panel in payload['panels']}
            self.assertIn('Stochastic K / D', panels)
            self.assertIn('Choppiness (filter)', panels)
            self.assertIn('entry_lower', payload['overlays'])
            k = panels['Stochastic K / D']['stoch_k']
            self.assertEqual(len(k), 700)
            self.assertTrue(any(value is not None for value in k))
            for event in result['events']:
                if event['kind'] == 'open':
                    self.assertEqual(event['bar'], event['signal']['bar']+1)
                    self.assertEqual(event['position']['leverage'], 5.)


if __name__ == '__main__':
    unittest.main()
