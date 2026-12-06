"""Linear-contract arithmetic shared by execution and financial reporting.

Fees are deferred liabilities until settlement. Funding is the project's fixed
charge proxy, not historical exchange funding. All prices here are actual fills
unless explicitly described as marks or liquidation triggers.
"""
import math


def positive(value, name):
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f'{name} must be finite and positive')
    return value


def rate(value, name):
    if not math.isfinite(value) or not 0 <= value < 1:
        raise ValueError(f'{name} must be finite and in [0, 1)')
    return value


def gross_pnl(side, quantity, entry_price, exit_price):
    if side not in ('long', 'short'):
        raise ValueError('side must be long or short')
    return quantity * (exit_price - entry_price) * (1 if side == 'long' else -1)


def execution_fee(quantity, price, fee_rate):
    return quantity * price * fee_rate


def linear_close(*, side, entry_price, exit_price, quantity, margin, balance,
                 quantity_no_fee, margin_no_fee, balance_without_fee,
                 entry_fee_rate, exit_fee_rate, funding_fee=0.):
    """Settle a complete linear tranche, with an independent fee-free shadow.

    No solvency clamp: negative cash remains an explicit liability. The caller
    journals this result and removes the tranche exactly once.
    """
    pnl = gross_pnl(side, quantity, entry_price, exit_price)
    pnl_no_fee = gross_pnl(side, quantity_no_fee, entry_price, exit_price)
    entry_fee = execution_fee(quantity, entry_price, entry_fee_rate)
    exit_fee = execution_fee(quantity, exit_price, exit_fee_rate)
    total_fee = entry_fee + exit_fee + funding_fee
    return dict(pnl=pnl, pnl_no_fee=pnl_no_fee, entry_fee=entry_fee, exit_fee=exit_fee,
                funding_fee=funding_fee, total_fee=total_fee, profit=pnl-total_fee,
                balance=balance+margin+pnl-total_fee,
                balance_without_fee=balance_without_fee+margin_no_fee+pnl_no_fee)


def adverse_fill(price, side, entering, slippage):
    positive(price, 'price')
    rate(slippage, 'slippage_rate')
    if side not in ('long', 'short'):
        raise ValueError('side must be long or short')
    increase = (side == 'long') == entering
    return price * (1 + slippage if increase else 1 - slippage)


def funding_charge(notional, elapsed_hours, funding_rate):
    intervals = max(0, math.ceil(max(0., elapsed_hours) / 8. - 1e-12))
    return notional * funding_rate * intervals


def round_quantity(quantity, step):
    if not math.isfinite(step) or step < 0:
        raise ValueError('quantity_step must be finite and nonnegative')
    if not step:
        return quantity
    from decimal import Decimal, ROUND_FLOOR
    unit = Decimal(str(step))
    return float((Decimal(str(quantity)) / unit).to_integral_value(rounding=ROUND_FLOOR) * unit)


def transfer_savings(balance, balance_without_fee, savings, amount):
    """Move signed cash into the shared savings bucket, conserving both ledgers."""
    if not math.isfinite(amount):
        raise ValueError('savings transfer must be finite')
    if (amount > 0 and amount > balance) or (amount < 0 and -amount > savings):
        raise ValueError('savings transfer exceeds available funds')
    return balance - amount, balance_without_fee - amount, savings + amount
