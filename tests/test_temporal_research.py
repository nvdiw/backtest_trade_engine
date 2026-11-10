"""Independent extended evidence: forward windows, monthly cubes and entry context."""
import base64
import csv
import gzip
import json
from pathlib import Path
import re
import tempfile
import unittest

import numpy as np
import pandas as pd

from temporal_analysis import TemporalConfig, analyze_temporal, prepare_market, prepare_trades, trade_metrics
from temporal_research import extended_market_metrics, trade_events_and_conditions
from temporal_reporting import dashboard_html, publish_temporal, publish_for_result, ARTIFACTS
from tests.test_temporal_analysis import candles, journal


class TemporalResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload=analyze_temporal(candles(),journal(),config=TemporalConfig(interval_minutes=60))

    def test_candle_shape_and_direction_are_measured_separately(self):
        data=candles('2025-01-01','2025-01-01 00:15',15)
        data.update(high_prices=[110.],low_prices=[90.],close_prices=[108.])
        bars,_=prepare_market(data,TemporalConfig())
        row=bars.iloc[0]
        self.assertEqual(row.upper_wick_pct,2.)
        self.assertEqual(row.lower_wick_pct,10.)
        self.assertEqual(row.close_location_pct,90.)
        self.assertEqual(row.efficiency_pct,40.)
        self.assertTrue(row.sharp)
        self.assertFalse(row.directional_sharp)

    def test_forward_windows_start_at_event_close_and_require_exact_continuity(self):
        data=candles('2025-01-01','2025-01-01 03:00',15)
        close=np.arange(101.,113.)
        data.update(close_prices=close,open_prices=close-.5,high_prices=close+1,low_prices=close-1)
        bars,_=prepare_market(data,TemporalConfig())
        self.assertAlmostEqual(bars.forward_60m_pct.iloc[0],(105/101-1)*100)
        self.assertTrue(bars.forward_60m_pct.iloc[-4:].isna().all())
        for key,value in list(data.items()):
            if key!='timeframe':data[key]=np.delete(value,3).tolist()
        gapped,_=prepare_market(data,TemporalConfig())
        self.assertTrue(pd.isna(gapped.forward_60m_pct.iloc[0]))

    def test_trade_risk_quality_and_recorded_costs_are_independent_of_account_replay(self):
        rows=[dict(open_time='2025-01-01',close_time=f'2025-01-01 0{i+1}:00',
            profit=p,fee_paid=1.,amount=100.,side='LONG') for i,p in enumerate([10.,-4.,6.,-8.])]
        cohorts,_=prepare_trades(rows,TemporalConfig(),15)
        stats=trade_metrics(cohorts['entry'])
        self.assertEqual(stats['net_profit'],4.)
        self.assertEqual(stats['profit_before_recorded_fees'],8.)
        self.assertEqual(stats['gross_winning_profit'],16.)
        self.assertEqual(stats['gross_losing_loss'],12.)
        self.assertEqual(stats['mean_win'],8.)
        self.assertEqual(stats['mean_loss'],6.)
        self.assertAlmostEqual(stats['payoff_ratio'],4/3)
        self.assertEqual(stats['cohort_drawdown_cash'],-8.)
        self.assertEqual(stats['mean_duration_hours'],2.5)
        self.assertEqual(stats['max_loss_streak'],1)

    def test_unavailable_fee_or_margin_is_not_an_infinite_cost_or_zero_return(self):
        cohorts,meta=prepare_trades([dict(open_time='2025-01-01',close_time='2025-01-02',
            profit=5.,fee_paid=float('inf'),amount=float('inf'),side='LONG')],TemporalConfig(),15)
        stats=trade_metrics(cohorts['entry'])
        self.assertEqual(meta['unknown_fee_rows'],1)
        self.assertEqual(meta['unknown_margin_rows'],1)
        self.assertIsNone(stats['total_fees'])
        self.assertIsNone(stats['profit_before_recorded_fees'])
        self.assertIsNone(stats['mean_margin_return_pct'])

    def test_monthly_profiles_partition_market_and_both_trade_attribution_bases(self):
        profiles=self.payload['research']['period_profiles']
        cols=profiles['columns']
        for dimension,groups in profiles['dimensions'].items():
            rows=[dict(zip(cols,values)) for items in groups.values() for values in items]
            with self.subTest(dimension=dimension):
                self.assertEqual(sum(r['candles'] for r in rows),1416)
                for basis in ('entry','exit'):
                    self.assertEqual(sum(r[basis+'_all_trades'] for r in rows),2)
                    self.assertEqual(sum(r[basis+'_all_net_profit'] for r in rows),8.)
        noon=profiles['dimensions']['slot']['720']
        self.assertEqual([r[0] for r in noon],['2025-01','2025-02'])
        self.assertEqual([r[cols.index('candles')] for r in noon],[31.,28.])

    def test_week_calendar_is_saturday_first_and_marks_partial_edges(self):
        weeks=self.payload['dimensions']['week']['rows']
        self.assertEqual(weeks[0]['values']['week'],'2024-12-28')
        self.assertFalse(weeks[0]['complete'])
        self.assertTrue(weeks[-1]['complete'])
        self.assertEqual(weeks[-1]['market']['candles'],168)
        self.assertEqual(self.payload['daily'][0]['values']['weekday'],4)
        self.assertEqual(self.payload['daily'][0]['values']['week'],'2024-12-28')

    def test_entry_conditions_use_completed_previous_window_and_expire_at_gaps(self):
        data=candles('2025-01-01','2025-01-01 02:00',15)
        data['high_prices'][2]=150.
        bars,_=prepare_market(data,TemporalConfig());bars.attrs['minutes']=15
        rows=[dict(open_time=time,close_time='2025-01-01 01:45',profit=1.,fee_paid=0.,amount=100.,side='LONG')
              for time in ('2025-01-01 00:00','2025-01-01 00:30','2025-01-01 00:45')]
        cohorts,_=prepare_trades(rows,TemporalConfig(),15)
        events,conditions=trade_events_and_conditions(bars,cohorts['entry'],TemporalConfig(),trade_metrics,cohorts['exit'])
        self.assertEqual(events[0]['prior_sharp'],'unknown')
        self.assertEqual(events[1]['prior_sharp'],'ordinary')
        self.assertEqual(events[2]['prior_sharp'],'sharp')
        self.assertTrue(events[2]['prior_window_time'].startswith('2025-01-01T00:30'))
        for factor in conditions:self.assertEqual(sum(row['trades']['all']['trades'] for row in factor['rows']),3)
        # The preceding candle is too old when the entry follows a missing window.
        gapped=bars.drop(bars.index[2])
        events,_=trade_events_and_conditions(gapped,cohorts['entry'],TemporalConfig(),trade_metrics)
        self.assertEqual(events[2]['prior_sharp'],'unknown')

    def test_threshold_ladder_and_distribution_count_all_observations(self):
        research=self.payload['research']
        self.assertEqual(len(research['thresholds']),13)
        self.assertEqual(sum(r['candles'] for r in research['distribution']),1416)
        self.assertAlmostEqual(sum(r['share_pct'] for r in research['distribution']),100.)
        for row in research['thresholds']:
            self.assertLessEqual(row['events'],row['eligible_candles'])
            for horizon in (15,30,60,240):self.assertLessEqual(row[f'forward_{horizon}m']['samples'],row['events'])

    def test_compressed_html_is_deterministic_and_exactly_reconstructs_evidence(self):
        text=dashboard_html(self.payload)
        match=re.search(r'<script id="temporal-data"([^>]*)>(.*?)</script>',text,re.S)
        self.assertIn('gzip-base64',match.group(1))
        decoded=json.loads(gzip.decompress(base64.b64decode(match.group(2))))
        self.assertEqual(decoded,self.payload)
        self.assertEqual(text,dashboard_html(self.payload))
        self.assertNotIn('__RESEARCH_SCRIPT__',text)

    def test_detailed_csv_exports_are_present_and_removed_when_evidence_becomes_unavailable(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            publish_temporal(root,candles('2025-01-01','2025-01-04',60),journal(),config=TemporalConfig(interval_minutes=60))
            for artifact in ARTIFACTS:self.assertTrue((root/artifact).is_file(),artifact)
            with (root/'temporal/monthly_profiles.csv').open(encoding='utf-8-sig',newline='') as file:
                records=list(csv.DictReader(file))
            self.assertTrue(any(r['dimension']=='slot' for r in records))
            with (root/'temporal/trade_events.csv').open(encoding='utf-8-sig',newline='') as file:
                events=list(csv.DictReader(file))
            self.assertEqual(len(events),2)
            self.assertIn('entry_calendar_half',events[0])
            (root/'report_index.html').write_text('old completion',encoding='utf-8')
            (root/'artifact_manifest.json').write_text('{}',encoding='utf-8')
            publish_for_result(root,{})
            for artifact in ARTIFACTS:self.assertFalse((root/artifact).exists(),artifact)
            self.assertFalse((root/'report_index.html').exists())
            self.assertFalse((root/'artifact_manifest.json').exists())


if __name__=='__main__':unittest.main()
