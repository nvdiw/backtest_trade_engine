"""Review a development shortlist with fixed costs and neighborhood checks."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from tools.research.range_evaluate import evaluate, regime_labels, WINDOWS
from tools.research.range_robustness import audit


def review(final=False):
    stage = CAMPAIGN/'stage_08'
    paths = sorted(stage.glob('seed_*/training_shortlist/comparison.csv'))
    if final and len(paths) != 5:
        raise ValueError('Wait for all five frozen training shortlists before final selection')
    frame = pd.concat([pd.read_csv(path) for path in paths], ignore_index=True)
    frame['development_eligible'] = ((frame.development_profit > 0) & (frame.development_drawdown.abs() <= 10)
        & (frame.development_trades >= 12) & (frame.range_pnl > 0))
    frame.to_csv(CAMPAIGN/'development_selection_pool.csv', index=False)
    candidates = frame[frame.development_eligible].sort_values('development_profit', ascending=False)
    labels, rows, seen = regime_labels(), [], set()
    for _, row in candidates.iterrows():
        params = json.loads(Path(row.params_file).read_text(encoding='utf-8'))
        identity = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()
        if identity in seen:
            continue
        seen.add(identity)
        directory = CAMPAIGN/'candidate_reviews'/identity[:16]
        if not (directory/'params.json').exists():
            dump(directory/'params.json', params)
        target = directory/'development_double_cost.json'
        stress = (json.loads(target.read_text(encoding='utf-8')) if target.exists()
                  else evaluate({**params, **{key: params[key]*2 for key in
                                 ('fee_rate', 'slippage_rate', 'funding_rate_per_8h')}},
                                *WINDOWS['development'], labels, target))
        neighbor = {}
        if stress['total_profit_percent'] > 0:
            target = directory/'neighborhood_development.json'
            neighbor = (json.loads(target.read_text(encoding='utf-8')) if target.exists()
                        else audit(8, int(row.seed), params_file=directory/'params.json'))
        fraction = neighbor.get('positive_neighbors', 0)/max(1, neighbor.get('neighbors', 0))
        qualified = stress['total_profit_percent'] > 0 and neighbor.get('neighbors', 0) >= 8 and fraction >= .6
        rows.append(dict(stage=8, seed=int(row.seed), rank=int(row['rank']), params_file=str(directory/'params.json'),
            origin_params_file=row.params_file, training_trades=int(row.training_trades), training_profit=float(row.training_profit),
            development_profit=float(row.development_profit), development_trades=int(row.development_trades),
            development_drawdown=float(row.development_drawdown), range_profit_factor=float(row.range_profit_factor),
            doubled_cost_profit=stress['total_profit_percent'], neighbor_positive_fraction=fraction,
            neighbor_median_profit=neighbor.get('median_net_return_percent'), development_checks_pass=bool(qualified)))
        # Candidates are ordered by development return: the first one passing
        # fixed cost/neighborhood gates is the best eligible return in this pool.
        if qualified:
            break
    dump(CAMPAIGN/'candidate_reviews/summary.json', rows)
    pd.DataFrame(rows).to_csv(CAMPAIGN/'candidate_reviews/summary.csv', index=False)
    qualified = [row for row in rows if row['development_checks_pass']]
    if final:
        dump(CAMPAIGN/'candidate_reviews/final_development_selection.json', {
            'chosen': qualified[0] if qualified else None,
            'rule': 'Top development net profit subject to positive doubled-cost result, >=8 one-axis neighbors, >=60% positive neighbors; training/validation eligibility frozen separately.',
            'holdout_read': False, 'no_qualified_candidate': not bool(qualified)})
    print(pd.DataFrame(rows).to_string(index=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--final', action='store_true')
    args = parser.parse_args()
    initialize()
    review(args.final)
