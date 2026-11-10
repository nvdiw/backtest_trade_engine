from pathlib import Path
import tempfile
import unittest
import subprocess
import sys

import pandas as pd

from candle_direction import basic,classify,describe,view
from candle_study import CandleStudyConfig,load_candles,analyze_candles
from tests.test_candle_hourly import write_hours


def row(change,date='2024-01-01',share=80.,span=1.25):
    wick=(span-abs(change))/2
    high=max(100.,100+change)+wick;low=min(100.,100+change)-wick
    return dict(date=date,month=date[:7],return_pct=change,range_pct=span,body_pct=abs(change),body_share_pct=share,
        open=100.,high=high,low=low,close=100+change,upper_wick_pct=wick,lower_wick_pct=wick,
        close_position_pct=(100+change-low)/span*100 if span else None)


class DirectionStudyTests(unittest.TestCase):
    def setUp(self):self.config=CandleStudyConfig()

    def test_neutral_boundaries_are_inclusive_and_zero_band_keeps_raw_sign(self):
        self.assertEqual([classify(x,.05) for x in [1,-1,.05,-.05,0]],['up','down','neutral','neutral','neutral'])
        self.assertEqual([classify(x,0) for x in [1e-10,-1e-10,0]],['up','down','neutral'])

    def test_counts_shape_and_conditional_denominators_are_separate(self):
        rows=[row(1),row(-2,share=20,span=10),row(.05,share=1,span=5),row(-.05,share=1,span=5),row(0,share=None,span=0)]
        summary=basic(rows,self.config)
        self.assertEqual(summary['counts'],dict(up=1,down=1,neutral=3))
        self.assertEqual(summary['rates'],dict(up=20,down=20,neutral=60))
        self.assertEqual(summary['dominant'],'neutral')
        self.assertEqual(summary['body_dominant_count'],1)
        self.assertEqual(summary['wick_dominant_count'],3)
        self.assertEqual(summary['flat_count'],1)
        selected=view(rows,self.config,dict(fixed=.5,p90=None))
        self.assertEqual(selected['sharp_counts']['fixed'],4)
        self.assertEqual(selected['body_sharp_counts']['fixed'],1)
        self.assertIsNone(selected['sharp_counts']['p90'])
        up=view(rows[:1],self.config,dict(fixed=.5))
        self.assertEqual(up['n'],1);self.assertEqual(up['sharp_counts']['fixed'],1)
        self.assertEqual(summary['counts']['up']/summary['n']*100,20)

    def test_months_get_equal_weight_and_older_newer_are_chronological(self):
        january=[row(1,'2024-01-01'),row(1,'2024-01-02')]
        february=[row(-1,f'2024-02-{i:02}') for i in range(1,7)]
        rows=january+february
        month_base={'2024-01':basic(january+[row(-1)]*2,self.config),
            '2024-02':basic(february+[row(1,'2024-02-10')]*6,self.config)}
        baseline=basic(january+[row(-1)]*2+february+[row(1,'2024-02-10')]*6,self.config)
        result=describe(rows,self.config,dict(fixed=.5),'2024-02-01',baseline,month_base,2)
        self.assertAlmostEqual(result['baseline_lift_pp']['up'],-25)
        self.assertAlmostEqual(result['stability']['mean_up_lift_pp'],0)
        self.assertEqual(result['stability']['eligible_months'],2)
        self.assertEqual(result['stability']['up_lift_positive_months'],1)
        self.assertEqual(result['periods']['older']['counts']['up'],2)
        self.assertEqual(result['periods']['newer']['counts']['down'],6)

    def test_empty_samples_have_missing_statistics_and_configuration_is_validated(self):
        result=view([],self.config,dict(fixed=.5))
        self.assertEqual(result['n'],0);self.assertIsNone(result['median_range_pct'])
        self.assertIsNone(result['body_dominant_pct'])
        for values in [dict(direction_neutral_pct=-1),dict(direction_neutral_pct=float('nan')),
            dict(direction_neutral_pct=True),dict(direction_body_min_share=25),dict(direction_wick_max_share=80)]:
            with self.subTest(values=values),self.assertRaises(ValueError):CandleStudyConfig(**values)

    def test_hour17_has_all_three_directions_and_profiles_partition_observations(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'hours.csv';raw=write_hours(path)
            local=pd.to_datetime(raw['Open time'],utc=True).dt.tz_convert('Asia/Tehran')
            raw.loc[local.dt.day.eq(3)&local.dt.hour.eq(17)&local.dt.minute.eq(45),'Close']=99.6
            raw.to_csv(path,index=False)
            config=CandleStudyConfig(timezone='Asia/Tehran');frame,meta=load_candles(path,config)
            data=analyze_candles(frame,meta,config);study=data['direction_study']
            hour=next(row for row in study['units']['hour']['profiles']['complete'] if row['key']=='17')
            self.assertEqual(hour['counts'],dict(up=1,down=1,neutral=1))
            self.assertEqual(hour['views']['up']['sharp_counts']['050'],1)
            self.assertEqual(hour['views']['down']['sharp_counts']['050'],1)
            self.assertEqual(hour['views']['neutral']['sharp_counts']['050'],0)
            self.assertEqual(hour['views']['up']['body_sharp_counts']['050'],0)
            self.assertEqual(study['split_date'],'2024-01-02')
            self.assertEqual(hour['periods']['older']['counts'],dict(up=1,down=0,neutral=0))
            self.assertEqual(hour['periods']['newer']['counts'],dict(up=0,down=1,neutral=1))
            for scope in study['units'].values():
                for mode,profiles in scope['profiles'].items():
                    self.assertEqual(sum(row['n'] for row in profiles),scope['baselines'][mode]['n'])
                    for row in profiles:
                        self.assertEqual(sum(row['counts'].values()),row['n'])
                        self.assertEqual(sum(row['views'][direction]['n'] for direction in ['up','down','neutral']),row['n'])

    def test_cli_rejects_invalid_direction_settings_without_a_traceback(self):
        process=subprocess.run([sys.executable,'candle_study.py','--neutral-pct','-1'],capture_output=True,text=True)
        self.assertEqual(process.returncode,2)
        self.assertIn('direction_neutral_pct',process.stderr)
        self.assertNotIn('Traceback',process.stderr)


if __name__=='__main__':unittest.main()
