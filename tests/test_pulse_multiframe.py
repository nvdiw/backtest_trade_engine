import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
import pandas as pd

import optimize
from market_data import clear_market_data_cache
from pulse_strategy import pulse_strategy, _FEATURE_CACHE
from pulse_strategy_config import build_strategy_config
from trade_engine import TradeEngine


def market_frame(rows=550):
    times=pd.date_range('2025-01-01',periods=rows,freq='1min')
    price=100+(np.arange(rows)//5)*.02
    price[300:305]=103
    price[305:]=103.2
    return pd.DataFrame({'Open time':times,'Close time':times+pd.Timedelta(minutes=1)-pd.Timedelta(milliseconds=1),
        'Open':price,'High':price+.1,'Low':price-.1,'Close':price,'Volume':1.})


class MultiFrameTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        self.path=self.root/'candles.csv'
        self.tune=dict(optimize=True,signal_timeframe_minutes=5,signal_ema_period=50,
                       max_hold_minutes=120,breakout_lookback_bars=20,stop_atr_mult=2,
                       take_profit_r=2,min_reward_cost_ratio=4,fee_rate=0.,slippage_rate=0.)

    def tearDown(self):
        clear_market_data_cache(); TradeEngine.load_market_data.cache_clear();_FEATURE_CACHE.clear()
        self.temp.cleanup()

    def run_frame(self,frame=None,**kwargs):
        frame=market_frame() if frame is None else frame
        frame.to_csv(self.path,index=False)
        clear_market_data_cache();TradeEngine.load_market_data.cache_clear();_FEATURE_CACHE.clear()
        tune={**self.tune,**kwargs.pop('tune',{})}
        return pulse_strategy(tune,kwargs.pop('start',0),len(frame),data_file=self.path,
                              timeframe='1m',trace=True,**kwargs)

    def events(self,result,kind):
        return [e for e in result['events'] if e['kind']==kind]

    def test_five_minute_confirmation_then_next_minute_fill_both_sides(self):
        for short in (False,True):
            frame=market_frame()
            if short:
                old=frame.copy()
                frame.Open,frame.Close=200-old.Open,200-old.Close
                frame.High,frame.Low=200-old.Low,200-old.High
            result=self.run_frame(frame)
            signal=self.events(result,'signal')[0];entry=self.events(result,'entry')[0]
            self.assertEqual((signal['bar'],entry['bar']),(304,305))
            self.assertEqual(entry['side'],'short' if short else 'long')
            self.assertAlmostEqual(entry['signal_atr'], (19*.2+1.92)/20)
            self.assertEqual(result['signal_timeframe'],'5m')
            self.assertEqual(result['timeframe'],'1m')

    def test_incomplete_bucket_and_future_extremes_never_create_early_signal(self):
        frame=market_frame()
        result=self.run_frame(frame.iloc[:304])
        self.assertFalse(self.events(result,'entry'))
        self.assertFalse(self.events(result,'signal'))
        baseline=self.run_frame(frame)
        frame.loc[304,'High']=200
        changed=self.run_frame(frame)
        self.assertEqual([e for e in baseline['events'] if e['bar']<304],
                         [e for e in changed['events'] if e['bar']<304])

    def test_missing_execution_candle_invalidates_bucket_and_restarts_ema(self):
        frame=market_frame().drop(index=302).reset_index(drop=True)
        result=self.run_frame(frame)
        self.assertFalse(self.events(result,'entry'))

    def test_same_candle_stop_target_collision_is_stop_first(self):
        frame=market_frame();frame.loc[306,['High','Low']]=[110,95]
        result=self.run_frame(frame)
        exit_event=self.events(result,'exit')[0]
        self.assertEqual((exit_event['bar'],exit_event['reason']),(306,'stop_exit'))

    def test_fixed_target_fills_without_waiting_for_five_minute_close(self):
        frame=market_frame();frame.loc[306,'High']=110
        result=self.run_frame(frame)
        entry=self.events(result,'entry')[0];exit_event=self.events(result,'exit')[0]
        self.assertEqual((exit_event['bar'],exit_event['reason']),(306,'fixed_target_exit'))
        self.assertAlmostEqual(exit_event['price'],entry['price']+4*entry['signal_atr'])

    def test_two_hour_time_exit_and_warmup_replay_invariance(self):
        result=self.run_frame()
        self.assertEqual(self.events(result,'exit')[0]['bar'],425)
        short_history=self.run_frame(start=299)
        extra_history=self.run_frame(start=299,indicator_warmup_candles=2000)
        self.assertEqual(short_history['events'],extra_history['events'])
        self.assertEqual(self.events(result,'entry'),self.events(short_history,'entry'))

    def test_opposite_ema_lookback_and_hold_do_not_change_active_direction_trades(self):
        for side in ('long', 'short'):
            opposite = 'short' if side == 'long' else 'long'
            frame = market_frame()
            if side == 'short':
                old = frame.copy()
                frame.Open, frame.Close = 200-old.Open, 200-old.Close
                frame.High, frame.Low = 200-old.Low, 200-old.High
            tune = {'enable_' + opposite: False, side + '_max_hold_minutes': 60}
            first = self.run_frame(frame, tune=tune)
            changed = self.run_frame(frame, tune={**tune, opposite + '_signal_ema_period': 300,
                opposite + '_breakout_lookback_bars': 200, opposite + '_max_hold_minutes': 180})
            self.assertTrue(self.events(first, 'entry'))
            self.assertEqual(self.events(first, 'entry'), self.events(changed, 'entry'))
            self.assertEqual(self.events(first, 'exit'), self.events(changed, 'exit'))
            self.assertEqual(self.events(first, 'exit')[0]['bar'], 365)

    def test_favorable_gap_at_time_exit_is_capped_at_existing_target(self):
        frame=market_frame()
        frame.loc[425:,['Open','High','Low','Close']]=[110,111,109,110]
        result=self.run_frame(frame)
        entry=self.events(result,'entry')[0];exit_event=self.events(result,'exit')[0]
        self.assertEqual((exit_event['bar'],exit_event['reason']),(425,'fixed_target_exit'))
        self.assertAlmostEqual(exit_event['price'],entry['price']+4*entry['signal_atr'])

    def test_cost_filter_and_unsupported_legacy_options(self):
        result=self.run_frame(tune={'fee_rate':.01})
        self.assertFalse(self.events(result,'entry'))
        self.assertGreater(result['diagnostics']['reward_cost_filter'],0)
        with self.assertRaisesRegex(ValueError,'legacy'):
            build_strategy_config({**self.tune,'trailing_stop_atr_mult':2})
        with self.assertRaisesRegex(ValueError,'multiple'):
            self.run_frame(tune={'signal_timeframe_minutes':1})

    def test_optimizer_parallel_result_matches_frozen_replay(self):
        self.run_frame()
        params=self.root/'params.json';params.write_text(json.dumps(self.tune))
        grid=self.root/'grid.json';grid.write_text(json.dumps({'signal_ema_period':[30,50]}))
        output=self.root/'search'
        with contextlib.redirect_stdout(io.StringIO()):
            optimize.main(['--strategy','pulse','--mode','grid','--param-grid',str(grid),
                '--params-file',str(params),'--data-file',str(self.path),'--timeframe','1m',
                '--date-policy','fixed','--start','299','--end','550','-w','2',
                '--excel-top','2','--output-dir',str(output)])
        best=json.loads((output/'best_params.json').read_text())
        expected=json.loads((output/'optimization_summary.json').read_text())['best_metrics']
        actual=pulse_strategy({**best,'optimize':True},299,550,data_file=self.path,timeframe='1m')
        for key in ('total_profit_percent','maximum_drawdown','closed_trades','signal_timeframe'):
            self.assertEqual(expected[key],actual[key])
