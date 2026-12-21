"""Closed-candle breakouts, retest orders and causal trade protection."""
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np

from chart_contract import ChartPanel, execution_details, rule_decision, scored_decision
from financial_accounting import adverse_fill, funding_charge
from strategies._shared.backtest import prepare_research_backtest
from strategies._shared.directional import SIDES
from strategies.pressure.config import (
    CANONICAL_PARAMETER_DOMAINS, LEGACY_PARAMETER_KEYS, OPTIMIZER_CAPABILITIES, OPTIMIZER_PROFILE_SOURCES,
    build_strategy_config, load_strategy_tune, optimizer_auto_search_space, optimizer_directional_keys,
    optimizer_scope_search,
)
from strategies.pressure.features import VOLUME_REASONS, nearest_confirmed_level, prepare_pressure
from strategies.pressure.scoring import (ENTRY_COMPONENTS, EXIT_COMPONENTS, entry_quality, exit_pressure,
                                         normalized_weights, weighted_decision, weighted_points)
from strategy_contract import RiskOrder, StrategyDecision
from strategy_workspace import output_session


IDENTIFIER = 'strategies.pressure.strategy:run'
OUTPUT_SLUG = 'pressure'
DISPLAY_NAME = 'Pressure Breakout'
TIMEFRAME = '15m'
CANDLE_HOURS = .25
CANDLE_INTERVAL_NS = 900_000_000_000
DATA_FILE = (Path(__file__).resolve().parents[2] / 'outputs' / 'market' /
             'bitcoin_data_audit_2026-11-12' / 'corrected' /
             'BTCUSDT-futures_um-15m-2020-01-to-2026-09.csv')
EXIT_LABELS = {'stop_exit': 'حد ضرر اولیه', 'fixed_target_exit': 'حد سود', 'data_gap_exit': 'وقفهٔ داده',
               'liquidation_exit': 'لیکویید شدن', 'trailing_stop_exit': 'حد ضرر متحرک',
               'early_retest_failure_exit': 'خروج زودهنگام پس از شکست ریتست',
               'profit_lock_exit': 'خروج با قفل سود',
               'peak_stop_exit': 'حفاظت از بخشی از سود کندل بسته‌شده',
               'weighted_exit_score': 'خروج با امتیاز وزنی',
               'adverse_flow_exit': 'خروج زودهنگام با فشار تیکر خلاف معامله',
               'time_limit_exit': 'پایان مهلت نگهداری معامله',
               'failed_breakout_exit': 'خروج پس از برگشت قیمت داخل محدوده'}
COUNTERTREND_REJECTION = 'countertrend_retest_too_weak'
COUNTERTREND_FIELDS = ('countertrend_efficiency', 'countertrend_efficiency_limit', 'countertrend_lookback_bars',
                       'countertrend_retest_min_retention', 'countertrend_retest_retention',
                       'countertrend_retest_bar', 'countertrend_retest_time', 'countertrend_retest_pass',
                       'countertrend_retest_blocked_attempts')


class PressureStrategy:
    def __init__(self, config):
        self.configure_rules(config)

    def configure_rules(self, config):
        """Build static rules without reinitializing the account or trade history."""
        self.config = config
        self.adaptive = config.execution_model == 'adaptive'
        self.sides = {side: config.rules(side) for side in SIDES if getattr(config, f'enable_{side}')}
        self.refinements = {side: config.refinements(side) for side in self.sides}
        entry_components = ENTRY_COMPONENTS if config.volume_filter else ('compression', 'breakout', 'retest')
        self.entry_weights = {side: normalized_weights(r, 'entry', entry_components)
                              for side, r in self.refinements.items() if self.adaptive and r.entry_score_threshold}
        self.exit_weights = {side: normalized_weights(r, 'exit', EXIT_COMPONENTS)
                             for side, r in self.refinements.items() if self.adaptive and r.exit_score_threshold}
        # A saved explicit notional takes precedence over equity-based sizing.
        size_from_equity = config.size_from_equity and config.position_notional is None
        self.entry_allocation = config.trade_amount_percent if size_from_equity else 1.
        fixed_notional = None if size_from_equity else config.order_notional
        # The engine checks affordability and liquidation against the requested size and box stop.
        self.orders = {side: RiskOrder(None, risk_per_trade=1., max_gross_exposure=config.leverage,
                       target_multiple=rules.take_profit_r, fixed_notional=fixed_notional)
                       for side, rules in self.sides.items()}
        # Both modes need compression and a breakout. The filtered mode also needs volume.
        self.entry_threshold = 2 + config.volume_filter

    def on_start(self, features):
        self.f = features['indicators']
        self.market = features['market']
        self.chart = features['chart_state']
        self.record = features['record']
        self.trace = features['trace']
        self.review = self.record or self.trace
        self.pending = self.active = self.waiting = self.pending_exit = None
        self.events, self.reviews = [], []
        self.diagnostics = Counter()
        self.side_underwater = {side: 0. for side in self.sides}
        self.candidate_mask = np.logical_or.reduce([self.f[f'{side}_entry_candidate'] for side in self.sides]) if self.sides else None
        if self.record:
            count = len(self.market['close_prices'])
            self.stop_line = np.full(count, np.nan)
            self.target_line = np.full(count, np.nan)
            self.level_side = np.zeros(count, dtype=np.int8)
            self.signal_long = np.zeros(count)
            self.signal_short = np.zeros(count)
            self.weighted_entry_line = {side: np.full(count, np.nan) for side in self.entry_weights}
            self.weighted_exit_line = {side: np.full(count, np.nan) for side in self.exit_weights}
            self.retest_retention = {side: np.full(count, np.nan) for side, rules in self.refinements.items()
                                     if self.adaptive and rules.min_retest_retention}
            self.countertrend_retention_line = {
                side: np.full(count, np.nan) for side, rules in self.refinements.items()
                if self.adaptive and rules.countertrend_retest_min_retention}
            if self.adaptive and any(r.profit_lock_arm_r for r in self.refinements.values()):
                self.profit_lock_line = np.full(count, np.nan)

    @property
    def opening_work_pending(self):
        return self.pending is not None or self.pending_exit is not None

    def needs_closed_candle(self, index):
        # Account marks, gap handling and pending orders always run in the engine.
        return (self.record or self.active is not None or self.waiting is not None
                or (self.candidate_mask is not None and self.candidate_mask[index]))

    def on_candle(self, context):
        i = context.index
        if self.record:
            self.chart['chart_data'].append([i, context.static_equity, context.equity])
            if self.active:
                self.mark_levels(i, self.active)
        protection_update = None
        if self.adaptive and self.active:
            protection_update = self.manage_trade(context)
        elif self.waiting:
            if 'resistance_wait_deadline_bar' in self.waiting:
                self.review_resistance_wait(context)
            elif self.adaptive:
                self.review_retest(context)
        side = next((name for name in self.sides if self.f[f'{name}_entry_candidate'][i]), None)
        if side is None:
            return protection_update
        rules = self.sides[side]
        buy_share = float(self.f['taker_buy_share'][i])
        volume_pass = bool(self.f[f'{side}_volume_pass'][i])
        volume_reason = VOLUME_REASONS.get(self.f['volume_status'][i])
        if self.config.volume_filter and not volume_reason and not volume_pass:
            volume_reason = ('taker_buy_share_below_long_minimum' if side == 'long'
                             else 'taker_buy_share_above_short_maximum')
        score = int(self.f[f'{side}_entry_score'][i])
        zone_pass = not self.adaptive or bool(self.f[f'{side}_zone_pass'][i])
        breakout_pass = not self.adaptive or bool(self.f[f'{side}_breakout_pass'][i])
        passed_volume = not self.config.volume_filter or volume_pass
        reason = ('volume_filter_disabled' if not self.config.volume_filter
                  else volume_reason or 'taker_buy_share_confirmed')
        signal = dict(bar=i, range_start=i - rules.range_bars, range_end=i - 1,
                      candle_time=str(self.market['open_times'][i]), signal_time=str(context.timestamp), side=side,
                      close=float(self.market['close_prices'][i]), range_high=float(self.f[f'{side}_range_upper'][i]),
                      range_low=float(self.f[f'{side}_range_lower'][i]),
                      prior_normalized_atr=float(self.f[f'{side}_prior_normalized_atr'][i]),
                      compression_threshold=float(self.f[f'{side}_compression_threshold'][i]),
                      compression_streak=int(self.f[f'{side}_compression_streak'][i]),
                      compression_confirm_bars=rules.compression_confirm_bars,
                      taker_buy_share=buy_share if np.isfinite(buy_share) else None, volume_limit=rules.buy_share,
                      score=score, required_score=self.entry_threshold,
                      compression_points=int(zone_pass), breakout_points=int(breakout_pass),
                      volume_points=int(volume_pass) if self.config.volume_filter else None,
                      status='confirmed' if passed_volume else 'rejected_volume', filter_reason=reason,
                      execution_reason='pending' if passed_volume else 'volume_filter_rejected',
                      trade_id=None, fill_time=None, fill_bar=None, fill_price=None)
        if self.adaptive:
            self.describe_setup(signal, i, side, zone_pass, breakout_pass)
        if self.review:
            self.reviews.append(signal)
        self.diagnostics[signal['filter_reason']] += 1
        if signal['status'] == 'confirmed':
            if self.record:
                (self.signal_long if side == 'long' else self.signal_short)[i] = 1
            if not self.adaptive and not (self.pending or self.waiting):
                self.pending = signal
            elif context.positions:
                self.record_outcome(signal, 'position_already_open')
            elif self.waiting or self.pending:
                self.record_outcome(signal, 'setup_already_waiting')
            else:
                self.waiting = signal
        return protection_update

    def describe_setup(self, signal, i, side, zone_pass, breakout_pass):
        cfg = self.sides[side]
        refinement = self.refinements[side]
        for key in ('previous_atr', 'box_width_atr', 'box_efficiency', 'breakout_atr', 'breakout_close_location'):
            value = self.f[f'{side}_{key}'][i]
            signal[key] = float(value) if np.isfinite(value) else None
        level = signal['range_high' if side == 'long' else 'range_low']
        atr_floor = refinement.min_atr_to_cost * 2 * (self.config.fee_rate + self.config.slippage_rate)
        if refinement.min_box_width_atr or refinement.min_atr_to_cost:
            signal.update(min_box_width_atr=refinement.min_box_width_atr, min_normalized_atr=atr_floor)
        signal.update(breakout_level=level, max_box_width_atr=cfg.max_box_width_atr,
                      max_box_efficiency=cfg.max_box_efficiency, min_breakout_atr=cfg.min_breakout_atr,
                      min_breakout_close_location=cfg.min_breakout_close_location,
                      retest_deadline_bar=i + cfg.retest_bars)
        if refinement.refinement_max_atr_percent and (refinement.retest_follow_through_bars or
                                                       refinement.early_failure_window_bars):
            # Use the same strictly prior ATR observation for both refinements.
            maximum = refinement.refinement_max_atr_percent
            signal.update(refinement_max_atr_percent=maximum,
                          refinement_eligible=signal['prior_normalized_atr'] * 100 <= maximum)
        if signal['previous_atr']:
            padding = signal['previous_atr'] * cfg.retest_tolerance_atr
            signal.update(retest_lower=level - padding, retest_upper=level + padding)
            reclaim = refinement.min_retest_reclaim_atr
            if reclaim:
                signal['min_retest_reclaim_atr'] = reclaim
        trend_failed = refinement.trend_ema_bars and not self.f[f'{side}_trend_pass'][i]
        if refinement.trend_ema_bars:
            ema = self.f[f'{side}_trend_ema'][i]
            signal.update(trend_ema_bars=refinement.trend_ema_bars, trend_ema=float(ema) if np.isfinite(ema) else None)
        context_failed = False
        if refinement.entry_context_bars:
            drift = self.f[f'{side}_entry_context_atr'][i]
            context_failed = not self.f[f'{side}_entry_context_pass'][i]
            signal.update(entry_context_atr=float(drift) if np.isfinite(drift) else None,
                          entry_context_bars=refinement.entry_context_bars,
                          entry_context_min_atr=refinement.entry_context_min_atr,
                          entry_context_pass=not context_failed)
        regime_reason = None
        if refinement.regime_bars:
            eff = self.f[f'{side}_regime_efficiency'][i]
            failures = self.f[f'{side}_regime_failure_rate'][i]
            ready = self.f[f'{side}_regime_ready'][i]
            signal.update(regime_bars=refinement.regime_bars,
                          regime_efficiency=float(eff) if np.isfinite(eff) else None,
                          regime_failure_rate=float(failures) if np.isfinite(failures) else None,
                          regime_min_efficiency=refinement.regime_min_efficiency,
                          regime_max_failure_rate=refinement.regime_max_failure_rate)
            if not ready:
                regime_reason = 'regime_warmup'
            elif eff < refinement.regime_min_efficiency:
                regime_reason = 'regime_direction_filter'
            elif failures > refinement.regime_max_failure_rate:
                regime_reason = 'regime_failed_breakouts'
        if zone_pass and breakout_pass:
            if refinement.countertrend_retest_min_retention:
                # Freeze direction before the breakout so the breakout itself cannot erase opposing pressure.
                efficiency = self.f[f'{side}_countertrend_efficiency'][i]
                direction = 1 if side == 'long' else -1
                limit = refinement.countertrend_min_efficiency
                signal.update(countertrend_efficiency=float(efficiency) if np.isfinite(efficiency) else None,
                              countertrend_efficiency_limit=limit,
                              countertrend_lookback_bars=refinement.countertrend_lookback_bars)
                if direction * efficiency <= -limit:
                    signal['countertrend_retest_min_retention'] = refinement.countertrend_retest_min_retention
            return
        reason = ('box_atr_unavailable' if signal['box_width_atr'] is None or not signal['previous_atr'] else
                  'box_too_wide' if signal['box_width_atr'] > cfg.max_box_width_atr else
                  'box_too_narrow' if signal['box_width_atr'] < refinement.min_box_width_atr else
                  'atr_below_cost_floor' if signal['prior_normalized_atr'] < atr_floor else
                  'box_too_directional' if not zone_pass else 'trend_ema_filter' if trend_failed else
                  'entry_context_filter' if context_failed else regime_reason or 'weak_breakout')
        signal.update(status='rejected_setup', filter_reason=reason, execution_reason='setup_filter_rejected')

    def review_retest(self, context):
        signal = self.waiting
        i = context.index
        side = signal['side']
        rules = self.sides[side]
        direction = 1 if side == 'long' else -1
        level = signal['breakout_level']
        close = self.market['close_prices'][i]
        low, high = self.market['low_prices'][i], self.market['high_prices'][i]
        distance = direction * (close - level)
        if 'follow_through_deadline_bar' in signal:
            # A counter-direction retest must show renewed movement on a later
            # closed candle. Until then the engine has no pending entry.
            if distance < -(signal['retest_upper'] - level):
                self.record_outcome(signal, 'retest_follow_through_failed')
            elif direction * (close - signal['follow_through_level']) > 0:
                signal.update(follow_through_bar=i, follow_through_time=str(context.timestamp),
                              follow_through_close=float(close))
                self.pending = signal
            elif i < signal['follow_through_deadline_bar']:
                return
            else:
                self.record_outcome(signal, 'retest_follow_through_expired')
            self.waiting = None
            return
        touched = low <= signal['retest_upper'] and high >= signal['retest_lower']
        refinement = self.refinements[side]
        minimum = refinement.min_retest_reclaim_atr * signal['previous_atr']
        if distance < -(signal['retest_upper'] - level):
            self.record_outcome(signal, 'retest_failed')
        elif touched and distance > 0 and distance >= minimum:
            countertrend_floor = signal.get('countertrend_retest_min_retention', 0.)
            if countertrend_floor or refinement.min_retest_retention or side in self.entry_weights:
                # Normalize the retest by the breakout's own distance beyond the box.
                retention = distance / (direction * (signal['close'] - level))
            if refinement.min_retest_retention:
                signal.update(retest_retention_ratio=float(retention),
                              retest_retention_min=refinement.min_retest_retention,
                              retest_retention_time=str(context.timestamp), retest_retention_bar=i)
                if self.record:
                    self.retest_retention[side][i] = retention
                if retention < refinement.min_retest_retention:
                    if i >= signal['retest_deadline_bar']:
                        self.record_outcome(signal, 'retest_breakout_not_held')
                        self.waiting = None
                    return
            if side in self.entry_weights and not self.review_entry_score(context, signal, retention):
                # A low score may retry only within the original retest window.
                if i >= signal['retest_deadline_bar']:
                    self.record_outcome(signal, 'weighted_entry_score_below_threshold')
                    self.waiting = None
                return
            if countertrend_floor:
                passed = retention >= countertrend_floor
                signal.update(countertrend_retest_retention=float(retention), countertrend_retest_pass=passed,
                              countertrend_retest_bar=i, countertrend_retest_time=str(context.timestamp))
                if self.record:
                    self.countertrend_retention_line[side][i] = retention
                if not passed:
                    signal['countertrend_retest_blocked_attempts'] = signal.get('countertrend_retest_blocked_attempts', 0) + 1
                    self.diagnostics['countertrend_retest_blocked_attempt'] += 1
                    if i >= signal['retest_deadline_bar']:
                        self.record_outcome(signal, COUNTERTREND_REJECTION)
                        self.waiting = None
                    return
            if self.config.volume_filter and refinement.retest_min_taker_share:
                # Confirm participation on the retest itself, separately from breakout volume.
                share = self.f['taker_buy_share'][i]
                aligned = share if side == 'long' else 1 - share
                passed = np.isfinite(aligned) and aligned >= refinement.retest_min_taker_share
                signal.update(retest_taker_share=float(aligned) if np.isfinite(aligned) else None,
                              retest_taker_minimum=refinement.retest_min_taker_share,
                              retest_taker_pass=bool(passed), retest_taker_bar=i)
                if not passed:
                    if i >= signal['retest_deadline_bar']:
                        self.record_outcome(signal, 'retest_taker_unavailable' if not np.isfinite(aligned)
                                            else 'retest_taker_flow_rejected')
                        self.waiting = None
                    return
            atr = signal['previous_atr']
            swing = low if side == 'long' else high
            # Anchor the stop beyond the retest wick with minimum room beyond the broken level.
            stop_distance = max(rules.min_stop_atr * atr,
                                direction * (level - swing) + rules.stop_buffer_atr * atr)
            signal.update(retest_bar=i, retest_time=str(context.timestamp), retest_price=float(close),
                          retest_extreme=float(swing), planned_stop=float(level - direction * stop_distance))
            if (refinement.retest_follow_through_bars and signal.get('refinement_eligible', True)
                    and direction * (close - self.market['open_prices'][i]) <= 0):
                signal.update(follow_through_level=float(close),
                              follow_through_deadline_bar=i + refinement.retest_follow_through_bars)
                return
            self.pending = signal
        elif i < signal['retest_deadline_bar']:
            return
        else:
            if signal.get('countertrend_retest_pass') is False:
                reason = COUNTERTREND_REJECTION
            elif signal.get('retest_taker_pass') is False:
                reason = ('retest_taker_unavailable' if signal['retest_taker_share'] is None
                          else 'retest_taker_flow_rejected')
            elif 'weighted_entry_score' in signal:
                reason = 'weighted_entry_score_below_threshold'
            elif 'retest_retention_ratio' in signal:
                reason = 'retest_breakout_not_held'
            else:
                reason = 'retest_insufficient_reclaim' if touched and minimum > 0 else 'retest_expired'
            self.record_outcome(signal, reason)
        self.waiting = None

    def review_entry_score(self, context, signal, retention):
        side = signal['side']
        refinement = self.refinements[side]
        ratios = self.f.get('relative_volume')
        if ratios is not None and 'relative_volume' in self.entry_weights[side]:
            ratio = ratios[signal['bar']]
            signal['breakout_relative_volume'] = float(ratio) if np.isfinite(ratio) else None
        points = weighted_points(self.entry_weights[side], entry_quality(signal, self.sides[side], refinement, retention))
        value = sum(points.values())
        signal.update(weighted_entry_score=value, weighted_entry_threshold=refinement.entry_score_threshold,
                      weighted_entry_score_bar=context.index, weighted_entry_score_time=str(context.timestamp))
        if self.review:
            signal['weighted_entry_points'] = points
        if self.record:
            self.weighted_entry_line[side][context.index] = value
        return value + 1e-9 >= refinement.entry_score_threshold

    def review_resistance_wait(self, context):
        signal = self.waiting
        i = context.index
        direction = 1 if signal['side'] == 'long' else -1
        close = self.market['close_prices'][i]
        edge = signal.get('breakout_level', signal['range_high' if direction == 1 else 'range_low'])
        tolerance = signal.get('retest_upper', edge) - edge
        if direction * (close - edge) < -tolerance:
            self.record_outcome(signal, 'resistance_wait_invalidated')
        elif direction * (close - signal['resistance_level']) > 0:
            signal.update(resistance_confirmation_bar=i, resistance_confirmation_time=str(context.timestamp),
                          resistance_confirmation_price=float(close))
            self.pending = signal
        elif i < signal['resistance_wait_deadline_bar']:
            return
        else:
            self.record_outcome(signal, 'resistance_wait_expired')
        signal['resistance_resolution_bar'] = i
        self.waiting = None

    def entry_has_room(self, signal, context, opening, entry, risk, direction):
        cfg = self.config
        delayed = 'resistance_confirmation_bar' in signal
        if delayed and direction * (opening - signal['resistance_level']) <= 0:
            self.record_outcome(signal, 'resistance_reopened_at_level')
            return False
        level, time = nearest_confirmed_level(self.market, context.index, entry, direction,
            cfg.resistance_lookback_bars, cfg.resistance_pivot_bars, CANDLE_INTERVAL_NS)
        room = direction * (level - entry) / risk if level is not None else None
        if delayed:
            # The next open must also have room to any further level. A setup
            # gets one wait window and cannot roll forward indefinitely.
            signal.update(resistance_followup_level=level, resistance_followup_room_r=room)
            if room is not None and room < cfg.resistance_min_room_r:
                self.record_outcome(signal, 'resistance_next_level_too_close')
                return False
            return True
        signal.update(resistance_check_bar=context.index, resistance_check_time=str(context.timestamp),
                      resistance_entry_price=float(entry), resistance_level=level, resistance_pivot_time=time,
                      resistance_room_r=room, resistance_min_room_r=cfg.resistance_min_room_r,
                      resistance_action=cfg.resistance_action)
        if room is None or room >= cfg.resistance_min_room_r:
            signal['resistance_outcome'] = 'passed'
            return True
        if cfg.resistance_action == 'wait':
            signal.update(resistance_outcome='waiting',
                          resistance_wait_deadline_bar=context.index + cfg.resistance_wait_bars - 1)
            self.waiting = signal
            self.record_outcome(signal, 'resistance_waiting')
        else:
            signal.update(resistance_outcome='rejected', resistance_resolution_bar=context.index)
            self.record_outcome(signal, 'resistance_room_rejected')
        return False

    def manage_trade(self, context):
        i = context.index
        protection = self.active
        position = context.positions[0]
        rules = self.sides[position.side]
        refinement = self.refinements[position.side]
        direction = 1 if position.side == 'long' else -1
        close = self.market['close_prices'][i]
        edge_distance = direction * (close - protection['breakout_level'])
        invalid = edge_distance < -protection['invalidation_distance']
        self.invalid_closes = self.invalid_closes + 1 if invalid else 0
        held = i - position.entry_index + 1
        if self.invalid_closes >= refinement.exit_invalidation_bars or (refinement.max_hold_bars and held >= refinement.max_hold_bars):
            reason = 'failed_breakout_exit' if self.invalid_closes >= refinement.exit_invalidation_bars else 'time_limit_exit'
            self.pending_exit = dict(reason=reason, exit_signal_bar=i, exit_signal_time=str(context.timestamp))
            return None
        gain = direction * (close - position.entry_price)
        atr = self.f[f'{position.side}_atr'][i]
        risk = protection['initial_risk']
        if (self.config.volume_filter and 0 < held <= refinement.adverse_flow_exit_bars
                and gain <= -refinement.adverse_flow_exit_loss_r * risk
                and direction * (close - self.market['open_prices'][i]) < 0):
            share = self.f['taker_buy_share'][i]
            opposing = 1 - share if position.side == 'long' else share
            if np.isfinite(opposing) and opposing >= refinement.adverse_flow_exit_share:
                self.pending_exit = dict(reason='adverse_flow_exit', exit_signal_bar=i,
                                         exit_signal_time=str(context.timestamp), adverse_share=float(opposing),
                                         adverse_share_min=refinement.adverse_flow_exit_share,
                                         current_close_r=float(gain / risk))
                return None
        if held <= self.early_failure_window_bars or position.side in self.exit_weights:
            self.peak_close_gain = max(self.peak_close_gain, gain)
        if held <= self.early_failure_window_bars:
            self.back_inside_closes = self.back_inside_closes + 1 if edge_distance < 0 else 0
            if self.back_inside_closes >= 2 and self.peak_close_gain < refinement.early_failure_min_progress_r * risk:
                # This position has yet to confirm continuation. Let the next
                # open price the exit instead of reacting to one intrabar wick.
                self.pending_exit = dict(reason='early_retest_failure_exit', exit_signal_bar=i,
                                         exit_signal_time=str(context.timestamp), back_inside_closes=self.back_inside_closes,
                                         peak_close_r=float(self.peak_close_gain / risk),
                                         required_progress_r=refinement.early_failure_min_progress_r)
                return None
        if position.side in self.exit_weights and self.review_exit_score(context, position.side, held,
                edge_distance, gain / risk, self.peak_close_gain / risk):
            return None
        next_stop, stop_reason = protection['stop'], 'trailing_stop_exit'
        if refinement.profit_lock_arm_r and 'profit_lock_price' not in protection:
            extreme = self.market['high_prices' if direction == 1 else 'low_prices'][i]
            progress = direction * (extreme - position.entry_price) / risk
            if progress >= refinement.profit_lock_arm_r:
                floor = self.net_protection_quote(position, direction, held, refinement.profit_lock_keep_r * risk)
                # Only protect gains that the observed price path could have reached after costs.
                if 0 < floor < np.inf and direction * (extreme - floor) >= 0:
                    protection.update(profit_lock_price=float(floor), profit_lock_arm_time=str(context.timestamp),
                                      profit_lock_progress_r=float(progress))
            if 'profit_lock_price' in protection:
                floor = protection['profit_lock_price']
                if direction * (floor - next_stop) > 0:
                    # A stop raised after the close cannot fill on the candle that armed it.
                    if direction * (close - floor) <= 0:
                        self.pending_exit = dict(reason='profit_lock_exit', exit_signal_bar=i,
                                                 exit_signal_time=str(context.timestamp))
                        return None
                    next_stop, stop_reason = floor, 'profit_lock_exit'
        if gain >= rules.trail_activation_r * risk and np.isfinite(atr) and atr > 0:
            floor = (self.net_protection_quote(position, direction, held)
                     if refinement.net_breakeven_trail else position.entry_price)
            if not refinement.net_breakeven_trail or direction * (close - floor) > 0:
                trail = position.entry_price + direction * max(direction * (floor - position.entry_price),
                                                                 gain - rules.trail_atr * atr)
                if direction * (trail - next_stop) > 0:
                    next_stop, stop_reason = trail, 'trailing_stop_exit'
        # Ratchet only after a close. Interpolate from the cost-adjusted break-even
        # quote, so the protected share applies to net gains at a normal stop fill.
        if refinement.peak_stop_arm_r and gain >= refinement.peak_stop_arm_r * risk:
            breakeven = self.net_protection_quote(position, direction, held)
            if direction * (close - breakeven) > 0:
                floor = breakeven + refinement.peak_stop_fraction * (close - breakeven)
                if direction * (floor - next_stop) > 0:
                    next_stop, stop_reason = floor, 'peak_stop_exit'
                    protection.update(peak_stop_close_r=float(gain / risk),
                                      peak_stop_fraction=refinement.peak_stop_fraction,
                                      peak_stop_time=str(context.timestamp))
        if direction * (next_stop - protection['stop']) <= 0:
            return None
        protection['stop'] = float(next_stop)
        return StrategyDecision('update_stop', position_id=position.trade_id,
                                stop_price=protection['stop'], reason=stop_reason)

    def review_exit_score(self, context, side, held, edge_distance, gain_r, peak_r):
        weights = self.exit_weights[side]
        refinement = self.refinements[side]
        quality = exit_pressure(edge_distance, self.active['invalidation_distance'], gain_r, peak_r)
        points = weighted_points(weights, quality)
        value = sum(points.values())
        if self.record:
            self.weighted_exit_line[side][context.index] = value
        if held < refinement.exit_score_min_bars or value + 1e-9 < refinement.exit_score_threshold:
            return False
        self.pending_exit = dict(reason='weighted_exit_score', exit_signal_bar=context.index,
                                 exit_signal_time=str(context.timestamp), weighted_exit_score=value,
                                 weighted_exit_threshold=refinement.exit_score_threshold, peak_close_r=float(peak_r),
                                 current_close_r=float(gain_r))
        if self.review:
            self.pending_exit['weighted_exit_decision'] = weighted_decision(
                'weighted_exit_score', EXIT_LABELS['weighted_exit_score'], points, weights,
                refinement.exit_score_threshold, EXIT_COMPONENTS)
        return True

    def net_protection_quote(self, position, direction, held, desired_gain=0.):
        # Model the fees and adverse stop fill through the first actionable bar.
        elapsed = (held + 1) * CANDLE_HOURS
        funding = funding_charge(position.entry_price, elapsed, self.config.funding_rate_per_8h)
        fee = self.config.fee_rate
        exit_fill = (position.entry_price * (direction + fee) + (funding + desired_gain)) / (direction - fee)
        return exit_fill / (1. - direction * self.config.slippage_rate)

    def on_open(self, context):
        if context.gap and self.waiting:
            signal = self.waiting
            reason = 'retest_data_gap'
            if 'resistance_wait_deadline_bar' in signal:
                signal['resistance_resolution_bar'] = context.index
                reason = 'resistance_wait_data_gap'
            self.record_outcome(signal, reason)
            self.waiting = None
        exit_signal, self.pending_exit = self.pending_exit, None
        if exit_signal and context.positions:
            reason = exit_signal['reason']
            receipt = yield StrategyDecision('close', position_id=context.positions[0].trade_id, reason=reason)
            self.finish_trade(context, receipt, dict(execution_phase='open', **exit_signal))
        # Consume the closed-bar signal once, even when the immediately following open is unusable.
        signal, self.pending = self.pending, None
        if signal is None:
            return
        if 'resistance_confirmation_bar' in signal:
            signal['resistance_resolution_bar'] = context.index
        if context.gap or context.positions or not context.account.trade_power:
            reason = ('missing_next_candle' if context.gap else
                      'position_already_open' if context.positions else 'trading_disabled')
            self.record_outcome(signal, reason)
            return
        side = signal['side']
        stop = signal['range_low'] if side == 'long' else signal['range_high']
        order = self.orders[side]
        direction = 1 if side == 'long' else -1
        if self.adaptive or self.config.resistance_filter_enabled:
            opening = self.market['open_prices'][context.index]
            entry = adverse_fill(opening, side, True, self.config.slippage_rate)
        if self.adaptive:
            rules = self.sides[side]
            refinement = self.refinements[side]
            stop = signal['planned_stop']
            risk = direction * (entry - stop)
            if direction * (opening - signal['breakout_level']) <= 0:
                self.record_outcome(signal, 'retest_open_back_inside')
                return
            if risk > rules.max_entry_risk_atr * signal['previous_atr']:
                self.record_outcome(signal, 'entry_risk_too_wide')
                return
            extension = direction * (entry - signal['breakout_level']) / signal['previous_atr']
            if refinement.max_open_extension_atr and extension > refinement.max_open_extension_atr:
                self.record_outcome(signal, 'entry_overextended')
                return
            # Approximate a same-price round trip, including one funding interval and exit slippage.
            estimated_cost = entry * (2 * self.config.fee_rate + self.config.slippage_rate +
                                      self.config.funding_rate_per_8h)
            if risk < refinement.min_risk_to_cost * estimated_cost:
                self.record_outcome(signal, 'entry_cost_too_high')
                return
            # Project the box once from its broken edge, then bound reward in R using the fill estimate.
            projected = signal['breakout_level'] + direction * (signal['range_high'] - signal['range_low'])
            target_r = np.clip(direction * (projected - entry) / risk,
                               order.target_multiple * rules.target_floor_fraction, order.target_multiple)
            order = replace(order, target_multiple=float(target_r))
            signal.update(measured_target=float(projected), target_r=order.target_multiple)
        if self.config.resistance_filter_enabled:
            risk = direction * (entry - stop)
            if risk > 0 and not self.entry_has_room(signal, context, opening, entry, risk, direction):
                return
        allocation = self.entry_allocation
        trigger = self.config.side_drawdown_trigger_pct
        if trigger and self.side_underwater[side] * 100 >= trigger:
            factor = self.config.side_drawdown_size_factor
            if order.fixed_notional is None:
                allocation *= factor
            else:
                order = replace(order, fixed_notional=order.fixed_notional * factor)
            signal.update(side_drawdown_pct=100 * self.side_underwater[side], side_size_factor=factor)
        receipt = yield StrategyDecision('open', side=side, reason='pressure_breakout',
                                          allocation=allocation, leverage=self.config.leverage,
                                          stop_price=stop, risk=order)
        position = receipt.position
        if position is None:
            self.record_outcome(signal, receipt.result['rejection'])
            return
        # The protection distance starts at the executed entry, including slippage.
        target = position.entry_price + direction * abs(position.entry_price - stop) * order.target_multiple
        self.active = dict(stop=stop, target=target, side=side)
        if 'side_size_factor' in signal:
            self.diagnostics[f'{side}_reduced_size'] += 1
            self.active.update(side_size_factor=signal['side_size_factor'],
                               side_drawdown_pct=signal['side_drawdown_pct'])
        if self.adaptive:
            self.invalid_closes = 0
            self.peak_close_gain = 0.
            self.back_inside_closes = 0
            self.early_failure_window_bars = (refinement.early_failure_window_bars
                                              if signal.get('refinement_eligible', True) else 0)
            self.active.update(initial_risk=abs(position.entry_price - stop), initial_stop=stop,
                               breakout_level=signal['breakout_level'],
                               invalidation_distance=signal['previous_atr'] * rules.exit_invalidation_atr)
            signal.update(initial_target=target, initial_risk=self.active['initial_risk'])
        self.record_outcome(signal, 'filled')
        signal.update(trade_id=position.trade_id, fill_time=position.open_time_value,
                      fill_bar=context.index, fill_price=position.entry_price)
        if self.review:
            decision = self.entry_decision(signal)
            self.events.append(dict(kind='open', bar=context.index, price=position.entry_price,
                trade_id=position.trade_id, execution_time=position.open_time_value, reason='pressure_breakout',
                signal_bar=signal['bar'], signal_time=signal['signal_time'], **self.active,
                **({key: signal[key] for key in ('retest_bar', 'retest_time', 'target_r', 'measured_target')}
                   if self.adaptive else {}),
                **{key: signal[key] for key in ('follow_through_bar', 'follow_through_time', 'follow_through_close',
                                               'resistance_check_time', 'resistance_confirmation_time',
                                               'resistance_level', 'resistance_room_r', 'resistance_min_room_r',
                                               'weighted_entry_score_bar', 'weighted_entry_score_time',
                                               'breakout_relative_volume', 'entry_context_atr',
                                               'entry_context_min_atr', 'retest_taker_share',
                                               'regime_bars', 'regime_efficiency', 'regime_failure_rate',
                                               'retest_taker_minimum', *COUNTERTREND_FIELDS) if key in signal},
                position=position.to_dict(), result=execution_details(receipt.result), decision=decision))

    def entry_decision(self, signal):
        context = None
        if signal.get('countertrend_retest_pass'):
            context = dict(code='countertrend_retest_retention',
                           label=(f"ریتست خلاف جهت حرکت قبلی در ۱۵ دقیقه · ماندگاری "
                                  f"{signal['countertrend_retest_retention']:.0%} از حداقل "
                                  f"{signal['countertrend_retest_min_retention']:.0%}"))
        if 'weighted_entry_points' in signal:
            decision = weighted_decision('pressure_breakout', 'ورود با امتیاز وزنی', signal['weighted_entry_points'],
                                         self.entry_weights[signal['side']], signal['weighted_entry_threshold'], ENTRY_COMPONENTS)
            if context:
                decision['components'].append(context)
            return decision
        parts = [('compression', 'کیفیت محدودهٔ فشردگی' if self.adaptive else 'فشردگی نوسان', signal['compression_points']),
                 ('breakout', 'قدرت شکست' if self.adaptive else 'بسته‌شدن بیرون محدوده', signal['breakout_points'])]
        if self.config.volume_filter:
            parts.append(('volume', 'تأیید سهم خرید تیکر', signal['volume_points']))
        retest_point = int('retest_retention_min' in signal)
        if retest_point:
            label = (f"ماندگاری شکست در ریتست {signal['retest_retention_ratio']:.0%} "
                     f"از حداقل {signal['retest_retention_min']:.0%}")
            parts.append(('retest_retention', label, retest_point))
        decision = scored_decision('pressure_breakout', 'شکست محدودهٔ فشردگی',
                                   signal['score'] + retest_point, signal['required_score'] + retest_point, parts)
        if context:
            decision['components'].append(context)
        return decision

    def mark_levels(self, i, protection):
        self.stop_line[i], self.target_line[i] = protection['stop'], protection['target']
        self.level_side[i] = 1 if protection['side'] == 'long' else -1
        if 'profit_lock_price' in protection:
            self.profit_lock_line[i] = protection['profit_lock_price']

    def record_outcome(self, signal, reason):
        signal['execution_reason'] = reason
        if reason == 'weighted_entry_score_below_threshold':
            signal['status'] = 'rejected_score'
        if reason == COUNTERTREND_REJECTION:
            signal['status'] = 'rejected_countertrend'
        self.diagnostics[reason] += 1
        if 'resistance_wait_deadline_bar' in signal and reason != 'resistance_waiting':
            if reason == 'filled':
                signal['resistance_outcome'] = 'delayed_fill'
                self.diagnostics['resistance_delayed_fill'] += 1
            else:
                signal['resistance_outcome'] = 'rejected'
                self.diagnostics['resistance_wait_no_fill'] += 1

    def on_protective_exit(self, context, receipt):
        self.finish_trade(context, receipt, dict(receipt.event))

    def finish_trade(self, context, receipt, checks):
        protection, self.active = self.active, None
        if self.config.side_drawdown_trigger_pct:
            # Track a separate high-water mark per direction at the base allocation.
            # Normalize by actual margin so smaller recovery trades still count fully.
            side = receipt.position.side
            allocation = (self.config.position_notional / (self.config.balance * self.config.leverage)
                          if self.config.position_notional is not None else self.config.trade_amount_percent)
            change = allocation * receipt.result['profit'] / receipt.position.margin
            ratio = (1 - self.side_underwater[side]) * (1 + change)
            self.side_underwater[side] = min(1., max(0., 1 - ratio))
        reason = checks['reason']
        self.diagnostics[reason] += 1
        i = context.index
        if self.record:
            self.mark_levels(i, protection)
        if 'profit_lock_price' in protection:
            checks.update({key: protection[key] for key in ('profit_lock_price', 'profit_lock_arm_time',
                                                           'profit_lock_progress_r')})
        if self.review:
            result = receipt.result
            position = receipt.position
            label = EXIT_LABELS.get(reason, reason)
            low, high = sorted((protection['stop'], protection['target']))
            # Opening fills have a known ordering. Only an intrabar tie needs the stop-first rule.
            collision = (checks.get('execution_phase') == 'intrabar' and
                         self.market['low_prices'][i] <= low <= high <= self.market['high_prices'][i])
            checks['stop_and_target_touched_intrabar'] = bool(collision)
            decision = checks.pop('weighted_exit_decision', None)
            if decision is None:
                decision = (rule_decision(reason, label, (('trigger', label),)) if position.side in self.exit_weights
                            else scored_decision(reason, label, 2, 2, (
                                ('position', 'پوزیشن باز', 1), ('trigger', 'شرط خروج برقرار است', 1))))
            tooltip = f'Exit: {reason} | phase: {checks.get("execution_phase", "unknown")}'
            if collision:
                tooltip += '\nBoth protections touched intrabar. The engine gives the stop priority.'
            self.events.append(dict(kind='close', bar=i, price=result['close_price'],
                trade_id=position.trade_id, execution_time=result.get('close_time_value', str(context.timestamp)),
                reason=reason, **protection, position=position.to_dict(), checks=checks,
                result=execution_details(result), decision=decision, tooltip=tooltip))

    def on_finish(self):
        if self.pending:
            self.record_outcome(self.pending, 'no_next_candle')
        if self.waiting:
            signal = self.waiting
            reason = 'retest_end_of_data'
            if 'resistance_wait_deadline_bar' in signal:
                signal['resistance_resolution_bar'] = len(self.market['close_prices']) - 1
                reason = 'resistance_wait_end_of_data'
            self.record_outcome(signal, reason)
        metrics = {'diagnostics': dict(self.diagnostics)}
        if self.trace:
            metrics.update(events=self.events, signal_reviews=self.reviews)
        return metrics

    def customize_chart_spec(self, spec):
        count = len(self.market['close_prices'])
        required = {side: rules.compression_confirm_bars for side, rules in self.sides.items()}
        if len(set(required.values())) <= 1:
            streak_limits = {'required_compression_bars': next(iter(required.values()), self.config.compression_confirm_bars)}
        else:
            streak_limits = {f'{side}_required_compression_bars': value for side, value in required.items()}
        guide = {f'reference_{level}': np.full(count, level) for level in (40, 50, 60)}
        thresholds = {f'{side}_buy_threshold': rules.buy_share * 100 for side, rules in self.sides.items()}
        guide.update({name: np.full(count, level) for name, level in thresholds.items() if level not in (40, 50, 60)})
        panels = tuple(panel for panel in spec.panels if panel.title != 'ATR') + (
            ChartPanel('Entry score', {**{f'{side}_entry_score': self.f[f'{side}_entry_score'] for side in self.sides},
                       'required_score': np.full(count, self.entry_threshold)}, (0, 3)),
            ChartPanel('Taker buy share (%)', {'taker_buy_share_pct': self.f['taker_buy_share'] * 100, **guide}, (0, 100)),
            ChartPanel('Compression (%)', {f'{side}_{name}_pct': self.f[f'{side}_{name}'] * 100
                       for side in self.sides for name in ('prior_normalized_atr', 'compression_threshold')}),
            ChartPanel('Compression streak', {
                **{f'{side}_compression_streak': self.f[f'{side}_compression_streak'] for side in self.sides},
                **{name: np.full(count, value) for name, value in streak_limits.items()},
            }, series_styles=dict.fromkeys(streak_limits, 'dashed'),
                       description='تعداد کندل‌های بسته‌شدهٔ متوالی زیر آستانه یا برابر با آن، پیش از کندل فعلی.'))
        if self.adaptive:
            panels += (ChartPanel('Box quality vs limits', {
                **{f'{side}_{name}_ratio': self.f[f'{side}_{name}'] / limit
                   for side, rules in self.sides.items() for name, limit in (
                       ('box_width_atr', rules.max_box_width_atr),
                       ('box_efficiency', rules.max_box_efficiency))},
                'box_quality_limit': np.ones(count),
            }, series_styles={'box_quality_limit': 'dashed'},
                description='عرض محدوده و جهت‌داری حرکت نسبت به سقف مجاز. هر دو باید حداکثر ۱ باشند.'),)
        for phase, lines, description in (
                ('entry', self.weighted_entry_line, 'امتیاز کیفیت ورود روی کلوز ریتست. خط‌چین حداقل لازم برای ورود است.'),
                ('exit', self.weighted_exit_line, 'امتیاز فشار خروج در پایان کندل. خط‌چین آستانهٔ خروج پس از حداقل زمان نگهداری است.')):
            if lines:
                values = {f'{side}_weighted_{phase}_score': line for side, line in lines.items()}
                floors = {f'{side}_weighted_{phase}_threshold': np.full(count, getattr(self.refinements[side],
                           f'{phase}_score_threshold')) for side in lines}
                styles = dict.fromkeys(floors, 'dashed')
                if phase == 'entry':
                    styles.update(dict.fromkeys(values, 'points'))
                panels += (ChartPanel(f'Weighted {phase} score', {**values, **floors}, (0, 100),
                                      series_styles=styles, description=description),)
        overlays = {f'{side}_{key}': np.where(self.level_side == sign, values, np.nan)
                    for side, sign in (('long', 1), ('short', -1)) if side in self.sides
                    for key, values in (('active_stop', self.stop_line), ('profit_target', self.target_line))}
        if self.adaptive:
            overlays.update({f'{side}_trend_ema': self.f[f'{side}_trend_ema']
                             for side, refinement in self.refinements.items() if refinement.trend_ema_bars})
            if hasattr(self, 'profit_lock_line'):
                overlays['profit_lock_floor'] = self.profit_lock_line
            if self.retest_retention:
                floors = {f'{side}_min_retained_breakout': np.full(count, self.refinements[side].min_retest_retention)
                          for side in self.retest_retention}
                points = {f'{side}_retained_breakout': values for side, values in self.retest_retention.items()}
                panels += (ChartPanel('Retest retention', {**points, **floors},
                    series_styles={**dict.fromkeys(points, 'points'), **dict.fromkeys(floors, 'dashed')},
                    description='فاصلهٔ کلوز ریتست تا لبهٔ محدوده، تقسیم بر فاصلهٔ کلوز شکست تا همان لبه.'),)
            if self.countertrend_retention_line:
                points = {f'{side}_retained_breakout_pct': values * 100
                          for side, values in self.countertrend_retention_line.items()}
                floors = {f'{side}_minimum_retention_pct': np.full(count, self.refinements[side].countertrend_retest_min_retention * 100)
                          for side in self.countertrend_retention_line}
                panels += (ChartPanel('Countertrend retest (%)', {**points, **floors},
                    series_styles={**dict.fromkeys(points, 'points'), **dict.fromkeys(floors, 'dashed')},
                    description='نقطه میزان حفظ شکست هنگام ریتست خلاف حرکت قبلی در ۱۵ دقیقه است. خط‌چین حداقل لازم برای ورود است.'),)
        entry_notes = ('A compact, sideways box and a strong break can qualify for a retest. Entry uses the open '
                       'after a successful closed-candle retest. Stop updates and failed-breakout exits take effect '
                       'from the next candle.' if self.adaptive else 'Entry uses the next open with slippage.')
        if self.adaptive and any(r.retest_follow_through_bars for r in self.refinements.values()):
            entry_notes += ' A counter-direction retest needs a later close past the retest close before entry.'
        if self.adaptive and any(r.early_failure_window_bars for r in self.refinements.values()):
            entry_notes += ' An early failed retest can exit at the next open after two closes back inside the box without sufficient progress.'
        if self.adaptive and any(r.refinement_max_atr_percent for r in self.refinements.values()):
            entry_notes += ' An ATR cap can limit these retest rules to quieter setups using the prior normalized ATR.'
        if self.config.resistance_filter_enabled:
            entry_notes += (' The room filter uses only confirmed pivots available before an entry open. '
                            'In wait mode a close must clear the level before a later open can fill.')
        if self.adaptive and any(r.min_retest_retention for r in self.refinements.values()):
            entry_notes += ' Retests must retain the configured fraction of the original breakout distance.'
        if self.countertrend_retention_line:
            entry_notes += ' Countertrend retests need stronger retention when the 15-minute closes before the breakout show opposing pressure.'
        if self.adaptive and any(r.profit_lock_arm_r for r in self.refinements.values()):
            entry_notes += ' Profit lock arms on completed candles only and first takes effect on the next bar.'
        if self.entry_weights:
            entry_notes += ' Weighted entry is checked on the retest close after the original setup conditions pass.'
        if self.exit_weights:
            entry_notes += ' Weighted exit can close at the next open after its score and minimum holding time are met.'
        notes = ('Compression requires the configured number of consecutive prior closed candles, each with normalized '
                 'Wilder ATR at or below its own strictly earlier percentile. '
                 'Each required condition of the initial setup is worth one point. '
                 f'{entry_notes} Stop and target are active on the entry candle. '
                 'The engine checks opening fills first and gives the stop priority when both levels touch intrabar. '
                 'Intrabar fills carry the engine’s candle-close timestamp. All times are UTC.')
        return replace(spec, overlays=overlays, panels=panels, notes=notes, decision_report=True,
                       signal_reviews=tuple(self.reviews))


create_strategy = PressureStrategy


def required_indicator_warmup(config):
    price_warmup = max(max(rules.range_bars, rules.atr_period + rules.compression_window + rules.compression_confirm_bars,
                   config.refinements(side).trend_ema_bars)
               for side in SIDES for rules in (config.rules(side),))
    if config.resistance_filter_enabled:
        price_warmup = max(price_warmup, config.resistance_lookback_bars + config.resistance_pivot_bars)
    if config.execution_model == 'adaptive' and config.volume_filter and any(
            getattr(config, f'enable_{side}') and config.refinements(side).entry_score_threshold for side in SIDES):
        price_warmup = max(price_warmup, config.entry_relative_volume_bars)
    if config.execution_model == 'adaptive':
        for side in SIDES:
            refinement = config.refinements(side)
            if getattr(config, f'enable_{side}') and refinement.regime_bars:
                price_warmup = max(price_warmup, refinement.regime_bars + config.rules(side).range_bars + 5)
            if getattr(config, f'enable_{side}') and refinement.countertrend_retest_min_retention:
                price_warmup = max(price_warmup, refinement.countertrend_lookback_bars + 1)
            if getattr(config, f'enable_{side}') and refinement.entry_context_bars:
                price_warmup = max(price_warmup, refinement.entry_context_bars + 1)
    return price_warmup


def is_valid_candidate(params):
    try:
        build_strategy_config(params)
        return True
    except (TypeError, ValueError):
        return False


def prepare_backtest(config, start=0, end='latest', **options):
    return prepare_research_backtest(__name__, config, start, end, feature_builder=prepare_pressure,
                                     review_volume=True, **options)


@output_session
def run(tune=None, start=0, end='latest', *, output_dir=None, html_only=False, **options):
    config = build_strategy_config(tune)
    optimize = options.pop('optimize', None)
    if optimize is not None:
        config = replace(config, optimize=bool(optimize))
    if html_only:
        from strategies.pressure.comparison import publish_single_html
        if config.optimize:
            raise ValueError('HTML output requires backtest mode')
        options.update(write_chart=True, write_excel=False, write_trades=False,
                       chart_publisher=publish_single_html)
        job = prepare_backtest(config, start, end, output_dir=output_dir, **options)
        return job.run(create_strategy(config), publish_report=False)
    if config.optimize or not (
            options.get('write_chart', True) or options.get('show_chart') or options.get('chart_file')):
        job = prepare_backtest(config, start, end, output_dir=output_dir, **options)
        return job.run(create_strategy(config))
    from strategies.pressure.comparison import compare_modes
    return compare_modes(config, start, end, output_dir, options)
