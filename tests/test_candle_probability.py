"""Empirical probabilities retain exact colour, coverage and recurrence evidence."""
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from candle_probability import wilson
from candle_study import CandleStudyConfig,load_candles,analyze_candles
from tests.test_candle_study import write_candles


class CandleProbabilityTests(unittest.TestCase):
    def analyze(self,modify=None,start='2024-02-28',end='2024-03-02',**settings):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'candles.csv';frame=write_candles(path,start,end)
            if modify is not None:frame=modify(frame)
            frame.to_csv(path,index=False)
            config=CandleStudyConfig(**settings);loaded,meta=load_candles(path,config)
            return analyze_candles(loaded,meta,config)

    def test_raw_green_is_not_confused_with_neutral_deadband(self):
        def modify(f):
            f['Close']=100.01
            f.loc[f['Open time'].dt.day.eq(29),'Close']=99.99
            f.loc[f['Open time'].dt.month.eq(3),'Close']=100.
            return f
        study=self.analyze(modify)['probability_study']
        row=next(r for r in study['units']['slot']['profiles']['observed'] if r['key']=='960')
        self.assertEqual(row['n'],3)
        self.assertEqual(row['models']['raw']['counts'],dict(up=1,down=1,neutral=1))
        self.assertEqual(row['models']['band']['counts'],dict(up=0,down=0,neutral=3))
        for direction in ('up','down','neutral'):
            self.assertAlmostEqual(row['models']['raw']['rates_pct'][direction],100/3)
        self.assertEqual(row['older']['n']+row['newer']['n'],row['n'])
        self.assertEqual(sum(y[1] for y in row['yearly']),row['n'])

    def test_missing_candle_is_not_a_negative_outcome(self):
        def modify(f):return f.drop(f.index[f['Open time'].eq(pd.Timestamp('2024-02-29T16:00Z'))])
        study=self.analyze(modify)['probability_study']
        row=next(r for r in study['units']['slot']['profiles']['observed'] if r['key']=='960')
        self.assertEqual((row['n'],row['expected_occurrences'],row['unrepresented_occurrences']),(2,3,1))
        self.assertEqual(row['models']['raw']['rates_pct']['up'],100)
        annual=study['units']['annual_day']['profiles']
        leap=next(r for r in annual['complete'] if r['key']=='02-29')
        self.assertEqual((leap['n'],leap['expected_occurrences']),(0,1))
        self.assertIsNone(leap['models']['raw']['rates_pct']['up'])
        self.assertEqual(leap['models']['raw']['wilson95_pct']['up'],[None,None])
        self.assertEqual(next(r for r in annual['observed'] if r['key']=='02-29')['n'],1)

    def test_annual_date_uses_daily_ohlc_and_calendar_opportunities(self):
        study=self.analyze(start='2023-06-15',end='2025-06-16')['probability_study']
        row=next(r for r in study['units']['annual_day']['profiles']['complete'] if r['key']=='06-15')
        self.assertEqual((row['n'],row['years'],row['expected_occurrences']),(3,3,3))
        self.assertEqual([v[0] for v in row['yearly']],[2023,2024,2025])
        leap=next(r for r in study['units']['annual_day']['profiles']['complete'] if r['key']=='02-29')
        self.assertEqual((leap['n'],leap['expected_occurrences']),(1,1))
        baseline=study['units']['annual_day']['baselines_by_year']['complete']
        self.assertEqual([baseline[str(y)]['n'] for y in (2023,2024,2025)],[200,366,166])

    def test_wilson_point_estimate_is_not_certainty(self):
        self.assertEqual(wilson(0,0),[None,None])
        small=wilson(9,10);large=wilson(900,1000)
        self.assertLess(small[0],large[0]);self.assertGreater(small[1],large[1])
        self.assertAlmostEqual(wilson(10,10)[0],72.2467200137,places=8)
        self.assertAlmostEqual(wilson(0,10)[1],27.7532799863,places=8)


if __name__=='__main__':unittest.main()
