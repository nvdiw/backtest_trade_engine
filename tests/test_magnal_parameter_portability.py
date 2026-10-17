"""Compare exported configs and execution ledgers in two independent processes.

Set MAGNAL_PROJECT_ROOT when Magnal is not a sibling checkout. No database,
network, live bot, or exchange executor is used by this contract test.
"""
from dataclasses import asdict
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

import optimize
from strategy_adapter import resolve_strategy

ROOT = Path(__file__).resolve().parents[1]
MAGNAL = Path(os.environ.get('MAGNAL_PROJECT_ROOT', ROOT.parent / 'magnal'))
NAMES = ('ma', 'pulse', 'example', 'trend_pullback', 'bb_reversion', 'squeeze_breakout')
ENGINE_FIELDS = ('stops', 'stop_reasons', 'targets', 'profit_buckets', 'group_metrics',
                 'first_balance', 'next_trade_id', 'pending_monthly_stop_reason',
                 'pending_monthly_stop_value', 'monthly_stop_reasons', 'monthly_stop_values', 'equity_peak')


def portable(value):
    if isinstance(value, dict):
        return {str(key): portable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [portable(item) for item in value]
    if isinstance(value, np.generic):
        return portable(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def fixture(name):
    n = 700
    x = np.arange(n)
    close = 100 + .012*x + 3*np.sin(x/8) + .5*np.sin(x/2)
    if name == 'pulse':
        close = np.r_[np.full(21, 100.), 102., np.full(n-22, 110.)]
    if name == 'squeeze_breakout':
        close = np.r_[np.full(60, 100.), 106., 108., np.full(n-62, 110.)]
    if name in ('trend_pullback', 'bb_reversion'):
        close = 100 + np.random.default_rng(17).normal(0, .7, n).cumsum()
        if name == 'trend_pullback':
            close += .1*x
    opens = np.r_[close[0], close[:-1]]
    times = pd.date_range('2025-01-01', periods=n, freq='1min' if name == 'pulse' else '15min')
    interval = times[1]-times[0]
    return pd.DataFrame({'Open time': times, 'Close time': times+interval-pd.Timedelta(milliseconds=1),
        'Open': opens, 'High': np.maximum(opens, close)+.2, 'Low': np.minimum(opens, close)-.2,
        'Close': close, 'Volume': np.full(n, 100.)})


TUNES = {
    'ma': dict(atr_filter=False, volume_filter=False, scale_enabled=False, rsi_enabled=False,
        monthly_profit_close_filter=False, monthly_loss_close_filter=False,
        entry_score_threshold=4, exit_score_threshold=3, leverage=1,
        safe_leverage_low=1, safe_leverage_med=1, safe_leverage_high=1,
        long_ema_16_period=10, short_ema_16_period=20),
    'pulse': dict(long_breakout_lookback_bars=20, short_breakout_lookback_bars=30,
        long_max_hold_bars=3, short_max_hold_bars=5),
    'trend_pullback': dict(long_fast_ema_period=10, short_fast_ema_period=30,
        long_slow_ema_period=50, short_slow_ema_period=100, pullback_tolerance_atr=.5),
    'bb_reversion': dict(long_bb_std_mult=1.5, short_bb_std_mult=2., rsi_extreme=40., max_adx=30.),
    'squeeze_breakout': dict(min_volume_ratio=0., long_stop_atr_mult=2., short_stop_atr_mult=3.),
}

HOST_CODE = '''
from dataclasses import asdict
import json, math, sys
from pathlib import Path
import numpy as np
from trading.strategy_sdk.plugins import resolve_plugin
from trading.strategy_sdk.realtime import RealtimeSession
from trading.strategy_sdk.checkpoint import dump_engine, unpack
def portable(value):
    if isinstance(value, dict): return {str(k):portable(v) for k,v in value.items()}
    if isinstance(value, (list,tuple)): return [portable(v) for v in value]
    if isinstance(value, np.generic): return portable(value.item())
    if isinstance(value, float) and not math.isfinite(value): return str(value)
    return value
requests=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
results=[]
for row in requests:
    plugin=resolve_plugin(row['strategy'])
    config=plugin.config(row['params'])
    result=dict(config=asdict(config))
    if row.get('data'):
        session=RealtimeSession(plugin, config, plugin.prepare(config, start=0, end=700,
            data_file=row['data'], timeframe=row['timeframe'], optimize=True,
            show_chart=False, write_chart=False, write_trades=False, write_excel=False, verbose=False))
        events=session.advance()
        result.update(ledger=unpack(dump_engine(session.engine)), events=len(events))
    results.append(portable(result))
Path(sys.argv[2]).write_text(json.dumps(results,allow_nan=False),encoding='utf-8')
'''


@unittest.skipUnless((MAGNAL / 'trading/strategy_sdk/plugins.py').is_file(), 'Magnal checkout unavailable')
class MagnalParameterPortabilityTests(unittest.TestCase):
    def assert_equivalent(self, expected, actual, path=''):
        if isinstance(expected, dict):
            self.assertEqual(set(expected), set(actual), path)
            for key in expected:
                self.assert_equivalent(expected[key], actual[key], path + '.' + key)
        elif isinstance(expected, list):
            self.assertEqual(len(expected), len(actual), path)
            for index, (left, right) in enumerate(zip(expected, actual)):
                self.assert_equivalent(left, right, path + f'[{index}]')
        elif isinstance(expected, float):
            self.assertTrue(math.isclose(expected, actual, rel_tol=1e-12, abs_tol=1e-9),
                            f'{path}: {expected} != {actual}')
        else:
            self.assertEqual(expected, actual, path)

    def test_exported_asymmetric_params_match_magnal_live_ledgers_and_existing_winners_load(self):
        expected, requests = [], []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in NAMES:
                adapter = resolve_strategy(name)
                params = optimize._freeze_strategy_tune(adapter, TUNES.get(name, {}))
                if 'optimize' in params:
                    params['optimize'] = True
                params_path = root / (name + '_best_params.json')
                params_path.write_text(json.dumps(params), encoding='utf-8')
                data_path = root / (name + '_candles.csv')
                fixture(name).to_csv(data_path, index=False)
                config = adapter.build_config(adapter.load_tune(params_path))
                job = adapter.module.prepare_backtest(config, start=0, end=700,
                    data_file=str(data_path), timeframe='1m' if name == 'pulse' else '15m',
                    optimize=True, show_chart=False, write_trades=False,
                    write_excel=False, verbose=False)
                job.runner.run(adapter.create(config), features=job.features, finalize=lambda *args: {})
                engine = job.runner.engine
                ledger = dict(account=asdict(engine.account), positions=[asdict(p) for p in engine.positions],
                              **{key: getattr(engine, key) for key in ENGINE_FIELDS})
                expected.append(dict(config=asdict(config), ledger=portable(ledger)))
                requests.append(dict(strategy=name, params=str(params_path), data=str(data_path),
                                     timeframe='1m' if name == 'pulse' else '15m'))
            for params_path in sorted((ROOT / 'outputs').glob('*/*/best_params.json')):
                name = params_path.parent.parent.name
                if name not in NAMES:
                    continue
                adapter = resolve_strategy(name)
                expected.append(dict(config=adapter.default_values(adapter.load_tune(params_path))))
                requests.append(dict(strategy=name, params=str(params_path)))
            request_path, result_path = root / 'requests.json', root / 'observed.json'
            request_path.write_text(json.dumps(requests), encoding='utf-8')
            run = subprocess.run([sys.executable, '-B', '-c', HOST_CODE, str(request_path), str(result_path)],
                cwd=MAGNAL, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
                capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stderr)
            actual = json.loads(result_path.read_text(encoding='utf-8'))
            self.assertEqual(len(expected), len(actual))
            for request, left, right in zip(requests, expected, actual):
                with self.subTest(strategy=request['strategy'], params=request['params']):
                    if 'ledger' in left:
                        self.assertGreater(right.pop('events'), 0, 'Fixture must execute real strategy decisions')
                    self.assert_equivalent(portable(left), right)
