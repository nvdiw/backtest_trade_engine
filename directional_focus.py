"""Adaptive side-local search. Selection evidence never replaces portfolio scores."""
import math
from statistics import median


def side_keys(grid, strategy):
    """Use strategy-owned fields, never guess that every prefix is independent."""
    if strategy != 'ma_strategy:ma_strategy':
        raise ValueError('Adaptive direction focus currently supports MA only')
    from ma_strategy_config import DIRECTIONAL_FIELDS
    return {side: tuple(key for key, values in grid.items() if len(values) > 1 and
                       (key in {side + '_' + name for name in DIRECTIONAL_FIELDS}
                        or key.startswith('rsi_' + side + '_')))
            for side in ('long', 'short')}


def materialize_ma(grid, tune):
    """Turn inherited MA values into explicit, equivalent independent directions."""
    from ma_strategy_config import DIRECTIONAL_FIELDS, build_ma_strategy_config
    from dataclasses import asdict
    base = asdict(build_ma_strategy_config(tune))
    for side in ('long', 'short'):
        for name in DIRECTIONAL_FIELDS:
            key = side + '_' + name
            if base[key] is None:
                base[key] = base[name]
    expanded = {}
    for key, values in grid.items():
        targets = [side + '_' + key for side in ('long', 'short')] if key in DIRECTIONAL_FIELDS else [key]
        for target in targets:
            # An explicit direction-specific search range takes precedence.
            options = list(grid.get(target, values))
            value = base[target]
            if len(options) > 1 and value not in options:
                options.append(value)
            expanded[target] = options
    return expanded, base


def auto_search_space(grid, tune, strategy):
    """Enable adaptive directions for ordinary MA Auto without a special mode."""
    if strategy != 'ma_strategy:ma_strategy':
        return grid, tune, False
    from ma_strategy_config import DIRECTIONAL_FIELDS
    known = set(DIRECTIONAL_FIELDS)
    if not any(key in known or key.startswith(('long_', 'short_', 'rsi_long_', 'rsi_short_')) for key in grid):
        return grid, tune, False
    expanded, base = materialize_ma(grid, tune)
    supported = all(side_keys(expanded, strategy).values())
    return (expanded, base, True) if supported else (grid, tune, False)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def plan_focus(hall, grid, strategy, previous=None, base=None):
    keys = side_keys(grid, strategy)
    result = dict(version=1, side=None, fraction=0.0, evidence=[], reason='insufficient_side_evidence')
    base = base or {}
    for side in keys:
        keys[side] = tuple(key for key in keys[side]
            if not (base.get('scale_enabled') is False and
                    key.removeprefix(side + '_').startswith(('scale_', 'profit_scale_')))
            and not (base.get('rsi_enabled') is False and
                     (key.startswith('rsi_' + side + '_') or
                      key.removeprefix(side + '_').startswith(('rsi_', 'lowest_rsi_', 'highest_rsi_')))))
    if any(base.get(side + '_enabled') is False for side in keys):
        return dict(result, reason='direction_disabled')
    # Distinct Final and Validation estimates, never sum overlapping windows.
    for stage, minimum in (('final', 20), ('validation', 10)):
        gaps = []
        for row in hall[:5]:
            params = row.get('effective_params') or row.get('params') or base
            if any(params.get(side + '_enabled') is False for side in keys):
                continue
            metrics = row.get('stage_metrics', {}).get(stage, {})
            values = [metrics.get(side + '_profit') for side in keys]
            counts = [metrics.get(side + '_trades') for side in keys]
            if not all(_number(v) for v in values + counts) or min(counts) < minimum:
                continue
            long, short = values
            scale = abs(long) + abs(short)
            if scale > 1e-9:
                gaps.append((long - short) / scale)
        if gaps:
            result['evidence'].append(dict(stage=stage, candidates=len(gaps), gap=median(gaps)))
    if not result['evidence']:
        return result
    gap = median(item['gap'] for item in result['evidence'])
    desired = 'short' if gap > 0 else 'long'
    old = (previous or {}).get('side')
    # Release near parity; require stronger evidence to switch direction.
    threshold = .20 if old == desired else .35
    if abs(gap) < threshold:
        return dict(result, reason='balanced_or_conflicting_evidence', gap=gap)
    if not keys[desired]:
        return dict(result, reason='no_independent_mutable_parameters', gap=gap)
    return dict(result, side=desired, gap=gap, fraction=min(.75, .50 + .25 * abs(gap)),
                reason='weaker_net_profit', mutable_parameters=list(keys[desired]))


def generate_focused(generator, count, plan, anchor):
    """Mutate only the weak side; reject canonicalization that touches other keys."""
    from optimizer_candidates import is_valid_candidate
    mutable = tuple(plan.get('mutable_parameters', ()))
    if not mutable or not count:
        return []
    full_anchor = dict(anchor)
    anchor = {key: anchor[key] for key in generator.keys}
    protected = set(anchor) - set(mutable)
    output = []
    original_keys = generator.mutable_keys
    try:
        generator.mutable_keys = mutable
        for _ in range(max(100, count * 100)):
            candidate = dict(anchor)
            width = max(1, round(math.sqrt(len(mutable))))
            roll = generator.random.random()
            n = 1 if roll < .70 else generator.random.randint(1, min(3, width)) if roll < .95 else width
            wide = generator.random.random() < .15
            for key in generator._coupled_mutation_keys(generator._weighted_mutation_keys(n)):
                if wide:
                    generator._wide_mutation(candidate, key)
                else:
                    generator._mutate_key(candidate, key, prefer_local=True)
            candidate = generator._canonicalize(candidate)
            if any(candidate[key] != anchor[key] for key in protected):
                continue
            signature = generator._signature(candidate)
            if candidate == anchor or signature in generator.seen or not is_valid_candidate({**full_anchor, **candidate}, generator.strategy_adapter):
                continue
            generator.seen.add(signature)
            output.append(candidate)
            if len(output) == count:
                break
    finally:
        generator.mutable_keys = original_keys
    return output


def focus_outcomes(plan, stage_results):
    """Expose actual evaluated budget and survivors without claiming causal gains."""
    ids = set(plan.get('candidate_ids', []))
    outcomes = {}
    for stage, rows in stage_results.items():
        focused = [row for row in rows if row.get('candidate_id') in ids]
        profits = [row.get('result', {}).get(plan.get('side', '') + '_profit') for row in focused]
        profits = [p for p in profits if _number(p)]
        outcomes[stage] = dict(evaluated=len(focused), total_evaluated=len(rows),
                               median_weak_profit=median(profits) if profits else None,
                               best_weak_profit=max(profits) if profits else None)
    return outcomes


def retain_reference(candidates, reference):
    """One measured control per stage, outside the search budget and pruning."""
    if reference and not any(row['candidate_id'] == reference['candidate_id'] for row in candidates):
        return [*candidates, reference]
    return candidates


def guard_finalists(finalists, plan):
    """Require paired Final/Validation improvement before replacing the control.

    The control is run in the same batches (including identical warmup). Old
    source scores are never used as a performance gate in the new campaign.
    """
    side = plan.get('side')
    reference = next((row for row in finalists if row['candidate_id'] == plan.get('reference_candidate_id')), None)
    if side is None:
        return finalists, {}
    if not reference:
        return ([{**row, 'robust_score': -math.inf} for row in finalists],
                {row['candidate_id']: dict(passed=False, reasons=['missing_reference']) for row in finalists})
    strong = 'long' if side == 'short' else 'short'
    output, decisions = [], {}
    for row in finalists:
        reasons = []
        if row is not reference:
            params = row.get('effective_params') or row.get('params') or {}
            if any(params.get(direction + '_enabled') is False for direction in ('long', 'short')):
                reasons.append('direction_disabled')
            for stage in ('final', 'validation'):
                baseline = reference.get('stage_metrics', {}).get(stage, {})
                result = row.get('stage_metrics', {}).get(stage, {})
                required = (side+'_profit', strong+'_profit', 'total_profit_percent', 'maximum_drawdown')
                if not all(_number(metrics.get(key)) for metrics in (baseline, result) for key in required):
                    reasons.append(stage + ':missing_paired_metrics')
                    continue
                minimum = 20 if stage == 'final' else 10
                if any(not _number(result.get(direction + '_trades')) or
                       result[direction + '_trades'] < minimum for direction in ('long', 'short')):
                    reasons.append(stage + ':insufficient_side_trades')
                weak_delta = result[side+'_profit'] - baseline[side+'_profit']
                if weak_delta < 0 or (stage == 'final' and weak_delta <= 1e-9):
                    reasons.append(stage + ':weak_side_not_improved')
                tolerance = .02 * abs(baseline[strong+'_profit'])
                if result[strong+'_profit'] < baseline[strong+'_profit'] - tolerance:
                    reasons.append(stage + ':strong_side_regressed')
                if result['total_profit_percent'] < baseline['total_profit_percent'] - 1e-9:
                    reasons.append(stage + ':portfolio_return_regressed')
                if abs(result['maximum_drawdown']) > abs(baseline['maximum_drawdown']) + 2.0:
                    reasons.append(stage + ':drawdown_regressed')
        decisions[row['candidate_id']] = dict(passed=not reasons, reasons=reasons)
        output.append({**row, 'robust_score': -math.inf} if reasons else row)
    return output, decisions
