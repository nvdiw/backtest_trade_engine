"""Explicit, valid one-axis perturbations and conservative finalist penalties."""
import json
import math
import random
import statistics

EXECUTION_COST_KEYS = frozenset(('fee_rate', 'slippage_rate', 'funding_rate_per_8h',
                               'maintenance_margin_rate', 'liquidation_fee_rate'))


def stability_neighbors(params, grid, adapter, base=None, importance=None, interactions=(), limit=8, seed=42):
    """Adjacent legal values, including coupled perturbations of influential keys."""
    base = base or {}
    importance = importance or {}
    rng = random.Random(seed)
    keys = [k for k, values in grid.items() if len(values) > 1 and params.get(k) in values]
    rng.shuffle(keys)
    keys.sort(key=lambda k: importance.get(k, {}).get('weight', 0.), reverse=True)
    proposals, seen = [], {json.dumps(params, sort_keys=True)}

    def accept(changes):
        candidate = {**params, **changes}
        canonical = adapter.canonicalize_candidate({**base, **candidate}, {**base, **params})
        candidate = {k: canonical.get(k, candidate[k]) for k in grid}
        signature = json.dumps(candidate, sort_keys=True)
        if (signature not in seen and all(candidate[k] in grid[k] for k in grid)
                and adapter.validate_candidate({**base, **candidate})):
            seen.add(signature)
            proposals.append(candidate)

    def adjacent(k):
        values = list(grid[k])
        index = values.index(params[k])
        return [values[i] for i in (index - 1, index + 1) if 0 <= i < len(values)]

    for key in keys:
        for value in adjacent(key):
            accept({key: value})
        if len(proposals) >= max(1, limit // 2):
            break
    pairs = [tuple(r['parameters']) for r in interactions if len(r.get('parameters', [])) == 2
             and all(k in keys for k in r['parameters'])]
    pairs += list(zip(keys[:16], keys[1:17]))
    for a, b in pairs:
        for av in adjacent(a):
            for bv in adjacent(b):
                accept({a: av, b: bv})
                if len(proposals) >= limit:
                    return proposals[:limit]
    for key in keys:
        for value in adjacent(key):
            accept({key: value})
        if len(proposals) >= limit:
            break
    return proposals[:limit]


def execution_cost_cases(declared, effective):
    """At most two supported, genuinely adverse execution-only scenarios."""
    cases, seen = [], set()
    for name, values in declared.items():
        if not values:
            continue
        if not set(values) <= EXECUTION_COST_KEYS:
            raise ValueError('Auto cost scenarios may only change execution costs')
        overrides = {}
        for key, value in values.items():
            if key not in effective:
                continue
            current = float(effective[key])
            value = float(value)
            if not math.isfinite(value) or not math.isfinite(current) or value < 0 or current < 0:
                raise ValueError('Execution costs must be finite and nonnegative')
            overrides[key] = max(value, current)
        if overrides and any(v > float(effective[k]) for k, v in overrides.items()):
            costs = {k: float(v) for k, v in effective.items() if k in EXECUTION_COST_KEYS}
            costs.update(overrides)
            signature = tuple(sorted(costs.items()))
            if signature in seen:
                continue
            seen.add(signature)
            cases.append(dict(name=name, overrides=overrides, effective_costs=costs))
        if len(cases) == 2:
            break
    return cases


def robustness_evidence(center, neighbors, costs):
    """Unknown/failed measurements lower confidence, never invent a zero return."""
    from optimizer_learning import _finite_number, _record_comparable_score, monthly_stability_evidence
    from economic_targets import DEFAULT_TARGETS, economic_evidence
    from evaluation_termination import hard_rejected
    center_score = _record_comparable_score(center)
    valid = [r for r in neighbors if not r.get('error') and _record_comparable_score(r) is not None]
    scores = [_record_comparable_score(r) for r in valid]
    neighborhood = neighbor_evidence(center_score, scores, len(neighbors)) if center_score is not None else dict(
        neighbor_status='FAILED', neighbor_penalty=50., neighbor_coverage=0.)
    neighbor_penalty = min(30., .25 * neighborhood['neighbor_penalty'])
    scenarios, hard_failure, cost_drops = [], False, []
    baseline_costs = {k: v for k, v in (center.get('params') or {}).items() if k in EXECUTION_COST_KEYS}
    environments = {tuple(sorted(case.get('effective_costs', {**baseline_costs, **case['overrides']}).items()))
                    for case, _ in costs}
    complete_costs = len(costs) == 2 and len(environments) == 2
    all_qualified = complete_costs
    for case, row in costs:
        result = row.get('result') or {}
        profit, dd, trades, liqs = [_finite_number(result.get(k)) for k in
                                  ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'liquidations')]
        observed = not row.get('error') and all(v is not None for v in (profit, dd, trades, liqs))
        qualified = observed and economic_evidence(result)['economic_qualified']
        all_qualified = all_qualified and qualified
        hard = bool(observed and (profit <= 0 or abs(dd) > DEFAULT_TARGETS.maximum_drawdown_percent
                                 or trades <= 0 or liqs > 0 or hard_rejected(row)))
        hard_failure = hard_failure or hard
        score = _record_comparable_score(row)
        cost_drops.append(min(30., max(0., center_score - score) * .25)
                          if center_score is not None and score is not None else 30.)
        scenarios.append(dict(name=case['name'], overrides=case['overrides'], candidate_id=row['candidate_id'],
            observed=observed, qualified=qualified, hard_failure=hard, score=score, error=row.get('error'),
            net_return_percent=profit, maximum_drawdown=dd, monthly_stability=monthly_stability_evidence(result)))
    complete_neighbors = len(valid) == len(neighbors)
    qualified_neighbors = sum(economic_evidence(r.get('result') or {})['economic_qualified'] for r in valid)
    qualified_ratio = qualified_neighbors / len(neighbors) if neighbors else 1.
    center_good = center_score is not None and not center.get('error') and not hard_rejected(center)
    cost_penalty = max(cost_drops) if cost_drops else 20.
    status = ('PASS' if center_good and complete_neighbors and qualified_ratio >= .75 and all_qualified and not hard_failure else
              'FAIL' if hard_failure else 'WATCH')
    return dict(status=status, hard_failure=hard_failure, penalty=neighbor_penalty + cost_penalty,
        neighborhood=neighborhood, cost_scenarios=scenarios,
        neighbor_qualified_ratio=qualified_ratio,
        cost_status='MEASURED' if complete_costs else 'INCOMPLETE' if costs else 'UNAVAILABLE',
        scope='development sensitivity and execution robustness; not independent Holdout')


def parameter_neighbors(params, grid, adapter, limit=24, seed=42):
    proposals, seen = [], set()
    for key, values in grid.items():
        values = list(values)
        current = params.get(key)
        if len(values) < 2 or current not in values:
            continue
        index = values.index(current)
        for other in (index - 1, index + 1):
            if not 0 <= other < len(values):
                continue
            proposal = {**params, key: values[other]}
            if not adapter.validate_candidate(proposal):
                continue
            canonical = adapter.canonicalize_candidate(proposal, params)
            if all(canonical.get(k) == params.get(k) for k in grid):
                continue
            signature = json.dumps(canonical, sort_keys=True)
            if signature not in seen:
                seen.add(signature)
                proposals.append(canonical)
    # Stable across process order; randomized order avoids favoring early keys.
    random.Random(seed).shuffle(proposals)
    return proposals[:max(0, limit)]


def neighbor_evidence(center_score, scores, requested):
    valid = [float(v) for v in scores if v is not None and math.isfinite(float(v))]
    coverage = len(valid) / requested if requested else 1.
    if not requested:
        return dict(neighbor_status='NOT_APPLICABLE', neighbor_count=0,
            neighbor_coverage=1., neighbor_penalty=0., neighbor_adjusted_score=center_score)
    median = statistics.median(valid) if valid else None
    lower = statistics.mean(sorted(valid)[:max(1, math.ceil(len(valid) / 4))]) if valid else None
    penalty = (0.5 * max(0., center_score - median) + .25 * max(0., center_score - lower)
               if valid else 50.) + 20 * (1 - coverage)
    return dict(neighbor_status='MEASURED' if valid else 'FAILED', neighbor_count=len(valid),
        neighbor_requested=requested, neighbor_coverage=coverage,
        neighbor_median_score=median, neighbor_lower_quarter_score=lower,
        neighbor_penalty=penalty, neighbor_adjusted_score=center_score - penalty)
