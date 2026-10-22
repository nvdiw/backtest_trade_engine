"""Freeze a profit/risk training shortlist, then evaluate development only.

The platform's objective/financial metrics remain unchanged. This explicit
research selection reports low-frequency candidates separately from generic
optimizer winners and never reads the 2026 holdout.
"""
import argparse
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from tools.research.range_evaluate import evaluate, regime_labels, WINDOWS


def run(stage, seed, top=20):
    run_directory = CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'
    directory = run_directory/'training_shortlist'
    frozen_path = directory/'frozen_candidates.json'
    if not frozen_path.exists():
        frame = pd.read_csv(run_directory/'optimization_results.csv')
        selected = frame[(frame.total_profit_percent > 0) & (frame.closed_trades >= 60)
                         & (frame.maximum_drawdown.abs() <= 15)]
        selected = selected.sort_values('total_profit_percent', ascending=False).drop_duplicates('parameters_json').head(top)
        candidates = [dict(rank=rank, params=json.loads(row.parameters_json),
            training_profit=float(row.total_profit_percent), training_trades=int(row.closed_trades),
            training_drawdown=float(row.maximum_drawdown), training_profit_factor=float(row.profit_factor))
            for rank, (_, row) in enumerate(selected.iterrows(), 1)]
        dump(frozen_path, {'selection_rule': 'Positive 2018–2024 net return, at least 60 closed training trades, training MaxDD <=15%; top 20 by net return before any new validation replay.',
                          'candidates': candidates, 'development': WINDOWS['development'],
                          'independent_oos': False})
    frozen = json.loads(frozen_path.read_text(encoding='utf-8'))
    labels, rows = regime_labels(), []
    for candidate in frozen['candidates']:
        out = directory/f"candidate_{candidate['rank']:02d}"
        dump(out/'params.json', candidate['params'])
        result_path = out/'evaluate_development.json'
        result = (json.loads(result_path.read_text(encoding='utf-8')) if result_path.exists()
                  else evaluate(candidate['params'], *WINDOWS['development'], labels, result_path))
        group = result['regime_groups'].get('range', {})
        rows.append({key: value for key, value in candidate.items() if key != 'params'} | dict(
            stage=stage, seed=seed, params_file=str(out/'params.json'),
            development_profit=result['total_profit_percent'], development_drawdown=result['maximum_drawdown'],
            development_trades=result['closed_trades'], development_profit_factor=result['profit_factor'],
            range_trades=group.get('trades', 0), range_pnl=group.get('net_pnl', 0), range_profit_factor=group.get('profit_factor')))
    dump(directory/'comparison.json', rows)
    pd.DataFrame(rows).to_csv(directory/'comparison.csv', index=False)
    print(pd.DataFrame(rows).sort_values('development_profit', ascending=False).head(8).to_string(index=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, default=8)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--top', type=int, default=20)
    args = parser.parse_args()
    initialize()
    run(args.stage, args.seed, args.top)
