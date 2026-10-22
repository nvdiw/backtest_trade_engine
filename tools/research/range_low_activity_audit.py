"""Inspect profitable training candidates excluded by an explicit sample gate."""
import argparse
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from tools.research.range_evaluate import evaluate, regime_labels, WINDOWS


def audit(stage, seed, top=5):
    directory = CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'
    frame = pd.read_csv(directory/'optimization_results.csv')
    candidates = frame[(frame.total_profit_percent > 0) & (frame.closed_trades < 100)]
    candidates = candidates.sort_values('total_profit_percent', ascending=False).drop_duplicates('parameters_json').head(top)
    labels = regime_labels()
    rows = []
    for rank, (_, row) in enumerate(candidates.iterrows(), 1):
        tune = json.loads(row.parameters_json)
        out = directory/'low_activity'/f'candidate_{rank:02d}'
        dump(out/'params.json', tune)
        result = evaluate(tune, *WINDOWS['development'], labels, out/'evaluate_development.json')
        rows.append(dict(rank=rank, training_profit=float(row.total_profit_percent),
            training_trades=int(row.closed_trades), development_profit=result['total_profit_percent'],
            development_drawdown=result['maximum_drawdown'], development_trades=result['closed_trades'],
            development_profit_factor=result['profit_factor'], range=result['regime_groups'].get('range', {})))
    dump(directory/'low_activity'/'summary.json', {'candidates': rows,
        'interpretation': 'Adaptive development diagnostics of low-activity candidates, not independent OOS. The original sample gate and historical winners are preserved; few trades limit evidence.'})
    print(json.dumps(rows), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--top', type=int, default=5)
    args = parser.parse_args()
    initialize()
    audit(args.stage, args.seed, args.top)
