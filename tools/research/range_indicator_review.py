"""Frozen training shortlist, active validation, cost/neighborhood checks."""
import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_indicator_campaign import CAMPAIGN, initialize, audit
from tools.research.range_campaign import SEEDS, dump, sha
from tools.research.range_evaluate import evaluate
from strategies.range_reversion.config import build_strategy_config


def identity(params):
    params = asdict(build_strategy_config(params))
    params['optimize'] = False
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:16], params


def labels():
    old = ROOT/'outputs/range_reversion/campaign_20261021/causal_daily_regimes.csv'
    target = CAMPAIGN/'causal_daily_regimes.csv'
    if not target.exists():
        target.write_bytes(old.read_bytes())
    return pd.read_csv(target, index_col=0).regime.to_dict()


def shortlist(stage, partial=False):
    directory = CAMPAIGN/f'stage_{stage:02d}'
    target = directory/('partial_training_shortlist.json' if partial else 'training_shortlist.json')
    if target.exists() and not partial:
        return json.loads(target.read_text(encoding='utf-8'))
    candidates = {}
    columns = ['test_index', 'total_profit_percent', 'closed_trades', 'maximum_drawdown',
               'parameters_json', 'result_json', 'error']
    for seed in SEEDS:
        out = directory/f'seed_{seed}'
        if not (out/'completed.json').exists():
            if partial:
                continue
            raise ValueError('Complete all five optimizer runs before reviewing a stage')
        rows = pd.read_csv(out/'optimization_results.csv', usecols=columns)
        rows = rows[rows.error.isna() & (rows.closed_trades >= 250) & (rows.maximum_drawdown >= -25)]
        rows = rows.sort_values('total_profit_percent', ascending=False).head(12)
        for _, row in rows.iterrows():
            key, params = identity(json.loads(row.parameters_json))
            candidates.setdefault(key, dict(key=key, params=params, training_result=json.loads(row.result_json),
                source=dict(stage=stage, seed=seed, test_index=int(row.test_index), method='training_return_shortlist')))
        for item in json.loads((out/'validation_results.json').read_text(encoding='utf-8')):
            key, params = identity(item['params'])
            candidates.setdefault(key, dict(key=key, params=params,
                source=dict(stage=stage, seed=seed, test_index=item.get('index'), method='shared_optimizer_validation_shortlist')))
    result = list(candidates.values())
    dump(target, result)
    return result


def review(stage, partial=False):
    regimes, rows = labels(), []
    for candidate in shortlist(stage, partial):
        root = CAMPAIGN/'candidates'/candidate['key']
        dump(root/'params.json', candidate['params'])
        target = root/'validation_2025.json'
        result = (json.loads(target.read_text(encoding='utf-8')) if target.exists() else
                  evaluate(candidate['params'], '2025-01-01', '2026-01-01', regimes, target))
        group = result['regime_groups'].get('range', {})
        row = dict(key=candidate['key'], stage=stage, source=candidate['source'],
            net_return=result['total_profit_percent'], trades=result['closed_trades'],
            drawdown=result['maximum_drawdown'], profit_factor=result['profit_factor'],
            range_trades=group.get('trades', 0), range_pnl=group.get('net_pnl', 0),
            range_profit_factor=group.get('profit_factor'), activity_qualified=result['closed_trades'] >= 100)
        rows.append(row)
        print(json.dumps(row), flush=True)
    rows.sort(key=lambda row: (row['activity_qualified'], row['net_return']), reverse=True)
    prefix = 'partial_' if partial else ''
    dump(CAMPAIGN/f'stage_{stage:02d}/{prefix}validation_comparison.json', rows)
    pd.DataFrame(rows).drop(columns=['source']).to_csv(CAMPAIGN/f'stage_{stage:02d}/{prefix}validation_comparison.csv', index=False)
    return rows


def robustness(stages):
    rows = [row for stage in stages for row in json.loads(
        (CAMPAIGN/f'stage_{stage:02d}/validation_comparison.json').read_text(encoding='utf-8'))]
    unique = {row['key']: row for row in rows}
    ranked = sorted(unique.values(), key=lambda row: (row['activity_qualified'], row['net_return']), reverse=True)
    # Freeze the order before doubled-cost / neighboring parameter observations.
    target = CAMPAIGN/'robustness_order.json'
    if target.exists():
        assert json.loads(target.read_text(encoding='utf-8')) == ranked
    else:
        dump(target, ranked)
    regimes, observations = labels(), []
    for row in ranked[:5]:
        root = CAMPAIGN/'candidates'/row['key']
        params = json.loads((root/'params.json').read_text(encoding='utf-8'))
        source = row['source']
        training_file = CAMPAIGN/f"stage_{source['stage']:02d}"/f"seed_{source['seed']}"/'optimization_results.csv'
        training_rows = pd.read_csv(training_file, usecols=['test_index', 'total_profit_percent', 'closed_trades', 'maximum_drawdown'])
        training_row = training_rows[training_rows.test_index == source['test_index']]
        training = (dict(net_return=float(training_row.iloc[0].total_profit_percent),
                         trades=int(training_row.iloc[0].closed_trades),
                         drawdown=float(training_row.iloc[0].maximum_drawdown)) if len(training_row) else None)
        costs = {**params, **{name: params[name]*2 for name in
                 ('fee_rate', 'slippage_rate', 'funding_rate_per_8h')}}
        path = root/'validation_2025_double_cost.json'
        cost_result = (json.loads(path.read_text(encoding='utf-8')) if path.exists() else
                       evaluate(costs, '2025-01-01', '2026-01-01', regimes, path))
        grid = json.loads((CAMPAIGN/f"stage_{row['stage']:02d}/grid.json").read_text(encoding='utf-8'))
        neighbors = []
        for name in ('bb_period', 'stop_atr_mult', 'stoch_period', 'stoch_extreme',
                     'entry_band_fraction', 'chop_period', 'min_choppiness'):
            if name not in grid or len(grid[name]) < 2 or params[name] not in grid[name]:
                continue
            values = sorted(grid[name])
            index = values.index(params[name])
            for adjacent in (index-1, index+1):
                if not 0 <= adjacent < len(values):
                    continue
                value = values[adjacent]
                path = root/'neighbors'/f'{name}_{value}.json'
                result = (json.loads(path.read_text(encoding='utf-8')) if path.exists() else
                          evaluate({**params, name: value}, '2025-01-01', '2026-01-01', regimes, path))
                neighbors.append(dict(parameter=name, value=value, net_return=result['total_profit_percent'],
                                      trades=result['closed_trades'], drawdown=result['maximum_drawdown']))
        positives = sum(item['net_return'] > 0 for item in neighbors)
        positive_ratio = positives/len(neighbors) if neighbors else 0
        observation = dict(**row, training_evidence=training, double_cost_return=cost_result['total_profit_percent'],
            neighbors=neighbors, positive_neighbor_ratio=positive_ratio,
            median_neighbor_return=float(np.median([item['net_return'] for item in neighbors])) if neighbors else None,
            robust_validation_pass=bool(row['activity_qualified'] and row['net_return'] >= 8
                and row['drawdown'] >= -15 and row['range_pnl'] > 0
                and (row['range_profit_factor'] or 0) >= 1.2
                and cost_result['total_profit_percent'] > 0 and positive_ratio >= .6))
        observations.append(observation)
        dump(root/'robustness.json', observation)
        print(json.dumps({k: v for k, v in observation.items() if k != 'neighbors'}), flush=True)
    dump(CAMPAIGN/'robustness_comparison.json', observations)
    passed = [row for row in observations if row['robust_validation_pass']]
    selected = (passed or observations)[0]
    dump(CAMPAIGN/'selection_before_secondary_check.json', dict(
        selected=selected, status='research_candidate' if not passed else 'validation_pass',
        independent_holdout=False, selection_rule='First robust pass by frozen validation order; otherwise best active diagnostic candidate, explicitly unqualified',
        params_sha256=sha(CAMPAIGN/'candidates'/selected['key']/'params.json')))
    return selected


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=int)
    parser.add_argument('--partial', action='store_true', help='Evaluate completed seeds; never publish a final stage comparison')
    parser.add_argument('--robustness', nargs='+', type=int)
    args = parser.parse_args()
    initialize()
    if args.stage:
        review(args.stage, args.partial)
    if args.robustness:
        robustness(args.robustness)
    audit()
