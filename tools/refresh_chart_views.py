"""Refresh saved offline chart views without rerunning strategies or optimizers."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from chart_renderer import write_html


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=ROOT / 'outputs/architecture_migration/charts')
    parser.add_argument('--copy-to', type=Path, help='Publish a separate preview and copy its full data alongside it')
    parser.add_argument('--window', type=int, default=500)
    args = parser.parse_args()
    directory = args.directory.resolve()
    files = sorted(directory.rglob('*.data.json'))
    if not files:
        parser.error(f'No chart evidence found in {directory}')
    for source in files:
        payload = json.loads(source.read_text(encoding='utf-8'))
        target = args.copy_to.resolve() / source.relative_to(directory) if args.copy_to else source
        html_path = target.with_name(target.name.removesuffix('.data.json') + '.html')
        write_html(payload, html_path, args.window)
        if target != source:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        print(html_path)
    print(f'Refreshed {len(files)} offline chart views; backtest evidence preserved.')


if __name__ == '__main__':
    main()
