"""Count prior support/resistance test episodes on historical engine receipts."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from tools.research.range_evaluate import WINDOWS
from strategies.range_reversion import strategy as plugin


def episodes(mask):
    return int(np.count_nonzero(mask & np.r_[True, ~mask[:-1]]))


def audit(stage, seed, window):
    directory = CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'
    tune = json.loads((directory/'best_params.json').read_text(encoding='utf-8'))
    result = plugin.run({**tune, 'optimize': True}, *WINDOWS[window], trace=True)
    frame = pd.read_csv(plugin.DATA_FILE, usecols=['Open time', 'High', 'Low'])
    first = int(np.searchsorted(pd.to_datetime(frame['Open time']).to_numpy(), np.datetime64(WINDOWS[window][0])))
    period = tune.get('box_period', 192)
    opened, rows = {}, []
    for event in result['events']:
        if event['kind'] == 'open':
            i = first+event['signal']['bar']
            history = frame.iloc[i-period:i]
            lower, upper = event['signal']['range_lower'], event['signal']['range_upper']
            width = upper-lower
            lower_tests = episodes(history.Low.to_numpy() <= lower+.1*width)
            upper_tests = episodes(history.High.to_numpy() >= upper-.1*width)
            opened[event['trade_id']] = dict(lower_tests=lower_tests, upper_tests=upper_tests,
                tested_both_edges=lower_tests >= 2 and upper_tests >= 2)
        elif event['kind'] == 'close':
            rows.append({**opened.pop(event['trade_id']), 'net_pnl': event['result']['profit'],
                         'trade_id': event['trade_id'], 'side': event['side']})
    summary = {'stage': stage, 'seed': seed, 'window': window,
        'groups': {str(gate): {'trades': sum(row['tested_both_edges'] == gate for row in rows),
                               'receipt_net_pnl_sum': float(sum(row['net_pnl'] for row in rows if row['tested_both_edges'] == gate))}
                   for gate in (True, False)},
        'interpretation': 'Only prior bars define level tests. Retrospective grouping of actual receipts is not a full backtest of a filtered strategy.'}
    dump(directory/f'level_audit_{window}.json', summary)
    pd.DataFrame(rows).to_csv(directory/f'level_audit_{window}.csv', index=False)
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--window', choices=['validation', 'development'], default='development')
    args = parser.parse_args()
    initialize()
    audit(args.stage, args.seed, args.window)
