"""End-to-end oscillator target intent through the shared execution engine."""
from pathlib import Path
import tempfile
import unittest

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config
from tests.test_research_strategies import candles


class RangeProtectiveTargetTests(unittest.TestCase):
    def tune(self):
        return dict(use_oscillator_entry=True, use_reward_filter=True, min_reward_r=1.,
            use_chop_filter=False, bb_period=60, stoch_period=14, stoch_smooth=1,
            entry_band_fraction=.25, min_target_percent=.15, take_profit_r=.75)

    def test_target_requires_supported_mode_and_covered_reward(self):
        cfg = build_strategy_config(self.tune())
        self.assertEqual(cfg.take_profit_r, .75)
        self.assertEqual(cfg.leverage, 5.)
        for tune in ({'take_profit_r': .75}, {**self.tune(), 'min_reward_r': .5},
                     {**self.tune(), 'leverage': 10}):
            with self.subTest(tune=tune), self.assertRaises(ValueError):
                build_strategy_config(tune)

    def test_shared_engine_fills_protective_targets_and_accounts_costs(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'market.csv'
            candles().to_csv(path, index=False)
            result = plugin.run({**self.tune(), 'optimize': True}, 0, 700, data_file=path, trace=True)
            opens = [event for event in result['events'] if event['kind'] == 'open']
            closes = [event for event in result['events'] if event['kind'] == 'close']
            self.assertTrue(opens)
            self.assertTrue(any('target' in event['reason'] for event in closes))
            for entry in opens:
                self.assertEqual(entry['position']['leverage'], 5.)
                self.assertEqual(entry['bar'], entry['signal']['bar']+1)
                direction = 1 if entry['side'] == 'long' else -1
                self.assertAlmostEqual(direction*(entry['target']-entry['price'])/entry['initial_distance'], .75)
            for close in closes:
                self.assertGreater(close['result']['total_fee'], 0)

    def test_same_bar_stop_and_target_collision_is_stop_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            frame = candles()
            original = root/'original.csv'
            frame.to_csv(original, index=False)
            tune = {**self.tune(), 'optimize': True}
            base = plugin.run(tune, 0, 700, data_file=original, trace=True)
            first = next(event for event in base['events'] if event['kind'] == 'open')
            bar = first['bar']
            frame.loc[bar, 'High'] = max(frame.loc[bar, 'High'], first['stop'], first['target'])+1
            frame.loc[bar, 'Low'] = min(frame.loc[bar, 'Low'], first['stop'], first['target'])-1
            changed = root/'collision.csv'
            frame.to_csv(changed, index=False)
            result = plugin.run(tune, 0, 700, data_file=changed, trace=True)
            entry = next(event for event in result['events'] if event['kind'] == 'open')
            close = next(event for event in result['events'] if event['kind'] == 'close')
            self.assertEqual(entry['bar'], bar)
            self.assertEqual(close['bar'], bar)
            self.assertEqual(entry['trade_id'], close['trade_id'])
            self.assertIn('stop', close['reason'])
            self.assertLess(close['result']['profit'], 0)


if __name__ == '__main__':
    unittest.main()
