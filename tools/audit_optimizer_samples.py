"""Read-only activity audit; a bounded convenience sample, not calibration."""
import csv
import gzip
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optimization_persistence import source_files


def audit(directory, limit=36):
    rates = []
    files = list(source_files(Path(directory)))[:limit]
    for path in files:
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt', encoding='utf-8') as stream:
            for row in csv.DictReader(stream):
                try:
                    rates.append(float(row['closed_trades']) / float(row['backtest_days']) * 365.25 / 12)
                except (KeyError, ValueError, ZeroDivisionError):
                    pass
    rates.sort()
    return dict(files=len(files), sample_rows=len(rates),
                median_trades_per_month=statistics.median(rates) if rates else None,
                p10=rates[len(rates)//10] if rates else None,
                p90=rates[len(rates)*9//10] if rates else None,
                scope='First 36 stored stage files; selected, overlapping observations; not independent activity estimates')


if __name__ == '__main__':
    result = {name: audit(name) for name in sys.argv[1:]}
    Path('docs/measurements/optimizer_activity_audit.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))
