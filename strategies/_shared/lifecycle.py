"""Shared position lifecycle; subclasses own signals and discretionary exits."""
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict
import math
import numpy as np
from strategy_contract import StrategyDecision, RiskOrder
from chart_contract import execution_details, rule_decision
from generate_reason_text import generate_entry_reason_text, generate_close_reason_text
from strategies._shared.directional import directional_config, SIDES


def detached(value):
    """Keep immutable receipts portable in event / chart JSON evidence."""
    if isinstance(value, Mapping):
        return {key: detached(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [detached(item) for item in value]
    return value


class ResearchStrategy:
    explain_decisions = False

    def __init__(self, config):
        self.config = self.cfg = config

    def on_start(self, features):
        self.f = features['indicators']
        self.market = features['market']
        self.chart = features['chart_state']
        self.record = features['record']
        self.trace = features['trace']
        self.side_configs = {side: directional_config(self.cfg, side) for side in SIDES}
        self.pending = self.position = None
        self.stop = self.target = self.initial_distance = None
        self.next_entry = dict.fromkeys(SIDES, 0)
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

    def value(self, key, i, side=None):
        name = f'{side}_{key}' if side and f'{side}_{key}' in self.f else key
        return float(self.f[name][i])

    def ready(self, i, keys, side=None):
        return i > 0 and all(math.isfinite(self.value(key, j, side)) for key in keys for j in (i - 1, i)) and self.value('atr', i, side) > 0

    def signal(self, i):
        for side in SIDES:
            if getattr(self.cfg, 'enable_' + side) and i >= self.next_entry[side]:
                signal = self.signal_for_side(i, side)
                if signal:
                    return signal

    def signal_for_side(self, i, side):
        raise NotImplementedError

    def exit_reason(self, i, position):
        return None

    def exit_signal(self, i, position):
        return self.exit_reason(i, position), {}

    def snapshot(self, i, side=None):
        names = [key for key in self.f if not key.startswith(('long_', 'short_'))]
        return {'bar': i, 'signal_time': str(self.market['close_times'][i]),
                'signal_close': float(self.market['close_prices'][i]),
                **{key: self.value(key, i, side) for key in names}}

    def emit(self, action, i, position, result, reason, signal=None, checks=None, free_balance=None):
        if not (self.record or self.trace):
            return
        price = position.entry_price if action == 'open' else result['close_price']
        timestamp = position.open_time_value if action == 'open' else result.get('close_time_value', self.market['close_times'][i])
        cfg = self.side_configs[position.side]
        details = dict(kind=action, bar=i, side=position.side, price=float(price),
            trade_id=position.trade_id, execution_time=str(timestamp), reason=reason,
            signal=signal or {}, checks=checks or {}, stop=self.stop, target=self.target,
            initial_distance=self.initial_distance, position=position.to_dict(), result=execution_details(result),
            free_balance=free_balance, effective_params=asdict(cfg))
        if signal:
            details.update(signal_bar=signal['bar'], signal_time=signal['signal_time'])
        if checks and 'decision' in checks:
            details['decision'] = checks['decision']
        elif self.explain_decisions:
            label = {'stop_exit': 'حد ضرر', 'fixed_target_exit': 'هدف سود', 'time_exit': 'سقف زمان نگهداری',
                     'data_gap_exit': 'وقفهٔ داده', 'liquidation_exit': 'لیکویید شدن',
                     'trailing_stop_exit': 'حد ضرر متحرک'}.get(reason, reason)
            details['decision'] = rule_decision(reason, label)
        self.events.append(details)
        if self.record:
            lines = [f'{type(self).__name__} {position.side.upper()} {action.upper()}: {reason}',
                     'Signal at completed candle; discretionary orders fill at next open.',
                     'Open prices are evaluated first. When intrabar order is unknown, the stop takes precedence.',
                     f'Active stop: {self.stop}; target: {self.target}; initial distance (1R): {self.initial_distance}']
            if signal:
                lines += ['SIGNAL CANDLE'] + [f'{key}: {value}' for key, value in signal.items()]
            if checks:
                lines += ['ENTRY / EXIT CONDITIONS'] + [f'{key}: {value}' for key, value in checks.items()]
            lines += ['RISK / COST SETTINGS',
                      f'Risk per trade: {cfg.risk_per_trade * 100}% of equity (before costs/gaps)',
                      f'Exposure cap: {cfg.max_gross_exposure}x; leverage: {cfg.leverage}x',
                      f'Margin allocation cap: {cfg.trade_amount_percent * 100}% of equity',
                      f'Fee per fill: {cfg.fee_rate}; slippage per fill: {cfg.slippage_rate}',
                      f'Funding proxy per 8h: {cfg.funding_rate_per_8h}',
                      f'Max holding: {cfg.max_hold_bars} candles; cooldown: {cfg.cooldown_bars} candles']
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
        self.next_entry[position.side] = i + self.side_configs[position.side].cooldown_bars + 1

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
        if context.positions or context.index < self.next_entry[order['side']]:
            return
        cfg = self.side_configs[order['side']]
        receipt = yield StrategyDecision('open', side=order['side'], reason=order['reason'],
            allocation=cfg.trade_amount_percent, leverage=cfg.leverage,
            risk=RiskOrder(order['distance'], cfg.risk_per_trade,
                cfg.max_gross_exposure, target_multiple=cfg.take_profit_r))
        if receipt.position is None:
            self.diagnostics['entry_rejected_' + receipt.result.get('rejection', 'unknown')] += 1
            return
        self.position = receipt.position
        self.initial_distance = order['distance']
        self.stop = float(receipt.result['stop'])
        direction = 1 if self.position.side == 'long' else -1
        self.target = (self.position.entry_price + direction * self.initial_distance * cfg.take_profit_r
                       if cfg.take_profit_r else None)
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
            cfg = self.side_configs[position.side]
            if self.record:
                self.stop_line[i], self.target_line[i] = self.stop, self.target or np.nan
            reason, checks = self.exit_signal(i, position)
            held = i - position.entry_index + 1
            if held >= cfg.max_hold_bars:
                reason = reason or 'time_exit'
            if reason:
                self.pending = dict(action='close', reason=reason, signal=self.snapshot(i, position.side),
                                    checks={**checks, 'held_bars': held})
                return
            atr = self.value('atr', i, position.side)
            direction = 1 if position.side == 'long' else -1
            close = self.market['close_prices'][i]
            gain_r = direction * (close - position.entry_price) / self.initial_distance
            if cfg.trailing_atr_mult and math.isfinite(atr) and gain_r >= cfg.trailing_activation_r:
                candidate = float(close - direction * cfg.trailing_atr_mult * atr)
                if direction * (candidate - self.stop) > 0:
                    self.stop = candidate
                    yield StrategyDecision('update_stop', position_id=position.trade_id,
                                           stop_price=candidate, reason='trailing_stop_exit')
            return
        if context.gap or i == self.last_exit or not context.account.trade_power:
            return
        signal = self.signal(i)
        if signal:
            side, reason, checks = signal
            if not getattr(self.cfg, 'enable_' + side) or i < self.next_entry[side]:
                return
            self.diagnostics[side + '_signals'] += 1
            if self.record:
                (self.signal_long if side == 'long' else self.signal_short)[i] = 1
            self.pending = dict(action='open', side=side, reason=reason,
                signal=self.snapshot(i, side), checks=checks,
                distance=self.value('atr', i, side) * self.side_configs[side].stop_atr_mult)

    def on_finish(self):
        result = {'diagnostics': dict(self.diagnostics)}
        if self.trace:
            result['events'] = self.events
        return result
