"""Standalone yearly engine robustness runs, with explicit account resets."""
import argparse
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import initialize, dump
from tools.research.range_evaluate import evaluate, regime_labels


def run(params_file, output):
    tune = json.loads(params_file.read_text(encoding='utf-8'))
    labels, rows = regime_labels(), []
    for year in range(2018, 2026):
        target = output/f'{year}.json'
        result = (json.loads(target.read_text(encoding='utf-8')) if target.exists()
                  else evaluate(tune, f'{year}-01-01', f'{year+1}-01-01', labels, target))
        rows.append(dict(year=year, **{key: result[key] for key in
            ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'profit_factor')}))
    dump(output/'interpretation.json', {'account_reset_each_year': True,
        'cross_year_positions_not_carried': True, 'independent_oos': False,
        'purpose': 'Development stability using exact shared engine results. Annual reruns do not equal the monthly aggregation of a continuous multi-year account.'})
    pd.DataFrame(rows).to_csv(output/'comparison.csv', index=False)
    print(pd.DataFrame(rows).to_string(index=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--params-file', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    initialize()
    run(args.params_file, args.output_dir)
