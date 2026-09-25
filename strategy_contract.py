"""Small, runtime-neutral trading intent and observation contract.

An on_candle generator may yield several decisions, receiving an immutable
execution receipt after each. This preserves rules that depend on the outcome
of an earlier tranche in the same candle without exposing the account ledger.
"""
from dataclasses import dataclass
from typing import Protocol, Literal, Mapping, Any, Generator, NamedTuple
from types import MappingProxyType


def read_only(value):
    """Detach mutable receipt containers from canonical engine state."""
    if isinstance(value, dict):
        return MappingProxyType({k: read_only(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(read_only(v) for v in value)
    return value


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


@dataclass(frozen=True, slots=True)
class ExecutionReceipt:
    context: StrategyContext
    result: Mapping[str, Any] | None = None
    position: PositionSnapshot | None = None
    monthly_stop_reason: str | None = None
    monthly_stop_value: float | None = None


class Strategy(Protocol):
    def on_start(self, features: Mapping[str, Any]) -> None: ...

    def on_candle(self, context: StrategyContext) -> Generator[StrategyDecision, ExecutionReceipt, None]: ...

    def on_finish(self) -> Mapping[str, Any]: ...
