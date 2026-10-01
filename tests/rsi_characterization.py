"""Test-only observation of the unmodified legacy RSI loop.

Only input candles/RSI are stubbed. sys.settrace observes completed production
operations; settlement dictionaries come directly from legacy linear_close.
No shared-engine execution is substituted and no golden is written here.
"""
import ast
import copy
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import inspect
import io
import json
import math
from pathlib import Path
import sys
from unittest.mock import patch

import numpy as np
import rsi_strategy as legacy


GOLDENS = Path(__file__).parent / 'fixtures/rsi_execution'
COMPONENTS = ('inputs', 'trace', 'trades', 'result', 'month_ends', 'trade_csv')


def normalize(value):
    """Stable JSON: 12 decimal places, explicit nonfinite tags, no volatile paths."""
    if isinstance(value, dict):
        return {str(k): normalize(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [normalize(v) for v in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        value = float(value)
        if not math.isfinite(value):
            return {'nonfinite': 'nan' if math.isnan(value) else 'inf' if value > 0 else '-inf'}
        return round(value, 12) or 0.0
    return value


def digest(value):
    encoded = json.dumps(normalize(value), sort_keys=True, separators=(',', ':'),
                         ensure_ascii=False, allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def normalize_csv(text):
    """Preserve row/column order; normalize numeric cells and line endings only."""
    reader = csv.DictReader(io.StringIO(text))
    numeric = {'qty', 'price', 'entry_price', 'close_price', 'tactical_balance',
        'balance_before', 'balance_after', 'total_assets', 'amount', 'profit',
        'cumulative_net_profit', 'side_cumulative_net_profit', 'long_cumulative_net_profit',
        'short_cumulative_net_profit', 'profit_percent', 'pnl_percent', 'fee_paid',
        'leverage', 'trade_amount_percent', 'duration_minutes_total', 'duration_days',
        'duration_hours', 'duration_minutes', 'save_money', 'profit_percent_per_month',
        'other_open_positions_at_close'}
    def cell(key, value):
        if key not in numeric or value is None or value == '':
            return value
        try:
            return normalize(float(value))
        except ValueError:
            return value
    return {'columns': reader.fieldnames or [],
            'rows': [{key: cell(key, value) for key, value in row.items()} for row in reader]}


def differences(expected, actual, path='$'):
    """Ordered recursive comparison; returns concrete paths, never reorders events."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        output = []
        for key in sorted(expected.keys() | actual.keys()):
            if key not in expected or key not in actual:
                output.append(f'{path}.{key}: missing from ' + ('expected' if key not in expected else 'actual'))
            else:
                output.extend(differences(expected[key], actual[key], f'{path}.{key}'))
        return output
    if isinstance(expected, list) and isinstance(actual, list):
        output = [] if len(expected) == len(actual) else [f'{path}: length {len(expected)} != {len(actual)}']
        for i, (left, right) in enumerate(zip(expected, actual)):
            output.extend(differences(left, right, f'{path}[{i}]'))
        return output
    return [] if expected == actual else [f'{path}: {expected!r} != {actual!r}']


def fixtures():
    output = {}
    for side in ('long', 'short'):
        sign = 1 if side == 'long' else -1
        entry_rsi = [None, 25., 35.] if side == 'long' else [None, 75., 65.]
        held, exit_rsi = (40., 60.) if side == 'long' else (60., 40.)
        for case in ('ordinary', 'stop', 'stop_liquidation_collision', 'pending_exit_stop_collision',
                     'signal_stop_collision', 'scale_unsupported', 'funding_boundary',
                     'month_boundary', 'end_open', 'target', 'gap_stop'):
            n = 8 if case in ('scale_unsupported', 'funding_boundary') else 6
            opens = [100.] * n
            closes = opens.copy()
            lows, highs = [99.5] * n, [100.5] * n
            signals = entry_rsi + [held] * (n-3)
            times = [datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i) for i in range(n)]
            tune = dict(balance=1000., period_rsi=2, trade_amount_percent=.5, leverage=2.,
                        stop_loss_pct=.04, take_profit_pct=.5, cooldown_candles=0,
                        fee_rate=.001, slippage_rate=.001, funding_rate_per_8h=.0001,
                        maintenance_margin_rate=.005, liquidation_fee_rate=.002,
                        enable_long=side == 'long', enable_short=side == 'short')
            if case in ('ordinary', 'month_boundary'):
                signals[4] = exit_rsi
                opens[5] = closes[5] = 100 + sign*3
                lows[5], highs[5] = opens[5]-.5, opens[5]+.5
            if case in ('stop', 'signal_stop_collision', 'gap_stop'):
                if side == 'long': lows[4] = 94.
                else: highs[4] = 106.
                if case == 'signal_stop_collision': signals[4] = exit_rsi
                if case == 'gap_stop':
                    opens[4] = closes[4] = 100-sign*5
                    lows[4], highs[4] = opens[4]-1, opens[4]+1
            if case in ('stop_liquidation_collision', 'pending_exit_stop_collision'):
                if side == 'long': lows[4] = 40.
                else: highs[4] = 160.
                if case == 'pending_exit_stop_collision': signals[3] = exit_rsi
            if case == 'scale_unsupported':
                signals = entry_rsi + [entry_rsi[1], entry_rsi[2], entry_rsi[1], entry_rsi[2], held]
            if case == 'funding_boundary':
                origin = datetime(2024, 1, 1, tzinfo=timezone.utc)
                # Entry is at hour 3; observe exactly 8h and one second beyond.
                offsets = [0, 1, 2, 3, 4, 11, 11+1/3600, 12]
                times = [origin + timedelta(hours=i) for i in offsets]
                signals[6] = exit_rsi
            if case == 'month_boundary':
                origin = datetime(2024, 1, 31, 20, tzinfo=timezone.utc)
                times = [origin+timedelta(hours=i) for i in range(n)]
            if case == 'end_open':
                closes[-1] = 100+sign*2
                lows[-1], highs[-1] = min(100, closes[-1])-.5, max(100, closes[-1])+.5
            if case == 'target':
                tune['take_profit_pct'] = .03
                if side == 'long': highs[4] = 105.
                else: lows[4] = 95.
            output[f'{case}_{side}'] = dict(case=case, side=side, tune=tune, rsi=signals,
                opens=opens, closes=closes, lows=lows, highs=highs,
                times=[time.isoformat() for time in times])
    return output


class LegacyObserver:
    def __init__(self):
        self.trace, self.trades = [], []
        self.root = None
        self.before_close = None
        self.pending = None
        self.funding_settled = 0.
        self.accrued_total = 0.
        tree = ast.parse(inspect.getsource(legacy))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'rsi_strategy')
        loop = next(n for n in function.body if isinstance(n, ast.For) and ast.unparse(n.target) == 'index')
        # The second loop statement is protection, after pending execution is complete.
        protection = loop.body[1]
        assert isinstance(protection, ast.If) and ast.unparse(protection.test) == 'position is not None'
        self.after_entry_line = protection.lineno
        self.reasons = {}
        for n in ast.walk(loop):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'close_position':
                raw = ast.unparse(n.args[0])
                self.reasons[n.lineno] = ('liquidation' if raw == 'liquidation_price' else
                    'target' if raw == 'target_price' else 'stop' if 'stop_price' in raw else 'pending_rsi_exit')
        self.last_position = None

    def state(self, price, index):
        values = self.root.f_locals
        position, config = values['position'], values['config']
        time = values['open_time_ns'][index]
        equity = legacy._position_mark(values['cash'], position, price, time, config)
        margin = position['margin'] if position else 0.
        funding = legacy._funding_cost(position, time, config) if position else 0.
        return dict(position=copy.deepcopy(position), cash=values['cash'],
            cash_without_fee=values['cash_without_fee'], equity=equity,
            average_entry=position['entry_price'] if position else None,
            realized_pnl=sum(values['profits']), realized_gross_pnl=sum(values['gross_profits']),
            unrealized_pnl=equity-values['cash']-margin, funding_accrued=funding,
            entry_fee_liability=position['entry_fee'] if position else 0.,
            estimated_exit_fee=legacy.execution_fee(position['quantity'], price, config.fee_rate) if position else 0.)

    def event(self, kind, index, price, *, before=None, reason='', qty=None, side=None,
              fee_delta=0., funding_delta=0., raw_price=None):
        state = self.state(price, index)
        position = state.pop('position')
        accrued_total = self.funding_settled + state['funding_accrued']
        event = dict(sequence=len(self.trace), bar=index,
            timestamp=str(self.root.f_locals['open_times'][index]), event_kind=kind,
            side=side or (position or before or {}).get('side'),
            qty=qty if qty is not None else (position or before or {}).get('quantity', 0.),
            price=price, raw_price=raw_price, reason=reason, position_before=copy.deepcopy(before),
            position_after=position, fee_delta=fee_delta, funding_delta=funding_delta,
            funding_accrual_delta=accrued_total-self.accrued_total, **state)
        self.accrued_total = accrued_total
        self.trace.append(event)
        self.last_position = copy.deepcopy(position)

    def observe(self, frame, event, arg):
        if frame.f_code is legacy.rsi_strategy.__code__:
            self.root = frame
            values = frame.f_locals
            if event == 'line' and 'index' in values and 'position' in values:
                index = values['index']
                if frame.f_lineno == self.after_entry_line and values['position'] is not None and self.last_position is None:
                    p = values['position']
                    self.event('entry', index, p['entry_price'], reason='pending_rsi_entry',
                               raw_price=float(values['open_prices'][index]))
                pending = values.get('pending_order')
                if pending is not None and pending != self.pending:
                    self.event('intent', index, float(values['close_prices'][index]),
                               before=values['position'], reason=pending, side=values['position']['side'] if values['position'] else pending,
                               qty=0.)
                self.pending = pending
            if event == 'return':
                index = len(values['close_prices'])-1
                self.event('terminal_mark', index, float(values['close_prices'][-1]),
                           before=values['position'], reason='no_synthetic_exit')
                self.month_ends = dict(values['month_ends'])
            return self.observe
        if frame.f_code.co_name == 'close_position' and frame.f_back is self.root:
            if event == 'call':
                self.before_close = copy.deepcopy(self.root.f_locals['position'])
                self.close_reason = self.reasons[frame.f_back.f_lineno]
            elif event == 'return':
                v = frame.f_locals
                settled = dict(v['settled'])
                self.funding_settled += settled['funding_fee']
                self.event('close', v['candle_index'], v['exit_price'], before=self.before_close,
                    reason=self.close_reason, fee_delta=settled['entry_fee']+settled['exit_fee'],
                    funding_delta=settled['funding_fee'], raw_price=float(v['raw_price']))
                self.trades.append(dict(position=self.before_close, exit_bar=v['candle_index'],
                    exit_price=v['exit_price'], reason=self.close_reason,
                    exit_time=str(self.root.f_locals['open_times'][v['candle_index']]), accounting=settled))
            return self.observe
        if frame.f_code is legacy._position_mark.__code__ and frame.f_back is self.root:
            if event == 'return' and 'final_equity' not in self.root.f_locals:
                # The final extra mark is followed by terminal_mark; omit duplication.
                line = inspect.getframeinfo(self.root).code_context[0].strip()
                if not line.startswith('final_equity'):
                    index = self.root.f_locals['index']
                    self.event('bar_mark', index, float(frame.f_locals['price']),
                               before=self.root.f_locals['position'], reason='close_price_open_timestamp')
            return self.observe
        return None


def capture(spec, *, traced=True):
    market = dict(open_prices=np.asarray(spec['opens']), close_prices=np.asarray(spec['closes']),
        high_prices=np.asarray(spec['highs']), low_prices=np.asarray(spec['lows']),
        open_times=spec['times'], history_close_prices=np.asarray(spec['closes']), warmup_offset=0)
    observer = LegacyObserver()
    previous = sys.gettrace()
    with patch.object(legacy.TradeEngine, 'load_market_data', return_value=market), \
            patch.object(legacy, '_cached_rsi', return_value=spec['rsi']):
        try:
            if traced:
                sys.settrace(observer.observe)
            result = legacy.rsi_strategy(spec['tune'], start=0, end=len(spec['opens']), research=True)
        finally:
            sys.settrace(previous)
    if not traced:
        return normalize(result)
    payload = normalize(dict(schema_version=1, inputs=spec, trace=observer.trace,
        trades=observer.trades, result=result, month_ends=observer.month_ends,
        trade_csv={'production_emitted': False, 'columns': [], 'rows': []}))
    payload['hashes'] = {key: digest(payload[key]) for key in COMPONENTS}
    payload['hashes']['combined'] = digest({key: payload[key] for key in COMPONENTS})
    return payload
