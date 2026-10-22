"""Diagnostics between the two focused phases, never alternative accounting."""
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_focused_evolution import CAMPAIGN, initialize, read, dump, WINDOWS, audit
from strategies.range_reversion import strategy as plugin


def inspect_retracements():
    initialize()
    parents = read(CAMPAIGN/'stage_A/continued_parents.json')
    evidence = []
    for parent in parents[:3]:
        cfg = plugin.build_strategy_config({**parent['params'], 'optimize': True})
        job = plugin.prepare_backtest(cfg, *WINDOWS['validation'], trace=True)
        market = job.features['market']
        result = job.run(plugin.create_strategy(cfg))
        opened, rows = {}, []
        for event in result['events']:
            if event['kind'] == 'open':
                opened[event['trade_id']] = event
            elif event['kind'] == 'close':
                entry = opened.pop(event['trade_id'])
                start, end = entry['bar'], event['bar']
                distance = entry['initial_distance']
                # Exclude the closing bar entirely: its path or post-open
                # high/low cannot establish an earlier target opportunity.
                favorable = (np.max(market['high_prices'][start:end])-entry['price']
                    if event['side'] == 'long' and end > start else
                    entry['price']-np.min(market['low_prices'][start:end])
                    if end > start else 0.)
                rows.append(dict(trade_id=entry['trade_id'], side=entry['side'],
                    entry_bar=start, close_bar=end, exit_reason=event['reason'],
                    net_pnl=event['result']['profit'],
                    maximum_favorable_r_before_close_bar=float(max(0., favorable/distance))))
        negative = [row for row in rows if row['net_pnl'] < 0]
        item = dict(parent_key=parent['key'], validation_return=result['total_profit_percent'],
            trades=result['closed_trades'], losing_trades=len(negative),
            losing_trades_previously_reached_half_R=int(sum(row['maximum_favorable_r_before_close_bar'] >= .5 for row in negative)),
            losing_trades_previously_reached_three_quarter_R=int(sum(row['maximum_favorable_r_before_close_bar'] >= .75 for row in negative)),
            losing_trades_previously_reached_one_R=int(sum(row['maximum_favorable_r_before_close_bar'] >= 1 for row in negative)),
            warning='Opportunity diagnostic only, not hypothetical profit. Earlier target changes later entries and costs; use full engine replay. Closing-bar high/low excluded.',
            trade_observations=rows)
        evidence.append(item)
        print(json.dumps({k:v for k,v in item.items() if k != 'trade_observations'}), flush=True)
    dump(CAMPAIGN/'stage_A/retracement_diagnostics.json', evidence)
    dump(CAMPAIGN/'change_decision.json', dict(
        previous_rule='Oscillator mode closes at a completed-candle mean crossing, filled at next open; ATR stop and time exit already active.',
        proposed_single_change='Enable existing engine RiskOrder protective take_profit_r in oscillator mode, retaining mean/time exits and stop-first collision handling. Target=0 remains exact legacy behavior.',
        rationale='Capture a bounded favorable excursion intrabar rather than waiting for mean close/next open; assess full-path consequences with eight continued optimizations.',
        target_domain=[.5, .75, 1., 1.5], source='Top three stage-A parents; validation-only retracement diagnostics',
        use_2026_to_choose_change=False, engine_changes_required=False,
        carry_forward_parent_keys=[p['key'] for p in parents]))
    audit()


if __name__ == '__main__':
    inspect_retracements()
