"""Entry/exit isolation, inherited compatibility and causal MA preparation."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np

import ma_strategy as ma
from strategies.ma.backtest import prepare_ma_backtest
from strategies.ma.config import build_ma_strategy_config as build, directional_config, ma_phase_config, MA_PERIOD_FIELDS
from strategy_contract import AccountSnapshot, ExecutionReceipt, PositionSnapshot, StrategyContext
from tests.ma_parity_support import BASE, write_candles


class MAOpenCloseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name)/'candles.csv'
        write_candles(cls.path)

    @classmethod
    def tearDownClass(cls):
        from market_data import clear_market_data_cache
        from trade_engine import TradeEngine
        clear_market_data_cache(); TradeEngine.load_market_data.cache_clear()
        cls.temp.cleanup()

    def job(self, tune=None, **options):
        return prepare_ma_backtest(build({**BASE, **(tune or {})}),300,7000,
            optimize=True,data_file=self.path,timeframe='15m',research=True,
            show_chart=False,write_trades=False,write_excel=False,**options)

    def test_inheritance_and_string_coercion(self):
        cfg=build({'long_ema_16_period':8,'short_ema_16_period':12,
                   'exit_ma_50_period':'60','long_exit_ema_16_period':'14'})
        a=ma_phase_config(directional_config(cfg,'long'),'exit')
        b=ma_phase_config(directional_config(cfg,'short'),'exit')
        self.assertEqual((a.ema_16_period,a.ma_50_period,b.ema_16_period,b.ma_50_period),(14,60,12,60))

    def test_explicit_equal_periods_match_every_trade_and_result(self):
        explicit={f'{side}_exit_{name}':getattr(directional_config(build(BASE),side),name)
                  for side in ('long','short') for name in MA_PERIOD_FIELDS}
        with patch.dict('os.environ',{'BTE_DATA_FILE':str(self.path),'BTE_TIMEFRAME':'15m'}):
            a=ma.ma_strategy(BASE,300,7000,research=True,trace=True)
            b=ma.ma_strategy({**BASE,**explicit},300,7000,research=True,trace=True)
        self.assertEqual(a,b)

    def test_exit_history_cannot_change_entry_arrays_or_cross_events(self):
        a=self.job().features
        b=self.job({'long_exit_ema_16_period':35,'long_exit_ma_50_period':70,
                    'long_exit_ma_100_period':200,'long_exit_ma_200_period':500}).features
        for side in ('long','short'):
            for name in ('ema_16','ma_50','ma_100','ma_200','adx','atr','rsi_list'):
                np.testing.assert_array_equal(a[side+'_'+name],b[side+'_'+name])
            self.assertEqual(a[side+'_cross_events'],b[side+'_cross_events'])
        self.assertFalse(np.array_equal(a['exit_arrays']['long']['ema_16'],b['exit_arrays']['long']['ema_16']))
        np.testing.assert_array_equal(a['exit_arrays']['short']['ema_16'],b['exit_arrays']['short']['ema_16'])

    def test_chart_entry_and_exit_scores_match_signal_receipts(self):
        thresholds = {'long_entry_score': 4, 'short_entry_score': 5,
                      'long_exit_score': 3, 'short_exit_score': 4}
        tune = {**BASE, 'optimize': False, 'indicator_precision': 'full',
                **{f'{name}_threshold': value for name, value in thresholds.items()}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'chart.png'
            ma.ma_strategy(tune, 300, 2400, data_file=self.path, timeframe='15m',
                           output_dir=directory, chart_file=path, show_chart=False,
                           write_trades=False, write_excel=False, verbose=False)
            chart = json.loads(path.with_suffix('.data.json').read_text(encoding='utf-8'))
        panel = next(panel for panel in chart['panels'] if panel['title'] == 'Entry / Exit Scores')
        self.assertTrue(panel['trade_scores'])
        for score_key, threshold in thresholds.items():
            scores = panel['series'][score_key]
            self.assertEqual(len(scores), len(chart['times']))
            self.assertTrue(any(score is not None and score < threshold for score in scores))
            if score_key.endswith('entry_score'):
                self.assertNotIn(None, scores)  # The fixture has warmed indicators.
                self.assertNotIn(score_key, panel['series_styles'])  # Solid line.
            else:
                self.assertIsNone(scores[0])  # No position to evaluate on the first candle.
                self.assertIsNone(scores[-1])  # No exit decision without a next open.
                self.assertEqual(panel['series_styles'][score_key], 'points')
            self.assertEqual(panel['series'][score_key + '_threshold'], [threshold] * len(scores))
            self.assertEqual(panel['series_styles'][score_key + '_threshold'], 'dashed')
        seen = set()
        for event in chart['events']:
            signal = event['signal_bar']
            decision = event['decision']
            if decision['kind'] not in ('ma_entry_score', 'ma_exit_score'):
                continue
            score_key = event['side'] + decision['kind'][2:]
            seen.add(score_key)
            self.assertEqual(event['bar'], signal + 1)
            self.assertEqual(panel['series'][score_key][signal], decision['score'])
            self.assertEqual(decision['threshold'], thresholds[score_key])
            self.assertEqual(decision['score'], sum(rule['points'] for rule in decision['components']))
        self.assertEqual(seen, set(thresholds))

    def test_exit_arrays_match_entry_calculation_with_same_periods(self):
        periods=dict(ema_16_period=14,ma_50_period=60,ma_100_period=120,ma_200_period=240)
        a=self.job({'long_exit_'+k:v for k,v in periods.items()}).features
        b=self.job({'long_'+k:v for k,v in periods.items()}).features
        for name in ('ema_16','ma_50','ma_100','ma_200'):
            np.testing.assert_array_equal(a['exit_arrays']['long'][name],b['long_'+name])
        self.assertEqual(a['exit_cross_events']['long'],b['long_cross_events'])

    def test_invalid_exit_order_and_optimizer_warmup(self):
        self.assertFalse(ma.is_valid_candidate({'long_exit_ema_16_period':70,'long_exit_ma_50_period':30}))
        self.assertFalse(ma.is_valid_candidate({'short_exit_ma_200_period':0}))
        self.assertEqual(ma.maximum_optimizer_warmup({'short_exit_ma_200_period':[240,400]},BASE),400)
        self.assertEqual(ma.maximum_optimizer_warmup({'exit_ma_200_period':[240,400]},BASE),400)

    def test_focused_generator_validates_against_fixed_base_periods(self):
        from optimizer_candidates import SmartCandidateGenerator
        from strategy_adapter import resolve_strategy
        adapter=resolve_strategy('ma')
        base={**BASE,'long_ma_100_period':90,'long_exit_ma_100_period':90,
              'long_exit_ema_16_period':10,'long_exit_ma_50_period':25}
        grid={'long_ema_16_period':[8,14], 'long_exit_ma_50_period':[60,95]}
        generator=SmartCandidateGenerator(grid,baseline_params=base,strategy_adapter=adapter)
        proposed=generator.generate(10)
        self.assertTrue(proposed)
        self.assertTrue(all(row['long_exit_ma_50_period']==60 for row in proposed))
        self.assertTrue(all(adapter.validate_candidate({**base,**row}) for row in proposed))

    def test_future_candles_cannot_change_past_exit_features(self):
        import pandas as pd
        frame = pd.read_csv(self.path)
        other = self.path.with_name('future_changed.csv')
        for name in ('Open', 'High', 'Low', 'Close'):
            frame.loc[4300:, name] *= 7
        frame.to_csv(other, index=False)
        tune={'long_exit_ema_16_period':14,'long_exit_ma_50_period':60}
        a=self.job(tune).features
        b=prepare_ma_backtest(build({**BASE,**tune}),300,7000,optimize=True,
            data_file=other,timeframe='15m',show_chart=False,write_trades=False,write_excel=False).features
        for name in ('ema_16','ma_50','ma_100','ma_200'):
            np.testing.assert_array_equal(a['exit_arrays']['long'][name][:4000],b['exit_arrays']['long'][name][:4000])
        self.assertEqual({i:x for i,x in a['exit_cross_events']['long'].items() if i<4000},
                         {i:x for i,x in b['exit_cross_events']['long'].items() if i<4000})

    def test_exit_decision_reads_exit_ma_when_entry_ma_says_hold(self):
        for side in ('long','short'):
            with self.subTest(side=side):
                tune={side+'_entry_score_threshold':0,side+'_exit_score_threshold':1,
                      side+'_exit_score_ema_cross':1,side+'_post_cross_penalty_score':0}
                for name in ('loss_guard_1','loss_guard_2','profit_guard_1','profit_guard_2',
                             'ema_slope','ma_trend','trailing','adx','opposite_candle'):
                    tune[side+'_exit_score_'+name]=0
                f=self.job(tune).features
                f[side+'_ready']=True; f[('short' if side=='long' else 'long')+'_ready']=False
                f[side+'_state'].update(cross_seen=True,last_cross_dir='bull' if side=='long' else 'bear',last_cross_index=19)
                f['exit_arrays']={s:dict(a) for s,a in f['exit_arrays'].items()}
                f['exit_arrays'][side]['ema_16']=[90. if side=='long' else 110.]*6700
                f['exit_arrays'][side]['ma_50']=[100.]*6700
                f[side+'_ema_16']=[110. if side=='long' else 90.]*6700
                f[side+'_ma_50']=[100.]*6700
                account=AccountSnapshot(1000.,1000.,1000.,0.,0.,True,1000,50.)
                _,on_candle,_,_,_=ma._make_handlers(f)
                stream=on_candle(StrategyContext(20,'probe',account,()))
                decision=next(stream);self.assertEqual((decision.action,decision.side),('open',side))
                p=PositionSnapshot('probe',side,100.,21,100.,100.,1.,1.,'ma_strategy','probe')
                with self.assertRaises(StopIteration):
                    stream.send(ExecutionReceipt(StrategyContext(20,'probe',account,(p,)),{'profit':0},p))
                decision=next(on_candle(StrategyContext(22,'probe',account,(p,))))
                self.assertEqual((decision.action,decision.side),('close',side))
