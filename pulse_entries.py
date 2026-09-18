"""Breakout retests refer to a frozen, already observed channel boundary."""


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
