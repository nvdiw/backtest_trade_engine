"""Execution session: position collection, account mutations and capital policy.

Uses TradeEngine's authoritative accounting methods. No indicator or strategy
names occur here; a tranche's reason and optional metadata are opaque labels.
"""
from dataclasses import fields
from functools import lru_cache
from itertools import chain
import math
from types import MappingProxyType

import pandas as pd

from financial_accounting import adverse_fill, positive
from strategy_contract import AccountSnapshot, PositionSnapshot
from trade_engine import AccountState, Position, TradeEngine


class BacktestExecution(TradeEngine):
    def bind_market_clock(self, market):
        """Resolve the reusable market clock once, outside candidate hot loops.

        Market windows already have a four-entry cache. Keep parsed UTC scalars
        with that window, so candidates reuse them just like indicator inputs.
        Opaque test/client timestamp labels retain the scalar fallback.
        """
        clock = market.get('_equity_clock')
        if clock is None:
            try:
                values = dict.fromkeys(chain(market['open_times'], market['close_times']))
                parsed = pd.to_datetime(list(values), utc=True, format='mixed', errors='raise')
                seconds = parsed.as_unit('ns').asi8 / 1e9
                clock = {label: value for label, stamp, value in zip(values, parsed, seconds)
                         if not pd.isna(stamp)}
                market['_equity_clock'] = clock
            except (TypeError, ValueError):
                clock = {}
        self._equity_clock = clock
        self.observe_equity_time(market['open_times'][0], self.initial_equity)
        if self.funding_rate_per_8h <= 0:
            return
        clock = market.get('_funding_clock')
        if clock is None:
            try:
                clock = dict.fromkeys(chain(market['open_times'], market['close_times']))
                parsed = pd.to_datetime(list(clock), utc=True, format='mixed', errors='raise')
                clock.update(zip(clock, parsed))
            except (ValueError, TypeError):
                return
            clock = market['_funding_clock'] = MappingProxyType(clock)
        fallback = self._funding_timestamp

        def timestamp(value):
            try:
                return clock[value]
            except KeyError:
                return fallback(value)
        self._funding_timestamp = timestamp

    def start_account(self, balance, saved=0):
        # Repeated marks share entry timestamps (and timestamps across tranches).
        # Cache parsing only; elapsed intervals and charges remain authoritative
        # in TradeEngine. The cache is bounded and scoped to this one session.
        positive(balance, 'balance')
        if not math.isfinite(saved) or saved < 0:
            raise ValueError('initial savings must be finite and nonnegative')
        self.initial_equity = float(balance + saved)
        self.equity_peak = self.initial_equity
        self._funding_timestamp = lru_cache(maxsize=4096)(TradeEngine._funding_timestamp)
        self.account = AccountState(balance, save_money=saved)
        from equity_path import EquityPath
        self.equity_path = EquityPath(balance + saved)
        self.positions = []
        self.stops = {}
        self.stop_reasons = {}
        self.targets = {}
        self.profit_buckets = {}
        self.group_metrics = {}
        self.next_trade_id = 1
        self.pending_monthly_stop_reason = None
        self.pending_monthly_stop_value = 0.0
        self.monthly_stop_reasons = []
        self.monthly_stop_values = []
        self._refresh_snapshot()

    def _refresh_snapshot(self):
        a = self.account
        self.account_snapshot = AccountSnapshot(a.balance, a.balance_without_fee,
            a.tactical_balance, a.save_money, a.profit_percent_per_month,
            a.trade_power, a.cooldown_until_index,
            a.profits_lst[-1] if a.profits_lst else 0.0)
        self.position_snapshots = tuple(self.position_snapshot(p) for p in self.positions)
        self._liquidation_prices = {
            p.trade_id: p.entry_price * (1 - 1 / p.leverage + self.maintenance_margin_rate
                                       if p.side == 'long'
                                       else 1 + 1 / p.leverage - self.maintenance_margin_rate)
            for p in self.positions
        }

    @staticmethod
    def position_snapshot(position):
        return PositionSnapshot(**{f.name: getattr(position, f.name) for f in fields(PositionSnapshot)})

    def mark_account(self, price, time):
        a = self.account
        margin = equity = 0.0
        for position in self.positions:
            margin += position.margin
            equity += self.position_equity(position, price) - self.accrued_position_costs(position, time)
        static = a.balance + margin + a.save_money
        dynamic = a.balance + equity + a.save_money
        a.equity_curve, a.max_drawdown = self._update_drawdown(a.equity_curve, a.max_drawdown, dynamic)
        self.observe_equity_time(time, dynamic)
        return static, dynamic

    def marked_equity(self, price, time):
        equity = self.account.balance + self.account.save_money
        for position in self.positions:
            equity += self.position_equity(position, price)
            equity -= self.accrued_position_costs(position, time)
        return equity

    def remaining_marked_equity(self, excluded, price, time):
        """Other tranches retain their marked P/L and accrued liabilities."""
        equity = 0.0
        for position in self.positions:
            if position is excluded:
                continue
            trigger = self._liquidation_prices[position.trade_id]
            crossed = price <= trigger if position.side == 'long' else price >= trigger
            if crossed:
                # Another tranche at the same observed price is already
                # exposed to the isolated wipe. Include its liability once
                # while the current batch is settling.
                value = -position.margin * position.leverage * self.liquidation_fee_rate
            else:
                value = self.position_equity(position, price)
            equity += value - self.accrued_position_costs(position, time)
        return equity

    def _remaining_position_state(self, excluded, price, time):
        """Supply the same portfolio valuation to every settlement route."""
        return dict(
            remaining_open_margin=sum(p.margin for p in self.positions if p is not excluded),
            remaining_open_margin_no_fee=sum(p.margin_no_fee for p in self.positions if p is not excluded),
            remaining_open_equity=self.remaining_marked_equity(excluded, price, time))

    def _release_position(self, position):
        """Release a settled tranche and all of its protective state together."""
        self.positions.remove(position)
        self.stops.pop(position.trade_id, None)
        self.stop_reasons.pop(position.trade_id, None)
        self.targets.pop(position.trade_id, None)

    def reset_period(self, bucket=''):
        a = self.account
        reason, value = self.pending_monthly_stop_reason, self.pending_monthly_stop_value
        if reason in ('profit', 'loss'):
            value = a.profit_percent_per_month if value is None else value
            self.monthly_stop_values.append(abs(value) * (1 if reason == 'profit' else -1))
            self.monthly_stop_reasons.append(reason)
        else:
            self.monthly_stop_values.append(a.profit_percent_per_month)
        a.profit_percent_per_month = 0
        self.pending_monthly_stop_reason = None
        self.pending_monthly_stop_value = 0.0
        amount = min(self.profit_buckets.pop(bucket, 0.0), max(0.0, a.balance))
        if amount > 0:
            a.balance, a.balance_without_fee, a.save_money = self.transfer_savings(
                a.balance, a.balance_without_fee, a.save_money, amount)
        a.trade_power = True
        self._refresh_snapshot()

    def execute_decision(self, decision, index, market, *, at_open=False):
        a = self.account
        if decision.action == 'hold':
            return None, None
        if decision.action == 'reset_period':
            self.reset_period(decision.profit_bucket)
            return None, None
        if decision.action == 'update_stop':
            position = next(p for p in self.positions if p.trade_id == decision.position_id)
            stop = decision.stop_price
            liq = self.liquidation_price(position.side, position.entry_price, position.leverage)
            direction = 1 if position.side == 'long' else -1
            if stop is not None and (not math.isfinite(stop) or direction * (stop-liq) <= 0):
                raise ValueError('stop must lie strictly inside liquidation boundary')
            self.stops[position.trade_id] = stop
            self.stop_reasons[position.trade_id] = decision.reason or 'stop_exit'
            return None, self.position_snapshot(position)
        execution_i = index if at_open else index + 1
        if execution_i >= len(market['open_prices']):
            return None, None
        open_prices, open_times = market['open_prices'], market['open_times']
        if decision.action == 'close':
            return self._execute_close(decision, index, execution_i, market, at_open=at_open)
        if decision.action == 'open' and decision.risk is not None:
            if self.positions:
                raise ValueError('risk-budgeted entry requires a flat account')
            risk = decision.risk
            position, stop, rejection = self.open_risk_position(
                execution_i, open_prices, open_times, a, side=decision.side,
                stop_distance=risk.stop_distance, risk_per_trade=risk.risk_per_trade,
                max_gross_exposure=risk.max_gross_exposure, quantity_step=risk.quantity_step,
                min_quantity=risk.min_quantity, min_notional=risk.min_notional,
                leverage=decision.leverage, trade_amount_percent=decision.allocation,
                trade_id=decision.position_id or f'{decision.reason}_{self.next_trade_id:04d}',
                entry_reason=decision.reason, stop_price=decision.stop_price,
                fixed_notional=risk.fixed_notional, target_multiple=risk.target_multiple)
            self.next_trade_id += 1
            if rejection:
                return {'rejection': rejection}, None
            self.positions.append(position)
            self.stops[position.trade_id] = stop
            self.stop_reasons[position.trade_id] = 'stop_exit'
            if risk.target_multiple:
                sign = 1 if position.side == 'long' else -1
                distance = risk.stop_distance if decision.stop_price is None else abs(position.entry_price - stop)
                self.targets[position.trade_id] = position.entry_price + sign * distance * risk.target_multiple
            self._refresh_snapshot()
            return {'stop': stop, 'sizing': self.last_risk_sizing}, self.position_snapshots[-1]
        if decision.action in ('open', 'scale'):
            if decision.action == 'scale':
                matching = [p for p in self.positions if p.side == decision.side]
                if not matching:
                    raise ValueError('scale requires an existing position on the requested side')
                if not at_open and all(self._opening_protection(p, open_prices[execution_i]) for p in matching):
                    return None, None
            if decision.stop_price is not None:
                fill = adverse_fill(open_prices[execution_i], decision.side, True, self.slippage_rate)
                liq = self.liquidation_price(decision.side, fill, decision.leverage)
                direction = 1 if decision.side == 'long' else -1
                if not math.isfinite(decision.stop_price) or direction * (decision.stop_price-liq) <= 0:
                    raise ValueError('stop must lie strictly inside liquidation boundary')
            method = self.open_long if decision.side == 'long' else self.open_short
            result = method(execution_i, open_prices, open_times, a,
                trade_amount_percent=decision.allocation,
                margin_balance=a.balance + sum(p.margin for p in self.positions),
                margin_balance_no_fee=a.balance_without_fee + sum(p.margin_no_fee for p in self.positions),
                leverage=decision.leverage)
            position = None
            if result is not None:
                position = Position.from_open_result(result,
                    trade_id=f'{decision.reason}_{self.next_trade_id:04d}', side=decision.side,
                    entry_index=execution_i, high_price=open_prices[execution_i],
                    low_price=open_prices[execution_i], reason=decision.reason)
                self.positions.append(position)
                if decision.stop_price is not None:
                    self.stops[position.trade_id] = decision.stop_price
                self.next_trade_id += 1
        else:
            raise ValueError(f'unsupported execution action: {decision.action}')
        self._refresh_snapshot()
        return result, self.position_snapshot(position) if position is not None else None

    def _opening_protection(self, position, opening):
        return self.resolve_intrabar_exit(position=position, open_price=opening, high_price=opening,
            low_price=opening, stop_price=self.stops.get(position.trade_id),
            stop_reason=self.stop_reasons.get(position.trade_id, 'stop_exit'))

    def _execute_close(self, decision, index, execution_i, market, *, at_open):
        """Settle a close against the protection effective at its execution open."""
        position = next(p for p in self.positions if p.trade_id == decision.position_id)
        prices, times = market['open_prices'], market['open_times']
        opening, timestamp = prices[execution_i], times[execution_i]
        remaining = self._remaining_position_state(position, opening, timestamp)
        if at_open and decision.reference_price is not None:
            # A sparse execution-price lookup preserves the actual candle index
            # for cooldowns without copying or modifying the market series.
            prices = {execution_i: decision.reference_price}
        self.apply_tracking(position, decision.metadata)
        event = None if at_open else self._opening_protection(position, opening)
        if event is not None:
            result = self.execute_protective_exit(event, position, self.account, timestamp,
                execution_index=execution_i, **remaining)
        else:
            method = self.close_long if position.side == 'long' else self.close_short
            result = method(execution_i, prices, times, position, self.account,
                fee_rate=self.fee_rate, cooldown_after_big_pnl=decision.cooldown,
                reason_to_close=decision.reason or None, **remaining)
        self._release_position(position)
        if decision.profit_bucket:
            self.profit_buckets[decision.profit_bucket] = self.profit_buckets.get(decision.profit_bucket, 0) + result['profit']
        if decision.report_group:
            metrics = self.group_metrics.setdefault((decision.report_group, position.side),
                dict(total=0, wins=0, losses=0, total_profit=0.0))
            metrics['total'] += 1
            metrics['wins' if result['profit'] > 0 else 'losses'] += 1
            metrics['total_profit'] += result['profit']
        if decision.settle_policy:
            reason, value = self.apply_capital_policy(self.account, remaining['remaining_open_margin'], index)
            self.pending_monthly_stop_reason, self.pending_monthly_stop_value = reason, value
        self._refresh_snapshot()
        return result, self.position_snapshot(position)

    def close_reference(self, position, reference, timestamp, reason, event=None, *,
                        execution_index=0, mark=None, exit_at_limit=False):
        """Settle one order and publish an immutable position observation."""
        remaining = self._remaining_position_state(position, reference if mark is None else mark, timestamp)
        result = (self.execute_protective_exit(event, position, self.account, timestamp,
                                              execution_index=execution_index, **remaining)
                  if event else self.close_at_reference(position, self.account, reference, timestamp,
                      reason=reason, execution_index=execution_index, exit_at_limit=exit_at_limit, **remaining))
        snapshot = self.position_snapshot(position)
        self._release_position(position)
        self._refresh_snapshot()
        return result, snapshot

    def phase_exits(self, index, market, *, phase, gap=False):
        """Resolve opening prices before any ambiguous intrabar ordering."""
        events = []
        opening = market['open_prices'][index]
        for position in self.positions[:]:
            stop = self.stops.get(position.trade_id)
            # Open-phase resolution cannot inspect the new candle's extremes.
            high = opening if phase == 'open' else market['high_prices'][index]
            low = opening if phase == 'open' else market['low_prices'][index]
            # Validated stops lie inside liquidation, so crossing neither the
            # stop nor the target proves there is no protective event to settle.
            threshold = stop if stop is not None else self._liquidation_prices[position.trade_id]
            long = position.side == 'long'
            protection_touched = low <= threshold if long else high >= threshold
            target = self.targets.get(position.trade_id)
            target_touched = target is not None and (high >= target if long else low <= target)
            if not protection_touched and not target_touched and not (phase == 'open' and gap):
                continue
            event = self.resolve_intrabar_exit(position=position, open_price=opening,
                high_price=high, low_price=low, stop_price=stop,
                stop_reason=self.stop_reasons.get(position.trade_id, 'stop_exit'))
            limit_exit = event is None and target_touched
            if event is not None and (not gap or event.kind == 'liquidation'):
                reference, reason = event.reference_price, event.reason
            elif limit_exit:
                # Model a resting limit at its order price, including at a
                # favorable open. Defer ambiguous intrabar ties to the stop.
                reference, reason = target, 'fixed_target_exit'
            elif phase == 'open' and gap:
                reference, reason, event = opening, 'data_gap_exit', None
            else:
                continue
            at_open = (event.execution_phase == 'open') if event else phase == 'open'
            timestamp = market['open_times' if at_open else 'close_times'][index]
            result, snapshot = self.close_reference(position, reference, timestamp, reason, event,
                execution_index=index, mark=opening if at_open else None, exit_at_limit=limit_exit)
            details = {'reference': float(reference), 'reason': reason,
                       'execution_phase': 'open' if at_open else 'intrabar'}
            events.append((snapshot, result, details))
        return events

    @staticmethod
    def apply_tracking(position, metadata):
        # Compatibility fields used by legacy journals/charts, never financial.
        for key in ('highest_since_entry', 'lowest_since_entry', 'target_close_price_loss'):
            if metadata and key in metadata:
                setattr(position, key, metadata[key])

    def protective_exits(self, index, market, *, legacy_liquidation=False, tracking=None):
        events = []
        for p in self.positions[:]:
            if legacy_liquidation:
                extreme = market['low_prices'] if p.side == 'long' else market['high_prices']
                threshold = self._liquidation_prices[p.trade_id]
                opening = market['open_prices'][index]
                at_open = opening <= threshold if p.side == 'long' else opening >= threshold
                intrabar = extreme[index] <= threshold if p.side == 'long' else extreme[index] >= threshold
                if not (at_open or intrabar):
                    continue
                if tracking:
                    self.apply_tracking(p, tracking(p.trade_id))
                prices = market['open_prices'] if at_open else extreme
                times = market['open_times'] if at_open else market['close_times']
                remaining = self._remaining_position_state(p, opening if at_open else threshold, times[index])
                method = self.check_liquidation_long if p.side == 'long' else self.check_liquidation_short
                result = method(index, prices, times, p, self.account, **remaining)
                if not result['liquidated']:
                    continue
            else:
                event = self.resolve_intrabar_exit(position=p,
                    open_price=market['open_prices'][index], high_price=market['high_prices'][index],
                    low_price=market['low_prices'][index], stop_price=self.stops.get(p.trade_id),
                    stop_reason=self.stop_reasons.get(p.trade_id, 'stop_exit'))
                if event is None:
                    continue
                if tracking:
                    self.apply_tracking(p, tracking(p.trade_id))
                time = market['open_times'][index] if event.execution_phase == 'open' else market['close_times'][index]
                mark = market['open_prices'][index] if event.execution_phase == 'open' else event.reference_price
                result = self.execute_protective_exit(event, p, self.account, time, execution_index=index,
                    **self._remaining_position_state(p, mark, time))
            self._release_position(p)
            events.append((self.position_snapshot(p), result))
        if events:
            self._refresh_snapshot()
        return events

    def apply_capital_policy(self, account, remaining_open_margin, i):
        used_save_money_for_monthly_loss = False
        monthly_stop_reason = None
        monthly_stop_value = None
        if account.trade_power and remaining_open_margin <= 0 and (self.monthly_profit_close_filter == True):
            if account.profit_percent_per_month >= self.monthly_profit_percent_stop_trade:
                monthly_stop_reason = 'profit'
                monthly_stop_value = account.profit_percent_per_month
                if account.balance >= account.tactical_balance + account.tactical_balance * self.monthly_compound / 100:
                    account.tactical_balance = account.tactical_balance + account.tactical_balance * self.monthly_compound / 100
                else:
                    account.tactical_balance = account.balance
                monthly_surplus = account.balance - account.tactical_balance
                if monthly_surplus > 0:
                    (account.balance, account.balance_without_fee, account.save_money) = self.transfer_savings(
                        account.balance,
                        account.balance_without_fee,
                        account.save_money,
                        monthly_surplus,
                    )
                account.balance = account.tactical_balance
                account.cooldown_until_index = i
                account.trade_power = False
        if account.trade_power and remaining_open_margin <= 0 and (self.monthly_loss_close_filter == True):
            if account.profit_percent_per_month <= -self.monthly_loss_percent_stop_trade:
                monthly_stop_reason = 'loss'
                monthly_stop_value = account.profit_percent_per_month
                needed_to_tactical = account.tactical_balance - account.balance
                if needed_to_tactical > 0 and account.save_money >= needed_to_tactical:
                    (account.balance, account.balance_without_fee, account.save_money) = self.transfer_savings(
                        account.balance,
                        account.balance_without_fee,
                        account.save_money,
                        -needed_to_tactical,
                    )
                    used_save_money_for_monthly_loss = True
            if account.profit_percent_per_month <= -self.monthly_loss_percent_stop_trade:
                account.cooldown_until_index = i
                account.trade_power = False
        if (self.tactical_balance_auto_growth_filter
                and self.monthly_profit_close_filter == False
                and self.monthly_loss_close_filter == False):
            if account.balance >= account.tactical_balance * 1.08:
                account.tactical_balance = account.balance
        if account.trade_power and (not used_save_money_for_monthly_loss):
            save_money_recover_amount_pct = 100 - self.save_money_recover_trigger_pct
            active_capital = account.balance + remaining_open_margin
            recover_trigger_capital = account.tactical_balance * self.save_money_recover_trigger_pct / 100
            recover_amount = account.tactical_balance * save_money_recover_amount_pct / 100
            if active_capital < recover_trigger_capital:
                if account.save_money >= recover_amount:
                    (account.balance, account.balance_without_fee, account.save_money) = self.transfer_savings(
                        account.balance,
                        account.balance_without_fee,
                        account.save_money,
                        -recover_amount,
                    )
        return monthly_stop_reason, monthly_stop_value
