"""One-axis neighborhood audit using public engine runs on development data."""
import argparse
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from strategies.range_reversion import strategy as plugin


def audit(stage, seed, window='development', params_file=None):
    run_directory = CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'
    directory = Path(params_file).parent if params_file else run_directory
    parameter_path = Path(params_file) if params_file else directory/'best_params.json'
    tune = json.loads(parameter_path.read_text(encoding='utf-8'))
    frozen = json.loads((run_directory.parent/'frozen.json').read_text(encoding='utf-8'))
    grid_path = run_directory.parent/'source/active_grid.json'
    if not grid_path.exists():
        grid_path = run_directory.parent/'source/profiles/range_focused.json'
    grid = json.loads(grid_path.read_text(encoding='utf-8'))
    start, end = (('2025-01-01', '2026-01-01') if window == 'development'
                  else ('2024-01-01', '2025-01-01'))
    rows = []
    for key, values in grid.items():
        if len(values) < 2 or key.startswith('use_'):
            continue
        position = values.index(tune[key])
        for index in (position-1, position+1):
            if not 0 <= index < len(values):
                continue
            neighbor = {**tune, key: values[index], 'optimize': True}
            if not plugin.is_valid_candidate(neighbor):
                continue
            result = plugin.run(neighbor, start, end)
            rows.append(dict(parameter=key, original=tune[key], neighbor=values[index],
                **{name: result[name] for name in ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'profit_factor')}))
    summary = {'stage': stage, 'seed': seed, 'window': window, 'neighbors': len(rows),
        'positive_neighbors': int(sum(row['total_profit_percent'] > 0 for row in rows)),
        'median_net_return_percent': float(pd.Series([row['total_profit_percent'] for row in rows]).median()),
        'worst_net_return_percent': min(row['total_profit_percent'] for row in rows),
        'source_sha256': frozen['source_sha256'],
        'interpretation': 'Development sensitivity, not independent evidence; no holdout was used.'}
    dump(directory/f'neighborhood_{window}.json', summary)
    pd.DataFrame(rows).to_csv(directory/f'neighborhood_{window}.csv', index=False)
    print(json.dumps(summary), flush=True)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--window', choices=['validation', 'development'], default='development')
    parser.add_argument('--params-file', type=Path)
    args = parser.parse_args()
    initialize()
    audit(args.stage, args.seed, args.window, args.params_file)
