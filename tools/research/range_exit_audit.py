"""Diagnose target touches without changing the historical execution ledger."""
import argparse
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from tools.research.range_evaluate import WINDOWS
from strategies.range_reversion import strategy as plugin


def audit(stage, seed, window):
    directory = CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'
    tune = json.loads((directory/'best_params.json').read_text(encoding='utf-8'))
    start, end = WINDOWS[window]
    result = plugin.run({**tune, 'optimize': True}, start, end, trace=True)
    frame = pd.read_csv(plugin.DATA_FILE, usecols=['Open time', 'High', 'Low'])
    times = pd.to_datetime(frame['Open time'])
    frame = frame[(times >= start) & (times < end)].reset_index(drop=True)
    opened, rows = {}, []
    for event in result['events']:
        if event['kind'] == 'open':
            opened[event['trade_id']] = event
        elif event['kind'] == 'close':
            entry = opened.pop(event['trade_id'])
            if not tune.get('use_box_entry'):
                continue
            target = entry['signal']['range_middle']
            # Exclude the close candle: intrabar stop/target order is unknown.
            bars = frame.iloc[entry['bar']:event['bar']]
            target_touched = bool((bars.High >= target).any() if entry['side'] == 'long'
                                  else (bars.Low <= target).any())
            rows.append(dict(trade_id=entry['trade_id'], target_touched_before_close_candle=target_touched,
                             exit_reason=event['reason'], net_pnl=event['result']['profit']))
    summary = dict(stage=stage, seed=seed, window=window, trades=len(rows),
        losing_trades=int(sum(row['net_pnl'] < 0 for row in rows)),
        losing_trades_with_prior_target_touch=int(sum(row['net_pnl'] < 0 and row['target_touched_before_close_candle'] for row in rows)),
        interpretation='Diagnostic only. A touched target would need a pre-existing protective target order; never substitute hypothetical PnL for engine results.')
    dump(directory/f'exit_audit_{window}.json', summary)
    pd.DataFrame(rows).to_csv(directory/f'exit_audit_{window}.csv', index=False)
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--seed', type=int, default=11)
    parser.add_argument('--window', choices=['validation', 'development'], default='validation')
    args = parser.parse_args()
    initialize()
    audit(args.stage, args.seed, args.window)
