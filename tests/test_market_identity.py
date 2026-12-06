"""Prevent feed mixing and stale market declarations at engine and desk boundaries."""
import csv
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from market_data import MarketDataSource
from market_identity import market_identity, validate_market_identity
from engine_ui.catalog import Catalog
from engine_ui.jobs import JobManager


class MarketIdentityTest(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[1]/'outputs/_tmp'
        root.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='market_',dir=root)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.path=self.root/'data_candle/BTCUSDT-futures_um-15m.csv'
        self.path.parent.mkdir()
        with self.path.open('w',newline='',encoding='utf-8') as handle:
            writer=csv.writer(handle)
            writer.writerow(['Open time','Close time','Open','High','Low','Close','Volume'])
            for i in range(96):
                stamp=datetime(2025,1,1)+timedelta(minutes=15*i)
                writer.writerow([stamp.isoformat(),(stamp+timedelta(minutes=15,milliseconds=-1)).isoformat(),100,102,99,101,5])

    def mark(self,market='futures_um',**changes):
        value=dict(version=1,market=market,symbol='BTCUSDT',timeframe='15m',
                   csv_sha256=hashlib.sha256(self.path.read_bytes()).hexdigest(),**changes)
        self.path.with_suffix('.source.json').write_text(json.dumps(value),encoding='utf-8')

    def test_filename_does_not_verify_a_market(self):
        self.assertEqual(market_identity(self.path)['market_status'],'unverified')
        self.assertEqual(validate_market_identity(self.path)['market'],'unknown')

    def test_auto_and_equivalent_explicit_intervals_check_verified_timeframe(self):
        self.mark('spot')
        self.assertEqual(MarketDataSource(self.path, '15min').load(0, 3)['timeframe'], '15m')
        path = self.path.with_suffix('.source.json')
        declaration = json.loads(path.read_text())
        path.write_text(json.dumps({**declaration, 'timeframe': '1m'}))
        with self.assertRaisesRegex(ValueError, 'timeframe'):
            MarketDataSource(self.path, 'auto').load(0, 3)

    def test_default_loader_rechecks_market_identity(self):
        from unittest.mock import patch
        from trade_engine import TradeEngine
        with patch('fetch_calculate_data.DATA_FILE', self.path), patch('get_candle_index.DATA_FILE', self.path), \
                patch.dict('os.environ', {'BTE_DATA_FILE': '', 'BTE_TIMEFRAME': ''}):
            self.mark('spot')
            self.assertEqual(len(TradeEngine.load_market_data(0, 3)['close_prices']), 3)
            self.mark('mixed')
            with self.assertRaisesRegex(ValueError, 'ترکیبی'):
                TradeEngine.load_market_data(0, 3)

    def test_hash_bound_identity_is_carried_with_loaded_window(self):
        self.mark()
        result=MarketDataSource(self.path,'15m').load('2025-01-01','2025-01-02')
        self.assertEqual(result['market_identity']['market'],'futures_um')
        self.assertEqual(result['market_identity']['market_status'],'verified')

    def test_mixed_source_is_rejected_even_when_market_window_is_cached(self):
        self.mark('spot')
        source=MarketDataSource(self.path,'15m')
        source.load('2025-01-01','2025-01-02')
        self.mark('mixed')
        with self.assertRaisesRegex(ValueError,'ترکیبی'):
            source.load('2025-01-01','2025-01-02')

    def test_csv_revision_invalidates_declared_identity(self):
        self.mark()
        self.assertEqual(market_identity(self.path)['market_status'],'verified')
        with self.path.open('a') as handle:handle.write('\n')
        self.assertEqual(market_identity(self.path)['market_status'],'invalid')
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            validate_market_identity(self.path)

    def test_invalid_json_and_wrong_timeframe_are_rejected(self):
        self.path.with_suffix('.source.json').write_text('[]')
        with self.assertRaisesRegex(ValueError,'هویت'):
            validate_market_identity(self.path)
        self.mark()
        with self.assertRaisesRegex(ValueError,'timeframe'):
            validate_market_identity(self.path,'1m')

    def test_catalog_refreshes_metadata_and_disables_mixed_csv(self):
        catalog=Catalog(self.root)
        self.assertEqual(catalog.data[0]['market'],'unknown')
        self.mark('spot')
        catalog.refresh()
        self.assertEqual(catalog.data[0]['market'],'spot')
        self.mark('mixed')
        catalog.refresh()
        self.assertFalse(catalog.data[0]['supported'])
        with self.assertRaisesRegex(ValueError,'ترکیبی'):
            catalog.coverage(catalog.data[0]['id'])

    def test_plan_revalidates_metadata_after_coverage_was_cached(self):
        self.mark('spot')
        catalog=Catalog(self.root)
        identity=catalog.data[0]['id']
        catalog.coverage(identity)
        manager=JobManager(catalog)
        self.addCleanup(manager.close)
        request=dict(strategy='example',mode='backtest',dataset=identity,start='2025-01-01',end='2025-01-02')
        plan=manager.plan(request)
        self.assertEqual(plan['data_market'],'spot')
        self.assertTrue(any('Spot' in warning for warning in plan['warnings']))
        self.mark('mixed')
        with self.assertRaisesRegex(ValueError,'ترکیبی'):
            manager.plan(request)
