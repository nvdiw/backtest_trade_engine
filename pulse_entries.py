"""Causal entry checks using frozen signal data and the executable opening price."""


def entry_execution_reason(pending, opening, settings, fee_rate, slippage_rate):
    """Revalidate at next open, without reading that candle's high/low/close.

    Slippage cannot rescue a broken signal. Distance and cost caps use the
    modeled fill price, matching TradeEngine.open_risk_position.
    """
    direction = 1 if pending['side'] == 'long' else -1
    atr = pending['atr']
    if direction * (opening - pending['boundary']) <= settings['breakout_buffer_atr'] * atr:
        return 'entry_boundary_filter'
    fill = opening * (1 + direction * slippage_rate)
    if settings['max_entry_gap_atr'] and direction * (fill - pending['signal_close']) > settings['max_entry_gap_atr'] * atr:
        return 'entry_gap_filter'
    if settings['max_breakout_distance_atr'] and direction * (fill - pending['boundary']) > settings['max_breakout_distance_atr'] * atr:
        return 'entry_extension_filter'
    cost = fill * 2 * (fee_rate + slippage_rate)
    if atr < settings['min_atr_cost_ratio'] * cost:
        return 'entry_cost_filter'
    ratio = settings['min_reward_cost_ratio']
    if ratio and (not settings['take_profit_r'] or pending['distance'] * settings['take_profit_r'] < ratio * cost):
        return 'entry_reward_cost_filter'
    return None


def retest_status(setup, index, opening, high, low, close):
    if index <= setup['bar']:
        return 'waiting'
    direction = 1 if setup['side'] == 'long' else -1
    if index - setup['bar'] > setup['bars']:
        return 'expired'
    if direction * (close - setup['boundary']) < -setup['failure_atr'] * setup['atr']:
        return 'invalidated'
    touched = (low <= setup['boundary'] + setup['tolerance_atr'] * setup['atr'] if direction == 1
               else high >= setup['boundary'] - setup['tolerance_atr'] * setup['atr'])
    return ('confirmed' if touched and direction * (close - setup['boundary']) > 0
            and direction * (close - opening) > 0 else 'waiting')
