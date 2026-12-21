"""Small, runtime-neutral trading intent and observation contract.

An on_candle generator may yield several decisions, receiving an immutable
execution receipt after each. This preserves rules that depend on the outcome
of an earlier tranche in the same candle without exposing the account ledger.
"""
from dataclasses import dataclass
from typing import Protocol, Literal, Mapping, Any, Generator, NamedTuple
from types import MappingProxyType
import math


@dataclass(frozen=True, slots=True)
class RiskOrder:
    """Stop-distance sizing request; the execution ledger owns all quantities."""
    stop_distance: float | None
    risk_per_trade: float
    max_gross_exposure: float
    quantity_step: float = 0.0
    min_quantity: float = 0.0
    min_notional: float = 0.0
    target_multiple: float = 0.0
    fixed_notional: float | None = None

    def __post_init__(self):
        if not math.isfinite(self.target_multiple) or self.target_multiple < 0:
            raise ValueError('target_multiple must be finite and nonnegative')
        if self.fixed_notional is not None and (not math.isfinite(self.fixed_notional) or self.fixed_notional <= 0):
            raise ValueError('fixed_notional must be finite and positive')


def read_only(value):
    """Detach mutable receipt containers from canonical engine state."""
    if isinstance(value, dict):
        return MappingProxyType({k: read_only(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(read_only(v) for v in value)
    return value


def execution_observation(result):
    """A fill receipt excludes growing ledger histories (available in reports).

    Copying cumulative equity/profit arrays on every fill is quadratic in the
    trade count. Scalar settlement fields and structured sizing stay available.
    """
    if result is None:
        return None
    return MappingProxyType({key: read_only(value) if isinstance(value, dict) else value
                             for key, value in result.items() if not isinstance(value, (list, tuple))})


@dataclass(frozen=True, slots=True)
class StrategyDecision:
    action: Literal['hold', 'open', 'close', 'scale', 'update_stop', 'reset_period']
    side: str = ''
    reason: str = ''
    allocation: float = 1.0
    leverage: float = 1.0
    position_id: str = ''
    cooldown: int = 0
    settle_policy: bool = False
    profit_bucket: str = ''
    report_group: str = ''
    stop_price: float | None = None
    metadata: Mapping[str, Any] | None = None
    risk: RiskOrder | None = None
    reference_price: float | None = None

    def __post_init__(self):
        if self.metadata is not None:
            object.__setattr__(self, 'metadata', read_only(dict(self.metadata)))
        if self.action not in ('hold', 'open', 'close', 'scale', 'update_stop', 'reset_period'):
            raise ValueError(f'unsupported strategy action: {self.action}')
        if self.action in ('open', 'scale') and self.side not in ('long', 'short'):
            raise ValueError('opening side must be long or short')
        if self.action in ('close', 'update_stop') and not self.position_id:
            raise ValueError('position_id is required')


HOLD = StrategyDecision('hold')


@dataclass(frozen=True, slots=True)
class AccountSnapshot:
    balance: float
    balance_without_fee: float
    tactical_balance: float
    save_money: float
    profit_percent_per_month: float
    trade_power: bool
    cooldown_until_index: int
    last_profit: float


@dataclass(frozen=True, slots=True)
class PositionSnapshot:
    trade_id: str
    side: str
    entry_price: float
    entry_index: int
    margin: float
    margin_no_fee: float
    leverage: float
    position_size: float
    reason: str
    open_time_value: str

    def get(self, name, default=None):
        return getattr(self, name, default)

    def to_dict(self):
        from dataclasses import asdict
        return asdict(self)


class StrategyContext(NamedTuple):
    index: int
    timestamp: Any
    account: AccountSnapshot
    positions: tuple[PositionSnapshot, ...]
    features: Mapping[str, Any] | None = None
    equity: float | None = None
    static_equity: float | None = None
    gap: bool = False


@dataclass(frozen=True, slots=True)
class ExecutionReceipt:
    context: StrategyContext
    result: Mapping[str, Any] | None = None
    position: PositionSnapshot | None = None
    monthly_stop_reason: str | None = None
    monthly_stop_value: float | None = None
    event: Mapping[str, Any] | None = None


class Strategy(Protocol):
    def on_start(self, features: Mapping[str, Any]) -> None: ...

    def on_candle(self, context: StrategyContext) -> Generator[StrategyDecision, ExecutionReceipt, None]: ...

    def on_finish(self) -> Mapping[str, Any]: ...


class PhasedStrategy(Strategy, Protocol):
    """Optional opening hook, used only with ExecutionPolicy.phased_execution.

    Store closed-bar orders in on_candle and revalidate using opening-only
    observations in on_open. A false opening_work_pending property permits
    skipping idle opening callbacks, except at a data gap.
    """
    def on_open(self, context: StrategyContext) -> Generator[StrategyDecision, ExecutionReceipt, None] | None: ...
