"""Explicit legacy RSI golden capture/check and normalized JSON/CSV diff.

Normal tests and `check` only read goldens. Regeneration requires the dedicated
subcommand and acknowledgement flag; review its diff before accepting it.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.rsi_characterization import (
    GOLDENS, capture, differences, digest, fixtures, normalize, normalize_csv,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    check = commands.add_parser('check', help='compare current legacy execution to committed goldens')
    check.add_argument('--directory', type=Path, default=GOLDENS)
    regenerate = commands.add_parser('regenerate', help='explicitly overwrite legacy characterization goldens')
    regenerate.add_argument('--accept-current-legacy-baseline', action='store_true', required=True)
    regenerate.add_argument('--directory', type=Path, default=GOLDENS)
    compare = commands.add_parser('compare', help='compare ordered JSON artifacts or normalized trade CSV')
    compare.add_argument('expected', type=Path)
    compare.add_argument('actual', type=Path)
    compare.add_argument('--csv', action='store_true')
    args = parser.parse_args(argv)
    if args.command == 'compare':
        parse = normalize_csv if args.csv else lambda text: normalize(json.loads(text))
        expected, actual = (parse(path.read_text(encoding='utf-8')) for path in (args.expected, args.actual))
        changes = differences(expected, actual)
        print(f'expected SHA-256: {digest(expected)}\nactual SHA-256:   {digest(actual)}')
        print('\n'.join(changes[:100]) if changes else 'Identical normalized content')
        return int(bool(changes))
    captures = {name: capture(spec) for name, spec in fixtures().items()}
    if args.command == 'check':
        changes = []
        for name, actual in captures.items():
            path = args.directory/(name+'.json')
            if not path.is_file():
                changes.append(f'{path}: missing golden (not regenerated)')
            else:
                changes.extend(differences(json.loads(path.read_text()), actual, name))
        print('\n'.join(changes[:100]) if changes else f'{len(captures)} legacy RSI goldens match')
        return int(bool(changes))
    args.directory.mkdir(parents=True, exist_ok=True)
    for name, payload in captures.items():
        (args.directory/(name+'.json')).write_text(json.dumps(payload, indent=2, sort_keys=True,
                                                  allow_nan=False)+'\n', encoding='utf-8')
    manifest = dict(schema_version=1, fixture_hashes={name: value['hashes'] for name, value in captures.items()},
                    source_hashes={name: hashlib.sha256((ROOT/name).read_text(encoding='utf-8').encode()).hexdigest()
                        for name in ('rsi_strategy.py', 'rsi_strategy_config.py',
                                     'financial_accounting.py', 'trade_engine.py')},
                    note='CURRENT LEGACY RSI ONLY; no shared-engine parity claim. CSV is absent in production.')
    manifest['combined_sha256'] = digest({name: value['hashes']['combined'] for name, value in captures.items()})
    (args.directory/'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True)+'\n', encoding='utf-8')
    print(f'Explicitly regenerated {len(captures)} legacy goldens; combined SHA-256 {manifest["combined_sha256"]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
