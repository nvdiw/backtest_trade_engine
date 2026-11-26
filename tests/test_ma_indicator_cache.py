"""Compare directional cached features and executions with fresh calculations."""
import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

import ma_strategy as ma
import strategies.ma.backtest as preparation
from indicators import Indicator
from market_data import clear_market_data_cache
from strategies.ma.config import build_validated_ma_strategy_config
from strategy_output import dumps, portable
from tests.ma_parity_support import BASE, CASES, run_case, write_candles
from trade_engine import TradeEngine


FEATURES = ('ema_16', 'ma_50', 'ma_100', 'ma_200', 'adx', 'atr', 'atr_ma',
            'vol_avg_15_list', 'rsi_list')
PERIODS = dict(ema_16_period=11, ma_50_period=43, ma_100_period=91,
               ma_200_period=257, period_adx=23, period_atr=19,
               period_atr_ma=9, period_vol_avg=29, period_rsi=21,
               sharp_move_lookback_candles=87)


def without_cache(kind, range_key, key, builder):
    return builder()


class MAIndicatorCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name) / 'candles.csv'
        write_candles(cls.path)
        frame = pd.read_csv(cls.path)
        # A constant volume fixture cannot distinguish volume averaging periods.
        frame['Volume'] = 100 + np.arange(len(frame)) % 47
        frame.to_csv(cls.path, index=False)

    @classmethod
    def tearDownClass(cls):
        TradeEngine.load_market_data.cache_clear()
        clear_market_data_cache()
        for cache in ma._INDICATOR_CACHE.values():
            cache.clear()
        cls.temp.cleanup()

    def setUp(self):
        self.environment = patch.dict('os.environ', {
            'BTE_DATA_FILE': str(self.path), 'BTE_TIMEFRAME': '15m'})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        TradeEngine.load_market_data.cache_clear()
        clear_market_data_cache()
        for cache in ma._INDICATOR_CACHE.values():
            cache.clear()

    def job(self, tune=None, start=900, end=2300, fixed=None, warmup=True):
        cfg = build_validated_ma_strategy_config({**BASE, **(tune or {})})
        return preparation.prepare_ma_backtest(
            cfg, start, end, optimize=True, data_file=self.path, timeframe='15m',
            research=True, verbose=False, show_chart=False, write_trades=False,
            write_excel=False, indicator_warmup_candles=fixed,
            use_indicator_warmup=warmup)

    def assert_features_equal(self, first, second, side):
        for name in FEATURES:
            np.testing.assert_array_equal(
                np.asarray(first[side + '_' + name], dtype=float),
                np.asarray(second[side + '_' + name], dtype=float),
                err_msg=side + '_' + name)
        self.assertEqual(first[side + '_cross_events'], second[side + '_cross_events'])

    def assert_fresh_indicator_values(self, features, side, fixed):
        # Direct Indicator calls do not pass through either MA caching function.
        cfg = features[side + '_cfg']
        market = TradeEngine.load_market_data(
            900, 2300, warmup_candles=max(
                ma.required_indicator_warmup(features['cfg']), fixed or 0),
            data_file=self.path, timeframe='15m')
        count = max(ma.required_indicator_warmup(cfg), fixed or 0)
        start = max(0, market['warmup_offset'] - count)
        offset = market['warmup_offset'] - start
        close = market['history_close_prices'][start:]
        high = market['history_high_prices'][start:]
        low = market['history_low_prices'][start:]
        indicator = Indicator(close, legacy_rounding=cfg.indicator_precision == 'legacy_rounded')
        atr = indicator.get_ATR(high, low, close, cfg.period_atr)
        expected = {
            'ema_16': indicator.get_EMA(cfg.ema_16_period),
            'ma_50': indicator.get_MA(cfg.ma_50_period),
            'ma_100': indicator.get_MA(cfg.ma_100_period),
            'ma_200': indicator.get_MA(cfg.ma_200_period),
            'adx': indicator.get_ADX(high, low, close, cfg.period_adx),
            'atr': atr, 'atr_ma': indicator.get_ATR_MA(atr, cfg.period_atr_ma),
            'vol_avg_15_list': indicator.get_volume_avg(
                market['history_volume_prices'][start:], cfg.period_vol_avg),
            'rsi_list': indicator.get_RSI(close, cfg.period_rsi),
        }
        for name, values in expected.items():
            np.testing.assert_array_equal(
                np.asarray(features[side + '_' + name], dtype=float),
                np.asarray(values[offset:], dtype=float), err_msg=side + '_' + name)

    def test_distinct_periods_match_direct_indicators_and_cache_bypass(self):
        variants = [
            {},
            {f'short_{k}': v for k, v in PERIODS.items()},
            {f'long_{k}': v for k, v in PERIODS.items()},
            {f'short_{k}': v for k, v in PERIODS.items()} | {'long_period_atr': 31},
            # ATR_MA depends on both source ATR period and smoothing period.
            {'long_period_atr': 12, 'short_period_atr': 24,
             'long_period_atr_ma': 7, 'short_period_atr_ma': 7},
            {'long_period_atr': 24, 'short_period_atr': 12,
             'long_period_atr_ma': 7, 'short_period_atr_ma': 13},
            {'short_sharp_move_lookback_candles': 97},
            # Same EMA/MA periods but different seeding histories.
            {'short_period_adx': 151},
        ]
        for fixed in (None, 650):
            for tune in variants:
                with self.subTest(tune=tune, fixed=fixed):
                    cached = self.job(tune, fixed=fixed).features
                    # Repeat before bypassing: exercise actual cache hits.
                    repeated = self.job(tune, fixed=fixed).features
                    with patch.object(preparation, '_get_cached_indicator',
                                      side_effect=without_cache) as bypass:
                        fresh = self.job(tune, fixed=fixed).features
                    self.assertGreater(bypass.call_count, 0)
                    for side in ('long', 'short'):
                        self.assert_features_equal(cached, repeated, side)
                        self.assert_features_equal(cached, fresh, side)
                        self.assert_fresh_indicator_values(cached, side, fixed)

    def test_changing_only_one_side_cannot_change_other_side_features(self):
        for fixed in (None, 650):
            for active, changed in (('long', 'short'), ('short', 'long')):
                with self.subTest(fixed=fixed, active=active):
                    baseline = self.job(fixed=fixed).features
                    tune = {f'{changed}_{k}': v for k, v in PERIODS.items()}
                    tune[changed + '_ma_200_period'] = 1100
                    modified = self.job(tune, fixed=fixed).features
                    self.assert_features_equal(baseline, modified, active)
                    for name in FEATURES:
                        self.assertFalse(np.array_equal(
                            np.asarray(baseline[changed + '_' + name], dtype=float),
                            np.asarray(modified[changed + '_' + name], dtype=float),
                            equal_nan=True), name)

    def test_short_history_and_no_warmup_match_uncached_execution_features(self):
        tune = {f'short_{k}': v for k, v in PERIODS.items()}
        for start, warmup in ((0, True), (17, True), (900, False)):
            with self.subTest(start=start, warmup=warmup):
                cached = self.job(tune, start=start, warmup=warmup).features
                with patch.object(preparation, '_get_cached_indicator', side_effect=without_cache):
                    fresh = self.job(tune, start=start, warmup=warmup).features
                for side in ('long', 'short'):
                    self.assert_features_equal(cached, fresh, side)

    def test_equal_input_math_reuses_builders_without_sharing_live_state(self):
        methods = ('get_EMA', 'get_MA', 'get_ADX', 'get_ATR', 'get_ATR_MA',
                   'get_volume_avg', 'get_RSI')
        from contextlib import ExitStack
        with ExitStack() as stack:
            spies = {name: stack.enter_context(patch.object(
                Indicator, name, autospec=True, side_effect=getattr(Indicator, name)))
                for name in methods}
            first = self.job().features
            self.job()
        for name, spy in spies.items():
            self.assertEqual(spy.call_count, 3 if name == 'get_MA' else 1, name)
        self.assertIsNot(first['long_state'], first['short_state'])
        self.assertIsNot(first['rsi_cooldowns']['long'], first['rsi_cooldowns']['short'])

    def test_candidate_order_and_lru_eviction_do_not_change_arrays(self):
        baseline = self.job().features
        for period in range(1, 71):
            self.job({'ema_16_period': period, 'ma_50_period': 100,
                      'ma_100_period': 200, 'ma_200_period': 300}, end=1000)
        self.assertEqual(len(ma._INDICATOR_CACHE['ema']), ma._INDICATOR_CACHE_LIMIT)
        self.assertTrue(all(len(cache) <= ma._INDICATOR_CACHE_LIMIT
                            for cache in ma._INDICATOR_CACHE.values()))
        after = self.job().features
        for side in ('long', 'short'):
            self.assert_features_equal(baseline, after, side)

    def test_full_trade_histories_and_results_match_with_and_without_cache(self):
        for name in ('ordinary', 'scale', 'monthly', 'directional'):
            with self.subTest(case=name):
                tune = CASES[name]
                cached = portable(run_case(self.path, tune))
                repeated = portable(run_case(self.path, tune))
                self.assertGreater(len(cached['events']), 0)
                with patch.object(preparation, '_get_cached_indicator', side_effect=without_cache):
                    fresh = portable(run_case(self.path, tune))
                self.assertEqual(dumps(cached), dumps(repeated))
                self.assertEqual(dumps(cached), dumps(fresh))

    def test_execution_does_not_mutate_cached_cross_events(self):
        self.job(start=300, end=7000)
        before = copy.deepcopy(ma._INDICATOR_CACHE['sharp_moves'])
        self.assertTrue(any(before.values()))
        run_case(self.path, BASE)
        self.assertEqual(before, ma._INDICATOR_CACHE['sharp_moves'])

    def test_extending_window_does_not_change_past_indicator_values(self):
        first = self.job().features
        longer = self.job(end=3000).features
        for side in ('long', 'short'):
            for name in FEATURES:
                np.testing.assert_array_equal(
                    np.asarray(first[side + '_' + name], dtype=float),
                    np.asarray(longer[side + '_' + name][:1400], dtype=float))

    def test_replaced_source_refreshes_features_before_cache_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'changed.csv'
            path.write_bytes(self.path.read_bytes())
            with patch.dict('os.environ', {'BTE_DATA_FILE': str(path)}):
                first = self.job().features
                revision = path.stat().st_mtime_ns
                frame = pd.read_csv(path)
                for column in ('Open', 'High', 'Low', 'Close'):
                    frame[column] += 40
                frame['Volume'] *= 2
                frame.to_csv(path, index=False)
                os.utime(path, ns=(revision + 1_000_000_000, revision + 1_000_000_000))
                refreshed = self.job().features
                with patch.object(preparation, '_get_cached_indicator', side_effect=without_cache):
                    fresh = self.job().features
                for side in ('long', 'short'):
                    self.assert_features_equal(refreshed, fresh, side)
                    self.assertFalse(np.array_equal(first[side + '_ema_16'], refreshed[side + '_ema_16']))
                    self.assertFalse(np.array_equal(first[side + '_vol_avg_15_list'], refreshed[side + '_vol_avg_15_list']))


if __name__ == '__main__':
    unittest.main()
