"""Causal farther exits and execution parity; fixtures are not market evidence."""
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config
from tests import test_range_staged as legacy
from tests.test_research_strategies import candles


class ExtendedReversionExitTests(unittest.TestCase):
    def test_extension_bounds_and_closed_target_are_symmetric(self):
        for invalid in (.5,0.,2.1,float('nan')):
            with self.assertRaises(ValueError):
                build_strategy_config(dict(use_rejection_entry=True,rejection_exit_extension=invalid))
        with self.assertRaises(ValueError):
            build_strategy_config(dict(rejection_exit_extension=2.))
        for side in ('long','short'):
            strategy=legacy.StagedReversionTests().example(side)
            strategy.cfg=build_strategy_config({**asdict(strategy.cfg),'rejection_exit_extension':2.})
            direction=1 if side=='long' else -1
            strategy.entry_midpoint=100.+direction*10.
            position=SimpleNamespace(side=side,entry_price=100.,entry_index=0)
            self.assertEqual(strategy.reversion_exit_target(position),100.+direction*20.)
            strategy.market['close_prices'][3]=100.+direction*15.
            self.assertIsNone(strategy.exit_reason(3,position))
            strategy.market['close_prices'][3]=100.+direction*21.
            self.assertEqual(strategy.exit_reason(3,position),'extended_reversion_exit')

    def test_target_uses_frozen_known_values_and_default_is_exact(self):
        strategy=legacy.StagedReversionTests().example()
        strategy.entry_midpoint=102.
        strategy.cfg=build_strategy_config({**asdict(strategy.cfg),'rejection_exit_extension':1.5})
        strategy.market={}
        position=SimpleNamespace(entry_price=100.)
        self.assertEqual(strategy.reversion_exit_target(position),103.)
        strategy.cfg=build_strategy_config({**asdict(strategy.cfg),'rejection_exit_extension':1.})
        # Preserve the old target exactly rather than subtract/add at factor one.
        position.entry_price=1e20
        strategy.entry_midpoint=1.
        self.assertEqual(strategy.reversion_exit_target(position),1.)

    def tune(self):
        return legacy.StagedReversionTests().tune()

    def test_extended_exits_use_next_open_and_nonempty_scalar_vector_events_match(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory)/'market.csv'
            candles(2400).to_csv(data,index=False)
            extended_count=0
            for extension,lock in ((1.25,False),(1.5,False),(2.,True)):
                tune={**self.tune(),'optimize':True,'rejection_exit_extension':extension,
                      'rejection_followthrough_fraction':.5,'rejection_profit_lock':lock}
                vector=plugin.run(tune,0,2400,data_file=data,trace=True)
                with patch.object(plugin.RangeReversionStrategy,'prepare_rejection_masks',lambda self:None):
                    scalar=plugin.run(tune,0,2400,data_file=data,trace=True)
                for k in ('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance'):
                    self.assertEqual(vector[k],scalar[k],(extension,k))
                events=lambda r:[(e['kind'],e['bar'],e['side'],e['price'],e['reason']) for e in r['events']]
                self.assertEqual(events(vector),events(scalar))
                self.assertGreater(vector['closed_trades'],0)
                opens={e['trade_id']:e for e in vector['events'] if e['kind']=='open'}
                for event in vector['events']:
                    if event['kind']=='close' and event['reason']=='extended_reversion_exit':
                        extended_count+=1
                        entry=opens[event['trade_id']]
                        target=entry['price']+(entry['checks']['frozen_reversion_mean']-entry['price'])*extension
                        direction=1 if event['side']=='long' else -1
                        self.assertGreaterEqual(direction*(event['signal']['signal_close']-target),-1e-10)
                        self.assertEqual(event['bar'],event['signal']['bar']+1)
                        self.assertEqual(entry['position']['leverage'],5.)
            self.assertGreater(extended_count,0)

    def test_native_chart_contains_target_and_finances_match_optimizer(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            data=root/'market.csv'
            candles(1200).to_csv(data,index=False)
            tune={**self.tune(),'rejection_exit_extension':1.5,'rejection_followthrough_fraction':.5}
            normal=plugin.run(tune,0,1200,data_file=data,output_dir=root/'report')
            fast=plugin.run({**tune,'optimize':True},0,1200,data_file=data)
            for k in ('closed_trades','total_profit_percent','maximum_drawdown','final_balance'):
                self.assertEqual(normal[k],fast[k])
            payload=json.loads(Path(normal['chart_data_file']).read_text(encoding='utf-8'))
            self.assertIn('frozen_extended_reversion_target',payload['overlays'])
            self.assertIn('frozen_reversion_target',payload['overlays'])


if __name__=='__main__':
    unittest.main()
