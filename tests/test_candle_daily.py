"""Hand-calculated daily OHLC and recurring calendar-day contracts."""
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from candle_study import CandleStudyConfig,load_candles,analyze_candles


def fixture(path):
    times=pd.date_range('2024-01-01','2024-04-01',freq='15min',inclusive='left',tz='UTC')
    base=(100+times.month*100).to_numpy(dtype=float)
    quarter=(times.hour*4+times.minute//15).to_numpy()
    width=np.where(times.day==1,12.,np.where(times.day==3,8.,2.))
    closing=np.where(quarter==95,base*(1+width/400),base)
    high=np.where(quarter==18,base*(1+width/200),np.maximum(base*1.001,closing))
    low=np.where(quarter==70,base*(1-width/200),base*.999)
    frame=pd.DataFrame({'Open time':times,'Close time':times+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1),
        'Open':base,'High':high,'Low':low,'Close':closing,'Volume':10.})
    frame.to_csv(path,index=False)
    return frame


class DailyCandleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.path=Path(cls.temp.name)/'daily.csv';fixture(cls.path)
        cls.config=CandleStudyConfig();frame,meta=load_candles(cls.path,cls.config)
        cls.data=analyze_candles(frame,meta,cls.config)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_real_daily_ohlc_uses_extremes_first_open_and_last_close(self):
        day=self.data['daily'][0]
        for key,value in dict(daily_open=200,daily_high=212,daily_low=188,daily_close=206,
                              day_range_pct=12,day_body_pct=3,day_return_pct=3,day_body_share_pct=25,
                              day_upper_wick_pct=3,day_lower_wick_pct=6,day_close_position_pct=75,
                              day_up_excursion_pct=6,day_down_excursion_pct=6,daily_volume=960).items():
            with self.subTest(metric=key):self.assertAlmostEqual(day[key],value)
        self.assertTrue(day['complete'])
        self.assertIn('T04:30:00',day['day_high_time']);self.assertIn('T17:30:00',day['day_low_time'])
        self.assertIn('T00:00:00',day['day_first_candle_time']);self.assertIn('T23:45:00',day['day_last_candle_time'])
        self.assertLess(day['mean_range_pct'],day['day_range_pct'])

    def test_first_and_third_rank_by_daily_percentages_across_price_levels(self):
        profiles=self.data['daily_study']['profiles']['complete']
        ranked=sorted(profiles,key=lambda row:row['mean_day_range_pct'],reverse=True)
        self.assertEqual([row['day'] for row in ranked[:2]],[1,3])
        self.assertAlmostEqual(ranked[0]['mean_day_range_pct'],12)
        self.assertAlmostEqual(ranked[1]['mean_day_range_pct'],8)
        for row in ranked[:2]:
            self.assertEqual(row['sample_days'],3);self.assertEqual(row['daily_events_5'],3)
            self.assertEqual(row['reference_months'],3);self.assertEqual(row['above_month_median_days'],3)
        self.assertEqual(ranked[0]['month_wins'],3)
        self.assertEqual(ranked[1]['month_wins'],0)
        for day in [row for row in self.data['daily'] if row['values']['day']==3]:self.assertEqual(day['month_day_rank'],2)

    def test_leap_day_and_nonexistent_month_days_do_not_create_zero_samples(self):
        lookup={row['day']:row for row in self.data['daily_study']['profiles']['complete']}
        self.assertEqual(lookup[29]['sample_days'],3)
        self.assertEqual(lookup[30]['sample_days'],2)
        self.assertEqual(lookup[31]['sample_days'],2)
        self.assertEqual(sum(row['sample_days'] for row in lookup.values()),91)
        self.assertEqual(self.data['daily_study']['complete_reference_months'],3)

    def test_missing_extreme_is_observed_but_excluded_from_default_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'gap.csv';raw=fixture(path).drop(18);raw.to_csv(path,index=False)
            frame,meta=load_candles(path,self.config);data=analyze_candles(frame,meta,self.config)
            day=data['daily'][0]
            self.assertFalse(day['complete']);self.assertAlmostEqual(day['daily_high'],206)
            self.assertAlmostEqual(day['day_range_pct'],9)
            complete=next(row for row in data['daily_study']['profiles']['complete'] if row['day']==1)
            observed=next(row for row in data['daily_study']['profiles']['observed'] if row['day']==1)
            self.assertEqual((complete['sample_days'],observed['sample_days']),(2,3))
            self.assertAlmostEqual(complete['mean_day_range_pct'],12)
            self.assertAlmostEqual(observed['mean_day_range_pct'],11)
            self.assertEqual(complete['reference_months'],2)
            self.assertIsNone(day['month_day_rank'])
            self.assertEqual(data['daily_study']['incomplete_days'],1)

    def test_partial_date_range_keeps_missing_daily_statistics_distinct_from_zero(self):
        frame,meta=load_candles(self.path,self.config,start='2024-01-10 12:00',end='2024-01-12 12:00')
        data=analyze_candles(frame,meta,self.config);profiles=data['daily_study']['profiles']['complete']
        self.assertEqual(data['daily_study']['complete_days'],1)
        self.assertEqual([row['sample_days'] for row in profiles],[0,1,0])
        self.assertIsNone(profiles[0]['mean_day_range_pct'])
        self.assertIsNone(profiles[0]['up_rate_pct'])
        self.assertEqual(profiles[0]['reference_months'],0)
        self.assertTrue(all(row['month_day_rank'] is None for row in data['daily']))

    def test_large_input_range_is_flagged_and_preserved_while_median_is_robust(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'extreme.csv';raw=fixture(path);raw.loc[18,'High']=4000;raw.to_csv(path,index=False)
            before=path.read_bytes();frame,meta=load_candles(path,self.config);data=analyze_candles(frame,meta,self.config)
            review=data['daily_study']['quality_review']['days']
            self.assertEqual(len(review),1);self.assertEqual(review[0]['date'],'2024-01-01')
            self.assertEqual(review[0]['high'],4000)
            profile=next(row for row in data['daily_study']['profiles']['complete'] if row['day']==1)
            self.assertGreater(profile['mean_day_range_pct'],600)
            self.assertAlmostEqual(profile['median_day_range_pct'],12)
            self.assertEqual(path.read_bytes(),before)

    def test_signed_daily_change_is_distinct_from_body_and_intraday_direction_counts(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'direction.csv';raw=fixture(path).iloc[:96].copy()
            for closing,net,up,down,flat in [(206,3,1,0,0),(194,-3,0,1,0),(200,0,0,0,1)]:
                with self.subTest(closing=closing):
                    raw.loc[95,'Close']=closing
                    raw.loc[95,'Low']=min(199.8,closing)
                    raw.loc[95,'High']=max(200.2,closing)
                    raw.to_csv(path,index=False)
                    frame,meta=load_candles(path,self.config);data=analyze_candles(frame,meta,self.config)
                    day=data['daily'][0];profile=data['daily_study']['profiles']['complete'][0]
                    self.assertAlmostEqual(day['day_return_pct'],net)
                    self.assertAlmostEqual(day['day_body_pct'],abs(net))
                    self.assertEqual((profile['up_days'],profile['down_days'],profile['flat_days']),(up,down,flat))


if __name__=='__main__':unittest.main()
