"""Cross-boundary tests for the continuous Pressure workflow."""
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from optimizer_monthly_selection import paired_training_winners
from market_data import TAKER_BUY_BASE_VOLUME
from optimizer_pressure_walk import plan
from strategies.pressure.walk_forward import replay
from tests.test_pressure_strategy import BREAKOUT, REFERENCE_TUNE, fixture


class PressureWalkTests(unittest.TestCase):
    def test_calendar_has_no_gap_and_includes_partial_last_month(self):
        for end in ('2026-11-28','2026-12-01'):
            plans = plan('2025-01-01', end, '2020-01-01', 24)
            for name, folds in plans.items():
                self.assertEqual(len(folds), 23)
                self.assertEqual(folds[1]['train'][0][:10],
                                 '2020-01-01' if name == 'expanding' else '2023-02-01')
                for prev, fold in zip(folds, folds[1:]):
                    self.assertEqual(prev['test'][1], fold['train'][1])
                    self.assertEqual(fold['test'][0], fold['train'][1])
                self.assertEqual(folds[-1]['test'][1][:10], end)
                self.assertEqual(folds[-1]['partial'], end=='2026-11-28')

    def test_recent_score_prefers_last_six_and_obeys_gates(self):
        rows = []
        months = [f'2023-{i:02}' for i in range(1,13)]
        for i, series in enumerate(([.02]*6+[.01]*6, [.01]*6+[.02]*6, [.2]*12), 1):
            values = dict(total_profit_percent=100*(math.prod(1+x for x in series)-1),
                          closed_trades=100, maximum_drawdown=-50 if i==3 else -10,
                          monthly_returns=series, monthly_return_months=months,
                          monthly_full_observed_months=12, monthly_partial_months=0)
            rows.append(dict(test_index=i,result_json=json.dumps(values),parameters_json='{}'))
        controls = paired_training_winners(rows, months, min_trades=10, max_drawdown=25,
                                            recent_instead_of_rolling=True)
        self.assertEqual(set(controls), {'monthly','profit','recent'})
        self.assertEqual(controls['recent']['index'], 2)

    def test_real_engine_keeps_setup_entry_and_exit_across_midnight(self):
        for split, expected in ((1,'waiting'),(2,'pending'),(3,'active')):
            with self.subTest(split=split), tempfile.TemporaryDirectory() as temp:
                frame = fixture()
                frame.loc[BREAKOUT, 'High'] = 102.5
                frame.loc[BREAKOUT+1:BREAKOUT+3,['Open','High','Low','Close']] = [
                    [102.,102.2,100.4,100.8],[100.9,103.5,100.2,102.3],[102.3,102.45,100.6,101.3]]
                frame = pd.concat([frame,frame.iloc[[-1]]],ignore_index=True)
                first = pd.Timestamp('2025-02-01') - pd.Timedelta(minutes=15*(BREAKOUT+split))
                frame['Open time'] = pd.date_range(first, periods=len(frame), freq='15min')
                frame['Close time'] = frame['Open time']+pd.Timedelta(minutes=15,milliseconds=-1)
                data = Path(temp)/'candles.csv'
                frame.to_csv(data,index=False)
                base = dict(REFERENCE_TUNE, peak_stop_arm_r=1., peak_stop_fraction=.5,
                            trail_activation_r=4.,target_floor_fraction=1.,long_take_profit_r=5.,
                            side_drawdown_trigger_pct=20.,size_from_equity=True)
                changed = dict(base, peak_stop_arm_r=0., long_buy_share=.99)
                result = replay(data, BREAKOUT, len(frame), {'2025-01':base,'2025-02':changed})
                first_month, second_month = result['rows']
                self.assertTrue(first_month['state'][expected])
                self.assertEqual(first_month['end_equity'],second_month['start_equity'])
                self.assertEqual(second_month['events'][-1]['reason'],'peak_stop_exit')
                self.assertEqual(result['metrics']['closed_trades'],1)
                self.assertEqual(pd.Timestamp(second_month['activated']),frame.iloc[-1]['Open time'])
                self.assertEqual(result['metrics'],replay(data,BREAKOUT,len(frame),
                                 {'2025-01':base,'2025-02':base})['metrics'])
                self.assertEqual(first_month,replay(data,BREAKOUT,BREAKOUT+split,
                                 {'2025-01':base})['rows'][0])

    def test_pending_exit_executes_once_before_new_rules_and_preserves_risk(self):
        frame = fixture()
        frame.loc[BREAKOUT, 'High'] = 102.5
        frame.loc[BREAKOUT+1:BREAKOUT+3,['Open','High','Low','Close']] = [
            [102.,102.2,100.4,100.8], [100.9,101.,100.4,100.45],[100.55,100.8,100.5,100.7]]
        frame.loc[BREAKOUT+1, TAKER_BUY_BASE_VOLUME] = 60.
        frame.loc[BREAKOUT+2, TAKER_BUY_BASE_VOLUME] = 20.
        frame = pd.concat([frame,frame.iloc[[-1]]],ignore_index=True)
        first = pd.Timestamp('2025-02-01') - pd.Timedelta(minutes=15*(BREAKOUT+3))
        frame['Open time'] = pd.date_range(first, periods=len(frame), freq='15min')
        frame['Close time'] = frame['Open time']+pd.Timedelta(minutes=15,milliseconds=-1)
        base = dict(REFERENCE_TUNE, long_retest_bars=1, long_retest_min_taker_share=.55,
                    long_adverse_flow_exit_bars=2, long_adverse_flow_exit_loss_r=.3,
                    side_drawdown_trigger_pct=20., size_from_equity=True)
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)/'candles.csv'
            frame.to_csv(data,index=False)
            result = replay(data,BREAKOUT,len(frame),{'2025-01':base,'2025-02':dict(
                base,long_adverse_flow_exit_bars=0)})
        jan, feb = result['rows']
        self.assertTrue(jan['state']['pending_exit'])
        self.assertEqual(feb['trades'],1)
        self.assertEqual(feb['events'][0]['reason'],'adverse_flow_exit')
        self.assertEqual(pd.Timestamp(feb['events'][0]['time']),pd.Timestamp('2025-02-01'))
        self.assertGreater(feb['state']['underwater']['long'],0)
        self.assertEqual(feb['state']['underwater']['short'],0)
        self.assertEqual(pd.Timestamp(feb['activated']),pd.Timestamp('2025-02-01 00:15'))

    def test_finished_flag_cannot_hide_a_short_search(self):
        import optimizer_monthly as wf
        from types import SimpleNamespace
        args = SimpleNamespace(mode='smart',auto=False,tests=4,seed=1)
        with tempfile.TemporaryDirectory() as tmp, patch('optimize.run_optimization'), patch(
                'optimize._load_json',return_value=dict(search_finished=True,completed_tests=3)):
            with self.assertRaises(KeyboardInterrupt):
                wf.search_fold(args,wf.calendar_plan('2025-01-01','2025-02-01')[0],
                               tmp,{}, {'x':[1,2,3,4]},1)
