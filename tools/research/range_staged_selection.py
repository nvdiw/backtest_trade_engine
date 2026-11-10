"""Prospective range-priority research ranking; never a trading ledger.

Use already-settled regime PnL from engine receipts. These contributions are
not returns of a separately executed range-only portfolio or an independent
holdout. The original global rank remains the secondary criterion.
"""
import math


def range_priority(train, validation, initial_balance, original_rank):
    cash = float(initial_balance)
    if not math.isfinite(cash) or cash<=0:
        raise ValueError('Initial balance must be positive and finite')
    groups = [r.get('regime_groups',{}).get('range',{}) for r in (train,validation)]
    amounts = [float(g.get('net_pnl',0.)) for g in groups]
    counts = [int(g.get('trades',0)) for g in groups]
    if not all(math.isfinite(v) for v in amounts) or min(counts)<0:
        raise ValueError('Range attribution must contain finite PnL and valid counts')
    support = min(1.,counts[0]/100,counts[1]/30)
    activity = min(1.,train['closed_trades']/600,validation['closed_trades']/100)
    eligible = bool(original_rank[0] and min(amounts)>0 and min(counts)>0)
    contribution = min(amounts[0]/cash/7,amounts[1]/cash)*100
    score = contribution*support*activity
    return dict(selection_policy='range_priority_v1',
        both_range_positive_and_risk_valid=eligible,
        range_training_net_pnl=amounts[0],range_validation_net_pnl=amounts[1],
        range_training_trades=counts[0],range_validation_trades=counts[1],
        range_sample_support=support,range_selection_score=score,
        rank=[int(eligible),score if eligible else original_rank[1],
              original_rank[1],original_rank[2],activity,original_rank[-1]])
