"""Independent signals, indicator caches, real orders and optimizer search scopes."""
from dataclasses import asdict
import contextlib
import io
import json
from pathlib import Path
import pickle
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

from backtest_execution import BacktestExecution
from directional_focus import plan_focus
from optimizer_candidates import SmartCandidateGenerator
from strategies._shared.directional import directional_config
from strategies._shared.features import prepare_features, segment_features, _CACHE
from strategy_adapter import resolve_strategy
from tests import test_research_strategies as fixtures

NAMES = fixtures.NAMES
candles = fixtures.candles


class DirectionalResearchTests(unittest.TestCase):
    def test_public_optimize_side_export_freezes_the_other_direction(self):
        import optimize
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory)
            data = root / 'candles.csv'
            candles(350).to_csv(data, index=False)
            grid = root / 'grid.json'
            grid.write_text(json.dumps({'long_risk_per_trade': [.005, .01],
                                        'short_risk_per_trade': [.005, .01]}), encoding='utf-8')
            for name in NAMES:
                for side in ('long', 'short'):
                    opposite = 'short' if side == 'long' else 'long'
                    out = root / f'{name}_{side}'
                    base = root / 'base.json'
                    base.write_text(json.dumps({opposite + '_risk_per_trade': .02}), encoding='utf-8')
                    optimize.main(['--strategy', name, '--mode', 'grid', '--param-grid', str(grid),
                        '--data-file', str(data), '--timeframe', '15m', '--start', '0', '--end', '350',
                        '--date-policy', 'fixed', '--trade-side', 'both', '--optimize-side', side,
                        '--base-source', 'file', '--base-params', str(base), '--workers', '1',
                        '--excel-top', '0', '--output-dir', str(out)])
                    params = resolve_strategy(name).load_tune(out / 'best_params.json')
                    self.assertEqual(params[opposite + '_risk_per_trade'], .02)
                    self.assertIn(params[side + '_risk_per_trade'], [.005, .01])
                    self.assertTrue(params['enable_long'] and params['enable_short'])

    def test_legacy_inheritance_explicit_overrides_validation_and_worker_serialization(self):
        for name in NAMES:
            adapter = resolve_strategy(name)
            cfg = adapter.build_config({'leverage': 2., 'long_leverage': 5.,
                                        'short_leverage': None, 'short_trade_amount_percent': .1})
            self.assertEqual(directional_config(cfg, 'long').leverage, 5.)
            self.assertEqual(directional_config(cfg, 'short').leverage, 2.)
            self.assertEqual(directional_config(cfg, 'long').trade_amount_percent, 1.)
            self.assertEqual(directional_config(cfg, 'short').trade_amount_percent, .1)
            self.assertEqual(pickle.loads(pickle.dumps(cfg)), cfg)
            self.assertEqual(adapter.build_config(json.loads(json.dumps(asdict(cfg)))), cfg)
            for side in ('long', 'short'):
                for key, value in (('leverage', .5), ('trade_amount_percent', 1.1),
                                   ('risk_per_trade', float('nan')), ('atr_period', True),
                                   ('max_hold_bars', 0), ('cooldown_bars', -1)):
                    with self.subTest(strategy=name, side=side, key=key), self.assertRaises(ValueError):
                        adapter.build_config({f'{side}_{key}': value})
                adapter.build_config({f'{side}_cooldown_bars': 0})
        for side in ('long', 'short'):
            with self.assertRaises(ValueError):
                resolve_strategy('trend_pullback').build_config({f'{side}_fast_ema_period': 150})
            with self.assertRaises(ValueError):
                resolve_strategy('bb_reversion').build_config({f'{side}_rsi_extreme': 50.})

    def test_indicator_periods_cache_warmup_and_future_independence_are_side_local(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            frame = candles(700)
            frame.to_csv(path, index=False)
            market = BacktestExecution.load_market_data(0, 700, data_file=path, timeframe='15m')
            for name in NAMES:
                adapter = resolve_strategy(name)
                _CACHE.clear()
                base = prepare_features(market, adapter.build_config(), 15 * 60 * 10**9)
                cfg = adapter.build_config({'long_atr_period': 7, 'short_atr_period': 28,
                    **({'long_fast_ema_period': 10, 'short_slow_ema_period': 300} if name == 'trend_pullback'
                       else {'long_bb_period': 10, 'short_bb_period': 50})})
                actual = prepare_features(market, cfg, 15 * 60 * 10**9)
                for side in ('long', 'short'):
                    effective = directional_config(cfg, side)
                    expected = segment_features(frame.High, frame.Low, frame.Close, frame.Volume, effective)
                    prefix = segment_features(frame.High[:400], frame.Low[:400], frame.Close[:400],
                                              frame.Volume[:400], effective)
                    for key, values in expected.items():
                        np.testing.assert_allclose(actual[f'{side}_{key}'], values, equal_nan=True)
                        np.testing.assert_allclose(actual[f'{side}_{key}'][:400], prefix[key], equal_nan=True)
                self.assertFalse(np.allclose(actual['long_atr'], actual['short_atr'], equal_nan=True))
                changed = adapter.build_config({'long_atr_period': 7})
                only_long = prepare_features(market, changed, 15 * 60 * 10**9)
                for key in base:
                    if key.startswith('short_'):
                        np.testing.assert_array_equal(base[key], only_long[key])
                self.assertGreaterEqual(adapter.warmup_candles(asdict(cfg)),
                                        1501 if name == 'trend_pullback' else 251)

    def signal_fixture(self, name, side):
        if name == 'trend_pullback':
            close = np.array([100., 99.9, 102.])
            f = dict(atr=np.ones(3), fast_ema=np.array([100., 100., 100.5]),
                     slow_ema=np.array([98., 98.2, 98.4]), rsi=np.array([55., 50., 60.]))
            if side == 'short':
                close = 200 - close
                f.update(fast_ema=200-f['fast_ema'], slow_ema=200-f['slow_ema'], rsi=100-f['rsi'])
        elif name == 'bb_reversion':
            close = np.array([100., 97., 99.])
            f = dict(atr=np.ones(3), bb_lower=np.full(3, 98.), bb_upper=np.full(3, 102.),
                     bb_middle=np.full(3, 100.), rsi=np.array([40., 30., 45.]), adx=np.full(3, 20.))
            if side == 'short':
                close = 200-close
                f['rsi'] = 100-f['rsi']
        else:
            close = np.array([100., 100., 106. if side == 'long' else 94.])
            f = dict(atr=np.ones(3), squeeze=np.array([1., 1., 0.]), squeeze_bars=np.array([3., 4., 0.]),
                     range_upper=np.full(3, 102.), range_lower=np.full(3, 98.), volume_ratio=np.ones(3))
        market = dict(close_prices=close, low_prices=close-.1, high_prices=close+.1,
                      open_prices=close, close_times=['t0', 't1', 't2'])
        return dict(indicators={**f, **{f'{s}_{key}': v.copy() for s in ('long', 'short')
                    for key, v in f.items()}}, market=market, chart_state={}, record=False, trace=True)

    def test_signal_thresholds_and_readiness_never_leak_to_opposite_side(self):
        blocked = {'trend_pullback': ('rsi_confirmation', 70.),
                   'bb_reversion': ('rsi_extreme', 20.), 'squeeze_breakout': ('min_volume_ratio', 2.)}
        for name in NAMES:
            adapter = resolve_strategy(name)
            for side in ('long', 'short'):
                opposite = 'short' if side == 'long' else 'long'
                key, value = blocked[name]
                features = self.signal_fixture(name, side)
                strategy = adapter.create(adapter.build_config({f'{opposite}_{key}': value}))
                strategy.on_start(features)
                self.assertEqual(strategy.signal(2)[0], side)
                features['indicators'][opposite + '_atr'][:] = np.nan
                self.assertEqual(strategy.signal(2)[0], side)
                own = adapter.create(adapter.build_config({f'{side}_{key}': value}))
                own.on_start(features)
                self.assertIsNone(own.signal(2))

    def test_discretionary_exits_use_position_side_indicators(self):
        for name, key in (('trend_pullback', 'slow_ema'), ('bb_reversion', 'bb_middle')):
            adapter = resolve_strategy(name)
            for side in ('long', 'short'):
                features = self.signal_fixture(name, side)
                strategy = adapter.create(adapter.build_config())
                strategy.on_start(features)
                position = SimpleNamespace(side=side)
                self.assertIsNone(strategy.exit_reason(2, position))
                # Cross only the position's own exit reference.
                reference = (105. if side == 'long' else 95.) if name == 'trend_pullback' else (98. if side == 'long' else 102.)
                features['indicators'][f'{side}_{key}'][:] = reference
                expected = 'trend_reversal_exit' if name == 'trend_pullback' else 'middle_band_exit'
                self.assertEqual(strategy.exit_reason(2, position), expected)

    def test_orders_stops_targets_holding_and_cooldown_use_position_side(self):
        helper = fixtures.LifecycleTests()
        for name in NAMES:
            adapter = resolve_strategy(name)
            cfg = adapter.build_config(dict(optimize=True, risk_per_trade=.1, max_gross_exposure=5.,
                trailing_atr_mult=0., long_leverage=3., short_leverage=5.,
                long_trade_amount_percent=.03, short_trade_amount_percent=.07,
                long_stop_atr_mult=1.5, short_stop_atr_mult=3.,
                long_take_profit_r=1., short_take_profit_r=2.,
                long_max_hold_bars=3, short_max_hold_bars=6,
                long_cooldown_bars=8, short_cooldown_bars=1))
            for side, leverage, amount, distance, target_r, hold, cooldown in (
                    ('long', 3., .03, 1.5, 1., 3, 8), ('short', 5., .07, 3., 2., 6, 1)):
                result, _, strategy = helper.run_bars(config=cfg, side=side)
                entry, exit = result['events']
                self.assertAlmostEqual(entry['position']['margin'], 1000 * amount)
                self.assertAlmostEqual(entry['position']['position_size'], 10 * amount * leverage)
                self.assertEqual(entry['position']['leverage'], leverage)
                self.assertEqual(entry['initial_distance'], distance)
                sign = 1 if side == 'long' else -1
                self.assertEqual(entry['stop'], 100 - sign * distance)
                self.assertEqual(entry['target'], 100 + sign * distance * target_r)
                self.assertEqual(exit['bar'] - entry['bar'], hold)
                self.assertEqual(strategy.next_entry[side], exit['bar'] + cooldown + 1)
                opposite = 'short' if side == 'long' else 'long'
                self.assertEqual(strategy.next_entry[opposite], 0)
                self.assertEqual(entry['effective_params']['leverage'], leverage)

    def test_optimizer_scopes_profiles_and_auto_weak_side_mutations(self):
        for name in NAMES:
            adapter = resolve_strategy(name)
            profiles = adapter.discovered_profiles()
            for side in ('long', 'short'):
                single = profiles[side]
                self.assertEqual(single['enable_' + side], [True])
                opposite = 'short' if side == 'long' else 'long'
                self.assertEqual(single['enable_' + opposite], [False])
                self.assertFalse(any(k.startswith(opposite + '_') for k in single))
                grid, base = adapter.scope_search(profiles['focused'], {}, trade_side=side)
                self.assertTrue(base['enable_' + side])
                self.assertFalse(base['enable_' + opposite])
                self.assertTrue(all(len(v) == 1 for k, v in grid.items() if k.startswith(opposite + '_')))
                grid, base = adapter.scope_search(profiles['focused'], {}, optimize_side=side)
                self.assertTrue(base['enable_long'] and base['enable_short'])
                self.assertTrue(all(len(v) == 1 for k, v in grid.items() if not k.startswith(side + '_')))
                generator = SmartCandidateGenerator(grid, baseline_params=base, seed=17, strategy_adapter=adapter)
                candidate = generator.project(base)
                projected = dict(candidate)
                generator._mutate_key(candidate, side + '_leverage')
                self.assertNotEqual(candidate[side + '_leverage'], projected[side + '_leverage'])
                self.assertEqual(candidate[opposite + '_leverage'], projected[opposite + '_leverage'])
            expanded, base, enabled = adapter.auto_search_space({'leverage': [1., 2., 5.]}, {'short_leverage': 3.})
            self.assertTrue(enabled)
            self.assertEqual(set(expanded), {'long_leverage', 'short_leverage'})
            self.assertEqual(base['short_leverage'], 3.)
            metrics = dict(long_profit=1000, short_profit=-50, long_trades=40, short_trades=40)
            hall = [dict(effective_params=base, stage_metrics={'final': metrics, 'validation': metrics})]
            plan = plan_focus(hall, expanded, adapter, base=base)
            self.assertEqual(plan['side'], 'short')
            self.assertEqual(plan['mutable_parameters'], ['short_leverage'])
            self.assertIsNone(plan_focus(hall, expanded, adapter, base={**base, 'enable_short': False})['side'])


if __name__ == '__main__':
    unittest.main()
