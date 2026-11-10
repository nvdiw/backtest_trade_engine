from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from candle_study import CandleStudyConfig,load_candles,analyze_candles,date_bounds


def write_hours(path,start='2024-01-01',end='2024-01-04'):
    clock=pd.date_range(start,end,freq='15min',inclusive='left',tz='Asia/Tehran')
    width=np.where(clock.day==2,.2,2.)
    high=np.where((clock.hour==17)&(clock.minute==15),100+width/2,100.05)
    low=np.where((clock.hour==17)&(clock.minute==45),100-width/2,99.95)
    close=np.where((clock.hour==17)&(clock.minute==45),100+width/5,100.)
    high=np.maximum(high,close)
    utc=clock.tz_convert('UTC')
    raw=pd.DataFrame({'Open time':utc,'Close time':utc+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1),
        'Open':100.,'High':high,'Low':low,'Close':close,'Volume':10.})
    raw.to_csv(path,index=False);return raw


class HourlyStudyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'hours.csv';write_hours(self.path)
        self.config=CandleStudyConfig(timezone='Asia/Tehran')

    def tearDown(self):self.temp.cleanup()

    def analyze(self):
        frame,meta=load_candles(self.path,self.config);return analyze_candles(frame,meta,self.config)

    def test_tehran_five_pm_is_the_correct_hour_and_repetition_is_not_assumed(self):
        study=self.analyze()['hourly_study'];profile=study['profiles']['complete'][17]
        self.assertEqual(study['complete_hours'],72);self.assertEqual(profile['sample_days'],3)
        self.assertEqual(profile['hour_events_050'],2);self.assertEqual(profile['sharp_days_050'],2)
        self.assertAlmostEqual(profile['mean_range_pct'],1.4);self.assertAlmostEqual(profile['median_range_pct'],2)
        self.assertAlmostEqual(profile['mean_open_index'],100)
        self.assertAlmostEqual(profile['mean_high_index'],100.7);self.assertAlmostEqual(profile['mean_low_index'],99.3)
        rows=[dict(zip(study['records']['columns'],row)) for row in study['records']['rows']]
        first=next(row for row in rows if row['time'].startswith('2024-01-01T17:00'))
        self.assertEqual(first['time'],'2024-01-01T17:00:00+03:30')
        self.assertEqual((first['open'],first['high'],first['low'],first['close']),(100,101,99,100.4))
        self.assertEqual(first['volume'],40);self.assertEqual(first['candles'],4)
        self.assertIn('17:15',first['high_time']);self.assertIn('17:45',first['low_time'])
        self.assertEqual(first['day_hour_rank'],1)

    def test_missing_quarter_stays_visible_and_is_excluded_from_complete_mean(self):
        raw=write_hours(self.path);raw.drop(17*4+1).to_csv(self.path,index=False)
        study=self.analyze()['hourly_study'];complete=study['profiles']['complete'][17];observed=study['profiles']['observed'][17]
        self.assertEqual((complete['sample_hours'],observed['sample_hours']),(2,3))
        self.assertEqual(study['incomplete_hours'],1)
        self.assertEqual(complete['incomplete_hours'],1)
        self.assertEqual(complete['reference_days'],2)
        self.assertEqual(observed['candles'],11)

    def test_historical_dst_missing_and_repeated_clock_hours_keep_offsets(self):
        for start,end,expected in [('2018-03-21','2018-03-24',71),('2018-09-20','2018-09-23',73)]:
            with self.subTest(start=start):
                write_hours(self.path,start,end);study=self.analyze()['hourly_study']
                self.assertEqual(study['complete_hours'],expected)
                self.assertEqual(sum(sum(day['expected']) for day in study['calendar']),expected)
                if expected==71:self.assertTrue(any(0 in day['expected'] for day in study['calendar']))
                else:
                    repeated=next(day for day in study['calendar'] if 2 in day['expected']);hour=repeated['expected'].index(2)
                    records=[row[0] for row in study['records']['rows'] if row[0].startswith(repeated['date']+'T'+str(hour).zfill(2))]
                    self.assertEqual(len(records),2);self.assertNotEqual(records[0][-6:],records[1][-6:])
                    self.assertEqual(study['profiles']['complete'][hour]['repeated_hour_observations'],1)

    def test_local_inclusive_day_crops_and_monthly_profiles_preserve_counts(self):
        lower,upper=date_bounds('2024-01-02','2024-01-02',self.config.timezone)
        frame,meta=load_candles(self.path,self.config,start=lower,end=upper);data=analyze_candles(frame,meta,self.config)
        study=data['hourly_study'];self.assertEqual(study['complete_hours'],24)
        self.assertEqual(study['profiles']['complete'][17]['hour_events_050'],0)
        self.assertEqual(sum(row['sample_hours'] for row in study['monthly']['complete']),24)
        self.assertEqual(sum(row['sample_hours'] for row in study['weekday_profiles']['complete']),24)

    def test_mean_candle_normalizes_each_observation_before_averaging(self):
        raw=write_hours(self.path)
        local=pd.to_datetime(raw['Open time'],utc=True).dt.tz_convert('Asia/Tehran')
        raw.loc[local.dt.day.eq(3),['Open','High','Low','Close']]*=10
        raw.to_csv(self.path,index=False)
        profile=self.analyze()['hourly_study']['profiles']['complete'][17]
        self.assertAlmostEqual(profile['mean_range_pct'],1.4)
        self.assertAlmostEqual(profile['mean_high_index'],100.7)
        self.assertAlmostEqual(profile['mean_low_index'],99.3)
        self.assertAlmostEqual(profile['mean_close_index'],100.28)


if __name__=='__main__':unittest.main()
