"""Independent side overrides and strategy-owned optimizer contracts for ATR plugins."""
from dataclasses import asdict, fields, make_dataclass

from strategy_search_space import candidate_defaults, scope_search

SIDES = ('long', 'short')
SHARED_FIELDS = {'balance', 'fee_rate', 'slippage_rate', 'funding_rate_per_8h',
                 'enable_long', 'enable_short', 'optimize'}


def directional_config_class(cls):
    """None inherits the legacy value; explicit overrides survive JSON and workers."""
    names = tuple(field.name for field in fields(cls) if field.name not in SHARED_FIELDS)
    directional = make_dataclass(cls.__name__,
        [(f'{side}_{name}', object, None) for side in SIDES for name in names],
        bases=(cls,), frozen=True,
        namespace={'__module__': cls.__module__, '__shared_config_type__': cls,
                   'DIRECTIONAL_FIELDS': names})
    # Python 3.13 sets the caller's module in make_dataclass even with a namespace.
    directional.__module__ = cls.__module__
    return directional


def directional_config(config, side):
    if side not in SIDES:
        raise ValueError('side must be long or short')
    cls = getattr(type(config), '__shared_config_type__', type(config))
    values = {field.name: getattr(config, field.name) for field in fields(cls)}
    for name in getattr(config, 'DIRECTIONAL_FIELDS', ()):
        override = getattr(config, f'{side}_{name}')
        if override is not None:
            values[name] = override
    return cls(**values)


def directional_domains(domains):
    return {**domains, **{f'{side}_{key}': list(values) for side in SIDES
                         for key, values in domains.items() if key not in SHARED_FIELDS}}


class DirectionalSearch:
    """Bind the generic search contracts to one strategy's config builder."""
    def __init__(self, build):
        self.build = build

    def candidate_defaults(self, grid, tune=None):
        return candidate_defaults(grid, tune, self.build)

    def scope_search(self, grid, tune, trade_side=None, optimize_side=None):
        return scope_search(grid, tune, lambda params: asdict(self.build(params)),
                            trade_side, optimize_side)

    def materialize_search_space(self, grid, tune):
        config = self.build(tune)
        base = asdict(config)
        for side in SIDES:
            effective = directional_config(config, side)
            for name in config.DIRECTIONAL_FIELDS:
                base[f'{side}_{name}'] = getattr(effective, name)
        expanded = {}
        for key, values in grid.items():
            targets = [f'{side}_{key}' for side in SIDES] if key in config.DIRECTIONAL_FIELDS else [key]
            for target in targets:
                expanded[target] = list(grid.get(target, values))
        return expanded, base

    def directional_keys(self, grid, base=None):
        return {side: tuple(key for key, options in grid.items()
                            if key.startswith(side + '_') and len(options) > 1) for side in SIDES}

    def auto_search_space(self, grid, tune):
        expanded, base = self.materialize_search_space(grid, tune)
        enabled = all(self.directional_keys(expanded).values())
        return expanded, base, enabled


OPTIMIZER_CAPABILITIES = {'directional_profile': 'full', 'directional_sample_gate': True}
