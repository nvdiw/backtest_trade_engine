"""Regressions for equal-config state aliasing and cross-side cooldown receipts."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import ma_strategy as ma
from strategies.ma.backtest import prepare_ma_backtest
from strategies.ma.config import build_validated_ma_strategy_config as build, directional_config
from strategy_contract import AccountSnapshot, ExecutionReceipt, PositionSnapshot, StrategyContext
from tests.ma_parity_support import BASE, write_candles


class MADirectionalStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.path=Path(cls.temp.name)/'candles.csv'
        write_candles(cls.path)

    @classmethod
    def tearDownClass(cls):
        from market_data import clear_market_data_cache
        from trade_engine import TradeEngine
        clear_market_data_cache();TradeEngine.load_market_data.cache_clear()
        cls.temp.cleanup()

    def job(self,tune=None):
        return prepare_ma_backtest(build({**BASE,**(tune or {})}),300,7000,optimize=True,
            data_file=self.path,timeframe='15m',research=True,verbose=False,
            show_chart=False,write_trades=False,write_excel=False)

    def test_equal_configs_never_share_mutable_side_state(self):
        f=self.job().features
        self.assertIsNot(f['long_state'],f['short_state'])
        self.assertIsNot(f['rsi_cooldowns']['long'],f['rsi_cooldowns']['short'])
        f['long_state']['last_trade_cross_index']=7
        self.assertIsNone(f['short_state']['last_trade_cross_index'])

    def test_disabled_rsi_control_cannot_change_ordinary_trades(self):
        with patch.dict('os.environ',{'BTE_DATA_FILE':str(self.path),'BTE_TIMEFRAME':'15m'}):
            a=ma.ma_strategy(BASE,300,7000,research=True,trace=True)
            b=ma.ma_strategy({**BASE,'short_rsi_cooldown_bars':11},300,7000,research=True,trace=True)
        self.assertGreater(a['long_trades'],0);self.assertGreater(a['short_trades'],0)
        for key in ('trade_profits','decision_trace','final_balance','monthly_returns'):
            self.assertEqual(a[key],b[key],key)

    def controlled_open(self,side):
        other='short' if side=='long' else 'long'
        f=self.job({side+'_entry_score_threshold':0}).features
        f[side+'_cfg']=directional_config(f['cfg'],side)
        f['cooldowns']={side:-1,other:1000}
        for s in ('long','short'):
            f[s+'_ready']=True
            f[s+'_state']=dict(cross_seen=True,last_cross_dir='bull' if s=='long' else 'bear',
                last_cross_index=19,last_trade_cross_index=None,last_cross_strongest_up_move_pct=0.,
                last_cross_strongest_down_move_pct=0.)
        account=AccountSnapshot(1000.,1000.,1000.,0.,0.,True,1000,50.)
        _,on_candle,_,_,_=ma._make_handlers(f)
        gen=on_candle(StrategyContext(20,'probe',account,()))
        decision=next(gen)
        self.assertEqual((decision.action,decision.side),('open',side))
        position=PositionSnapshot('probe_'+side,side,100.,21,100.,100.,1.,1.,'ma_strategy','probe')
        with self.assertRaises(StopIteration):
            gen.send(ExecutionReceipt(StrategyContext(20,'probe',account,(position,)),{'profit':0},position))
        self.assertEqual(f['cooldowns'][side],-1)
        self.assertEqual(f['cooldowns'][other],1000)
        return f,on_candle,account,position

    def test_long_open_does_not_inherit_short_cooldown(self):self.controlled_open('long')
    def test_short_open_does_not_inherit_long_cooldown(self):self.controlled_open('short')

    def test_close_receipt_updates_only_the_side_that_started_a_cooldown(self):
        for side in ('long','short'):
            for triggered in (False,True):
                with self.subTest(side=side,triggered=triggered):
                    f,on_candle,account,position=self.controlled_open(side)
                    other='short' if side=='long' else 'long'
                    # Force a close without depending on a particular price pattern.
                    setattr(f[side+'_cfg'],'exit_score_threshold',0)
                    gen=on_candle(StrategyContext(22,'probe',account,(position,)))
                    decision=next(gen)
                    self.assertEqual((decision.action,decision.side),('close',side))
                    expiry=50 if triggered else 1000
                    closed=StrategyContext(22,'probe',replace(account,cooldown_until_index=expiry),())
                    result={'profit':0.,'cooldown_triggered':triggered,'cooldown_until_index':expiry}
                    with self.assertRaises(StopIteration):
                        gen.send(ExecutionReceipt(closed,result,position))
                    self.assertEqual(f['cooldowns'],{side:50 if triggered else -1,other:1000})

    def test_same_side_close_only_changes_its_own_cooldown(self):
        for side in ('long','short'):
            with self.subTest(side=side):
                f=self.job().features
                other='short' if side=='long' else 'long'
                f['cooldowns'].update({side:42,other:99})
                ma._record_side_cooldown(f['cooldowns'],side,{'cooldown_triggered':False,'cooldown_until_index':99})
                self.assertEqual(f['cooldowns'],{side:42,other:99})
                ma._record_side_cooldown(f['cooldowns'],side,{'cooldown_triggered':True,'cooldown_until_index':120})
                self.assertEqual(f['cooldowns'],{side:120,other:99})

    def test_engine_receipt_distinguishes_new_cooldown_from_retained_account_value(self):
        from trade_engine import AccountState, Position, TradeEngine
        for side in ('long','short'):
            for move,triggered in ((0.,False),(.03,False),(.05,True)):
                with self.subTest(side=side,move=move):
                    engine=TradeEngine(first_balance=1000.,optimize=True,verbose=False,fee_rate=0.)
                    account=AccountState(1000.,cooldown_until_index=999)
                    opened=(engine.open_long if side=='long' else engine.open_short)(
                        0,[100.],['2026-01-01'],account,trade_amount_percent=.1,leverage=2.)
                    p=Position.from_open_result(opened,trade_id='probe',side=side,entry_index=0,
                        high_price=100.,low_price=100.,reason='probe')
                    price=100*(1+move if side=='long' else 1-move)
                    result=engine.close_at_reference(p,account,price,'2026-01-02',reason='probe')
                    self.assertEqual(result['cooldown_triggered'],triggered)

    def test_liquidation_does_not_copy_opposite_cooldown(self):
        for side in ('long','short'):
            with self.subTest(side=side):
                f=self.job().features
                other='short' if side=='long' else 'long'
                f['cooldowns'].update({side:42,other:1000})
                _,_,protective,_,_=ma._make_handlers(f)
                account=AccountSnapshot(1000.,1000.,1000.,0.,0.,True,1000,-10.)
                position=PositionSnapshot('probe',side,100.,1,100.,100.,1.,1.,'ma_strategy','probe')
                context=StrategyContext(20,'probe',account,())
                protective(context,ExecutionReceipt(context,{'profit':-10.,'close_price':90.},position))
                self.assertEqual(f['cooldowns'],{side:42,other:1000})


if __name__=='__main__':unittest.main()
