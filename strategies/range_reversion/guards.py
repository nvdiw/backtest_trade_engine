"""Causal entry/exit policy; reuse existing features and shared-engine fills."""
import math

import numpy as np


def prepare_entry_guard(s):
    cfg, f = s.cfg, s.f
    close = np.asarray(s.market['close_prices'])
    prior_atr = np.roll(f['atr'], 1)
    movement = close - np.roll(close, 1)
    scaled = np.divide(movement, prior_atr, out=np.full(len(close), np.nan), where=prior_atr>0)
    confidence = f.get('range_confidence', np.full(len(close), np.nan))
    masks = getattr(s, 'rejection_masks', None)
    for side, direction in (('long', 1), ('short', -1)):
        travel = direction * scaled
        allowed = (np.isfinite(travel) & np.isfinite(f['rejection_drift_atr'])
            & (travel >= 0) & (travel <= cfg.entry_guard_max_confirmation_atr)
            & (direction*f['rejection_drift_atr'] >= -cfg.entry_guard_max_adverse_drift_atr))
        if cfg.entry_guard_min_confidence > 0:
            allowed &= np.isfinite(confidence) & (confidence >= cfg.entry_guard_min_confidence)
        if len(close):
            allowed[0] = False
        if masks is not None:
            masks[side] &= allowed
        f['entry_guard_'+side+'_confirmation_atr'] = travel


def entry_guard_scalar(s, i, side):
    """Independent scalar check and frozen facts for the next-open gap check."""
    cfg = s.cfg
    if i < 1:
        return False, {}
    direction = 1 if side == 'long' else -1
    setup_close = float(s.market['close_prices'][i-1])
    setup_atr = float(s.value('atr', i-1))
    drift = float(s.value('rejection_drift_atr', i))
    confidence = float(s.value('range_confidence', i)) if cfg.entry_guard_min_confidence>0 else 0.
    close = float(s.market['close_prices'][i])
    travel = direction*(close-setup_close)/setup_atr if setup_atr>0 else math.nan
    allowed = (all(math.isfinite(v) for v in (setup_close, setup_atr, travel, drift, confidence))
        and 0 <= travel <= cfg.entry_guard_max_confirmation_atr
        and direction*drift >= -cfg.entry_guard_max_adverse_drift_atr
        and confidence >= cfg.entry_guard_min_confidence)
    return bool(allowed), dict(entry_guard_confirmation_atr=travel,
        entry_guard_adverse_drift_atr=-direction*drift, entry_guard_confidence=confidence,
        entry_guard_setup_close=setup_close, entry_guard_setup_atr=setup_atr,
        entry_guard_confirmation_limit=cfg.entry_guard_max_confirmation_atr)


def fill_guard_accepts(cfg, side, opening, checks):
    """Known next-open fill price, including modeled slippage; no bar extrema."""
    direction = 1 if side == 'long' else -1
    limit = checks['entry_guard_setup_atr'] * cfg.entry_guard_max_confirmation_atr
    travel = direction*(opening-checks['entry_guard_setup_close'])
    # A favorable gap is allowed; structural/economic guards validate it next.
    return math.isfinite(travel) and travel <= limit


def exit_guard(s, i, position):
    cfg = s.cfg
    direction = 1 if position.side == 'long' else -1
    key = (position.entry_index, position.side, position.entry_price)
    if s.guard_position_key != key:
        s.guard_position_key, s.guard_peak, s.guard_armed = key, 0., False
    reward = direction*(s.entry_midpoint-position.entry_price) if s.entry_midpoint is not None else 0.
    gain = direction*(s.market['close_prices'][i]-position.entry_price)
    if not math.isfinite(float(gain)) or reward<=0:
        return None, {}
    s.guard_peak = max(s.guard_peak, float(gain))
    held = i-position.entry_index+1
    # Signal hurdle, never an alternative settlement ledger or guaranteed fill.
    cost = position.entry_price*(2*(cfg.fee_rate+cfg.slippage_rate)+cfg.funding_rate_per_8h*held/32)
    if s.guard_peak >= reward*cfg.exit_guard_activation and s.guard_peak>cost:
        s.guard_armed = True
    floor = max(cost, s.guard_peak*(1-cfg.exit_guard_giveback))
    progress = s.guard_peak/reward
    checks = dict(exit_guard_armed=s.guard_armed, exit_guard_peak_progress=progress,
        exit_guard_closed_gain=float(gain), exit_guard_signal_cost=cost,
        exit_guard_floor_price=position.entry_price+direction*floor)
    if s.record:
        s.guard_progress_line[i] = progress*100
        if s.guard_armed:
            s.guard_floor_line[i] = checks['exit_guard_floor_price']
    # Once armed, a jump below fees or below entry must not disable protection.
    # The actual next open can still gap; protective stops remain engine-owned.
    if s.guard_armed and gain <= floor:
        return 'armed_reversion_giveback_exit', checks
    drift = direction*s.value('rejection_drift_atr', i)
    if (held >= cfg.exit_guard_stall_bars and progress < cfg.exit_guard_min_progress
            and math.isfinite(float(drift)) and drift < -cfg.exit_guard_adverse_drift_atr):
        return 'failed_followthrough_guard_exit', checks
    return None, checks
