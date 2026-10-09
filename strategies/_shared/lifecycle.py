"""Shared position lifecycle; subclasses own signals and discretionary exits."""
from collections import Counter
from collections.abc import Mapping
import math
import numpy as np
from strategy_contract import StrategyDecision, RiskOrder
from chart_contract import execution_details
from generate_reason_text import generate_entry_reason_text, generate_close_reason_text


def detached(value):
    """Keep immutable receipts portable in event / chart JSON evidence."""
    if isinstance(value, Mapping):
        return {key: detached(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [detached(item) for item in value]
    return value


class ResearchStrategy:
    def __init__(self, config):
        self.config = self.cfg = config

    def on_start(self, features):
        self.f = features['indicators']
        self.market = features['market']
        self.chart = features['chart_state']
        self.record = features['record']
        self.trace = features['trace']
        self.pending = self.position = None
        self.stop = self.target = self.initial_distance = None
        self.next_entry = 0
        self.last_exit = -1
        self.events = []
        self.diagnostics = Counter()
        n = len(self.market['close_prices'])
        self.stop_line = np.full(n, np.nan) if self.record else None
        self.target_line = np.full(n, np.nan) if self.record else None
        self.signal_long = np.zeros(n) if self.record else None
        self.signal_short = np.zeros(n) if self.record else None

    @property
    def opening_work_pending(self):
        return self.pending is not None

    def value(self, key, i):
        return float(self.f[key][i])

    def ready(self, i, keys):
        return i > 0 and all(math.isfinite(self.value(key, j)) for key in keys for j in (i - 1, i)) and self.value('atr', i) > 0

    def signal(self, i):
        raise NotImplementedError

    def exit_reason(self, i, position):
        return None

    def snapshot(self, i):
        return {'bar': i, 'signal_time': str(self.market['close_times'][i]),
                'signal_close': float(self.market['close_prices'][i]),
                **{key: self.value(key, i) for key in self.f}}

    def emit(self, action, i, position, result, reason, signal=None, checks=None, free_balance=None):
        if not (self.record or self.trace):
            return
        price = position.entry_price if action == 'open' else result['close_price']
        timestamp = position.open_time_value if action == 'open' else result.get('close_time_value', self.market['close_times'][i])
        details = dict(kind=action, bar=i, side=position.side, price=float(price),
            trade_id=position.trade_id, execution_time=str(timestamp), reason=reason,
            signal=signal or {}, checks=checks or {}, stop=self.stop, target=self.target,
            initial_distance=self.initial_distance, position=position.to_dict(), result=execution_details(result),
            free_balance=free_balance)
        self.events.append(details)
        if self.record:
            lines = [f'{type(self).__name__} {position.side.upper()} {action.upper()}: {reason}',
                     'Signal at completed candle; discretionary orders fill at next open.',
                     'Protective exits: intrabar, stop first when stop and target both touch.',
                     f'Active stop: {self.stop}; target: {self.target}; initial distance (1R): {self.initial_distance}']
            if signal:
                lines += ['SIGNAL CANDLE'] + [f'{key}: {value}' for key, value in signal.items()]
            if checks:
                lines += ['ENTRY / EXIT CONDITIONS'] + [f'{key}: {value}' for key, value in checks.items()]
            lines += ['RISK / COST SETTINGS',
                      f'Risk per trade: {self.cfg.risk_per_trade * 100}% of equity (before costs/gaps)',
                      f'Exposure cap: {self.cfg.max_gross_exposure}x; leverage: {self.cfg.leverage}x',
                      f'Margin allocation cap: {self.cfg.trade_amount_percent * 100}% of equity',
                      f'Fee per fill: {self.cfg.fee_rate}; slippage per fill: {self.cfg.slippage_rate}',
                      f'Funding proxy per 8h: {self.cfg.funding_rate_per_8h}',
                      f'Max holding: {self.cfg.max_hold_bars} candles; cooldown: {self.cfg.cooldown_bars} candles']
            execution = {**position.to_dict(), **dict(result or {})}
            execution['position_value'] = position.entry_price * position.position_size
            execution['balance'] = free_balance
            if action == 'open':
                equity = result['sizing']['account_equity']
                execution['balance_before_trade'] = equity
                execution['trade_amount_percent'] = position.margin / equity if equity > 0 else 0.
            formatter = generate_entry_reason_text if action == 'open' else generate_close_reason_text
            lines += [formatter(position.trade_id, execution)]
            prefix = position.side + '_' + action
            self.chart[prefix + '_points'].append((i, price))
            self.chart[prefix + '_reasons'][i] = '\n'.join(lines)
            details['tooltip'] = '\n'.join(lines)

    def record_exit(self, context, receipt, reason, signal=None, checks=None):
        position = receipt.position
        i = context.index
        if self.record:
            self.stop_line[i], self.target_line[i] = self.stop, self.target or np.nan
        self.emit('close', i, position, receipt.result, reason, signal, checks, receipt.context.account.balance)
        self.diagnostics[reason] += 1
        self.position = self.pending = None
        self.last_exit = i
        self.next_entry = i + self.cfg.cooldown_bars + 1

    def on_protective_exit(self, context, receipt):
        self.record_exit(context, receipt, receipt.event['reason'], checks=dict(receipt.event))

    def on_open(self, context):
        if context.gap:
            self.pending = None
            self.diagnostics['data_gap'] += 1
            return
        order, self.pending = self.pending, None
        if not order:
            return
        if order['action'] == 'close':
            if context.positions:
                receipt = yield StrategyDecision('close', position_id=context.positions[0].trade_id, reason=order['reason'])
                self.record_exit(context, receipt, order['reason'], order['signal'], order['checks'])
            return
        if context.positions or context.index < self.next_entry:
            return
        receipt = yield StrategyDecision('open', side=order['side'], reason=order['reason'],
            allocation=self.cfg.trade_amount_percent, leverage=self.cfg.leverage,
            risk=RiskOrder(order['distance'], self.cfg.risk_per_trade,
                self.cfg.max_gross_exposure, target_multiple=self.cfg.take_profit_r))
        if receipt.position is None:
            self.diagnostics['entry_rejected_' + receipt.result.get('rejection', 'unknown')] += 1
            return
        self.position = receipt.position
        self.initial_distance = order['distance']
        self.stop = float(receipt.result['stop'])
        direction = 1 if self.position.side == 'long' else -1
        self.target = (self.position.entry_price + direction * self.initial_distance * self.cfg.take_profit_r
                       if self.cfg.take_profit_r else None)
        self.diagnostics[self.position.side + '_entries'] += 1
        self.emit('open', context.index, self.position, receipt.result, order['reason'], order['signal'],
                  order['checks'], receipt.context.account.balance)

    def on_candle(self, context):
        i = context.index
        if self.record:
            self.chart['chart_data'].append([i, context.static_equity, context.equity])
        if context.positions:
            position = context.positions[0]
            self.position = position
            if self.record:
                self.stop_line[i], self.target_line[i] = self.stop, self.target or np.nan
            reason = self.exit_reason(i, position)
            if i - position.entry_index + 1 >= self.cfg.max_hold_bars:
                reason = reason or 'time_exit'
            if reason:
                self.pending = dict(action='close', reason=reason, signal=self.snapshot(i),
                                    checks={'held_bars': i - position.entry_index + 1})
                return
            atr = self.value('atr', i)
            direction = 1 if position.side == 'long' else -1
            close = self.market['close_prices'][i]
            gain_r = direction * (close - position.entry_price) / self.initial_distance
            if self.cfg.trailing_atr_mult and math.isfinite(atr) and gain_r >= self.cfg.trailing_activation_r:
                candidate = float(close - direction * self.cfg.trailing_atr_mult * atr)
                if direction * (candidate - self.stop) > 0:
                    self.stop = candidate
                    yield StrategyDecision('update_stop', position_id=position.trade_id,
                                           stop_price=candidate, reason='trailing_stop_exit')
            return
        if context.gap or i == self.last_exit or i < self.next_entry or not context.account.trade_power:
            return
        signal = self.signal(i)
        if signal:
            side, reason, checks = signal
            if not getattr(self.cfg, 'enable_' + side):
                return
            self.diagnostics[side + '_signals'] += 1
            if self.record:
                (self.signal_long if side == 'long' else self.signal_short)[i] = 1
            self.pending = dict(action='open', side=side, reason=reason,
                signal=self.snapshot(i), checks=checks, distance=self.value('atr', i) * self.cfg.stop_atr_mult)

    def on_finish(self):
        result = {'diagnostics': dict(self.diagnostics)}
        if self.trace:
            result['events'] = self.events
        return result
