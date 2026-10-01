"""Explicit compatibility surface for historical MA-default optimizer APIs.

Production candidate paths pass an adapter; old notebooks/tests may still call
the pre-plugin helpers without one. Keep their exact behavior here.
"""
DEFAULT_STRATEGY = 'ma'
LEGACY_STRATEGY_ID = 'ma_strategy:ma_strategy'


def ma_strategy(*args, **kwargs):
    from ma_strategy import ma_strategy as run
    return run(*args, **kwargs)


def legacy_attribute(name):
    if name in {'FULL_PARAM_GRID', 'FOCUSED_PARAM_GRID', 'LEGACY_FOCUSED_PARAM_GRID',
                'PARAMETER_PROFILES', 'STAGED_AUTO_PHASES', 'param_grid',
                'build_ma_strategy_config', 'load_ma_strategy_tune', 'DIRECTIONAL_FIELDS'}:
        import ma_strategy_config
        return getattr(ma_strategy_config, name)
    raise AttributeError(name)


def build_ma_strategy_config(tune=None):
    return legacy_attribute('build_ma_strategy_config')(tune)


def legacy_candidate_defaults(grid, tune):
    from ma_strategy_config import optimizer_candidate_defaults
    return optimizer_candidate_defaults(grid, tune)


def legacy_validate(candidate):
    from ma_strategy_config import is_valid_shared_candidate
    return is_valid_shared_candidate(candidate)


def legacy_canonicalize(candidate, baseline):
    from ma_strategy_config import canonicalize_shared_candidate
    return canonicalize_shared_candidate(candidate, baseline)


def materialize_ma(grid, tune):
    from ma_strategy_config import optimizer_materialize_search_space
    return optimizer_materialize_search_space(grid, tune)


def legacy_adapter():
    from strategy_adapter import resolve_strategy
    return resolve_strategy(DEFAULT_STRATEGY)
