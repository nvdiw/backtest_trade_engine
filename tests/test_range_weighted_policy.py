"""Behavioral checks for risk pauses, votes and causal regime transitions."""
from collections import Counter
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
from strategies.range_reversion.policy import persistent_range, weighted, ENTRY_PARTS
from tests import test_range_staged as legacy
from tests.test_research_strategies import candles


class WeightedRangePolicyTests(unittest.TestCase):
    def test_public_optimizer_profile_accepts_the_inherited_money_controls(self):
        from strategy_adapter import resolve_strategy
        adapter=resolve_strategy('range_reversion')
        grid=dict(risk_per_trade=[.001,.0025,.005],max_gross_exposure=[.5,1.,1.5,2.],
                  trade_amount_percent=[.25,.5,1.],leverage=[5.],use_trade_pause=[False,True])
        self.assertEqual(adapter.validate_profile(grid),grid)

    def tune(self):
        return {**legacy.StagedReversionTests().tune(),
                'rejection_followthrough_fraction':.5,'rejection_exit_extension':1.5,
                'use_entry_score':True,'entry_score_threshold':50.,
                'use_exit_score':True,'exit_score_threshold':40.}

    def test_weights_have_real_control_and_invalid_settings_fail(self):
        cfg=build_strategy_config(self.tune())
        votes=dict.fromkeys(ENTRY_PARTS,False); votes['rsi']=True
        initial=weighted(votes,cfg,'entry_',ENTRY_PARTS)
        changed=build_strategy_config({**asdict(cfg),'entry_rsi_weight':8.})
        self.assertGreater(weighted(votes,changed,'entry_',ENTRY_PARTS),initial)
        for extra in ({'entry_rsi_weight':-1.},{'exit_score_threshold':101.},
                      {'regime_exit_threshold':60.,'regime_enter_threshold':45.},
                      {'regime_width_break':1.},
                      {f'entry_{key}_weight':0. for key in ENTRY_PARTS}):
            with self.assertRaises(ValueError):
                build_strategy_config({**self.tune(),**extra})
        with self.assertRaises(ValueError):
            build_strategy_config({'use_entry_score':True})

    def test_settled_net_loss_pauses_both_sides_and_loss_streak_resets(self):
        cfg=build_strategy_config(dict(use_trade_pause=True,loss_pause_bars=4,
            win_pause_bars=2,loss_streak_limit=2,loss_streak_pause_bars=16,cooldown_bars=0))
        s=plugin.RangeReversionStrategy(cfg)
        s.record=s.trace=False
        s.next_entry={'long':0,'short':0}
        s.side_configs=dict.fromkeys(s.next_entry,cfg)
        s.diagnostics=Counter()
        s.consecutive_losses=0
        for bar,pnl,expected,streak in ((10,-.1,15,1),(20,-.1,37,0),(40,.2,43,0)):
            receipt=SimpleNamespace(position=SimpleNamespace(side='long'),result={'profit':pnl},
                context=SimpleNamespace(account=SimpleNamespace(balance=1000.)))
            s.record_exit(SimpleNamespace(index=bar),receipt,'stop_exit')
            self.assertEqual(s.next_entry,dict(long=expected,short=expected))
            self.assertEqual(s.consecutive_losses,streak)

    def test_regime_hysteresis_quarantine_and_gap_reset(self):
        cfg=build_strategy_config(dict(regime_confirm_bars=2,regime_quarantine_bars=2))
        confidence=np.array([np.nan,90,90,50,20,90,90,90,90,90,90])
        width=np.ones(len(confidence)); width[7]=2.
        gaps=np.zeros(len(confidence),dtype=bool);gaps[0]=True
        allowed,quarantine=persistent_range(confidence,width,gaps,cfg)
        self.assertEqual(np.flatnonzero(allowed).tolist(),[2,3,6,9,10])
        self.assertTrue(quarantine[4] and quarantine[5] and quarantine[7] and quarantine[8])
        gaps[9]=True
        later,_=persistent_range(confidence,width,gaps,cfg)
        self.assertFalse(later[9] or later[10])
        for end in range(1,len(confidence)):
            prefix,_=persistent_range(confidence[:end],width[:end],gaps[:end],cfg)
            np.testing.assert_array_equal(prefix,later[:end])

    def test_nonempty_weighted_scalar_vector_events_and_next_open_match(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory)/'market.csv';candles(2400).to_csv(data,index=False)
            for follow in (False,True):
                for pause in (False,True):
                    tune={**self.tune(),'optimize':True,'rejection_require_followthrough':follow,
                          'use_trade_pause':pause,'loss_pause_bars':8,'win_pause_bars':2}
                    vector=plugin.run(tune,0,2400,data_file=data,trace=True)
                    with patch.object(plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
                        scalar=plugin.run(tune,0,2400,data_file=data,trace=True)
                    for key in ('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance'):
                        self.assertEqual(vector[key],scalar[key],(follow,pause,key))
                    events=lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in r['events']]
                    self.assertEqual(events(vector),events(scalar))
                    self.assertGreater(vector['closed_trades'],0)
                    for event in vector['events']:
                        if event['kind']=='open':
                            self.assertEqual(event['bar'],event['signal']['bar']+1)
                            self.assertEqual(event['position']['leverage'],5.)
                            self.assertIn('entry_votes',event['checks'])

    def test_engine_reentry_respects_outcome_pause_on_either_side(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory)/'market.csv';candles(2400).to_csv(data,index=False)
            tune={**self.tune(),'optimize':True,'use_trade_pause':True,
                  'loss_pause_bars':12,'win_pause_bars':4,'loss_streak_limit':2,
                  'loss_streak_pause_bars':32}
            result=plugin.run(tune,0,2400,data_file=data,trace=True)
            earliest=0;losses=0;closes=0
            for event in result['events']:
                if event['kind']=='open':
                    # A signal may first be formed after the pause; its fill is next open.
                    self.assertGreater(event['bar'],earliest)
                else:
                    closes+=1
                    loss=event['result']['profit']<0
                    losses=losses+1 if loss else 0
                    pause=12 if loss else 4
                    if losses>=2:pause=32;losses=0
                    earliest=event['bar']+pause+1
            self.assertGreater(closes,0)

    def test_future_candles_do_not_change_scored_regime_events(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory)/'market.csv';candles(2400).to_csv(data,index=False)
            tune={**self.tune(),'optimize':True,'use_regime_policy':True,
                  'regime_enter_threshold':20.,'regime_exit_threshold':10.,
                  'regime_confirm_bars':2,'regime_quarantine_bars':4,
                  'regime_width_break':2.,'allow_aligned_trend':True}
            full=plugin.run(tune,0,2400,data_file=data,trace=True)
            prefix=plugin.run(tune,0,1200,data_file=data,trace=True)
            events=lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason'])
                             for e in r['events'] if e['bar']<1200]
            self.assertEqual(events(full),events(prefix))
            self.assertTrue(events(prefix))

    def test_native_chart_contains_scores_and_normal_optimizer_finances_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); data=root/'market.csv';candles(1200).to_csv(data,index=False)
            tune={**self.tune(),'use_regime_policy':True,'regime_enter_threshold':20.,
                  'regime_exit_threshold':10.,'regime_width_break':2.,
                  'rejection_stall_bars':1,'exit_stall_weight':8.}
            normal=plugin.run(tune,0,1200,data_file=data,trace=True,output_dir=root/'report')
            fast=plugin.run({**tune,'optimize':True},0,1200,data_file=data,trace=True)
            for key in ('total_profit_percent','closed_trades','maximum_drawdown','final_balance'):
                self.assertEqual(normal[key],fast[key])
            payload=json.loads(Path(normal['chart_data_file']).read_text(encoding='utf-8'))
            text=json.dumps(payload['panels'])
            for name in ('entry_score_long','exit_score','range_confidence','regime_quarantine'):
                self.assertIn(name,text)
            exits=[e for e in normal['events'] if e['reason']=='weighted_reversion_exit']
            self.assertTrue(exits)
            for event in exits:
                self.assertEqual(event['bar'],event['signal']['bar']+1)
                self.assertIn('exit_votes',event['checks'])


if __name__=='__main__':
    unittest.main()
