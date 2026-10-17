"""Runtime-neutral Pulse signal/state machine, with explicit opening revalidation."""
from collections import Counter
import json
from math import isfinite
import numpy as np
import pandas as pd
from strategy_contract import StrategyDecision, RiskOrder
from chart_contract import execution_details
from strategies.pulse.daily import DailySession
MINUTE_NS = 60_000_000_000
from strategies.pulse.diagnostics import sizing_metrics
from strategies.pulse.entries import retest_status, entry_execution_reason
from strategies.pulse.features import raw_breakouts, entry_filter_reason, entry_quality_score
from strategies.pulse.config import side_value

class PulseStrategy:
    def __init__(self, config):
        self.config = self.cfg = config
        keys = [key[5:] for key in config.__dataclass_fields__
                if key.startswith('long_') and key[5:] in config.__dataclass_fields__]
        self.side_settings = {side: {key: side_value(config, side, key) for key in keys}
                              for side in ('long', 'short')}

    def on_start(self, features):
        for key, value in features.items():
            setattr(self, key, value)
        # Zero-copy, read-only views return native scalars in callbacks, while
        # retaining the cached NumPy buffers and vectorized feature preparation.
        for key in ('opens', 'high', 'low', 'close', 'upper', 'lower', 'atr', 'ready', 'ns'):
            setattr(self, key, memoryview(getattr(self, key)).toreadonly())
        self.quality = {key: memoryview(values).toreadonly() for key, values in self.quality.items()}
        self.raw_long = memoryview(features['close'] > features['upper']).toreadonly()
        self.raw_short = memoryview(features['close'] < features['lower']).toreadonly()
        self.rearm_long = memoryview(features['close'] <= features['upper']).toreadonly()
        self.rearm_short = memoryview(features['close'] >= features['lower']).toreadonly()
        self.next_exists = memoryview(np.r_[np.diff(features['ns']) == self.interval_ns, False]).toreadonly()
        self.signal_ready = memoryview(features['ready'] & np.isfinite(features['atr']) & (features['atr'] > 0)).toreadonly()
        self.side_ready = {side: self.quality.get(side + '_ready', self.signal_ready)
                           for side in ('long', 'short')}
        self.position, self.stop, self.pending = (None, None, None)
        self.initial_risk, self.entry_boundary, self.stop_reason = (0.0, 0.0, 'stop_exit')
        self.best_close_gain = 0.0
        self.confirmations = {'long': 0, 'short': 0}
        self.retest_setup = None
        self.trend_exit_count = 0
        self.daily = DailySession(self.cfg, self.interval_ns)
        self.next_signal_index = {'long': 0, 'short': 0}
        self.armed = {'long': True, 'short': True}
        self.events, self.diagnostics = ([], Counter())
        for side, raw in (('long', self.raw_long), ('short', self.raw_short)):
            count = int(np.count_nonzero(np.asarray(raw) & features['ready']))
            if count:
                self.diagnostics[side + '_raw_breakout_bars'] = count
        self.trade_id = 0
        self.stop_context = {}
        self.entry_timestamps = []
        self.previous_equity = self.cfg.balance
        self.day_started_at = -1
        self.time_only = {side: not self.render_chart and not self.cfg.signal_timeframe_minutes
            and not any(self.side_settings[side][key] for key in (
                'trailing_stop_atr_mult', 'breakeven_activation_r', 'trend_exit_confirm_bars',
                'take_profit_r', 'profit_giveback_r', 'failed_breakout_bars', 'stagnation_exit_bars'))
            for side in ('long', 'short')}

    @property
    def opening_work_pending(self):
        return self.pending is not None

    def emit(self, kind, i, **details):
        reason_text = details.pop('reason_text', None)
        execution = details.pop('execution', None)
        if self.trace:
            self.events.append(dict(kind=kind, bar=int(self.market['start'] + i), **details))
        if self.render_chart and kind in ('entry', 'exit'):
            action = 'open' if kind == 'entry' else 'close'
            prefix = f"{details['side']}_{action}"
            self.chart_state[prefix + '_points'].append((i, details['price']))
            self.chart_state[prefix + '_reasons'][i] = reason_text or json.dumps(details, indent=2)
            self.stop_line[i] = details['stop']
            result = execution_details(execution)
            self.chart_state.setdefault('events', []).append(dict(kind=action, side=details['side'],
                bar=int(i), price=details['price'], result=result,
                reason=details.get('reason', self.position.reason if self.position else kind),
                signal_bar=details['signal_bar'] - int(self.market['start']) if action == 'open' else None,
                execution_time=result.get('close_time_value', self.times[i]),
                tooltip=reason_text or json.dumps(details, indent=2)))

    def record_exit(self, i, receipt, reference, reason, context=None, event=None):
        result = receipt.result
        text = None
        if self.render_chart:
            from strategies.pulse.reason_text import exit_reason
            text = exit_reason(self.position, result, reason, stop=self.stop, initial_risk=self.initial_risk, reference=reference, context=context or self.stop_context)
        self.emit('exit', i, side=self.position.side, price=result['close_price'], reason=reason, reference=float(reference), stop=float(self.stop), fees=result['total_fee'], reason_text=text, execution=result, **{'execution_phase': event['execution_phase']} if event and 'execution_phase' in event else {})
        self.diagnostics[reason] += 1
        cooldown = self.side_settings[self.position.side]['cooldown_bars']
        if result.get('profit', 0) < 0:
            cooldown = max(cooldown, self.side_settings[self.position.side]['loss_cooldown_bars'])
        self.next_signal_index[self.position.side] = i + cooldown
        self.position = None

    def on_protective_exit(self, context, receipt):
        details = receipt.event
        self.record_exit(context.index, receipt, details['reference'], details['reason'], event=details)
        self.pending = None

    def on_open(self, context):
        i = context.index
        self.daily.begin(self.ns[i], self.previous_equity)
        self.day_started_at = i
        if context.gap:
            self.retest_setup = None
            self.confirmations = {'long': 0, 'short': 0}
            self.diagnostics['data_gap'] += 1
            self.pending = None
            self.armed = {'long': True, 'short': True}
        if self.pending:
            return self._execute_pending(context)

    def _execute_pending(self, context):
        i = context.index
        if self.pending and self.pending['kind'] == 'exit' and self.position:
            reference, reason = (self.opens[i], self.pending.get('reason', 'time_exit'))
            if self.cfg.signal_timeframe_minutes:
                direction = 1 if self.position.side == 'long' else -1
                target_price = self.position.entry_price + direction * self.initial_risk * self.side_settings[self.position.side]['take_profit_r']
                if direction * (reference - target_price) >= 0:
                    reference, reason = (target_price, 'fixed_target_exit')
            receipt = (yield StrategyDecision('close', position_id=self.position.trade_id, reason=reason, reference_price=float(reference)))
            self.record_exit(i, receipt, reference, reason, self.pending.get('chart_context'))
        elif self.pending and self.pending['kind'] == 'entry' and (self.position is None):
            self.daily.observe(context.account.balance)
            side = self.pending['side']
            daily_rejection = self.daily.entry_block()
            rejection = daily_rejection or entry_execution_reason(self.pending, self.opens[i], self.side_settings[side], self.cfg.fee_rate, self.cfg.slippage_rate)
            if rejection:
                self.diagnostics[rejection] += 1
                self.diagnostics[side + '_' + rejection] += 1
                self.emit('entry_rejected', i, side=side, reason=rejection, signal_bar=self.pending['signal_bar'], opening=float(self.opens[i]), boundary=self.pending['boundary'])
                self.pending = None
            else:
                self.pending['accepted'] = True
        if self.pending and self.pending.get('accepted'):
            side = self.pending['side']
            self.trade_id += 1
            receipt = (yield StrategyDecision('open', side=side, reason='range_breakout', position_id=f'pulse_{self.trade_id:07d}', leverage=self.side_settings[side]['leverage'], allocation=self.side_settings[side]['trade_amount_percent'], risk=RiskOrder(self.pending['distance'], self.side_settings[side]['risk_per_trade'], self.side_settings[side]['max_gross_exposure'], self.cfg.quantity_step, self.cfg.min_quantity, self.cfg.min_notional, self.side_settings[side]['take_profit_r'] if self.cfg.signal_timeframe_minutes else 0)))
            self.position = receipt.position
            rejected = receipt.result.get('rejection')
            self.stop = receipt.result.get('stop')
            if rejected:
                self.diagnostics[rejected] += 1
                self.diagnostics[side + '_' + rejected] += 1
            else:
                sizing = receipt.result['sizing']
                self.entry_timestamps.append(int(self.ns[i]))
                self.daily.row['entries'] += 1
                self.confirmations = {'long': 0, 'short': 0}
                self.trend_exit_count = 0
                self.diagnostics[side + '_filled_entries'] += 1
                self.diagnostics[side + '_sizing_' + sizing['binding_limit']] += 1
                self.diagnostics[side + '_gross_exposure_sum'] += self.position.position_size * self.position.entry_price / sizing['account_equity']
                self.diagnostics[side + '_margin_fraction_sum'] += self.position.margin / sizing['account_equity']
                self.diagnostics[side + '_leverage_sum'] += self.position.leverage
                self.diagnostics[side + '_maximum_entry_leverage'] = max(self.diagnostics[side + '_maximum_entry_leverage'], self.position.leverage)
                self.initial_risk, self.entry_boundary, self.stop_reason = (self.pending['distance'], self.pending['boundary'], 'stop_exit')
                self.best_close_gain = 0.0
                self.stop_context = {}
                self.armed[side] = False
                text = None
                if self.render_chart:
                    from strategies.pulse.reason_text import entry_reason
                    text = entry_reason(self.cfg, self.position, self.pending['chart_signal'], balance=receipt.context.account.balance, fill_open=self.opens[i])
                self.emit('entry', i, side=side, price=self.position.entry_price, stop=self.stop, signal_atr=self.pending['atr'], quantity=self.position.position_size, margin=self.position.margin, leverage=self.position.leverage, entry_mode=self.pending['entry_mode'], boundary=self.pending['boundary'], signal_bar=self.pending['signal_bar'], reason_text=text, execution=receipt.result)
        self.pending = None

    def on_candle(self, context):
        i = context.index
        if self.day_started_at != i:
            self.daily.begin(self.ns[i], self.previous_equity)
        self.previous_equity = context.equity
        old_stop, old_reason = (self.stop, self.stop_reason)
        daily_exit = self.daily.observe(context.equity)
        if self.render_chart:
            self.chart_state['chart_data'].append([i, context.static_equity, context.equity])
            if self.position:
                self.stop_line[i] = self.stop
        if self.ready[i]:
            if self.position:
                if self.raw_long[i]:
                    self.diagnostics['long_blocked_by_open_position_bars'] += 1
                if self.raw_short[i]:
                    self.diagnostics['short_blocked_by_open_position_bars'] += 1
            if self.rearm_long[i]:
                self.armed['long'] = True
            if self.rearm_short[i]:
                self.armed['short'] = True
        if not self.ready[i] or self.position:
            self.confirmations = {'long': 0, 'short': 0}
        if not self.next_exists[i]:
            return
        if self.position:
            if daily_exit:
                self.pending = {'kind': 'exit', 'reason': daily_exit}
                self.emit('daily_limit_signal', i, side=self.position.side, reason=daily_exit, daily_return_percent=self.daily.row['return_percent'])
                return
            if self.time_only[self.position.side]:
                held_bars = i - self.position.entry_index + 1
                expired = (self.ns[i] + self.interval_ns - self.ns[self.position.entry_index]
                           >= self.side_settings[self.position.side]['max_hold_minutes'] * MINUTE_NS
                           if self.side_settings[self.position.side]['max_hold_minutes']
                           else held_bars >= self.side_settings[self.position.side]['max_hold_bars'])
                if expired:
                    self.pending = {'kind': 'exit'}
                    self.emit('time_signal', i, side=self.position.side)
                return
            multiplier = self.side_settings[self.position.side]['trailing_stop_atr_mult']
            direction = 1 if self.position.side == 'long' else -1
            gain = direction * (self.close[i] - self.position.entry_price)
            self.best_close_gain = max(self.best_close_gain, gain)
            activation = self.side_settings[self.position.side]['breakeven_activation_r']
            if activation and gain >= self.initial_risk * activation:
                proposed = self.position.entry_price * (1 + direction * self.cfg.fee_rate) / ((1 - direction * self.cfg.fee_rate) * (1 - direction * self.cfg.slippage_rate))
                if direction * (proposed - self.stop) > 0 and direction * (self.close[i] - proposed) > 0:
                    self.stop, self.stop_reason = (proposed, 'breakeven_stop_exit')
                    if self.render_chart:
                        self.stop_context = dict(time=str(self.closes_at[i]), close=float(self.close[i]), activation_r=activation, gain_r=gain / self.initial_risk, effective_from=str(self.times[i + 1]))
                    self.emit('stop_update', i, side=self.position.side, stop=float(self.stop), effective_bar=int(self.market['start'] + i + 1), source='breakeven')
            if multiplier and isfinite(self.atr[i]) and (gain >= self.initial_risk * self.side_settings[self.position.side]['trailing_activation_r']):
                proposed = self.close[i] - direction * multiplier * self.atr[i]
                if proposed > 0 and direction * (proposed - self.stop) > 0:
                    self.stop, self.stop_reason = (proposed, 'trailing_stop_exit')
                    if self.render_chart:
                        self.stop_context = dict(time=str(self.closes_at[i]), close=float(self.close[i]), atr=float(self.atr[i]), multiplier=multiplier, effective_from=str(self.times[i + 1]))
                    self.emit('stop_update', i, side=self.position.side, stop=float(self.stop), effective_bar=int(self.market['start'] + i + 1))
            held_bars = i - self.position.entry_index + 1
            trend_exit_bars = self.side_settings[self.position.side]['trend_exit_confirm_bars']
            trend = self.quality[self.position.side + '_trend'][i]
            lost_trend = self.side_settings[self.position.side]['trend_ma_bars'] and isfinite(trend) and (direction * (self.close[i] - trend) < 0)
            self.trend_exit_count = self.trend_exit_count + 1 if lost_trend else 0
            failure_window = self.side_settings[self.position.side]['failed_breakout_bars']
            target = self.side_settings[self.position.side]['take_profit_r']
            giveback = self.side_settings[self.position.side]['profit_giveback_r']
            protect_at = self.side_settings[self.position.side]['profit_protect_activation_r']
            if trend_exit_bars and self.trend_exit_count >= trend_exit_bars:
                self.pending = {'kind': 'exit', 'reason': 'trend_reversal_exit'}
                self.emit('trend_exit_signal', i, side=self.position.side, confirmation_bars=self.trend_exit_count)
            elif target and (not self.cfg.signal_timeframe_minutes) and (gain >= self.initial_risk * target):
                self.pending = {'kind': 'exit', 'reason': 'take_profit_exit'}
                self.emit('take_profit_signal', i, side=self.position.side, gain_r=float(gain / self.initial_risk), target_r=target)
            elif giveback and self.best_close_gain >= self.initial_risk * protect_at and (self.best_close_gain - gain >= self.initial_risk * giveback):
                self.pending = {'kind': 'exit', 'reason': 'profit_giveback_exit'}
                self.emit('profit_giveback_signal', i, side=self.position.side, best_progress_r=float(self.best_close_gain / self.initial_risk), gain_r=float(gain / self.initial_risk))
            elif failure_window and held_bars <= failure_window and (direction * (self.close[i] - self.entry_boundary) < 0):
                self.pending = {'kind': 'exit', 'reason': 'failed_breakout_exit'}
                self.emit('failed_breakout_signal', i, side=self.position.side, boundary=float(self.entry_boundary))
            elif self.side_settings[self.position.side]['stagnation_exit_bars'] and held_bars >= self.side_settings[self.position.side]['stagnation_exit_bars'] and (self.best_close_gain < self.initial_risk * self.side_settings[self.position.side]['stagnation_min_progress_r']):
                self.pending = {'kind': 'exit', 'reason': 'stagnation_exit'}
                self.emit('stagnation_signal', i, side=self.position.side, best_progress_r=float(self.best_close_gain / self.initial_risk), held_bars=held_bars)
            elif (self.side_settings[self.position.side]['max_hold_minutes']
                  and self.ns[i] + self.interval_ns - self.ns[self.position.entry_index]
                  >= self.side_settings[self.position.side]['max_hold_minutes'] * MINUTE_NS
                  or not self.side_settings[self.position.side]['max_hold_minutes']
                  and held_bars >= self.side_settings[self.position.side]['max_hold_bars']):
                self.pending = {'kind': 'exit'}
                self.emit('time_signal', i, side=self.position.side)
            if self.render_chart and self.pending:
                self.pending['chart_context'] = dict(time=str(self.closes_at[i]), close=float(self.close[i]), held_bars=held_bars, channel_boundary=self.entry_boundary, best_progress_r=self.best_close_gain / self.initial_risk, maximum_hold_bars=self.side_settings[self.position.side]['max_hold_bars'], failure_window_bars=failure_window, stagnation_bars=self.side_settings[self.position.side]['stagnation_exit_bars'], minimum_progress_r=self.side_settings[self.position.side]['stagnation_min_progress_r'])
            if self.stop != old_stop or self.stop_reason != old_reason:
                return StrategyDecision('update_stop', position_id=self.position.trade_id, stop_price=float(self.stop), reason=self.stop_reason)
            return
        if not self.signal_ready[i]:
            return
        long_raw, short_raw = ((self.raw_long[i], self.raw_short[i]) if self.raw_breakouts is raw_breakouts
                              else self.raw_breakouts(self.close[i], self.upper[i], self.lower[i]))
        long_raw = long_raw and self.side_ready['long'][i]
        short_raw = short_raw and self.side_ready['short'][i]
        for direction, raw in (('long', long_raw), ('short', short_raw)):
            if not raw:
                self.confirmations[direction] = 0
        if long_raw and short_raw:
            self.diagnostics['invalid_dual_signal'] += 1
            return
        retest_boundary = None
        if self.retest_setup:
            status = retest_status(self.retest_setup, i, self.opens[i], self.high[i], self.low[i], self.close[i])
            if status in ('expired', 'invalidated'):
                self.diagnostics['retest_' + status] += 1
                self.emit('retest_cancelled', i, side=self.retest_setup['side'], reason=status)
                self.retest_setup = None
                return
            if status == 'waiting':
                return
            side = self.retest_setup['side']
            retest_boundary = self.retest_setup['boundary']
        else:
            side = 'long' if long_raw else 'short' if short_raw else None
        if side and (self.armed[side] or self.retest_setup) and getattr(self.cfg, f'enable_{side}'):
            direction = 1 if side == 'long' else -1
            trend_rejection = self.cfg.signal_timeframe_minutes and (direction * (self.close[i] - self.quality[side + '_trend'][i]) <= 0 or direction * (self.quality[side + '_trend'][i] - self.quality[side + '_trend_previous'][i]) <= 0)
            rejection = self.daily.entry_block() or ('signal_ema_filter' if trend_rejection else None) or ('cooldown' if i < self.next_signal_index[side] else entry_filter_reason(self.cfg, side, i, self.close, self.high, self.low, self.upper, self.lower, self.atr, self.quality, opens=self.opens, settings=self.side_settings[side], boundary_override=retest_boundary))
            if rejection:
                self.confirmations[side] = 0
                self.diagnostics[rejection] += 1
                self.diagnostics[side + '_' + rejection] += 1
                self.emit('entry_rejected', i, side=side, reason=rejection)
                return
            if self.retest_setup is None:
                self.confirmations[side] += 1
                if self.confirmations[side] < self.side_settings[side]['entry_confirmation_bars']:
                    self.diagnostics[side + '_awaiting_confirmation'] += 1
                    return
                if self.side_settings[side]['entry_retest_bars']:
                    self.retest_setup = dict(side=side, bar=i, boundary=float(self.upper[i] if side == 'long' else self.lower[i]), atr=float(self.atr[i]), bars=self.side_settings[side]['entry_retest_bars'], tolerance_atr=self.side_settings[side]['retest_tolerance_atr'], failure_atr=self.side_settings[side]['retest_failure_atr'])
                    self.diagnostics[side + '_retest_setups'] += 1
                    self.emit('retest_setup', i, side=side, boundary=self.retest_setup['boundary'])
                    return
            self.pending = dict(kind='entry', side=side, atr=float(self.atr[i]), boundary=float(retest_boundary if retest_boundary is not None else self.upper[i] if side == 'long' else self.lower[i]), entry_mode='retest' if self.retest_setup else 'breakout', signal_close=float(self.close[i]), distance=self.side_settings[side]['stop_atr_mult'] * float(self.atr[i]), signal_bar=int(self.market['start'] + i))
            self.retest_setup = None
            if self.render_chart:
                cost = self.close[i] * 2 * (self.cfg.fee_rate + self.cfg.slippage_rate)
                signal_time = str(pd.Timestamp(self.ns[i] + self.interval_ns - self.cfg.signal_timeframe_minutes * MINUTE_NS)) if self.cfg.signal_timeframe_minutes else str(self.times[i])
                self.pending['chart_signal'] = {**self.pending, 'signal_time': signal_time, 'confirmed_at': str(self.closes_at[i]), 'efficiency': float(self.quality['efficiency'][i]), 'relative_volume': float(self.quality['relative_volume'][i]), 'trend': float(self.quality[side + '_trend'][i]), 'trend_previous': float(self.quality[side + '_trend_previous'][i]), 'atr_expansion': float(self.quality['atr_expansion'][i]), 'range_atr': float((self.high[i] - self.low[i]) / self.atr[i]), 'atr_cost_ratio': float(self.atr[i] / cost) if cost else None, 'entry_score': entry_quality_score(side, i, self.close, self.high, self.low, self.upper, self.lower, self.atr, self.quality, retest_boundary)}
            self.diagnostics[side + '_entry_signals'] += 1
            score_details = {'entry_score': entry_quality_score(side, i, self.close, self.high, self.low, self.upper, self.lower, self.atr, self.quality, retest_boundary)} if self.side_settings[side]['entry_score_min'] and self.trace else {}
            self.emit('signal', i, side=side, upper=float(self.upper[i]), lower=float(self.lower[i]), atr=float(self.atr[i]), **score_details)

    def on_finish(self):
        return {'diagnostics': dict(self.diagnostics), **self.daily.metrics(),
                **sizing_metrics(self.diagnostics)}
