"""Discover package entry points from local descriptors without importing plugins."""
import json
from pathlib import Path


def discover_strategies(directory=None):
    root = Path(directory) if directory is not None else Path(__file__).parent
    found = {}
    for path in sorted(root.glob('*/strategy.json')):
        value = json.loads(path.read_text(encoding='utf-8'))
        name, entry = value['name'], value['entrypoint']
        if not isinstance(name, str) or not name or name in found or not isinstance(entry, str) or ':' not in entry:
            raise ValueError(f'Invalid or duplicate strategy descriptor: {path}')
        found[name] = dict(value, directory=path.parent)
    return found


def resolve_registered(specification):
    """Preserve workspace identity for migrated plugins and old command lines."""
    for name, plugin in discover_strategies().items():
        entry = plugin['entrypoint']
        legacy = plugin.get('legacy_entrypoint', entry)
        module = entry.split(':')[0]
        aliases = (name, legacy, legacy.split(':')[0], entry, module, module.rsplit('.', 1)[0] + ':run')
        if specification in aliases:
            return entry, legacy
    return specification, specification
