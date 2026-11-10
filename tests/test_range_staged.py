"""Strategy entry/exit changes: causal confirmation, costs and real engine parity."""
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config
from tests import test_range_rejection as legacy
from tests.test_research_strategies import candles


class StagedReversionTests(unittest.TestCase):
    def example(self, side='long', **extra):
        strategy = legacy.RangeRejectionTests().structural_example(side,
            rejection_require_followthrough=True, stop_atr_mult=4., **extra)
        strategy.market = {k: np.r_[v,v[-1]] for k,v in strategy.market.items()}
        strategy.f = {k: np.r_[v,v[-1]] for k,v in strategy.f.items()}
        values = dict(open_prices=100.1, close_prices=100.4, low_prices=99.8,
                      high_prices=100.7)
        if side == 'short':
            values = dict(open_prices=99.9, close_prices=99.6, low_prices=99.3,
                          high_prices=100.2)
        for k,v in values.items():
            strategy.market[k][3] = v
        strategy.f['rejection_structure_low'][3] = values['low_prices']
        strategy.f['rejection_structure_high'][3] = values['high_prices']
        strategy.f['rejection_rsi'][3] = 44. if side=='long' else 56.
        return strategy

    def test_fractional_closed_confirmation_is_symmetric_and_buffered(self):
        for side in ('long','short'):
            strict = self.example(side)
            self.assertIsNone(strict.rejection_signal(3, side))
            relaxed = self.example(side, rejection_followthrough_fraction=.5)
            signal = relaxed.rejection_signal(3, side)
            self.assertIsNotNone(signal)
            self.assertAlmostEqual(signal[2]['followthrough_level'],100.25 if side=='long' else 99.75)
            self.assertEqual(signal[2]['setup_bar'],2)
            self.assertIsNone(self.example(side, rejection_followthrough_fraction=.5,
                rejection_followthrough_atr=.2).rejection_signal(3,side))

    def test_confirmation_level_uses_only_previous_completed_bar(self):
        for side in ('long','short'):
            strategy = self.example(side, rejection_followthrough_fraction=.5,
                                    rejection_followthrough_atr=.1)
            expected = strategy.followthrough_level(3,side)
            strategy.market['high_prices'][3] = 10000.
            strategy.market['low_prices'][3] = .001
            strategy.f['atr'][3] = 1000.
            self.assertEqual(strategy.followthrough_level(3,side), expected)
            strategy.market = {k:v[:3] for k,v in strategy.market.items()}
            strategy.f = {k:v[:3] for k,v in strategy.f.items()}
            self.assertEqual(strategy.followthrough_level(3,side), expected)

    def lock_example(self, side='long'):
        strategy = self.example(side, rejection_profit_lock=True)
        strategy.entry_midpoint = 110. if side=='long' else 90.
        strategy.reversion_peak, strategy.reversion_peak_entry = 0.,None
        strategy.record = False
        position = SimpleNamespace(side=side, entry_price=100.,entry_index=0)
        direction = 1 if side=='long' else -1
        strategy.market['close_prices'][2] = 100.+direction*8.
        strategy.market['close_prices'][3] = 100.+direction*3.
        return strategy, position

    def test_closed_peak_profit_giveback_and_trade_state_reset(self):
        for side in ('long','short'):
            strategy,position = self.lock_example(side)
            self.assertIsNone(strategy.exit_reason(2,position))
            self.assertEqual(strategy.exit_reason(3,position),'reversion_profit_lock_exit')
            position.entry_index = 1
            self.assertIsNone(strategy.exit_reason(3,position))

    def test_giveback_below_estimated_costs_does_not_claim_profit_lock(self):
        for side in ('long','short'):
            strategy,position = self.lock_example(side)
            self.assertIsNone(strategy.exit_reason(2,position))
            strategy.market['close_prices'][3] = 100.+(.05 if side=='long' else -.05)
            self.assertIsNone(strategy.exit_reason(3,position))

    def test_invalid_entry_and_exit_configuration(self):
        for extra in ({'rejection_followthrough_fraction':0.},
                      {'rejection_followthrough_fraction':1.1},
                      {'rejection_followthrough_atr':-.1},
                      {'rejection_profit_activation':0.},
                      {'rejection_profit_giveback':1.}):
            with self.assertRaises(ValueError):
                build_strategy_config(dict(use_rejection_entry=True,**extra))
        with self.assertRaises(ValueError):
            build_strategy_config(dict(rejection_profit_lock=True))

    def tune(self):
        return dict(use_rejection_entry=True,use_rejection_structure=True,
            rejection_structure_lookback=2,rejection_stop_buffer_atr=.25,
            rejection_width_growth_limit=99.,bb_period=40,bb_std_mult=1.25,
            stop_atr_mult=5.,rejection_rsi_period=14,rejection_rsi_limit=49.,
            max_adx=100.,rejection_max_efficiency=1.,rejection_escape_efficiency=1.,
            max_mean_drift_atr=100.,rejection_cost_multiple=1.,min_target_percent=.15,
            rejection_close_fraction=.5,use_reward_filter=True,min_reward_r=1.,
            rejection_require_followthrough=True,rejection_reward_floor_atr=1.)

    def test_real_engine_nonempty_scalar_vector_parity_for_all_entry_thresholds(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)/'market.csv'
            candles(2400).to_csv(data,index=False)
            for fraction,buffer,lock in ((1.,0.,False),(.75,.1,False),(.5,0.,True),(.25,.2,True)):
                tune = {**self.tune(), 'rejection_followthrough_fraction':fraction,
                    'rejection_followthrough_atr':buffer, 'rejection_profit_lock':lock}
                vector = plugin.run({**tune,'optimize':True},0,2400,data_file=data,trace=True)
                with patch.object(plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
                    scalar = plugin.run({**tune,'optimize':True},0,2400,data_file=data,trace=True)
                for k in ('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance'):
                    self.assertEqual(vector[k],scalar[k],(fraction,buffer,lock,k))
                events = lambda r: [(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in r['events']]
                self.assertEqual(events(vector),events(scalar))
                self.assertGreater(vector['closed_trades'],0)
                for event in vector['events']:
                    if event['kind']=='open':
                        self.assertEqual(event['bar'],event['signal']['bar']+1)
                        self.assertEqual(event['position']['leverage'],5.)
                        self.assertAlmostEqual(event['result']['stop'],event['checks']['structure_stop_reference'],places=10)

    def test_future_candles_do_not_change_earlier_entry_or_exit_events(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)/'market.csv'
            candles(2400).to_csv(data,index=False)
            tune = {**self.tune(),'optimize':True,'rejection_followthrough_fraction':.5,
                    'rejection_profit_lock':True}
            full = plugin.run(tune,0,2400,data_file=data,trace=True)
            prefix = plugin.run(tune,0,1200,data_file=data,trace=True)
            events = lambda r: [(e['kind'],e['bar'],e['side'],e['price'],e['reason'])
                                for e in r['events'] if e['bar']<1200]
            self.assertEqual(events(full),events(prefix))
            self.assertTrue(events(prefix))

    def test_profit_lock_signal_fills_at_next_real_open_through_shared_engine(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frame = candles(1200)
            original = root/'original.csv'
            frame.to_csv(original,index=False)
            tune = {**self.tune(),'optimize':True,'rejection_followthrough_fraction':.5,
                    'rejection_profit_lock':True}
            initial = plugin.run(tune,0,1200,data_file=original,trace=True)
            entry = next(e for e in initial['events'] if e['kind']=='open'
                         and abs(e['checks']['frozen_reversion_mean']-e['price'])/e['price']>.01)
            i,price = entry['bar'],entry['price']
            direction = 1 if entry['side']=='long' else -1
            reward = abs(entry['checks']['frozen_reversion_mean']-price)
            epsilon = min(abs(price-entry['result']['stop']),reward)*.01
            peak,retreat = price+direction*.8*reward,price+direction*.3*reward
            for bar,opening,close in ((i,frame.loc[i,'Open'],peak),(i+1,peak,retreat),
                                      (i+2,retreat,retreat)):
                frame.loc[bar,['Open','High','Low','Close']] = [opening,max(opening,close)+epsilon,
                                                             min(opening,close)-epsilon,close]
            data = root/'giveback.csv'
            frame.to_csv(data,index=False)
            result = plugin.run(tune,0,i+4,data_file=data,trace=True)
            opened = next(e for e in result['events'] if e['kind']=='open' and e['bar']==i)
            self.assertEqual(opened['price'],price)
            exit = next(e for e in result['events'] if e['kind']=='close'
                        and e['trade_id']==opened['trade_id'])
            self.assertEqual(exit['reason'],'reversion_profit_lock_exit')
            self.assertEqual(exit['signal']['bar'],i+1)
            self.assertEqual(exit['bar'],i+2)
            self.assertAlmostEqual(exit['price'],retreat*(1-direction*tune.get('slippage_rate',.0001)))

    def test_chart_overlays_and_normal_optimizer_financial_parity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root/'market.csv'
            candles(2400).to_csv(data,index=False)
            tune = {**self.tune(),'rejection_followthrough_fraction':.5,
                    'rejection_profit_lock':True,'rejection_profit_activation':.5}
            normal = plugin.run(tune,0,2400,data_file=data,output_dir=root/'report',trace=True)
            fast = plugin.run({**tune,'optimize':True},0,2400,data_file=data)
            for k in ('closed_trades','total_profit_percent','maximum_drawdown','final_balance'):
                self.assertEqual(normal[k],fast[k])
            payload = json.loads(Path(normal['chart_data_file']).read_text(encoding='utf-8'))
            for name in ('rejection_long_confirmation','rejection_short_confirmation','reversion_profit_lock_level'):
                self.assertIn(name,payload['overlays'])
            # A close-based giveback signal still fills at the next actual open.
            for e in normal['events']:
                if e['kind']=='close' and e['reason']=='reversion_profit_lock_exit':
                    self.assertEqual(e['bar'],e['signal']['bar']+1)


if __name__=='__main__':
    unittest.main()
