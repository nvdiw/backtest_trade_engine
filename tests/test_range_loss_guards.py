"""Causal guards must preserve fills, scalar/vector parity and disabled models."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config
from strategies.range_reversion.guards import (
    prepare_entry_guard, entry_guard_scalar, fill_guard_accepts, exit_guard,
)
from tests import test_range_weighted_policy as weighted_tests
from tests.test_research_strategies import candles


class LossGuardTests(unittest.TestCase):
    def tune(self):
        return {**weighted_tests.WeightedRangePolicyTests().tune(), 'use_regime_policy':True,
            'regime_enter_threshold':20., 'regime_exit_threshold':10., 'regime_width_break':2.,
            'use_entry_guard':True, 'entry_guard_min_confidence':0.,
            'entry_guard_max_confirmation_atr':4., 'entry_guard_max_adverse_drift_atr':2.,
            'use_exit_guard':True, 'exit_guard_activation':.25, 'exit_guard_giveback':.25,
            'exit_guard_stall_bars':1, 'exit_guard_min_progress':.5,
            'exit_guard_adverse_drift_atr':0.}

    def guard_example(self, side='long', **extra):
        cfg=build_strategy_config(dict(use_rejection_entry=True, use_exit_guard=True,
            exit_guard_stall_bars=4, **extra))
        s=SimpleNamespace(cfg=cfg, record=False, guard_position_key=None, guard_peak=0.,
            guard_armed=False, entry_midpoint=110. if side=='long' else 90.,
            market={'close_prices':np.full(16,100.)}, drift=np.full(16,-.5 if side=='long' else .5))
        s.value=lambda key,i:s.drift[i]
        position=SimpleNamespace(side=side,entry_index=0,entry_price=100.)
        return s,position

    def test_guards_default_off_and_incompatible_modes_fail(self):
        cfg=build_strategy_config()
        self.assertFalse(cfg.use_entry_guard or cfg.use_exit_guard)
        for tune in ({'use_entry_guard':True},{'use_exit_guard':True},
                     {'use_rejection_entry':True,'use_entry_guard':True},
                     {'entry_guard_max_confirmation_atr':0.}, {'exit_guard_giveback':1.},
                     {'exit_guard_min_progress':0.}):
            with self.assertRaises(ValueError):build_strategy_config(tune)

    def test_independent_entry_guard_vector_scalar_agree_both_sides(self):
        cfg=build_strategy_config(dict(use_rejection_entry=True,rejection_require_followthrough=True,
            use_rejection_structure=True,use_regime_policy=True,use_entry_guard=True,
            entry_guard_max_confirmation_atr=1.,entry_guard_max_adverse_drift_atr=.25,
            entry_guard_min_confidence=75.))
        close=np.array([100.,100.5,102.,101.5,101.,100.8,101.])
        f=dict(atr=np.ones(7), rejection_drift_atr=np.array([0.,0.,0.,.2,-.8,0.,0.]),
               range_confidence=np.array([90.,90.,90.,90.,90.,60.,np.nan]))
        s=SimpleNamespace(cfg=cfg,f=f,market={'close_prices':close},
            rejection_masks={side:np.ones(7,dtype=bool) for side in ('long','short')})
        s.value=lambda key,i:s.f[key][i]
        prepare_entry_guard(s)
        for side in ('long','short'):
            scalar=[entry_guard_scalar(s,i,side)[0] for i in range(7)]
            np.testing.assert_array_equal(s.rejection_masks[side],scalar)
        self.assertTrue(s.rejection_masks['long'][1])
        self.assertFalse(s.rejection_masks['long'][2])
        self.assertTrue(s.rejection_masks['short'][3])
        self.assertFalse(any(s.rejection_masks['long'][5:]))

    def test_fill_gap_guard_is_symmetric_and_uses_known_open(self):
        cfg=build_strategy_config(dict(entry_guard_max_confirmation_atr=1.))
        facts=dict(entry_guard_setup_close=100.,entry_guard_setup_atr=1.)
        for side,direction in (('long',1),('short',-1)):
            self.assertTrue(fill_guard_accepts(cfg,side,100.+direction,facts))
            self.assertFalse(fill_guard_accepts(cfg,side,100.+1.01*direction,facts))
            self.assertTrue(fill_guard_accepts(cfg,side,100.-2.*direction,facts))
            self.assertFalse(fill_guard_accepts(cfg,side,float('nan'),facts))
            actual=build_strategy_config(dict(use_rejection_entry=True,rejection_require_followthrough=True,
                use_entry_guard=True,entry_guard_min_confidence=0.,entry_guard_max_confirmation_atr=1.))
            s=plugin.RangeReversionStrategy(actual)
            s.market={'open_prices':np.array([100.,100.+3.*direction])}
            s.pending=dict(action='open',side=side,distance=1.,
                signal={'rejection_mean':100.+20.*direction},checks=facts)
            s.diagnostics=Counter()
            self.assertEqual(list(s.on_open(SimpleNamespace(index=1))),[])
            self.assertIsNone(s.pending)
            self.assertEqual(s.diagnostics['entry_guard_fill_chase_canceled'],1)

    def test_armed_profit_protection_survives_drop_below_fees_or_entry(self):
        for side,direction in (('long',1),('short',-1)):
            for later_gain in (.05,-.2):
                s,p=self.guard_example(side)
                s.market['close_prices'][0]=100.+6.*direction
                self.assertIsNone(exit_guard(s,0,p)[0])
                self.assertTrue(s.guard_armed)
                s.market['close_prices'][1]=100.+later_gain*direction
                reason,checks=exit_guard(s,1,p)
                self.assertEqual(reason,'armed_reversion_giveback_exit')
                self.assertLess(checks['exit_guard_closed_gain'],checks['exit_guard_signal_cost'])

    def test_armed_state_cannot_leak_into_the_next_position(self):
        s,p=self.guard_example()
        s.market['close_prices'][0]=106.
        exit_guard(s,0,p)
        other=SimpleNamespace(side='long',entry_index=8,entry_price=100.)
        self.assertIsNone(exit_guard(s,8,other)[0])
        self.assertFalse(s.guard_armed)
        self.assertEqual(s.guard_peak,0.)

    def test_failed_followthrough_needs_time_and_adverse_drift(self):
        s,p=self.guard_example()
        s.market['close_prices'][:]=100.2
        self.assertIsNone(exit_guard(s,1,p)[0])
        self.assertEqual(exit_guard(s,3,p)[0],'failed_followthrough_guard_exit')
        s.drift[4]=.5
        self.assertIsNone(exit_guard(s,4,p)[0])
        s.guard_peak=3.
        s.drift[5]=-.5
        self.assertIsNone(exit_guard(s,5,p)[0])

    def test_real_nonempty_scalar_vector_guard_events_and_next_open_match(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory)/'market.csv';candles(2400).to_csv(data,index=False)
            tune={**self.tune(),'optimize':True}
            vector=plugin.run(tune,0,2400,data_file=data,trace=True)
            with patch.object(plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
                scalar=plugin.run(tune,0,2400,data_file=data,trace=True)
            for key in ('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance'):
                self.assertEqual(vector[key],scalar[key],key)
            events=lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in r['events']]
            self.assertEqual(events(vector),events(scalar))
            self.assertGreater(vector['closed_trades'],0)
            guarded=[e for e in vector['events'] if e['reason'] in
                ('armed_reversion_giveback_exit','failed_followthrough_guard_exit')]
            self.assertTrue(guarded)
            for e in guarded:
                self.assertEqual(e['bar'],e['signal']['bar']+1)
                self.assertIn('exit_guard_peak_progress',e['checks'])
            for e in vector['events']:
                if e['kind']=='open':
                    self.assertEqual(e['position']['leverage'],5.)
                    self.assertIn('entry_guard_confirmation_atr',e['checks'])

    def test_appending_future_candles_does_not_rewrite_guard_decisions(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory)/'market.csv';candles(2400).to_csv(data,index=False)
            tune={**self.tune(),'optimize':True}
            full=plugin.run(tune,0,2400,data_file=data,trace=True)
            prefix=plugin.run(tune,0,1200,data_file=data,trace=True)
            prior=lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason'])
                            for e in r['events'] if e['bar']<1199]
            self.assertTrue(prior(prefix))
            self.assertEqual(prior(prefix),prior(full))

    def test_native_chart_and_normal_optimizer_metrics_include_guards(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);data=root/'market.csv';candles(1200).to_csv(data,index=False)
            normal=plugin.run(self.tune(),0,1200,data_file=data,trace=True,output_dir=root/'native')
            fast=plugin.run({**self.tune(),'optimize':True},0,1200,data_file=data,trace=True)
            for key in ('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance'):
                self.assertEqual(normal[key],fast[key],key)
            payload=json.loads(Path(normal['chart_data_file']).read_text(encoding='utf-8'))
            self.assertIn('armed_reversion_guard_floor',payload['overlays'])
            panels=json.dumps(payload['panels'])
            self.assertIn('entry_guard_long_confirmation_atr',panels)
            self.assertIn('exit_guard_peak_progress_percent',panels)


if __name__=='__main__':
    unittest.main()
