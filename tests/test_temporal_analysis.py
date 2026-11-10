"""Independent numerical and publication contracts for temporal research."""
import copy
import csv
import json
import gzip
import base64
from pathlib import Path
import re
import tempfile
import unittest

import numpy as np
import pandas as pd

from temporal_analysis import (TemporalConfig, analyze_temporal, prepare_market,
                               prepare_trades, TemporalDataUnavailable)
from temporal_reporting import dashboard_html, publish_for_result, publish_temporal, main


def candles(start='2025-01-01', end='2025-03-01', minutes=60):
    times = pd.date_range(start, end, freq=f'{minutes}min', inclusive='left', tz='UTC')
    width = np.where(times.day <= 15, 4., 2.)
    return dict(open_times=times.astype(str).tolist(),
        close_times=(times + pd.Timedelta(minutes=minutes)).astype(str).tolist(),
        open_prices=np.full(len(times),100.), close_prices=100.+width/4,
        high_prices=100.+width/2, low_prices=100.-width/2,
        volume_prices=np.full(len(times),10.), timeframe=f'{minutes}m')


def journal():
    return [dict(open_time='2025-01-15 23:00:00',close_time='2025-01-16 01:00:00',
                 profit=12.,fee_paid=1.,amount=100.,side='LONG'),
            dict(open_time='2025-01-16 02:00:00',close_time='2025-01-20 02:00:00',
                 profit=-4.,fee_paid=.5,amount=50.,side='SHORT')]


class TemporalAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config=TemporalConfig(interval_minutes=60)
        cls.market=candles()
        cls.payload=analyze_temporal(cls.market,journal(),config=cls.config,
            result=dict(closed_trades=2,realized_profit=8.,open_positions=1,unrealized_profit=3.))

    def test_half_boundaries_normalized_rates_and_complete_month_pairs(self):
        data=self.payload
        a,b=data['dimensions']['half']['rows']
        self.assertEqual((a['market']['days'],b['market']['days']),(30,29))
        self.assertEqual((a['market']['candles'],b['market']['candles']),(720,696))
        self.assertAlmostEqual(a['market']['mean_range_pct'],4.)
        self.assertAlmostEqual(b['market']['mean_range_pct'],2.)
        self.assertEqual(a['market']['sharp_rate_pct'],100.)
        self.assertEqual(b['market']['sharp_rate_pct'],0.)
        self.assertEqual(data['paired_halves']['complete_pairs'],2)
        self.assertEqual(data['paired_halves']['first_sharper_months'],2)
        self.assertTrue(all(row['complete'] for row in data['dimensions']['month_half']['rows']))
        self.assertTrue(all(row['complete'] for row in data['daily']))
        day31=next(r for r in data['dimensions']['day']['rows'] if r['values']['day']==31)
        self.assertEqual(day31['market']['mean_range_pct'],2.)

    def test_entry_and_exit_cohorts_reconcile_without_double_deducting_fees(self):
        a,b=self.payload['dimensions']['half']['rows']
        self.assertEqual(a['trades']['entry']['all']['net_profit'],12.)
        self.assertEqual(b['trades']['entry']['all']['net_profit'],-4.)
        self.assertEqual(a['trades']['exit']['all']['net_profit'],0.)
        self.assertEqual(b['trades']['exit']['all']['net_profit'],8.)
        self.assertEqual(self.payload['journal']['status'],'complete')
        for dimension in self.payload['dimensions'].values():
            for basis in ('entry','exit'):
                self.assertEqual(sum(r['trades'][basis]['all']['trades'] for r in dimension['rows']),2)
                self.assertEqual(sum(r['trades'][basis]['all']['net_profit'] for r in dimension['rows']),8.)
        self.assertEqual(self.payload['overall']['trades']['entry']['all']['total_fees'],1.5)
        self.assertEqual(self.payload['overall']['trades']['entry']['all']['profit_factor'],3.)
        self.assertEqual(self.payload['overall']['trades']['entry']['all']['mean_margin_return_pct'],2.)

    def test_weekday_order_and_slot_counts(self):
        rows=self.payload['dimensions']['weekday']['rows']
        self.assertEqual([r['label'] for r in rows],['شنبه','یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنجشنبه','جمعه'])
        slots=self.payload['dimensions']['slot']['rows']
        self.assertEqual(len(slots),24)
        noon=next(r for r in slots if r['values']['slot']==720)
        self.assertEqual(noon['label'],'12:00–13:00')
        self.assertEqual(noon['market']['candles'],59)

    def test_timezone_changes_half_weekday_and_time_slot_at_same_instant(self):
        data=candles('2025-01-15 21:00','2025-01-15 21:30',15)
        utc,_=prepare_market(data,TemporalConfig())
        tehran,_=prepare_market(data,TemporalConfig(timezone='Asia/Tehran'))
        self.assertEqual(utc.half.iloc[0],1)
        self.assertEqual(tehran.half.iloc[0],2)
        self.assertNotEqual(utc.weekday.iloc[0],tehran.weekday.iloc[0])
        self.assertEqual(tehran.slot.iloc[0],30)

    def test_coarse_unaligned_timezone_cannot_invent_local_hour_windows(self):
        with self.assertRaisesRegex(TemporalDataUnavailable,'boundaries do not align'):
            prepare_market(candles('2025-01-01','2025-01-02',60),
                           TemporalConfig(timezone='Asia/Tehran',interval_minutes=60))

    def test_historical_tehran_dst_day_has_92_complete_quarter_hours(self):
        data=candles('2018-03-21 20:30','2018-03-22 19:30',15)
        payload=analyze_temporal(data,config=TemporalConfig(timezone='Asia/Tehran'))
        day=next(row for row in payload['daily'] if row['key']=='2018-03-22')
        self.assertEqual(day['market']['candles'],92)
        self.assertEqual(day['expected_candles'],92)
        self.assertTrue(day['complete'])

    def test_optional_volume_is_unavailable_rather_than_invented_zero(self):
        data=candles('2025-01-01','2025-01-01 02:00',15)
        del data['volume_prices']
        bars,meta=prepare_market(data,TemporalConfig())
        self.assertFalse(meta['volume_available'])
        self.assertTrue(bars.volume.isna().all())

    def test_one_minute_bars_form_real_fifteen_minute_ohlcv_windows(self):
        data=candles('2025-01-01 12:00','2025-01-01 12:30',1)
        data['high_prices']=101.+np.arange(30)
        data['low_prices']=99.-np.arange(30)
        bars,meta=prepare_market(data,TemporalConfig())
        self.assertEqual(len(bars),2)
        self.assertEqual(bars.iloc[0].high,115.)
        self.assertEqual(bars.iloc[0].low,85.)
        self.assertEqual(bars.iloc[0].volume,150.)
        self.assertEqual(bars.iloc[0].range_pct,30.)
        self.assertEqual((meta['native_interval_minutes'],meta['analysis_interval_minutes']),(1,15))
        self.assertEqual(bars.iloc[0].slot,720)

    def test_missing_minutes_drop_incomplete_bin_and_never_fill_market_data(self):
        data=candles('2025-01-01 12:00','2025-01-01 12:31',1)
        for key,value in list(data.items()):
            if key!='timeframe':data[key]=np.delete(value,2).tolist()
        before=copy.deepcopy(data)
        bars,meta=prepare_market(data,TemporalConfig())
        self.assertEqual(len(bars),1)
        self.assertEqual(bars.index[0].minute,15)
        self.assertEqual(meta['missing_native_candles'],1)
        self.assertEqual(meta['incomplete_analysis_windows'],2)
        self.assertEqual(data,before)

    def test_exact_window_excludes_future_and_warmup(self):
        data=candles('2025-01-01','2025-01-02',15)
        bars,_=prepare_market(data,TemporalConfig(),start='2025-01-01 01:00',end='2025-01-01 02:00')
        self.assertEqual(len(bars),4)
        self.assertEqual(bars.index[0].hour,1)
        self.assertEqual(bars.index[-1].minute,45)

    def test_relative_atr_uses_only_previous_candles_and_resets_at_gap(self):
        config=TemporalConfig(atr_period=3)
        data=candles('2025-01-01','2025-01-01 03:00',15)
        prefix={key:value[:8] if key!='timeframe' else value for key,value in data.items()}
        data['high_prices'][-1]=150.
        full,_=prepare_market(data,config)
        part,_=prepare_market(prefix,config)
        np.testing.assert_allclose(full.relative_range.iloc[:8],part.relative_range,equal_nan=True)
        self.assertAlmostEqual(full.relative_range.iloc[-1],13.)
        self.assertTrue(full.relative_sharp.iloc[-1])
        for key,value in list(data.items()):
            if key!='timeframe':data[key]=np.delete(value,8).tolist()
        gap,_=prepare_market(data,config)
        self.assertTrue(pd.isna(gap.relative_range.iloc[8]))

    def test_flat_market_has_no_sharp_candles_or_invented_efficiency(self):
        data=candles('2025-01-01','2025-01-02',60)
        for key in ('high_prices','low_prices','close_prices'):data[key]=data['open_prices'].copy()
        bars,_=prepare_market(data,self.config)
        self.assertEqual(int(bars.sharp.sum()),0)
        self.assertTrue(bars.efficiency_pct.isna().all())
        self.assertTrue(bars.relative_range.isna().all())

    def test_partial_halves_are_retained_but_not_counted_as_complete_pairs(self):
        payload=analyze_temporal(candles('2025-01-05','2025-02-01',60),config=self.config)
        rows=payload['dimensions']['month_half']['rows']
        self.assertFalse(rows[0]['complete'])
        self.assertTrue(rows[1]['complete'])
        self.assertEqual(payload['paired_halves']['complete_pairs'],0)
        self.assertEqual(payload['journal']['status'],'unavailable')

    def test_bad_ohlcv_duplicate_clock_and_invalid_configuration_are_rejected(self):
        for change in ('price','duplicate','volume'):
            data=candles('2025-01-01','2025-01-02',60)
            if change=='price':data['high_prices'][0]=50.
            elif change=='duplicate':data['open_times'][1]=data['open_times'][0]
            else:data['volume_prices'][0]=float('nan')
            with self.subTest(change=change),self.assertRaises(ValueError):prepare_market(data,self.config)
        for options in ({'interval_minutes':7},{'sharp_percentile':100},{'relative_multiple':0},
                        {'atr_period':True},{'minimum_months':0}):
            with self.subTest(options=options),self.assertRaises(ValueError):TemporalConfig(**options)

    def test_invalid_journal_and_mismatched_totals_are_explicit(self):
        rows=journal()+[dict(open_time='invalid',close_time='2025-01-20',profit=100,side='LONG')]
        _,meta=prepare_trades(rows,self.config,60,dict(closed_trades=3,realized_profit=108))
        self.assertEqual(meta['status'],'partial')
        self.assertEqual(meta['rejected'],1)
        self.assertEqual(meta['net_profit'],8.)
        _,zero=prepare_trades([],self.config,60,dict(closed_trades=0,realized_profit=0))
        self.assertEqual(zero['status'],'complete')
        _,missing=prepare_trades(None,self.config,60,dict(closed_trades=0))
        self.assertEqual(missing['status'],'unavailable')

    def test_native_csv_summary_is_metadata_and_not_a_rejected_trade(self):
        rows=journal()+[dict(type='SUMMARY',profit=18.,open_time='2025-01-01',close_time='2025-03-01')]
        _,meta=prepare_trades(rows,self.config,60,dict(closed_trades=2,realized_profit=8.))
        self.assertEqual(meta['status'],'complete')
        self.assertEqual(meta['ignored_summary_rows'],1)
        self.assertEqual(meta['rejected'],0)

    def test_safe_offline_html_preserves_hostile_context_and_font_license(self):
        data=copy.deepcopy(self.payload)
        data['source']={'sha256':None}
        data['context']['symbol']='</script><script>alert(1)</script> __DATA__ & X'
        text=dashboard_html(data)
        match=re.search(r'<script id="temporal-data"([^>]*)>(.*?)</script>',text,re.S)
        raw=match.group(2)
        if 'gzip-base64' in match.group(1):raw=gzip.decompress(base64.b64decode(raw)).decode('utf-8')
        embedded=json.loads(raw)
        self.assertEqual(embedded,data)
        self.assertNotIn('</script><script>alert(1)',text)
        self.assertNotRegex(text,r'(?:src|href)="https?://')
        self.assertIn('SIL OPEN FONT LICENSE',text)
        self.assertNotIn('__STYLE__',text)

    def test_publish_report_and_machine_readable_exports(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            publish_temporal(root,candles('2025-01-01','2025-01-04',60),journal(),config=self.config)
            self.assertTrue((root/'temporal_report.html').is_file())
            with (root/'temporal/groups.csv').open(encoding='utf-8-sig',newline='') as file:
                rows=list(csv.DictReader(file))
            self.assertTrue(any(r['dimension']=='slot' for r in rows))
            self.assertTrue(any(r['dimension']=='weekday_slot' for r in rows))
            self.assertIn('entry_long_net_profit',rows[0])
            self.assertEqual(json.loads((root/'temporal/status.json').read_text())['status'],'generated')
            # Re-publication without evidence must not keep a stale successful atlas.
            self.assertIsNone(publish_for_result(root,{}))
            self.assertFalse((root/'temporal_report.html').exists())
            self.assertFalse((root/'temporal/analysis.json').exists())

    def test_short_run_reports_unavailable_without_breaking_financial_report(self):
        from reporting_job import ReportJob
        data=candles('2025-01-01','2025-01-01 00:05',1)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            ReportJob(root).publish_result(dict(score=1.,closed_trades=0),{},excel=False,market=data)
            self.assertTrue((root/'report_index.html').is_file())
            self.assertEqual(json.loads((root/'temporal/status.json').read_text())['status'],'unavailable')

    def test_automatic_report_job_uses_actual_market_and_supports_no_excel(self):
        from reporting_job import ReportJob
        data=candles('2025-01-01','2025-01-01 02:00',15)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            result=dict(closed_trades=0,realized_profit=0,score=1.,
                backtest_start=data['open_times'][0],backtest_end_exclusive=data['close_times'][3])
            ReportJob(root).publish_result(result,{},excel=False,market=data,trade_rows=[])
            payload=json.loads((root/'temporal/analysis.json').read_text(encoding='utf-8'))
            self.assertEqual(payload['market_metadata']['analysis_candles'],4)
            self.assertIn('temporal_report.html',(root/'report_index.html').read_text(encoding='utf-8'))
            artifacts=json.loads((root/'artifact_manifest.json').read_text())['artifacts']
            self.assertIn('temporal/groups.csv',[r['path'] for r in artifacts])

    def test_standalone_and_saved_backtest_cli_rebuild_exact_evidence(self):
        data=candles('2025-01-01','2025-01-03',60)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'input.csv';output=root/'atlas'
            pd.DataFrame({'Open time':data['open_times'],
                'Close time':pd.to_datetime(data['close_times'])-pd.Timedelta(milliseconds=1),
                'Open':data['open_prices'],'High':data['high_prices'],'Low':data['low_prices'],
                'Close':data['close_prices'],'Volume':data['volume_prices']}).to_csv(source,index=False)
            self.assertEqual(main(['--data-file',str(source),'--output-dir',str(output),
                '--interval-minutes','60','--sharp-percentile','80','--min-trades','3']),0)
            payload=json.loads((output/'temporal/analysis.json').read_text(encoding='utf-8'))
            self.assertEqual(payload['config']['minimum_trades'],3)
            self.assertEqual(payload['market_metadata']['analysis_candles'],48)
            self.assertEqual(len(payload['source']['sha256']),64)
            saved=root/'saved';saved.mkdir()
            (saved/'result.json').write_text(json.dumps(dict(data_file=str(source),timeframe='60m',
                backtest_start='2025-01-01',backtest_end_exclusive='2025-01-02',
                closed_trades=0,realized_profit=0)),encoding='utf-8')
            (saved/'trades').mkdir()
            (saved/'trades/data_orders.csv').write_text('open_time,close_time,profit,side\n',encoding='utf-8')
            before=(saved/'result.json').read_bytes()
            self.assertEqual(main(['--backtest-dir',str(saved),'--output-dir',str(output),
                                   '--interval-minutes','60']),0)
            rebuilt=json.loads((output/'temporal/analysis.json').read_text(encoding='utf-8'))
            self.assertEqual(rebuilt['market_metadata']['analysis_candles'],24)
            self.assertEqual(rebuilt['journal']['status'],'complete')
            self.assertEqual((saved/'result.json').read_bytes(),before)


if __name__=='__main__':unittest.main()
