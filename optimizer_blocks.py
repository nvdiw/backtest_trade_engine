"""Strategy-neutral parameter blocks with bounded local search and global exploration."""
import math

from optimizer_evidence import profit_evidence


def parameter_blocks(adapter, grid, profiles=None):
    """Use declared groups/profiles, then cover every otherwise unassigned key."""
    mutable = {key for key, values in grid.items() if len(values) > 1}
    declared = getattr(adapter.module, 'OPTIMIZER_PARAMETER_GROUPS', None)
    if declared is None:
        profiles = profiles or {}
        phases = getattr(adapter.module, 'STAGED_PHASES', ())
        if not phases and adapter.identifier == 'ma_strategy:ma_strategy':
            from ma_strategy_config import STAGED_AUTO_PHASES
            phases = STAGED_AUTO_PHASES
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


def plan_block(groups, previous=None):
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


def update_block(plan, records, cycle):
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


def scope_search(grid, tune, adapter, trade_side=None, optimize_side=None):
    """Lock trading direction and/or mutation scope using declared config fields."""
    if not trade_side and not optimize_side:
        return grid, tune
    base = adapter.default_values(tune)
    switches = {side: next((key for key in ('enable_' + side, side + '_enabled') if key in base), None)
                for side in ('long', 'short')}
    if trade_side and not all(switches.values()):
        raise ValueError('This strategy must expose enable_long/enable_short or long_enabled/short_enabled')
    expanded = {}
    for key, values in grid.items():
        targets = ([side + '_' + key for side in ('long', 'short')]
                   if all(side + '_' + key in base for side in ('long', 'short')) else [key])
        for target in targets:
            if target not in base:
                raise ValueError('Unknown strategy parameter: ' + target)
            if base[target] is None and target.startswith(('long_', 'short_')):
                base[target] = base[target.split('_', 1)[1]]
            expanded[target] = list(grid.get(target, values))
    if trade_side:
        for side, key in switches.items():
            base[key] = trade_side == 'both' or side == trade_side
            expanded[key] = [base[key]]
    if optimize_side:
        for key in switches.values():
            if key is not None:
                expanded[key] = [base[key]]
    active = optimize_side or (trade_side if trade_side in ('long', 'short') else None)
    if active:
        for key in expanded:
            opposite = 'long' if active == 'short' else 'short'
            if (optimize_side and not key.startswith((active + '_', 'rsi_' + active + '_'))
                    or key.startswith((opposite + '_', 'rsi_' + opposite + '_'))):
                expanded[key] = [base[key]]
    return expanded, base
