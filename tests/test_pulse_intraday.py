import unittest
from pulse_daily import DailySession, DAY_NS
from pulse_entries import retest_status
from pulse_strategy_config import build_strategy_config
from tests import test_pulse_strategy as helpers


class DailyTests(unittest.TestCase):
    def test_limits_latch_and_reset_at_midnight(self):
        daily = DailySession(build_strategy_config(dict(daily_loss_limit_percent=1,
                            stop_after_daily_target=True)), DAY_NS)
        daily.begin(0, 1000)
        self.assertEqual(daily.observe(1011), 'daily_target_exit')
        self.assertEqual(daily.observe(1000), 'daily_target_exit')
        daily.begin(DAY_NS, 1000)
        self.assertIsNone(daily.entry_block())
        self.assertEqual(daily.observe(989), 'daily_loss_exit')
        self.assertEqual(daily.observe(1000), 'daily_loss_exit')

    def test_report_includes_idle_days_but_excludes_partial_days(self):
        daily = DailySession(build_strategy_config(), DAY_NS // 2)
        daily.begin(0, 1000)
        daily.observe(1020)
        daily.begin(DAY_NS // 2, 1020)
        daily.observe(1020)
        daily.begin(DAY_NS, 1020)
        daily.begin(DAY_NS * 3 // 2, 1020)
        daily.begin(DAY_NS * 2, 1020)
        metrics = daily.metrics()
        self.assertEqual(metrics['daily_complete_days'], 2)
        self.assertEqual(metrics['daily_observed_days'], 3)
        self.assertEqual(metrics['daily_target_close_ratio'], .5)
        self.assertEqual(metrics['daily_average_entries'], 0)

    def test_entry_cap_is_not_an_exit(self):
        daily = DailySession(build_strategy_config(dict(max_entries_per_day=1)), DAY_NS)
        daily.begin(0, 1000)
        daily.row['entries'] = 1
        self.assertEqual(daily.entry_block(), 'daily_entry_limit')
        self.assertIsNone(daily.observe(1000))

    def test_retest_expiry_invalidation_and_mirrored_confirmation(self):
        for side in ('long', 'short'):
            setup = dict(side=side, bar=5, bars=3, boundary=100, atr=2,
                         tolerance_atr=.25, failure_atr=.5)
            sign = 1 if side == 'long' else -1
            self.assertEqual(retest_status(setup, 5, 100, 101, 99, 100.5), 'waiting')
            self.assertEqual(retest_status(setup, 6, 100, 101, 99, 100 + sign*.5), 'confirmed')
            self.assertEqual(retest_status(setup, 6, 100, 102, 98, 100 - sign*2), 'invalidated')
            self.assertEqual(retest_status(setup, 9, 100, 101, 99, 100 + sign*.5), 'expired')


class IntradayTests(unittest.TestCase):
    setUp = helpers.PulseTests.setUp
    tearDown = helpers.PulseTests.tearDown
    run_frame = helpers.PulseTests.run_frame
    events = helpers.PulseTests.events

    def test_confirmation_waits_for_two_closes(self):
        result = self.run_frame(tune={'entry_confirmation_bars': 2})
        self.assertEqual(self.events(result, 'signal')[0]['bar'], 22)
        self.assertEqual(self.events(result, 'entry')[0]['bar'], 23)

    def test_retest_next_open_both_sides_and_future_independence(self):
        for mirrored in (False, True):
            frame = helpers.candles()
            frame.loc[22, ['Open','High','Low','Close']] = [102,102.2,100.9,101.5]
            frame.loc[23, ['Open','High','Low','Close']] = [101.1,102,101,101.8]
            if mirrored:
                old = frame.copy()
                frame['Open'], frame['Close'] = 200-old.Open, 200-old.Close
                frame['High'], frame['Low'] = 200-old.Low, 200-old.High
            tune = {'entry_retest_bars': 5}
            result = self.run_frame(frame, tune=tune)
            self.assertEqual(self.events(result, 'retest_setup')[0]['bar'], 21)
            self.assertEqual(self.events(result, 'signal')[0]['bar'], 23)
            self.assertEqual(self.events(result, 'entry')[0]['bar'], 24)
            frame.loc[30:, ['Open','High','Low','Close']] = [200,210,190,205]
            changed = self.run_frame(frame, tune=tune)
            self.assertEqual([e for e in result['events'] if e['bar'] <= 25],
                             [e for e in changed['events'] if e['bar'] <= 25])

    def test_daily_loss_exits_at_next_open(self):
        result = self.run_frame(tune={'daily_loss_limit_percent': .001,
                                     'fee_rate': .001, 'max_hold_bars': 50})
        signal = self.events(result, 'daily_limit_signal')[0]
        exit_event = self.events(result, 'exit')[0]
        self.assertEqual(exit_event['reason'], 'daily_loss_exit')
        self.assertEqual(exit_event['bar'], signal['bar'] + 1)
        self.assertEqual(len(self.events(result, 'entry')), 1)

    def test_cost_filter_rejects_uneconomic_target(self):
        result = self.run_frame(tune={'min_reward_cost_ratio': 100,
                                     'take_profit_r': 1, 'fee_rate': .001})
        self.assertFalse(self.events(result, 'entry'))
        self.assertGreater(result['diagnostics']['reward_cost_filter'], 0)

    def test_losing_trade_cooldown_and_daily_cap_block_reentry(self):
        frame = helpers.candles()
        frame.loc[26, ['Open','High','Low','Close']] = [110,111,108,109]
        frame.loc[27:, ['Open','High','Low','Close']] = [112,113,111,112]
        tune = {'enable_short':False, 'fee_rate':.001}
        baseline = self.run_frame(frame, tune=tune)
        self.assertEqual(len(self.events(baseline, 'entry')), 2)
        for control in ({'loss_cooldown_bars':30}, {'max_entries_per_day':1}):
            result = self.run_frame(frame, tune={**tune, **control})
            self.assertEqual(len(self.events(result, 'entry')), 1)

    def test_retest_is_cancelled_across_missing_candles(self):
        frame = helpers.candles()
        frame.loc[23:, 'Open time'] += helpers.pd.Timedelta(minutes=1)
        frame.loc[23:, 'Close time'] += helpers.pd.Timedelta(minutes=1)
        result = self.run_frame(frame, tune={'entry_retest_bars':5})
        self.assertTrue(self.events(result, 'retest_setup'))
        self.assertFalse(self.events(result, 'entry'))

    def test_trend_exit_is_confirmed_and_next_open(self):
        frame = helpers.candles()
        frame.loc[23:, ['Open','High','Low','Close']] = [100,101,99,100]
        result = self.run_frame(frame, tune={'trend_ma_bars':5, 'trend_exit_confirm_bars':2,
                                             'stop_atr_mult':20, 'max_hold_bars':50})
        signal = self.events(result, 'trend_exit_signal')[0]
        event = self.events(result, 'exit')[0]
        self.assertEqual(signal['bar'], 24)
        self.assertEqual((event['bar'], event['reason']), (25, 'trend_reversal_exit'))
