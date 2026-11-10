"""Atlas denominators, true OHLC aggregation, and impulse versus wick movement."""
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from candle_study import CandleStudyConfig,load_candles,analyze_candles,date_bounds
from tests.test_candle_study import write_candles


class CandleTrendTests(unittest.TestCase):
    def analyze(self,modifier=None,*,start='2025-01-01',end='2025-01-01 01:00',timezone='UTC',select=None):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'candles.csv';raw=write_candles(path,start,end)
            if modifier is not None:raw=modifier(raw)
            raw.to_csv(path,index=False);config=CandleStudyConfig(timezone=timezone)
            lower,upper=date_bounds(*select,timezone) if select else (None,None)
            frame,meta=load_candles(path,config,start=lower,end=upper)
            return analyze_candles(frame,meta,config)['trend_study']

    def test_majority_green_native_candles_can_have_bearish_hour_ohlc(self):
        def modify(raw):
            raw['Open']=[100.,101.,102.,103.];raw['Close']=[101.,102.,103.,95.]
            raw['High']=raw[['Open','Close']].max(axis=1)+.1;raw['Low']=raw[['Open','Close']].min(axis=1)-.1
            return raw
        study=self.analyze(modify)
        native=study['units']['native']['modes']['observed']['profiles']['hour'][0]
        hour=study['units']['hour']['modes']['complete']['profiles']['hour'][0]
        self.assertEqual(native['models']['raw']['rates_pct'],dict(up=75.,down=25.,neutral=0.))
        self.assertEqual(hour['models']['raw']['rates_pct'],dict(up=0.,down=100.,neutral=0.))
        self.assertEqual(hour['models']['raw']['sharp']['impulse']['counts']['down'],1)
        r=dict(zip(study['periods']['hour']['columns'],study['periods']['hour']['rows'][0]))
        self.assertEqual((r['open'],r['high'],r['low'],r['close']),(100.,103.1,94.9,95.))
        self.assertEqual((r['native_up'],r['native_down'],r['native_neutral']),(3,1,0))

    def test_large_wick_is_not_mislabelled_a_directional_impulse(self):
        def modify(raw):raw['High']=120.;raw['Low']=80.;raw['Close']=100.1;return raw
        study=self.analyze(modify)
        r=study['units']['native']['modes']['observed']['profiles']['hour'][0]
        sharp=r['models']['raw']['sharp']
        self.assertEqual(sharp['range']['counts']['up'],4)
        self.assertEqual(sharp['p90']['counts']['up'],4)
        self.assertEqual(sum(sharp['impulse']['counts'].values()),0)

    def test_week_and_month_need_the_entire_calendar_period(self):
        study=self.analyze(start='2025-01-01',end='2025-03-01')
        self.assertEqual(study['units']['month']['complete'],2)
        self.assertEqual(study['units']['week']['observed'],9)
        self.assertEqual(study['units']['week']['complete'],8)
        rows=[dict(zip(study['periods']['month']['columns'],r)) for r in study['periods']['month']['rows']]
        self.assertEqual([r['expected_candles'] for r in rows],[31*96,28*96])
        cut=self.analyze(start='2025-01-01',end='2025-03-01',select=('2025-01-15','2025-01-17'))
        for unit in ('week','month'):
            self.assertEqual(cut['units'][unit]['modes']['complete']['n'],0)
            self.assertEqual(cut['units'][unit]['modes']['observed']['n'],1)
            self.assertIsNone(cut['units'][unit]['p90_range_pct'])

    def test_historical_dst_preserves_repeated_hour_and_expected_day_length(self):
        study=self.analyze(start='2018-09-20',end='2018-09-23',timezone='Asia/Tehran')
        columns=study['periods']['hour']['columns'];hours=[dict(zip(columns,r)) for r in study['periods']['hour']['rows']]
        repeated=[r for r in hours if r['time'].startswith('2018-09-21T23:00')]
        self.assertEqual(len(repeated),2);self.assertNotEqual(repeated[0]['time'],repeated[1]['time'])
        days=[dict(zip(study['periods']['day']['columns'],r)) for r in study['periods']['day']['rows']]
        repeated_day=next(r for r in days if r['key']=='2018-09-21')
        self.assertEqual((repeated_day['candles'],repeated_day['expected_candles']),(100,100))

    def test_all_profiles_partition_samples_and_joint_sharp_events(self):
        study=self.analyze(start='2025-01-01',end='2025-01-09')
        for unit,definition in study['units'].items():
            for mode,selection in definition['modes'].items():
                for axis,rows in selection['profiles'].items():
                    with self.subTest(unit=unit,mode=mode,axis=axis):
                        self.assertEqual(sum(r['n'] for r in rows),selection['n'])
                        for r in rows:
                            self.assertEqual(r['older']['n']+r['newer']['n'],r['n'])
                            self.assertEqual(sum(y[1] for y in r['yearly']),r['n'])
                            for model in ('raw','band'):
                                m=r['models'][model];self.assertEqual(sum(m['counts'].values()),r['n'])
                                self.assertAlmostEqual(sum(m['rates_pct'].values()),100)
                                for shape in m['sharp'].values():
                                    for side,count in shape['counts'].items():self.assertLessEqual(count,m['counts'][side])


if __name__=='__main__':unittest.main()
