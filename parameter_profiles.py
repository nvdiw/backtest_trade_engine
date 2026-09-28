"""Strategy-neutral JSON profiles and detached, lazy compatibility views."""
from collections.abc import Mapping
import hashlib
import json
import math
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def profile_path(sources, name, timeframe=None):
    if name not in sources:
        raise ValueError(f'Unknown profile {name!r}; available profiles: {", ".join(sources)}')
    source = sources[name]
    if isinstance(source, Mapping):
        source = source.get(timeframe, source.get('default'))
        if source is None:
            raise ValueError(f'Profile {name!r} has no source for timeframe {timeframe!r}')
    return Path(source).resolve()


def read_profile(sources, name, timeframe=None):
    path = profile_path(sources, name, timeframe)
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f'Profile {name!r}: expected source {path}') from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f'Profile {name!r}: invalid JSON in {path}: {exc}') from exc
    return validate_json_grid(payload, f'{name} ({path})')


def validate_json_grid(payload, source):
    if not isinstance(payload, dict) or not payload:
        raise ValueError(f'Profile {source} must be a nonempty parameter object')
    for key, values in payload.items():
        if not key or not isinstance(values, list) or not values or any(
                isinstance(v, (dict, list)) or v is None for v in values):
            raise ValueError(f'Profile {source}: {key!r} requires a nonempty scalar array')
    fingerprint(payload)  # Reject NaN/Infinity before generation.
    return payload


class ProfileViews(Mapping):
    """Legacy read-only mapping; values are detached JSON reads, never authority."""
    def __init__(self, sources, timeframe=None):
        self.sources, self.timeframe = sources, timeframe

    def __iter__(self):
        return iter(self.sources)

    def __len__(self):
        return len(self.sources)

    def __getitem__(self, name):
        return read_profile(self.sources, name, self.timeframe)


def profile_metadata(name, source, grid, timeframe=None):
    return dict(name=name, source=str(source) if source else None, timeframe=timeframe,
                resolved_profile=grid, fingerprint=fingerprint(grid),
                raw_cartesian_size=math.prod(map(len, grid.values())),
                mutable_parameters=sum(len(v) > 1 for v in grid.values()),
                singleton_parameters=sum(len(v) == 1 for v in grid.values()))


def assert_resume_profile(saved, current):
    if saved and saved.get('fingerprint') != current.get('fingerprint'):
        raise ValueError('Active profile fingerprint changed; resume requires the same profile. '
                         'Use --seed-campaign or evolve into a NEW output directory.')


def representable(params, grid, base=None):
    """Accept deltas or frozen configs whose non-search values equal the base."""
    if not all(k in params and params[k] in values for k, values in grid.items()):
        return False
    fixed = base or {}
    return all(k in fixed and value == fixed[k] for k, value in params.items() if k not in grid)
