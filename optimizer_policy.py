"""Selection constraints; these never alter strategy signals or position sizing."""
import math

from optimizer_evidence import DIRECTIONAL_MIN_TRADES, finite

MONTH_DAYS = 365.25 / 12


def resolve_sample_policy(adapter=None, minimum_per_month=None, directional_per_month=None):
    """Generic annual reference -> strategy metadata -> explicit CLI rate."""
    policy = dict(version=2, mode='duration', minimum_per_month=30/12,
                  directional_per_month=15/12, source='generic_annual_reference')
    if adapter is not None:
        metadata = adapter.research_sample_policy()
        for key in ('minimum_per_month', 'directional_per_month'):
            if key in metadata:
                policy[key] = metadata[key]
                policy['source'] = 'strategy'
    for key, value in [('minimum_per_month', minimum_per_month), ('directional_per_month', directional_per_month)]:
        if value is not None:
            policy[key] = value
            policy['source'] = 'cli'
        if finite(policy[key], None) is None or policy[key] <= 0:
            raise ValueError('Sample rates must be finite and positive')
    return policy


def evaluation_days(result, start=None, end=None):
    from datetime import datetime
    if start is not None and end is not None:
        try:
            days = (datetime.fromisoformat(str(end))-datetime.fromisoformat(str(start))).total_seconds()/86400
            if days > 0:
                return days
        except ValueError:
            pass
    days = finite(result.get('backtest_days'), None)
    return days if days is not None and days > 0 else None


def sample_evidence(result, policy=None, parameters=None, start=None, end=None):
    from optimizer_evidence import directional_evidence
    days = evaluation_days(result, start, end)
    trades = finite(result.get('closed_trades'), None)
    required = side_required = None
    if policy and policy.get('mode') == 'duration' and days is not None:
        required = max(1, math.ceil(days * policy['minimum_per_month']/MONTH_DAYS - 1e-12))
        side_required = max(1, math.ceil(days * policy['directional_per_month']/MONTH_DAYS - 1e-12))
    elif policy and policy.get('mode') == 'fixed':
        required = policy['minimum_trades']
        side_required = policy.get('directional_trades', 30)
    sides = directional_evidence(result, parameters, minimum=side_required) if side_required is not None else {}
    ratios = ([trades/required] if trades is not None and required else [])
    ratios.extend(item['trades']/side_required for item in sides.values()
                  if item['status'] != 'DISABLED' and item['trades'] is not None)
    missing = trades is None or required is None or any(v['status'] == 'MISSING' for v in sides.values())
    ratio = min(ratios, default=0)
    status = 'INSUFFICIENT' if missing or ratio < .5 else 'MARGINAL' if ratio < 1 else 'SUFFICIENT'
    return dict(sample_status=status, closed_trades=trades, evaluation_days=days,
                trades_per_day=trades/days if trades is not None and days else None,
                trades_per_month=trades*MONTH_DAYS/days if trades is not None and days else None,
                required_trades=required, directional=sides,
                long_required=side_required, short_required=side_required,
                long_actual=finite(result.get('long_trades'), None), short_actual=finite(result.get('short_trades'), None))


def required_directional_trades(strategy, stage_candles, final_candles):
    """Legacy fixed-policy directional gate, scaled over the Final reference."""
    from strategy_adapter import StrategyAdapter, resolve_strategy
    adapter = strategy if isinstance(strategy, StrategyAdapter) else resolve_strategy(strategy)
    if not adapter.optimizer_capability('directional_sample_gate', False):
        return 0
    return max(1, math.ceil(DIRECTIONAL_MIN_TRADES * stage_candles / max(1, final_candles)))


def apply_directional_gate(record, minimum, base_params=None, *, sample=None):
    """Recheck new and resumed evidence identically, retaining raw trade metrics."""
    if record.get('error') or (not minimum and sample is None):
        return record
    params = {**(base_params or {}), **record.get('params', {})}
    result = record.get('result') or {}
    if sample is not None:
        # Consume the shared decision, including missing/disabled directions.
        # Do not turn MARGINAL total coverage into a new directional rule.
        minimum = sample['long_required']
        sides = sample['directional']
        missing = ([side for side, evidence in sides.items()
                    if evidence['status'] not in ('SUFFICIENT', 'DISABLED')]
                   if sides else [side for side in ('long', 'short')
                       if params.get('enable_' + side, params.get(side + '_enabled', True)) is not False])
    else:
        # Saved fixed-policy campaigns keep the original count-only gate.
        missing = [side for side in ('long', 'short')
                   if params.get('enable_' + side, True) is not False
                   and finite(result.get(side + '_trades')) < minimum]
    record['required_directional_trades'] = minimum
    record['insufficient_directions'] = missing
    if missing:
        record['objective_score'] = None
        record['time_normalized_score'] = None
        record['learning_score'] = 0.0
        record['learning_source'] = 'insufficient_directional_trades'
    return record
