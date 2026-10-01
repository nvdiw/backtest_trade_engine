"""Read-only byte inventory of an optimizer campaign (no payloads are changed)."""
import argparse
from collections import Counter
import json
from pathlib import Path


def category(path):
    parts, name = path.parts, path.name
    if name.endswith(('.tmp', '.building.xlsx')):
        return 'temporary'
    if 'evaluations' in parts:
        return 'readable_evaluations'
    if 'snapshots' in parts:
        return 'snapshots'
    if 'checkpoints' in parts or name == 'auto_state.json':
        return 'checkpoints'
    if 'cache' in str(path):
        return 'caches'
    if 'temporal' in str(path):
        return 'temporal'
    if 'trade' in name and name.endswith(('.csv', '.xlsx')):
        return 'trade_logs'
    if any(word in name for word in ('equity', 'candle')):
        return 'equity_candles'
    if name.endswith('.xlsx'):
        return 'xlsx'
    if '_results.csv' in name:
        return 'source_results'
    if name.endswith('_candidates.json'):
        return 'candidate_plans'
    if name == 'walk_forward_summary.json':
        return 'walk_forward_summaries'
    return 'other'


def inventory(root):
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f'Not a directory: {root}')
    categories = Counter({key: 0 for key in (
        'temporary', 'readable_evaluations', 'snapshots', 'checkpoints', 'caches',
        'temporal', 'trade_logs', 'equity_candles', 'xlsx', 'source_results',
        'candidate_plans', 'walk_forward_summaries', 'other')})
    extensions, directories = Counter(), Counter()
    files = []
    for path in root.rglob('*'):
        if not path.is_file():
            continue
        size = path.stat().st_size
        relative = path.relative_to(root)
        categories[category(relative)] += size
        extensions[''.join(path.suffixes) or '(none)'] += size
        directories[str(relative.parent)] += size
        files.append((size, relative.as_posix()))
    return dict(root=str(root), bytes=sum(categories.values()), files=len(files),
                categories=dict(categories), extensions=dict(extensions),
                largest_files=sorted(files, reverse=True)[:20],
                largest_directories=directories.most_common(20))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('--output')
    args = parser.parse_args()
    result = json.dumps(inventory(args.directory), indent=2) + '\n'
    if args.output:
        Path(args.output).write_text(result, encoding='utf-8')
    else:
        print(result)
