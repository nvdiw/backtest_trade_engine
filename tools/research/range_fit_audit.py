"""Describe entry-time AR(1) fits on historical engine receipts, not new PnL."""
import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from tools.research.range_evaluate import WINDOWS
from strategies.range_reversion import strategy as plugin


def audit(stage, seed, window):
    directory = CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'
    tune = json.loads((directory/'best_params.json').read_text(encoding='utf-8'))
    result = plugin.run({**tune, 'optimize': True}, *WINDOWS[window], trace=True)
    frame = pd.read_csv(plugin.DATA_FILE, usecols=['Open time', 'Close'])
    first = int(np.searchsorted(pd.to_datetime(frame['Open time']).to_numpy(), np.datetime64(WINDOWS[window][0])))
    close = frame.Close.to_numpy()
    period = tune.get('box_period', 192)
    opened, rows = {}, []
    for event in result['events']:
        if event['kind'] == 'open':
            i = first+event['signal']['bar']
            prices = close[i-period-1:i]
            x, y = prices[:-1], np.diff(prices)
            design = np.column_stack((np.ones(len(x)), x))
            intercept, beta = np.linalg.lstsq(design, y, rcond=None)[0]
            residual = y-design@np.array([intercept, beta])
            denominator = np.sum((x-x.mean())**2)
            se = math.sqrt(np.sum(residual**2)/(len(x)-2)/denominator) if denominator > 0 else float('nan')
            tstat = float(beta/se) if se > 0 else None
            phi = 1+beta
            half_life = math.log(.5)/math.log(phi) if 0 < phi < 1 else None
            mean = float(-intercept/beta) if beta < 0 else None
            ahead = (mean is not None and (mean > event['signal']['signal_close'] if event['side'] == 'long'
                                          else mean < event['signal']['signal_close']))
            strong_fit = bool(tstat is not None and tstat <= -2.5 and half_life is not None and half_life <= 48 and ahead)
            opened[event['trade_id']] = dict(tstat=tstat, half_life=half_life, fitted_mean=mean,
                                             heuristic_fit_gate=strong_fit)
        elif event['kind'] == 'close':
            rows.append({**opened.pop(event['trade_id']), 'net_pnl': event['result']['profit'],
                         'trade_id': event['trade_id'], 'side': event['side']})
    summary = {'stage': stage, 'seed': seed, 'window': window, 'fit_period': period,
        'groups': {str(gate): {'trades': sum(row['heuristic_fit_gate'] == gate for row in rows),
                               'receipt_net_pnl_sum': float(sum(row['net_pnl'] for row in rows if row['heuristic_fit_gate'] == gate))}
                   for gate in (True, False)},
        'interpretation': 'Entry features use only earlier closes. Grouped historical receipts are retrospective diagnostics, not a backtest of a filtered strategy. A t-score threshold here is a heuristic, not an ADF p-value or a stationarity proof.',
        'references': ['https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.adfuller.html',
                       'https://www.statsmodels.org/stable/tsa.html']}
    dump(directory/f'fit_audit_{window}.json', summary)
    pd.DataFrame(rows).to_csv(directory/f'fit_audit_{window}.csv', index=False)
    print(json.dumps(summary), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--window', choices=['validation', 'development'], default='development')
    args = parser.parse_args()
    initialize()
    audit(args.stage, args.seed, args.window)
