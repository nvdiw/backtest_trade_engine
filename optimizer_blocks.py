"""Strategy-neutral parameter blocks with bounded local search and global exploration."""
import math
import copy
import statistics

from optimizer_evidence import profit_evidence


def parameter_blocks(adapter, grid, profiles=None):
    """Use declared groups/profiles, then cover every otherwise unassigned key."""
    mutable = {key for key, values in grid.items() if len(values) > 1}
    declared = getattr(adapter.module, 'OPTIMIZER_PARAMETER_GROUPS', None)
    if declared is None:
        profiles = profiles or {}
        phases = getattr(adapter.module, 'STAGED_PHASES', ())
        declared = {name: tuple(profiles.get(profile, {})) for name, profile in phases}
    groups, assigned = {}, set()
    for name, fields in declared.items():
        fields = set(fields)
        keys = [key for key in grid if key in mutable - assigned and
                (key in fields or (key.startswith(('long_', 'short_')) and key.split('_', 1)[1] in fields))]
        if keys:
            groups[str(name)] = keys
            assigned.update(keys)
    remaining = [key for key in grid if key in mutable - assigned]
    # No strategy-specific declaration is required for new plug-ins.
    for index in range(0, len(remaining), 8):
        groups[f'other_{index // 8 + 1}'] = remaining[index:index + 8]
    return groups


def _legacy_plan_block(groups, previous=None):
    previous = previous or {}
    names = list(groups)
    if not names:
        return {}
    name = previous.get('group', names[0])
    if name not in groups:
        name = names[0]
        previous = {}
    reason = 'continue_improving_group'
    if previous.get('cycles', 0) >= 4 or previous.get('stalled', 0) >= 2:
        name = names[(names.index(name) + 1) % len(names)]
        previous = {}
        reason = 'rotate_after_plateau_or_budget'
    return dict(group=name, mutable_parameters=groups[name], fraction=.60,
                cycles=previous.get('cycles', 0), stalled=previous.get('stalled', 0),
                best=previous.get('best'), reason=reason)


def _legacy_update_block(plan, records, cycle):
    """Only completed, gated Final observations; missing results are not successes."""
    if plan.get('completed_cycle') == cycle:
        return plan
    ids = set(plan.get('candidate_ids', []))
    scores = [profit_evidence(row['result']) for row in records
              if row.get('candidate_id') in ids and not row.get('error')
              and row.get('objective_score') is not None
              and math.isfinite(float(row['objective_score'])) and row.get('result')]
    best = max(scores, default=None)
    old = plan.get('best')
    improved = best is not None and (old is None or best > old + 1e-6)
    return dict(plan, best=best if improved else old, cycles=plan['cycles'] + 1,
                stalled=0 if improved else plan['stalled'] + 1,
                completed_cycle=cycle, observed_finalists=len(scores),
                metric='gated Final profit evidence; search data only')


def _observed_utility(result):
    try:
        if result.get('closed_trades', 0) <= 0 or not all(math.isfinite(float(result[key]))
                for key in ('closed_trades', 'total_profit_percent', 'maximum_drawdown')):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return profit_evidence(result)


def plan_block(groups, previous=None, *, cycle=None, reference=None):
    """Use existing observations to prioritize productive groups without extra tests.

    Old saved campaigns keep their rotation. New campaigns use the stored
    parent's Final result as a reference; promoted survivors are selection-biased
    search evidence, so all groups retain mandatory exploration.
    """
    if cycle is None:
        return _legacy_plan_block(groups, previous)
    names = list(groups)
    if not names:
        return {}
    previous = previous or {}
    allocation = copy.deepcopy(previous.get('allocation') or {})
    stats = allocation.setdefault('groups', {})
    for name in names:
        stats.setdefault(name, dict(pulls=0, observations=0, mean_gain=None,
                                   mean_service_seconds=None, last_cycle=0))
    cold = [name for name in names if not stats[name]['pulls']]
    overdue = [name for name in names if cycle - stats[name]['last_cycle'] >= 2 * len(names)]
    measured_costs = [stats[n]['mean_service_seconds'] for n in names
                      if (stats[n].get('mean_service_seconds') or 0) > 0]
    prior_cost = statistics.median(measured_costs) if measured_costs else 1.
    total = sum(stats[n]['pulls'] for n in names)
    scores = {}
    for name in names:
        row = stats[name]
        cost_ratio = max(.25, min(4., (row.get('mean_service_seconds') or prior_cost) / prior_cost))
        gain = row.get('mean_gain')
        bonus = .15 * math.sqrt(math.log(total + 2) / (row['observations'] + 1))
        scores[name] = ((gain if gain is not None else 0.) + bonus) / cost_ratio
    if cold:
        name, reason = cold[0], 'initial_group_coverage'
    elif overdue:
        name, reason = min(overdue, key=lambda n: (stats[n]['last_cycle'], names.index(n))), 'mandatory_group_revisit'
    else:
        candidates = names
        if previous.get('consecutive', 0) >= 3 and len(names) > 1:
            candidates = [n for n in names if n != previous.get('group')]
        name = max(candidates, key=lambda n: scores[n])
        reason = 'observed_improvement_cost_and_uncertainty'
    reference_metrics = (reference or {}).get('stage_metrics', {}).get('final') or {}
    reference_utility = _observed_utility(reference_metrics)
    return dict(version=2, group=name, mutable_parameters=groups[name],
                fraction=.60, cycles=0, stalled=0, best=None, allocation=allocation,
                consecutive=previous.get('consecutive', 0) + 1 if previous.get('group') == name else 1,
                selection_scores=scores, reason=reason, cycle=cycle,
                reference_utility=reference_utility, global_fraction=.40,
                evidence_scope='observed Final survivors vs stored parent; selected search evidence')


def update_block(plan, records, cycle, *, stages=None):
    """Reuse completed observations and their costs; add no reference/probe runs."""
    if plan.get('version') != 2:
        return _legacy_update_block(plan, records, cycle)
    if plan.get('completed_cycle') == cycle:
        return plan
    plan = copy.deepcopy(plan)
    row = plan['allocation']['groups'][plan['group']]
    ids = set(plan.get('candidate_ids', []))
    from evaluation_termination import hard_rejected
    observed = [_observed_utility(r['result']) for r in records if r.get('candidate_id') in ids
                and not r.get('error') and r.get('result') and not hard_rejected(r)
                and r.get('objective_score') is not None and math.isfinite(float(r['objective_score']))]
    observed = [value for value in observed if value is not None]
    reference = plan.get('reference_utility')
    gain = statistics.fmean(observed) - reference if observed and reference is not None else None
    stages = stages or {'final': records}
    cost = sum(max(0., float(r.get('duration') or 0)) for rows in stages.values()
               for r in rows if r.get('candidate_id') in ids and not r.get('observation_reused_from'))
    row['pulls'] += 1
    row['last_cycle'] = cycle
    row['mean_service_seconds'] = ((row.get('mean_service_seconds') or 0.) * (row['pulls'] - 1) + cost) / row['pulls']
    if gain is not None:
        count = row['observations']
        row['mean_gain'] = (row['mean_gain'] * count + gain) / (count + 1) if count else gain
        row['observations'] += 1
    plan.update(completed_cycle=cycle, cycles=1, observed_finalists=len(observed),
                outcome=dict(mean_gain=gain, group_service_seconds=cost,
                             gain_per_service_second=gain / cost if gain is not None and cost > 0 else None),
                metric='observed mean Final utility gain vs stored parent; group stage costs')
    return plan


def scope_search(grid, tune, adapter, trade_side=None, optimize_side=None):
    """Delegate parameter relationships to the strategy configuration contract."""
    return adapter.scope_search(grid, tune, trade_side, optimize_side)
