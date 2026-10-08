import json
from dataclasses import asdict
from pathlib import Path
import unittest

from pulse_entries import entry_execution_reason
from pulse_strategy_config import build_strategy_config, side_value, PARAMETER_PROFILES, validate_parameter_grid
from tests import test_pulse_strategy as helpers


class EntryExecutionTests(unittest.TestCase):
    def check(self, opening, side='long', fee=0., slip=0., **tune):
        cfg = build_strategy_config(tune)
        settings = {key: side_value(cfg, side, key) for key in (
            'breakout_buffer_atr', 'max_entry_gap_atr', 'max_breakout_distance_atr',
            'min_atr_cost_ratio', 'min_reward_cost_ratio', 'take_profit_r')}
        sign = 1 if side == 'long' else -1
        pending = dict(side=side, boundary=100., atr=2., signal_close=100+sign, distance=4.)
        return entry_execution_reason(pending, opening, settings, fee, slip)

    def test_boundary_and_buffer_revalidated_for_both_sides(self):
        for side, sign in [('long', 1), ('short', -1)]:
            for price in (100, 100-sign):
                self.assertEqual(self.check(price, side, slip=.01), 'entry_boundary_filter')
            self.assertEqual(self.check(100+sign*.4, side, breakout_buffer_atr=.25), 'entry_boundary_filter')
            self.assertIsNone(self.check(100+sign, side))

    def test_chase_distance_uses_fill_and_directional_override(self):
        self.assertEqual(self.check(101, slip=.001, max_breakout_distance_atr=.5), 'entry_extension_filter')
        self.assertEqual(self.check(99, 'short', slip=.001, max_breakout_distance_atr=.5), 'entry_extension_filter')
        self.assertIsNone(self.check(101, slip=.001, max_breakout_distance_atr=.5, long_max_breakout_distance_atr=1.))
        self.assertEqual(self.check(102, max_entry_gap_atr=.25), 'entry_gap_filter')

    def test_cost_and_reward_apply_to_single_timeframe_too(self):
        self.assertEqual(self.check(110, fee=.005, min_atr_cost_ratio=2), 'entry_cost_filter')
        self.assertEqual(self.check(110, fee=.005, min_reward_cost_ratio=4, take_profit_r=1), 'entry_reward_cost_filter')
        self.assertIsNone(self.check(110, fee=0., min_reward_cost_ratio=4, take_profit_r=1))

    def test_entry_profile_is_valid_and_leaves_exits_and_sizing_fixed(self):
        grid = PARAMETER_PROFILES['entries']
        validate_parameter_grid(grid)
        for side in ('long', 'short'):
            self.assertIn(side+'_entry_retest_bars', grid)
            self.assertNotIn(side+'_leverage', grid)
            self.assertNotIn(side+'_stop_atr_mult', grid)
        preset = json.loads((Path(__file__).resolve().parents[1]/'strategies/pulse/presets/pulse_entry_quality_v3.json').read_text())
        self.assertEqual(set(preset), set(asdict(build_strategy_config())))
        build_strategy_config(preset)


class EntryIntegrationTests(unittest.TestCase):
    setUp = helpers.PulseTests.setUp
    tearDown = helpers.PulseTests.tearDown
    run_frame = helpers.PulseTests.run_frame
    events = helpers.PulseTests.events

    def test_return_inside_channel_cancels_next_open_even_if_candle_recovers(self):
        for mirrored in (False, True):
            frame = helpers.candles()
            frame.loc[22, ['Open', 'High', 'Low', 'Close']] = [100., 111., 99., 110.]
            if mirrored:
                old = frame.copy()
                frame['Open'], frame['Close'] = 200-old.Open, 200-old.Close
                frame['High'], frame['Low'] = 200-old.Low, 200-old.High
            result = self.run_frame(frame)
            self.assertFalse(any(e['bar']==22 for e in self.events(result, 'entry')))
            rejects = [e for e in self.events(result, 'entry_rejected') if e['bar']==22]
            self.assertEqual(rejects[0]['reason'], 'entry_boundary_filter')
            self.assertEqual(rejects[0]['signal_bar'], 21)

    def test_next_open_extension_is_checked_against_frozen_signal_channel(self):
        result = self.run_frame(tune={'max_breakout_distance_atr': 1.})
        self.assertTrue(any(e['bar']==21 for e in self.events(result, 'signal')))
        self.assertFalse(any(e['bar']==22 for e in self.events(result, 'entry')))
        self.assertTrue(any(e['bar']==22 and e['reason']=='entry_extension_filter'
                            for e in self.events(result, 'entry_rejected')))

    def test_entry_decision_does_not_read_entry_candle_close(self):
        frame = helpers.candles()
        baseline = self.run_frame(frame)
        frame.loc[22, ['High', 'Close']] = [130., 125.]
        changed = self.run_frame(frame)
        self.assertEqual(self.events(baseline, 'entry')[0], self.events(changed, 'entry')[0])
