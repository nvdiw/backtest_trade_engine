"""Price-scale, causality and invalid-indicator regressions for MA execution."""
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from indicators import Indicator
from market_data import clear_market_data_cache
from strategies.ma.config import build_validated_ma_strategy_config as build
from strategies.ma.backtest import prepare_ma_backtest
from strategies.ma import strategy as ma
from strategy_contract import AccountSnapshot, StrategyContext
from tests.ma_parity_support import BASE
from trade_engine import TradeEngine


def series(indicator, close, high, low, period=14):
    atr = indicator.get_ATR(high, low, close, period)
    return dict(ma=indicator.get_MA(period), ema=indicator.get_EMA(period),
                atr=atr, atr_ma=indicator.get_ATR_MA(atr, 7),
                rsi=indicator.get_RSI(close, period), adx=indicator.get_ADX(high, low, close, period))


class FullPrecisionIndicatorTests(unittest.TestCase):
    def test_sma_and_sma_seeded_ema_match_independent_small_price_reference(self):
        close = [0.00413, 0.00429, 0.00417, 0.00442, 0.00458, 0.00431]
        period = 3
        sma = [None, None] + [math.fsum(close[i-2:i+1])/period for i in range(2,len(close))]
        expected = [None, None, math.fsum(close[:period])/period]
        for price in close[period:]:
            expected.append((2*price+(period-1)*expected[-1])/(period+1))
        actual = Indicator(close)
        np.testing.assert_allclose(np.array(actual.get_MA(period),float),np.array(sma,float),rtol=1e-14,equal_nan=True)
        np.testing.assert_allclose(np.array(actual.get_EMA(period),float),np.array(expected,float),rtol=1e-14,equal_nan=True)
        self.assertTrue(all(x>0 for x in actual.get_MA(period)[2:]))
        self.assertGreater(len(set(actual.get_EMA(period)[2:])),1)

    def test_atr_uses_unrounded_wilder_recurrence(self):
        close = np.array([4.1,4.3,4.2,4.5,4.7,4.4])*1e-9
        high,low=close*1.02,close*.98
        tr=[max(high[i]-low[i],abs(high[i]-close[i-1]),abs(low[i]-close[i-1])) for i in range(1,len(close))]
        seed=math.fsum(tr[:3])/3
        expected=[None,None,None,seed]
        for value in tr[3:]: expected.append((expected[-1]*2+value)/3)
        actual=Indicator(close).get_ATR(high,low,close,3)
        np.testing.assert_allclose(np.array(actual,float),np.array(expected,float),rtol=1e-14,equal_nan=True)
        self.assertTrue(all(value>0 for value in actual[3:]))

    def test_price_indicators_are_scale_equivariant_and_rsi_adx_invariant(self):
        x=np.arange(700)
        close=100+4*np.sin(x/9)+2*np.cos(x/31)
        high,low=close+.8,close-.7
        baseline=series(Indicator(close),close,high,low)
        for factor in (1e-9,1e-5,1e6):
            scaled=series(Indicator(close*factor),close*factor,high*factor,low*factor)
            for name,values in baseline.items():
                divisor=factor if name in ('ma','ema','atr','atr_ma') else 1
                with self.subTest(factor=factor,indicator=name):
                    np.testing.assert_allclose(np.array(scaled[name],float)/divisor,np.array(values,float),rtol=1e-10,atol=1e-10,equal_nan=True)

    def test_future_suffix_does_not_change_any_indicator_prefix(self):
        close=100+np.sin(np.arange(400)/9)
        first=series(Indicator(close[:200]),close[:200],close[:200]+1,close[:200]-1)
        changed=close.copy();changed[200:]*=11
        second=series(Indicator(changed),changed,changed+1,changed-1)
        for name in first:
            np.testing.assert_array_equal(np.array(first[name],float),np.array(second[name][:200],float))

    def test_flat_market_is_neutral_not_overbought_or_nonfinite_adx(self):
        close=np.full(80,0.0000004)
        indicator=Indicator(close)
        self.assertEqual(indicator.get_RSI(close,14)[14:],[50.]*66)
        self.assertEqual(indicator.get_ADX(close,close,close,14)[1:],[0.]*79)
        self.assertTrue(all(v>0 for v in indicator.get_EMA(14)[13:]))

    def test_invalid_periods_fail_with_clear_errors(self):
        indicator=Indicator([1.,2.,3.])
        methods=[lambda p:indicator.get_MA(p),lambda p:indicator.get_EMA(p),
                 lambda p:indicator.get_ATR([2.]*3,[1.]*3,[1.5]*3,p),
                 lambda p:indicator.get_ATR_MA([1.]*3,p),
                 lambda p:indicator.get_RSI([1.]*3,p),
                 lambda p:indicator.get_ADX([2.]*3,[1.]*3,[1.5]*3,p),
                 lambda p:indicator.get_volume_avg([1.]*3,p)]
        for value in (0,-1,True,1.5):
            for method in methods:
                with self.subTest(value=value),self.assertRaisesRegex(ValueError,'positive integer'):
                    method(value)


class MAScalePrecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.temp.name)
        x=np.arange(1800)
        close=100+8*np.sin(x/18)+3*np.sin(x/137)
        times=pd.date_range('2025-01-01',periods=len(x),freq='15min')
        cls.paths={}
        for name,factor in (('normal',1.),('tiny',1e-7)):
            path=cls.root/(name+'.csv')
            pd.DataFrame({'Open time':times,'Close time':times+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1),
                          'Open':close*factor,'Close':close*factor,'High':(close+1)*factor,'Low':(close-1)*factor,
                          'Volume':100+x%47}).to_csv(path,index=False)
            cls.paths[name]=path

    @classmethod
    def tearDownClass(cls):
        TradeEngine.load_market_data.cache_clear();clear_market_data_cache()
        for cache in ma._INDICATOR_CACHE.values():cache.clear()
        cls.temp.cleanup()

    def tune(self, **changes):
        return {**BASE,'indicator_precision':'full',**changes}

    def job(self, name='normal', **changes):
        return prepare_ma_backtest(build(self.tune(**changes)),300,1600,optimize=True,
                                  data_file=self.paths[name],timeframe='15m',research=True,
                                  show_chart=False,write_trades=False,write_excel=False)

    def test_full_precision_is_default_for_existing_best_parameter_files(self):
        config=build({'ema_16_period':8})
        self.assertEqual(config.indicator_precision,'full')
        with self.assertRaisesRegex(ValueError,'indicator_precision'):build({'indicator_precision':'automatic'})

    def test_invalid_runtime_periods_and_boolean_typos_cannot_run_silently(self):
        for tune in ({'period_atr':0},{'long_ma_50_period':0},{'ema_16_period':1.5},
                     {'ema_16':1.5},
                     {'period_rsi':True},{'monthly_profit_close_filter':'flase'},
                     {'fee_rate':float('nan')},{'short_exit_ema_16_period':1000}):
            with self.subTest(tune=tune),self.assertRaises(ValueError):build(tune)

    def test_fractional_scores_and_monthly_limits_are_preserved(self):
        config=build({'monthly_profit_percent_stop_trade':.1,'monthly_loss_percent_stop_trade':.25,
                      'entry_score_threshold':6.25,'short_entry_score_threshold':4.75})
        self.assertEqual(config.monthly_profit_percent_stop_trade,.1)
        self.assertEqual(config.monthly_loss_percent_stop_trade,.25)
        self.assertEqual(config.entry_score_threshold,6.25)
        self.assertEqual(config.short_entry_score_threshold,4.75)

    def test_resume_cannot_mix_unversioned_or_conflicting_precision_campaigns(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            ma.validate_resume_campaign(root,{}, {})
            (root/'optimization_results.csv').write_text('test_index,score\n1,2\n')
            with self.assertRaisesRegex(ValueError,'predates the indicator precision fix'):
                ma.validate_resume_campaign(root,{}, {})
            ma.validate_resume_campaign(root,{'frozen_base_tune':{'indicator_precision':'legacy_rounded'}}, {})
            for version in (None,'ma-float64-v1'):
                with self.subTest(version=version),self.assertRaisesRegex(ValueError,'ADX tick-tie fix'):
                    ma.validate_resume_campaign(root,{'frozen_base_tune':{'indicator_precision':'full'},
                                                      'indicator_model_version':version}, {})
            ma.validate_resume_campaign(root,{'frozen_base_tune':{'indicator_precision':'full'},
                                              'indicator_model_version':ma.INDICATOR_MODEL_VERSION}, {})
            with self.assertRaisesRegex(ValueError,'conflicting'):
                ma.validate_resume_campaign(root,{'frozen_base_tune':{'indicator_precision':'full'}},
                                            {'config':{'base_tune':{'indicator_precision':'legacy_rounded'}}})

    def test_precision_modes_have_isolated_indicator_and_cross_caches(self):
        for order in (('full','legacy_rounded'),('legacy_rounded','full')):
            for cache in ma._INDICATOR_CACHE.values():cache.clear()
            original={mode:self.job('tiny',indicator_precision=mode).features for mode in order}
            for mode in order:
                again=self.job('tiny',indicator_precision=mode).features
                for side in ('long','short'):
                    np.testing.assert_array_equal(original[mode][side+'_ema_16'],again[side+'_ema_16'])
                    self.assertEqual(original[mode][side+'_cross_events'],again[side+'_cross_events'])
            self.assertFalse(np.array_equal(original['full']['long_ema_16'],original['legacy_rounded']['long_ema_16']))
            self.assertGreater(len(original['full']['long_cross_events']),0)

    def test_same_signals_and_account_results_on_different_price_scales(self):
        results=[]
        for name in ('normal','tiny'):
            with np.errstate(divide='raise',invalid='raise'):
                results.append(ma.ma_strategy(self.tune(),start=300,end=1600,data_file=self.paths[name],
                                              timeframe='15m',research=True,trace=True))
        first,second=results
        self.assertGreater(first['closed_trades'],0)
        self.assertEqual(first['decision_trace'],second['decision_trace'])
        self.assertEqual(first['closed_trades'],second['closed_trades'])
        self.assertEqual(first['monthly_profit_stop_months'],0)
        self.assertEqual(second['monthly_profit_stop_months'],0)
        self.assertEqual(second['indicator_model_version'],'ma-float64-v2')
        for key in ('final_balance','total_profit_percent','maximum_drawdown'):
            self.assertAlmostEqual(first[key],second[key],places=5,msg=key)

    def test_unavailable_price_indicators_do_not_suppress_protective_processing(self):
        for value in (0.,float('nan'),float('inf'),None):
            features=self.job().features
            for side in ('long','short'):
                features[side+'_ema_16']=list(features[side+'_ema_16'])
                features[side+'_ema_16'][20]=value
            before,*_=ma._make_handlers(features)
            account=AccountSnapshot(1000.,1000.,1000.,0.,0.,True,0,0.)
            self.assertFalse(before(StrategyContext(20,'probe',account,())))
            self.assertTrue(before(StrategyContext(20,'probe',account,(object(),))))

    def controlled(self, side, **changes):
        other='short' if side=='long' else 'long'
        features=self.job(**{other+'_enabled':False,side+'_entry_score_threshold':0,**changes}).features
        features[side+'_ready']=True;features[other+'_ready']=False
        features[side+'_state'].update(cross_seen=True,last_cross_dir='bull' if side=='long' else 'bear',
                                       last_cross_index=19,last_trade_cross_index=None)
        return features,StrategyContext(20,'probe',AccountSnapshot(1000.,1000.,1000.,0.,0.,True,0,0.),())

    def test_zero_and_nonfinite_atr_denominators_block_entry_without_division(self):
        for side in ('long','short'):
            for value in (0.,float('nan'),float('inf'),None):
                features,context=self.controlled(side,**{side+'_atr_filter':True})
                features[side+'_atr_ma']=[value]*1300
                _,candle,*_=ma._make_handlers(features)
                with np.errstate(all='raise'):
                    self.assertEqual(list(candle(context)),[])

    def test_zero_volume_is_not_a_volume_spike(self):
        for side in ('long','short'):
            weights={side+'_entry_score_'+key:0 for key in ('cross','ema_vs_ma50','ma_trend','ma_distance_or_candle','adx')}
            features,context=self.controlled(side,**weights,**{side+'_volume_filter':True,
                side+'_entry_score_threshold':1,side+'_entry_score_volume':1,side+'_entry_late_penalty':0,
                side+'_volume_spike_multiplier':1})
            features['volume_prices']=np.zeros(1300)
            features[side+'_vol_avg_15_list']=[0.]*1300
            _,candle,*_=ma._make_handlers(features)
            self.assertEqual(list(candle(context)),[])
            features['volume_prices']=np.full(1300,100.)
            features[side+'_vol_avg_15_list']=[100.]*1300
            _,candle,*_=ma._make_handlers(features)
            stream=candle(context)
            decision=next(stream)
            self.assertEqual((decision.action,decision.side),('open',side))
            stream.close()


if __name__=='__main__':unittest.main()
