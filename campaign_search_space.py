"""Additive MA search-space upgrades without rewriting historical results."""
import hashlib
import json
from pathlib import Path


def upgraded_grid(state, source, adapter, grid_source_override=None):
    """Expand advertised built-in keys/ranges; keep custom grids and fixed values."""
    from directional_focus import materialize_ma
    config = state['config']
    tune = config.get('base_tune') or {}
    saved, _ = materialize_ma(config['parameter_grid'], tune)
    managed = not config.get('parameter_grid_source')
    profile = config.get('profile', 'full')
    grid_source = config.get('parameter_grid_source')
    seed_path = Path(source) / 'direction_focus_seed.json'
    if seed_path.is_file():
        seed = json.loads(seed_path.read_text(encoding='utf-8'))
        profile = seed.get('search_profile', profile)
        grid_source = seed.get('search_grid_source', grid_source)
        managed = bool(seed.get('managed_builtin_grid', managed))
        # Older prepared continuations record their source but not grid ownership.
        if 'managed_builtin_grid' not in seed and seed.get('source'):
            parent_state = Path(seed['source']) / 'auto_state.json'
            if parent_state.is_file():
                previous = json.loads(parent_state.read_text(encoding='utf-8'))
                managed = not previous['config'].get('parameter_grid_source')
                grid_source = previous['config'].get('parameter_grid_source')
    if grid_source_override:
        grid_source, managed = grid_source_override, False
    if managed:
        profiles = adapter.discovered_profiles()
    else:
        # A missing old grid must not make an otherwise valid checkpoint unusable.
        if not grid_source or not Path(grid_source).is_file():
            return saved, False
        from strategy_adapter import load_grid_source
        profiles = load_grid_source(grid_source)
    current = profiles.get(profile)
    if current is None:
        return saved, managed
    current, _ = materialize_ma(current, tune)
    merged = dict(saved)
    for key, values in current.items():
        if key not in merged:
            merged[key] = list(values)
        elif len(merged[key]) > 1 or not managed:
            merged[key] = [*merged[key], *(v for v in values if v not in merged[key])]
    return merged, managed


def grid_signature(grid):
    return hashlib.sha256(json.dumps(grid, sort_keys=True, separators=(',', ':')).encode()).hexdigest()[:10]


def lineage_state(seed):
    """Keep logical cycle numbering while counting only locally executed tests."""
    completed = max(0, int(seed.get('source_cycle') or 0))
    return dict(cycle=completed + 1, cycles_completed=completed,
                inherited_cycles_completed=completed,
                inherited_evaluations=max(0, int(seed.get('source_total_evaluations') or 0)),
                continuation_source=seed.get('source'),
                local_cycles_completed=0)
