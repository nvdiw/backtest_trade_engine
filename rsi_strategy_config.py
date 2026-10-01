"""RSI runtime defaults, legal domains, validation and profile manifest."""
from __future__ import annotations
from dataclasses import asdict, dataclass, fields
import json
from pathlib import Path
from typing import Any, Mapping
from financial_accounting import positive, rate

@dataclass(frozen=True)
class RSIStrategyConfig:
    balance: float = 1000.0
    period_rsi: int = 14
    long_entry_rsi: float = 30.0
    long_exit_rsi: float = 55.0
    short_entry_rsi: float = 70.0
    short_exit_rsi: float = 45.0
    enable_long: bool = True
    enable_short: bool = True
    trade_amount_percent: float = 0.50
    leverage: float = 2.0
    stop_loss_pct: float = 0.04
    take_profit_pct: float = 0.08
    cooldown_candles: int = 4
    fee_rate: float = 0.0005
    slippage_rate: float = 0.0001
    funding_rate_per_8h: float = 0.00005
    maintenance_margin_rate: float = 0.005
    liquidation_fee_rate: float = 0.002
    optimize: bool = False


CANONICAL_PARAMETER_DOMAINS = {'period_rsi': [7, 9, 14, 21], 'long_entry_rsi': [20.0, 25.0, 30.0, 35.0], 'long_exit_rsi': [50.0, 55.0, 60.0, 65.0], 'short_entry_rsi': [65.0, 70.0, 75.0, 80.0], 'short_exit_rsi': [35.0, 40.0, 45.0, 50.0], 'trade_amount_percent': [0.25, 0.5, 0.75], 'leverage': [1.0, 2.0, 3.0, 4.0], 'stop_loss_pct': [0.02, 0.04, 0.06, 0.08], 'take_profit_pct': [0.04, 0.08, 0.12, 0.16], 'cooldown_candles': [0, 4, 12, 24], 'fee_rate': [0.0005], 'slippage_rate': [0.0001], 'funding_rate_per_8h': [5e-05], 'maintenance_margin_rate': [0.005], 'liquidation_fee_rate': [0.002]}

# Search ranges live only in these JSON sources. Paths are independent of cwd.
OPTIMIZER_PROFILE_SOURCES = {
    'focused': Path(__file__).parent / 'param_grids/rsi_focused.json',
    'full': Path(__file__).parent / 'param_grids/rsi_full.json',
}
from parameter_profiles import ProfileViews
PARAMETER_PROFILES = ProfileViews(OPTIMIZER_PROFILE_SOURCES)

# Compatibility only: each access returns a detached JSON view.
def __getattr__(name):
    aliases = {'FULL_PARAM_GRID': 'full', 'FOCUSED_PARAM_GRID': 'focused', 'param_grid': 'full'}
    if name in aliases:
        return PARAMETER_PROFILES[aliases[name]]
    raise AttributeError(name)

def _coerce_config_values(tune: Mapping[str, Any] | None) -> dict[str, Any]:
    values = dict(tune or {})
    definitions = {field.name: field for field in fields(RSIStrategyConfig)}
    unknown = sorted(set(values) - set(definitions))
    if unknown:
        raise ValueError("unknown RSI strategy setting(s): " + ", ".join(unknown))
    defaults = RSIStrategyConfig()
    for name, value in list(values.items()):
        default = getattr(defaults, name)
        if isinstance(default, bool):
            if isinstance(value, str):
                lowered = value.strip().lower()
                if lowered not in {"true", "false"}:
                    raise ValueError(f"{name} must be true or false")
                value = lowered == "true"
            else:
                value = bool(value)
        elif isinstance(default, int) and not isinstance(default, bool):
            value = int(value)
        elif isinstance(default, float):
            value = float(value)
        values[name] = value
    return values


def build_strategy_config(
    tune: Mapping[str, Any] | None = None,
) -> RSIStrategyConfig:
    config = RSIStrategyConfig(**_coerce_config_values(tune))
    for name in ('balance', 'leverage', 'stop_loss_pct', 'take_profit_pct'):
        positive(getattr(config, name), name)
    if config.balance <= 0:
        raise ValueError("balance must be greater than zero")
    if config.period_rsi < 2:
        raise ValueError("period_rsi must be at least 2")
    if not 0 <= config.long_entry_rsi < config.long_exit_rsi <= 100:
        raise ValueError("RSI long levels must satisfy 0 <= entry < exit <= 100")
    if not 0 <= config.short_exit_rsi < config.short_entry_rsi <= 100:
        raise ValueError("RSI short levels must satisfy 0 <= exit < entry <= 100")
    if not (config.enable_long or config.enable_short):
        raise ValueError("at least one side must be enabled")
    if not 0 < config.trade_amount_percent <= 1:
        raise ValueError("trade_amount_percent must be in (0, 1]")
    if config.leverage < 1:
        raise ValueError("leverage must be at least 1")
    if config.stop_loss_pct <= 0 or config.take_profit_pct <= 0:
        raise ValueError("stop_loss_pct and take_profit_pct must be positive")
    if config.cooldown_candles < 0:
        raise ValueError("cooldown_candles cannot be negative")
    for name in (
        "fee_rate",
        "slippage_rate",
        "funding_rate_per_8h",
        "maintenance_margin_rate",
        "liquidation_fee_rate",
    ):
        rate(getattr(config, name), name)
    if config.maintenance_margin_rate >= 1.0 / config.leverage:
        raise ValueError("maintenance margin must be below initial margin")
    return config


# The function-name-specific alias is also recognized by StrategyAdapter.
build_rsi_strategy_config = build_strategy_config


def load_strategy_tune(path: str | Path) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("RSI parameter JSON must contain an object")
    return asdict(build_strategy_config(payload))


def required_indicator_warmup(config: RSIStrategyConfig | Mapping[str, Any]) -> int:
    if not isinstance(config, RSIStrategyConfig):
        config = build_strategy_config(config)
    return int(config.period_rsi) + 1


def maximum_optimizer_warmup(parameter_grid, base_tune=None) -> int:
    config = build_strategy_config(base_tune)
    periods = parameter_grid.get("period_rsi", ())
    return max([config.period_rsi, *periods]) + 1 if periods else config.period_rsi + 1


def is_valid_candidate(params: Mapping[str, Any]) -> bool:
    try:
        build_strategy_config(params)
    except (TypeError, ValueError):
        return False
    return True


def canonicalize_candidate(
    params: Mapping[str, Any], baseline: Mapping[str, Any]
) -> dict[str, Any]:
    candidate = dict(params)
    if candidate.get("enable_long") is False:
        for key in ("long_entry_rsi", "long_exit_rsi"):
            if key in candidate and key in baseline:
                candidate[key] = baseline[key]
    if candidate.get("enable_short") is False:
        for key in ("short_entry_rsi", "short_exit_rsi"):
            if key in candidate and key in baseline:
                candidate[key] = baseline[key]
    return candidate


from strategy_search_space import side_parameter_parent as optimizer_inherited_parameter


def optimizer_scope_search(grid, tune, trade_side=None, optimize_side=None):
    from strategy_search_space import scope_search, values
    return scope_search(grid, tune, lambda params: values(build_strategy_config(params)),
                        trade_side, optimize_side)
