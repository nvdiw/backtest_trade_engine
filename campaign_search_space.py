"""Legacy explicit directional preparation using the current authoritative profile."""
import hashlib
import json
from pathlib import Path


def upgraded_grid(state, source, adapter, grid_source_override=None):
    """Resolve the current profile for explicit preparation, never for resume."""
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
        from strategy_adapter import load_grid_source
        profiles = load_grid_source(grid_source, strategy_adapter=adapter)
    if profile not in profiles:
        raise ValueError(f'Unknown profile {profile!r}; available profiles: {", ".join(profiles)}')
    current, _ = materialize_ma(profiles[profile], tune)
    # Explicit evolution selects the current profile; old domains never union in.
    return current, managed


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
