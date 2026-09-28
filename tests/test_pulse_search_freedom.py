import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
import optimize
from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy
from pulse_features import rolling_features
from tests.test_pulse_strategy import PulseTests, candles

class SearchFreedomTests(unittest.TestCase):
    def test_profile_bounds_override_continuous_refinement(self):
        grid = {'long_breakout_lookback_bars': [15, 30], 'long_stop_atr_mult': [1., 2.], 'enable_short': [True]}
        def sample():
            g = SmartCandidateGenerator(grid, seed=7, continuous_refinement=True,
                refinement_round=8, strategy_adapter=resolve_strategy('pulse'))
            return g.generate_auto(100, elites=[{'params':g.baseline}])
        values = sample()
        self.assertEqual(values, sample())
        self.assertEqual(len({tuple(p.values()) for p in values}), 4)
        self.assertTrue(all(p['long_breakout_lookback_bars'] in [15, 30] and p['long_stop_atr_mult'] in [1., 2.] for p in values))
        self.assertTrue(all(resolve_strategy('pulse').validate_candidate(p) for p in values))
        self.assertTrue(all(p['enable_short'] is True for p in values))

    def test_discrete_search_stays_in_grid(self):
        grid = {'long_breakout_lookback_bars':[5,15,30]}
        g = SmartCandidateGenerator(grid, strategy_adapter=resolve_strategy('pulse'))
        self.assertEqual({p['long_breakout_lookback_bars'] for p in g.generate(20)}, {5,15,30})

    def test_rate_scales_with_timeframe_and_resume(self):
        state = {'optimizer_features': {'minimum_trades_per_day':10},
                 'config':{'strategy':'pulse_strategy:pulse_strategy','ranges':{'final':[0,1440]}}}
        for per_day in (1440,96):
            with patch.object(optimize, '_ACTIVE_CANDLES_PER_YEAR', 365.25*per_day):
                self.assertEqual(optimize.daily_trade_requirement(state,per_day),10)
                self.assertEqual(optimize.daily_trade_requirement(state,per_day*3),30)
        with patch.object(optimize, '_ACTIVE_CANDLES_PER_YEAR', 365.25*1440):
            record={'params':{},'range_candles':14400,'result':{'closed_trades':99,'long_trades':40,'short_trades':59},'objective_score':20}
            state['config']['ranges']['final']=[0,14400]
            optimize._gate_auto_records([record],state,{})
            self.assertIsNone(record['objective_score'])
            self.assertEqual(record['learning_source'],'insufficient_trade_frequency')
        args=optimize.build_parser().parse_args(['--strategy','pulse'])
        resume_state={'config':{'strategy':'pulse_strategy:pulse_strategy'},
                      'optimizer_features':state['optimizer_features']}
        optimize._restore_auto_resume_args(args,resume_state)
        self.assertEqual(args.auto_min_trades_per_day,10)

class FlexibleChannelTests(unittest.TestCase):
    setUp=PulseTests.setUp
    tearDown=PulseTests.tearDown
    run_frame=PulseTests.run_frame
    events=PulseTests.events

    def test_earlier_close_breakout_and_causality(self):
        frame=candles()
        frame.loc[21,['High','Close']]=[101.,100.5]
        frame.loc[22:,['Open','High','Low','Close']]=[100.5,101.,100.,100.5]
        old=self.run_frame(frame)
        new=self.run_frame(frame,tune={'breakout_channel_wick_weight':0.})
        self.assertFalse(self.events(old,'entry'))
        self.assertEqual(self.events(new,'entry')[0]['bar'],22)
        frame.loc[40:,['Open','High','Low','Close']]=[200.,201.,199.,200.]
        future=self.run_frame(frame,tune={'breakout_channel_wick_weight':0.})
        self.assertEqual([e for e in new['events'] if e['bar']<40], [e for e in future['events'] if e['bar']<40])

    def test_directional_channels_and_invalid_weights(self):
        frame=candles()
        u,l,_,_=rolling_features(frame.High.to_numpy(), frame.Low.to_numpy(), frame.Close.to_numpy(),
            pd.to_datetime(frame['Open time']).array.asi8,20,20,wick_long=0.,wick_short=1.)
        self.assertEqual(u[21],100.)
        self.assertEqual(l[21],99.)
        for value in (-.1,1.1):
            with self.assertRaises(ValueError):
                resolve_strategy('pulse').default_values({'breakout_channel_wick_weight':value})

if __name__=='__main__':
    unittest.main()
