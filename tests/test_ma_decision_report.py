import unittest

from strategies.ma.config import build_ma_strategy_config, directional_config
from strategies.ma.presentation import fill_recorder, rsi_exit_decision, scale_decision, score_decision
from strategy_contract import AccountSnapshot, ExecutionReceipt, PositionSnapshot, StrategyContext


class MADecisionReportTests(unittest.TestCase):
    def test_scored_reasons_use_directional_phase_periods_and_exact_thresholds(self):
        config = directional_config(build_ma_strategy_config({
            'long_ema_16_period': 8, 'long_ma_50_period': 25,
            'long_exit_ema_16_period': 11, 'long_exit_ma_50_period': 20,
            'long_loss_exit_pct_2': .025,
        }), 'long')
        entry = score_decision([('ema_alignment', 6), ('late_entry', -1.5)], 4.5, 4.25,
                               'long', config, phase='entry')
        exit = score_decision([('ema_alignment', 0), ('loss_2', 5)], 5, 5,
                              'long', config, phase='exit')
        self.assertIn('EMA(8) بالاتر از MA(25)', entry['components'][0]['label'])
        self.assertEqual(entry['components'][1]['points'], -1.5)
        self.assertEqual(entry['threshold'], 4.25)
        self.assertIn('EMA(11) پایین‌تر از MA(20)', exit['components'][0]['label'])
        self.assertEqual(exit['components'][0]['points'], 0)
        self.assertIn('2.5%', exit['components'][1]['label'])

    def test_batch_close_keeps_one_execution_and_one_pnl_per_trade_id(self):
        config = directional_config(build_ma_strategy_config(), 'short')
        decision = score_decision([('loss_1', 7), ('ema_slope', 2)], 9, 8,
                                  'short', config, phase='exit')
        decision.update(trigger_trade_id='ma_strategy_0001', batch_size=2)
        events = []
        record = fill_recorder({}, events)
        account = AccountSnapshot(1000, 1000, 1000, 0, 0, True, 0, 0)
        ctx = StrategyContext(3, '2026-01-01 00:59:59', account, ())
        for number, pnl in enumerate((-18.75, 8.25), 1):
            position = PositionSnapshot(f'ma_strategy_{number:04d}', 'short', 100, 1, 20,
                                        20, 5, 1, 'ma_strategy', '2026-01-01 00:30:00')
            record(ExecutionReceipt(ctx, {
                'profit': pnl, 'close_price': 105, 'close_time_value': '2026-01-01 01:00:00',
            }, position), 'close', 4, decision, signal_bar=3)
        first, second = events
        self.assertEqual([e['result']['profit'] for e in events], [-18.75, 8.25])
        self.assertEqual(second['signal_time'], '2026-01-01 00:59:59')
        self.assertEqual(second['execution_time'], '2026-01-01 01:00:00')
        self.assertNotIn('ma_strategy_0002', first['tooltip'])
        self.assertEqual(second['tooltip'].count('EXECUTION DETAILS'), 1)
        self.assertEqual(second['decision']['trigger_trade_id'], first['trade_id'])

    def test_rule_exit_and_scale_retain_their_actual_conditions(self):
        exit = rsi_exit_decision('short', 30, .035, .02, rsi_hit=False, target_hit=True, stop_hit=False)
        self.assertEqual([r['code'] for r in exit['components']], ['take_profit'])
        self.assertNotIn('score', exit)
        config = directional_config(build_ma_strategy_config({
            'short_profit_scale_entry_filter_enabled': True, 'short_profit_scale_entry_min_score': 2,
        }), 'short')
        scale = scale_decision('profit', 'short', config, [('momentum', 1), ('volume', 2)], 3)
        self.assertEqual(scale['kind'], 'scale_profit')
        self.assertEqual(scale['score'], 3)
        self.assertEqual([rule.get('points') for rule in scale['components']], [None, 1, 2])


if __name__ == '__main__':
    unittest.main()
