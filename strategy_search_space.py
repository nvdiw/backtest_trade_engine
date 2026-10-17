"""Opt-in configuration helpers shared by strategy-owned optimizer hooks.

The adapter never assumes that a parameter inherits from another. Strategies
explicitly expose these hooks when their configuration uses side inheritance.
"""
from dataclasses import asdict, is_dataclass


def values(config):
    return asdict(config) if is_dataclass(config) else dict(config)


def side_parameter_parent(key):
    return key.split('_', 1)[1] if key.startswith(('long_', 'short_')) else None


def candidate_defaults(grid, tune, build):
    defaults = values(build(tune))
    for key in grid:
        parent = side_parameter_parent(key)
        if parent and defaults.get(key) is None:
            defaults[key] = defaults.get(parent, grid[key][0])
    return defaults


def materialize_search_space(grid, tune, build):
    """Search inherited trading parameters independently, preserving explicit ranges."""
    base = values(build(tune))
    parents = {key for key in base
               if all(side + '_' + key in base for side in ('long', 'short'))}
    for key in parents:
        for side in ('long', 'short'):
            target = side + '_' + key
            if base[target] is None:
                base[target] = base[key]
    expanded = {}
    for key, options in grid.items():
        targets = [side + '_' + key for side in ('long', 'short')] if key in parents else [key]
        for target in targets:
            expanded[target] = list(grid.get(target, options))
    return expanded, base


def scope_search(grid, tune, build, trade_side=None, optimize_side=None, side_prefixes=None):
    """Lock trading direction and/or mutation scope using declared config fields."""
    if not trade_side and not optimize_side:
        return grid, tune
    base = dict(build(tune))
    side_prefixes = side_prefixes or {side: (side + "_",) for side in ("long", "short")}
    switches = {side: next((key for key in ('enable_' + side, side + '_enabled') if key in base), None)
                for side in ('long', 'short')}
    if trade_side and not all(switches.values()):
        raise ValueError('This strategy must expose enable_long/enable_short or long_enabled/short_enabled')
    expanded = {}
    for key, values in grid.items():
        targets = ([side + '_' + key for side in ('long', 'short')]
                   if all(side + '_' + key in base for side in ('long', 'short')) else [key])
        for target in targets:
            if target not in base:
                raise ValueError('Unknown strategy parameter: ' + target)
            if base[target] is None and target.startswith(('long_', 'short_')):
                base[target] = base[target.split('_', 1)[1]]
            expanded[target] = list(grid.get(target, values))
    if trade_side:
        for side, key in switches.items():
            base[key] = trade_side == 'both' or side == trade_side
            expanded[key] = [base[key]]
    if optimize_side:
        for key in switches.values():
            if key is not None:
                expanded[key] = [base[key]]
    active = optimize_side or (trade_side if trade_side in ('long', 'short') else None)
    if active:
        for key in expanded:
            opposite = 'long' if active == 'short' else 'short'
            if (optimize_side and not key.startswith(side_prefixes[active])
                    or key.startswith(side_prefixes[opposite])):
                expanded[key] = [base[key]]
    return expanded, base
