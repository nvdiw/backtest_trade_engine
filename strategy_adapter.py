"""Strategy plug-in contract used by :mod:`optimize`.

The optimizer deliberately knows as little as possible about a strategy.  A
strategy only needs a callable accepting ``tune``, ``start`` and ``end`` and
returning a mapping containing at least ``score`` and ``closed_trades``.

Optional attributes may live beside the strategy callable::

    CANONICAL_PARAMETER_DOMAINS = {"period": [7, 14, 21]}
    OPTIMIZER_PROFILE_SOURCES = {"focused": Path(__file__).parent / "param_grids/demo_focused.json"}
    def build_strategy_config(tune=None): ...
    def required_indicator_warmup(config): ...
    def is_valid_candidate(params): ...
    def canonicalize_candidate(params, baseline): ...

CLI specifications use ``module:function``. Built-in names include ``ma``,
``pulse``, ``example`` and the three 15m research plugins; ordinary plugins
need no registry entry.
"""

from __future__ import annotations

import importlib
import inspect
import json
import math
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Mapping

from market_data import MarketDataSource


StrategyCallable = Callable[..., Mapping[str, Any]]


def _callable_accepts(function: Callable[..., Any], name: str) -> bool:
    # Optimizer tests and user integrations may wrap a strategy in a callable
    # proxy. When it exposes a concrete side-effect callable, inspect that real
    # target instead of the proxy's broad ``**kwargs`` signature.
    side_effect = getattr(function, "side_effect", None)
    if callable(side_effect):
        function = side_effect
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return True
    return name in signature.parameters or any(
        parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )


def _plain_config_values(config: Any) -> dict[str, Any]:
    if config is None:
        return {}
    if isinstance(config, Mapping):
        return dict(config)
    fields = getattr(config, "__dataclass_fields__", None)
    if fields:
        return {name: getattr(config, name) for name in fields}
    values = vars(config) if hasattr(config, "__dict__") else {}
    return {name: value for name, value in values.items() if not name.startswith("_")}


@dataclass(frozen=True)
class StrategyAdapter:
    """Resolved strategy and its optional optimizer hooks."""

    name: str
    module_name: str
    function_name: str
    function: StrategyCallable
    module: ModuleType
    config_builder: Callable[..., Any] | None = None
    tune_loader: Callable[[str | Path], Mapping[str, Any]] | None = None
    warmup_calculator: Callable[[Any], int] | None = None
    candidate_validator: Callable[[Mapping[str, Any]], bool] | None = None
    candidate_canonicalizer: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]] | None = None

    @property
    def identifier(self) -> str:
        return f"{self.module_name}:{self.function_name}"

    def research_sample_policy(self):
        """Optional strategy-owned activity expectations, independent of timeframe."""
        hook = getattr(self.module, 'research_sample_policy', None)
        value = hook() if callable(hook) else getattr(self.module, 'RESEARCH_SAMPLE_POLICY', {})
        if not isinstance(value, Mapping):
            raise ValueError('Research sample policy must be a mapping')
        return dict(value)

    def optimizer_capability(self, name, default=None):
        return getattr(self.module, 'OPTIMIZER_CAPABILITIES', {}).get(name, default)

    def candidate_defaults(self, grid, tune=None):
        hook = getattr(self.module, 'optimizer_candidate_defaults', None)
        return dict(hook(grid, tune) if callable(hook) else self.default_values(tune))

    def materialize_search_space(self, grid, tune):
        hook = getattr(self.module, 'optimizer_materialize_search_space', None)
        return hook(grid, tune) if callable(hook) else (grid, self.default_values(tune))

    def directional_keys(self, grid, base=None):
        hook = getattr(self.module, 'optimizer_directional_keys', None)
        if not callable(hook):
            raise ValueError(f'{self.identifier} does not declare directional search support')
        return hook(grid, base)

    def auto_search_space(self, grid, tune):
        hook = getattr(self.module, 'optimizer_auto_search_space', None)
        return hook(grid, tune) if callable(hook) else (grid, tune, False)

    def inherited_parameter(self, key):
        hook = getattr(self.module, 'optimizer_inherited_parameter', None)
        return hook(key) if callable(hook) else None

    def scope_search(self, grid, tune, trade_side=None, optimize_side=None):
        if not trade_side and not optimize_side:
            return grid, tune
        hook = getattr(self.module, 'optimizer_scope_search', None)
        if not callable(hook):
            raise ValueError(f'{self.identifier} does not declare side-scoped search support')
        return hook(grid, tune, trade_side, optimize_side)

    @property
    def parameter_domains(self):
        """Legality is independent of the registered search profile."""
        domains = getattr(self.module, 'CANONICAL_PARAMETER_DOMAINS', None)
        if domains is not None:
            return normalize_grid(domains)
        return normalize_grid(getattr(self.module, 'param_grid', {}))

    def build_config(self, params=None):
        builder = getattr(self.module, 'build_runtime_config', None) or self.config_builder
        return builder(params) if builder else dict(params or {})

    def create(self, config):
        factory = getattr(self.module, 'create_strategy', None)
        if not callable(factory):
            raise TypeError(f'{self.identifier} uses the legacy callable contract')
        return factory(config)

    @property
    def data_file(self) -> Path | None:
        from runtime_settings import market_selection
        value, _ = market_selection(getattr(self.module, "DATA_FILE", None), None)
        return Path(value) if value else None

    @property
    def timeframe(self) -> str | None:
        from runtime_settings import market_selection
        _, value = market_selection(None, getattr(self.module, "TIMEFRAME", None))
        return str(value) if value else None

    def market_data_source(self, override=None) -> MarketDataSource | None:
        path = Path(override) if override else self.data_file
        return MarketDataSource(path, self.timeframe) if path else None

    def default_values(self, tune: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if self.config_builder is None:
            return dict(tune or {})
        return _plain_config_values(self.config_builder(dict(tune or {})))

    def load_tune(self, path: str | Path) -> dict[str, Any]:
        from strategy_workspace import assert_strategy_path
        assert_strategy_path(path, self.identifier)
        if self.tune_loader is not None:
            return dict(self.tune_loader(path))
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("base parameter JSON must contain an object")
        return payload

    def validate_candidate(self, params: Mapping[str, Any]) -> bool:
        return bool(self.candidate_validator(params)) if self.candidate_validator else True

    def validate_saved_result(self, params, result):
        from evaluation_termination import hard_rejected, validate_termination_metadata
        if hard_rejected(result):
            validate_termination_metadata(result)
            return
        validator = getattr(self.module, 'validate_saved_result', None)
        if callable(validator):
            validator(params, result)

    def canonicalize_candidate(
        self, params: Mapping[str, Any], baseline: Mapping[str, Any]
    ) -> dict[str, Any]:
        if self.candidate_canonicalizer is None:
            return dict(params)
        return dict(self.candidate_canonicalizer(dict(params), dict(baseline)))

    def warmup_candles(self, tune: Mapping[str, Any] | None = None) -> int:
        if self.warmup_calculator is None:
            return 0
        config = self.config_builder(dict(tune or {})) if self.config_builder else dict(tune or {})
        return max(0, int(self.warmup_calculator(config)))

    def maximum_optimizer_warmup(
        self,
        grid: Mapping[str, list[Any]],
        base_tune: Mapping[str, Any] | None = None,
    ) -> int:
        if self.warmup_calculator is None:
            return 0
        custom = getattr(self.module, "maximum_optimizer_warmup", None)
        if callable(custom):
            return max(0, int(custom(grid, dict(base_tune or {}))))

        # Generic plug-in fallback: try the all-maximum tune plus every
        # individual grid value. Strategy-specific hooks can model coupled
        # periods (for example ATR + ATR-MA) exactly.
        base = dict(base_tune or {})
        tunes = [base]
        maximums = {
            key: max(values) for key, values in grid.items()
            if values and all(isinstance(value, (int, float)) for value in values)
        }
        tunes.append({**base, **maximums})
        tunes.extend(
            {**base, key: value}
            for key, values in grid.items()
            for value in values
        )
        warmups = []
        for tune in tunes:
            try:
                warmups.append(self.warmup_candles(tune))
            except (KeyError, TypeError, ValueError):
                continue
        return max(warmups, default=0)

    def preload(
        self,
        start: Any,
        end: Any,
        tune: Mapping[str, Any],
        use_warmup: bool,
        indicator_warmup_candles: int | None = None,
    ) -> None:
        warmup = (
            max(0, int(indicator_warmup_candles))
            if use_warmup and indicator_warmup_candles is not None
            else self.warmup_candles(tune) if use_warmup else 0
        )
        custom = getattr(self.module, "preload_optimizer_data", None)
        if callable(custom):
            kwargs = {
                "start": start,
                "end": end,
                "tune": dict(tune),
                "use_indicator_warmup": use_warmup,
            }
            if _callable_accepts(custom, "indicator_warmup_candles"):
                kwargs["indicator_warmup_candles"] = warmup
            custom(**kwargs)
            return
        source = self.market_data_source()
        if source is not None:
            from trade_engine import TradeEngine

            TradeEngine.load_market_data(
                start=start,
                end=end,
                warmup_candles=warmup,
                data_file=source.data_file,
                timeframe=source.timeframe,
            )
            return

    def evaluate(
        self,
        *,
        tune: Mapping[str, Any],
        start: Any,
        end: Any,
        use_indicator_warmup: bool = True,
        indicator_warmup_candles: int | None = None,
        research: bool = False,
    ) -> Mapping[str, Any]:
        kwargs: dict[str, Any] = {
            "tune": {**dict(tune), "optimize": True},
            "start": start,
            "end": end,
        }
        if not use_indicator_warmup and _callable_accepts(self.function, "use_indicator_warmup"):
            kwargs["use_indicator_warmup"] = False
        if (
            use_indicator_warmup
            and indicator_warmup_candles is not None
            and _callable_accepts(self.function, "indicator_warmup_candles")
        ):
            kwargs["indicator_warmup_candles"] = max(
                self.warmup_candles(tune), int(indicator_warmup_candles)
            )
        if research and _callable_accepts(self.function, "research"):
            kwargs["research"] = True
        prepare = getattr(self.module, 'prepare_backtest', None)
        factory = getattr(self.module, 'create_strategy', None)
        # Explicit callable replacements are compatibility hooks (including
        # older optimizer integrations); they retain their original dispatch.
        if callable(prepare) and callable(factory) and self.function is getattr(self.module, self.function_name):
            config = self.build_config(kwargs.pop('tune'))
            kwargs['optimize'] = True
            result = prepare(config, **kwargs).run(self.create(config))
        else:
            from evaluation_termination import current_policy
            if current_policy() is not None:
                raise ValueError('Evaluation termination requires the native BacktestJob execution contract')
            result = self.function(**kwargs)
        if not isinstance(result, Mapping):
            raise TypeError(
                f"strategy {self.identifier} returned {type(result).__name__}; expected a mapping"
            )
        missing = [key for key in ('score', 'closed_trades') if key not in result]
        if missing:
            raise ValueError(f'Strategy contract error: {self.identifier}: missing required result metrics: {", ".join(missing)}')
        try:
            score = float(result['score'])  # Nonfinite scores retain existing eligibility policy.
            trades = float(result['closed_trades'])
        except (ValueError, TypeError, OverflowError) as exc:
            raise TypeError(f'Strategy contract error: {self.identifier}: score and closed_trades must be numeric') from exc
        if isinstance(result['closed_trades'], bool) or not math.isfinite(trades) or trades < 0 or not trades.is_integer():
            raise ValueError(f'Strategy contract error: {self.identifier}: closed_trades must be a finite nonnegative integer')
        # Numeric strings accepted by the contract must also work in ranking,
        # preflight and CSV writers, which consume numeric results.
        if isinstance(result['closed_trades'], str) or isinstance(result['score'], str):
            result = dict(result)
            if isinstance(result['closed_trades'], str):
                result['closed_trades'] = int(trades)
            if isinstance(result['score'], str):
                result['score'] = score
        # Validate before leaving the worker: an unsupported plug-in value
        # becomes a recorded evaluation error, not a parent CSV-writer crash.
        from strategy_output import portable
        portable(result)
        return result

    def profile_sources(self):
        sources = getattr(self.module, 'OPTIMIZER_PROFILE_SOURCES', None)
        if getattr(self.module, 'REQUIRES_PROFILE_SOURCES', False) and not sources:
            raise ValueError(f'{self.identifier}: OPTIMIZER_PROFILE_SOURCES must declare JSON search profiles')
        return sources

    def profile_source(self, profile, timeframe=None):
        from parameter_profiles import profile_path
        sources = self.profile_sources()
        return profile_path(sources, profile, timeframe or self.timeframe) if sources else None

    def discovered_profiles(self, timeframe=None) -> dict[str, dict[str, list[Any]]]:
        sources = self.profile_sources()
        if sources is not None:
            from parameter_profiles import read_profile
            result, loaded = {}, {}
            for name in sources:
                try:
                    path = self.profile_source(name, timeframe)
                    if path not in loaded:
                        loaded[path] = self.validate_profile(
                            read_profile(sources, name, timeframe or self.timeframe), profile_name=name)
                    result[name] = {key: list(values) for key, values in loaded[path].items()}
                except (ValueError, OSError) as exc:
                    raise type(exc)(f'{self.identifier}: {exc}') from exc
            return result
        # Compatibility only for third-party plugins predating the manifest.
        profiles = getattr(self.module, "PARAMETER_PROFILES", None)
        if isinstance(profiles, Mapping):
            return self.validate_profiles(profiles)
        for attribute in ("param_grid", "PARAM_GRID", "FULL_PARAM_GRID"):
            grid = getattr(self.module, attribute, None)
            if isinstance(grid, Mapping):
                normalized = normalize_grid(grid)
                return {"focused": normalized, "full": normalized}
        return {}

    def validate_profile(self, grid, *, profile_name='profile'):
        """Validate a search grid before it becomes a candidate source.

        Strategies may own richer domain/schema rules through the existing
        validate_parameter_grid hook. Otherwise param_grid is the domain.
        """
        normalized = normalize_grid(grid)
        validator = getattr(self.module, 'validate_parameter_grid', None)
        if callable(validator):
            try:
                validator(normalized)
            except ValueError as exc:
                raise ValueError(f"Parameter profile {profile_name!r}: {exc}") from exc
        else:
            for attribute in ('CANONICAL_PARAMETER_DOMAINS', 'param_grid', 'PARAM_GRID', 'FULL_PARAM_GRID'):
                canonical = getattr(self.module, attribute, None)
                if isinstance(canonical, Mapping):
                    validate_profile_domains(normalized, canonical, profile_name=profile_name)
                    break
        return normalized

    def validate_profiles(self, profiles, *, source=None):
        return {str(name): self.validate_profile(
            grid, profile_name=f'{source}:{name}' if source else str(name))
            for name, grid in profiles.items()}


def _optional_callable(module: ModuleType, *names: str) -> Callable[..., Any] | None:
    for name in names:
        value = getattr(module, name, None)
        if callable(value):
            return value
    return None


def resolve_strategy(specification: str | None = None) -> StrategyAdapter:
    """Resolve a built-in name or an importable ``module:function`` plugin."""
    specification = (specification or "ma").strip()
    from strategies.registry import resolve_registered
    resolved, identity = resolve_registered(specification)
    if ":" in resolved:
        module_name, function_name = resolved.rsplit(":", 1)
    else:
        module_name = function_name = resolved
    module = importlib.import_module(module_name)
    function = getattr(module, function_name, None)
    if getattr(module, 'STRATEGY_READY', True) is False:
        raise ValueError(f'{getattr(module, "DISPLAY_NAME", module_name)} is not implemented yet; trading rules are pending')
    if not callable(function):
        raise ValueError(f"strategy callable not found: {module_name}:{function_name}")

    config_builder = _optional_callable(
        module, "build_strategy_config", f"build_{function_name}_config"
    )
    tune_loader = _optional_callable(module, "load_strategy_tune", "load_tune")

    # Old workspaces and exported tunes retain their original ownership IDs.
    identity_module, identity_function = identity.rsplit(':', 1) if ':' in identity else (module_name, function_name)
    return StrategyAdapter(
        name=specification,
        module_name=identity_module,
        function_name=identity_function,
        function=function,
        module=module,
        config_builder=config_builder,
        tune_loader=tune_loader,
        warmup_calculator=_optional_callable(module, "required_indicator_warmup"),
        candidate_validator=_optional_callable(module, "is_valid_candidate"),
        candidate_canonicalizer=_optional_callable(module, "canonicalize_candidate"),
    )


def normalize_grid(grid: Mapping[str, Any]) -> dict[str, list[Any]]:
    if not grid:
        raise ValueError("param_grid cannot be empty")
    normalized: dict[str, list[Any]] = {}
    for key, values in grid.items():
        if not isinstance(key, str) or not key:
            raise ValueError("every param_grid key must be a non-empty string")
        if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
            values = [values]
        values = list(values)
        if not values:
            raise ValueError(f"param_grid[{key!r}] cannot be empty")
        normalized[key] = values
    return normalized


def normalize_profiles(profiles: Mapping[str, Any]) -> dict[str, dict[str, list[Any]]]:
    return {str(name): normalize_grid(grid) for name, grid in profiles.items()}


def validate_profile_domains(grid, canonical, *, profile_name='profile'):
    """Require profile values to be subsets of declared strategy domains.

    Validate without filtering or mutating either input. Strategy-specific schema
    validation remains responsible for keys absent from the canonical mapping.
    """
    for parameter, values in normalize_grid(grid).items():
        if parameter not in canonical:
            raise ValueError(f"Parameter profile {profile_name!r}: unknown parameter {parameter!r}")
        allowed = canonical[parameter]
        unsupported = [value for value in values if value not in allowed]
        if unsupported:
            raise ValueError(
                f"Parameter profile {profile_name!r} contains unsupported values "
                f"for {parameter!r}: unsupported: {unsupported!r}; allowed: {list(allowed)!r}"
            )


def load_grid_source(source: str | Path, *, strategy_adapter=None, profile_name=None) -> dict[str, dict[str, list[Any]]]:
    """Load JSON/module profiles; validate domains when a strategy is supplied."""
    source_text = str(source)
    path = Path(source_text)
    if path.is_file():
        payload = json.loads(path.read_text(encoding="utf-8"))
        from parameter_profiles import validate_json_grid
        if isinstance(payload, Mapping) and payload and all(isinstance(v, Mapping) for v in payload.values()):
            for name, grid in payload.items():
                validate_json_grid(grid, f'{path}:{name}')
        else:
            validate_json_grid(payload, str(path))
    else:
        if ":" not in source_text or path.drive or path.suffix.lower() == '.json':
            raise FileNotFoundError(
                f"parameter grid source not found: {source_text}; expected JSON or module:attribute"
            )
        module_name, attribute = source_text.rsplit(":", 1)
        module = importlib.import_module(module_name)
        payload = getattr(module, attribute, None)
        if payload is None:
            raise ValueError(f"grid attribute not found: {source_text}")
    if not isinstance(payload, Mapping):
        raise ValueError("parameter grid source must contain a mapping")
    # A mapping whose values are mappings is a profile collection; otherwise it
    # is one grid exposed under both conventional profile names.
    if payload and all(isinstance(value, Mapping) for value in payload.values()):
        profiles = normalize_profiles(payload)
    else:
        grid = normalize_grid(payload)
        profiles = {profile_name: grid} if profile_name else {"focused": grid, "full": grid}
    return (strategy_adapter.validate_profiles(profiles, source=source_text)
            if strategy_adapter is not None else profiles)
