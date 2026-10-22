"""Check engine stop receipts against the price box recorded at entry."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from tools.research.range_evaluate import WINDOWS
from strategies.range_reversion import strategy as plugin


def audit(stage, seed, window='validation'):
    directory = CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'
    tune = json.loads((directory/'best_params.json').read_text(encoding='utf-8'))
    result = plugin.run({**tune, 'optimize': True}, *WINDOWS[window], trace=True)
    opened, rows = {}, []
    for event in result['events']:
        if event['kind'] == 'open':
            if 'range_lower' not in event['signal']:
                continue
            signal, stop = event['signal'], event['stop']
            inside = (stop > signal['range_lower'] if event['side'] == 'long'
                      else stop < signal['range_upper'])
            opened[event['trade_id']] = {'side': event['side'], 'stop_inside_signal_box': bool(inside),
                'range_lower': signal['range_lower'], 'range_upper': signal['range_upper'],
                'initial_stop': stop, 'entry_price': event['price']}
        elif event['kind'] == 'close' and event['trade_id'] in opened:
            entry = opened.pop(event['trade_id'])
            rows.append({**entry, 'trade_id': event['trade_id'], 'exit_reason': event['reason'],
                         'net_pnl': event['result']['profit']})
    summary = dict(stage=stage, seed=seed, window=window, closed_trades=len(rows),
        stops_inside_box=sum(row['stop_inside_signal_box'] for row in rows),
        losing_stops_inside_box=int(sum(row['stop_inside_signal_box'] and row['net_pnl'] < 0 for row in rows)),
        interpretation='A stop inside the range does not require a range breakout. This audit describes receipts, not hypothetical replacement PnL.')
    dump(directory/f'stop_audit_{window}.json', summary)
    import pandas as pd
    pd.DataFrame(rows).to_csv(directory/f'stop_audit_{window}.csv', index=False)
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--window', choices=['validation', 'development'], default='validation')
    args = parser.parse_args()
    initialize()
    audit(args.stage, args.seed, args.window)
