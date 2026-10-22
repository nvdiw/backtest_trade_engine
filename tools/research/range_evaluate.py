"""Attribute shared-engine trades to fixed, causal daily market regimes."""
import argparse
from collections import defaultdict
from dataclasses import asdict
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, SEEDS, initialize, dump
from strategies.range_reversion import strategy as plugin
from indicators import adx_wilder

WINDOWS = {
    'train': ('2020-01-01', '2024-01-01'),
    'validation': ('2024-01-01', '2025-01-01'),
    'development': ('2025-01-01', '2026-01-01'),
    'holdout': ('2026-01-01', '2026-10-01'),
}


def regime_labels():
    target = CAMPAIGN/'causal_daily_regimes.csv'
    if target.exists():
        return pd.read_csv(target, index_col=0)['regime'].to_dict()
    frame = pd.read_csv(plugin.DATA_FILE, usecols=['Open time', 'High', 'Low', 'Close'])
    frame.index = pd.to_datetime(frame.pop('Open time'))
    daily = frame.resample('1D').agg({'High': 'max', 'Low': 'min', 'Close': 'last'})
    efficiency = daily.Close.diff(20).abs()/daily.Close.diff().abs().rolling(20).sum()
    adx = pd.Series(adx_wilder(daily.High.to_numpy(), daily.Low.to_numpy(),
                              daily.Close.to_numpy(), 14), index=daily.index)
    # Today's label is fixed before its first candle opens.
    efficiency, adx = efficiency.shift(1), adx.shift(1)
    daily['efficiency_20d_previous_close'] = efficiency
    daily['adx_14d_previous_close'] = adx
    daily['regime'] = np.select([
        efficiency.isna() | adx.isna(),
        (efficiency <= .25) & (adx <= 25),
        (efficiency >= .40) | (adx >= 30),
    ], ['unknown', 'range', 'trend'], default='transition')
    daily.index = daily.index.strftime('%Y-%m-%d')
    daily.to_csv(target)
    return daily.regime.to_dict()


def evaluate(tune, start, end, labels, output):
    result = plugin.run({**tune, 'optimize': True}, start, end, trace=True)
    groups = defaultdict(lambda: dict(trades=0, wins=0, net_pnl=0., gross_pnl=0., fees_and_funding=0., win_sum=0., loss_sum=0.))
    opened, trades = {}, []
    for event in result.pop('events'):
        if event['kind'] == 'open':
            opened[event['trade_id']] = event
        elif event['kind'] == 'close':
            entry = opened.pop(event['trade_id'], None)
            if entry is None:
                raise AssertionError('Every close requires a matching engine open receipt')
            pnl, fees = float(event['result']['profit']), float(event['result']['total_fee'])
            regime = labels.get(entry['execution_time'][:10], 'unknown')
            trade = dict(trade_id=event['trade_id'], side=event['side'],
                entry_time=entry['execution_time'], close_time=event['execution_time'],
                entry_regime=regime, exit_reason=event['reason'], net_pnl=pnl,
                fees_and_funding=fees, gross_pnl=pnl+fees, leverage=entry['position']['leverage'])
            if trade['leverage'] != 5:
                raise AssertionError('Every trade must use leverage five')
            trades.append(trade)
            for key in (regime, 'all', 'side_'+trade['side'], 'exit_'+trade['exit_reason']):
                group = groups[key]
                group['trades'] += 1
                group['wins'] += int(pnl > 0)
                group['net_pnl'] += pnl
                group['gross_pnl'] += pnl+fees
                group['fees_and_funding'] += fees
                group['win_sum'] += max(0., pnl)
                group['loss_sum'] += max(0., -pnl)
    for group in groups.values():
        group['profit_factor'] = group['win_sum']/group['loss_sum'] if group['loss_sum'] else None
    keep = ['final_balance', 'total_profit_percent', 'maximum_drawdown', 'closed_trades',
            'profit_factor', 'score', 'win_rate', 'monthly_returns', 'monthly_return_months',
            'economic_qualified', 'diagnostics', 'liquidations', 'total_fee']
    summary = {key: result[key] for key in keep if key in result}
    summary.update(start=start, end=end, parameters=asdict(plugin.build_strategy_config(tune)),
                   regime_groups=dict(groups), open_terminal_positions=len(opened))
    dump(output, summary)
    pd.DataFrame(trades).to_csv(output.with_suffix('.trades.csv'), index=False)
    return summary


def evaluate_stage(stage, windows):
    labels = regime_labels()
    directory = CAMPAIGN/f'stage_{stage:02d}'
    rows = []
    for seed in SEEDS:
        out = directory/f'seed_{seed}'
        tune = json.loads((out/'best_params.json').read_text(encoding='utf-8'))
        for name in windows:
            target = out/f'evaluate_{name}.json'
            summary = (json.loads(target.read_text(encoding='utf-8')) if target.exists()
                       else evaluate(tune, *WINDOWS[name], labels, target))
            range_group = summary['regime_groups'].get('range', {})
            row = dict(stage=stage, seed=seed, window=name,
                profit_percent=summary['total_profit_percent'], max_dd=summary['maximum_drawdown'],
                trades=summary['closed_trades'], profit_factor=summary['profit_factor'], score=summary['score'],
                range_trades=range_group.get('trades', 0), range_net_pnl=range_group.get('net_pnl', 0),
                range_profit_factor=range_group.get('profit_factor'))
            rows.append(row)
            print(json.dumps(row), flush=True)
    pd.DataFrame(rows).to_csv(directory/'comparison.csv', index=False)
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--windows', nargs='+', choices=WINDOWS, default=['validation', 'development'])
    args = parser.parse_args()
    if 'holdout' in args.windows:
        raise ValueError('Use the separately frozen final evaluation for the sealed holdout')
    initialize()
    evaluate_stage(args.stage, args.windows)
