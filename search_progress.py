"""Bounded, resumable search progress; only compares a fixed Final window."""
import json

from optimizer_learning import _finite_number


def recovery_active(progress):
    """Repeat broad exploration in continuous campaigns; retain bounded legacy runs."""
    stalled = int(progress.get('stalled_cycles', 0))
    if progress.get('repeat_recovery'):
        return stalled >= 50 and (stalled - 50) % 50 < 30
    return 50 <= stalled < 80


def stagnation_stop_due(progress, limit=100, *, block_complete=True):
    return bool(limit > 0 and block_complete and
                int(progress.get('stalled_cycles', 0)) >= limit)


def update_search_progress(state, finalists, cycle, elapsed_seconds, evaluations):
    scope = json.dumps(state.get('config', {}).get('ranges', {}).get('final'), sort_keys=True)
    progress = state.get('search_progress', {})
    if progress.get('scope') != scope:
        progress = {'scope': scope, 'history': [], 'best_final_return': None, 'stalled_cycles': 0}
    if progress['history'] and progress['history'][-1]['cycle'] >= cycle:
        return progress  # A resumed boundary must not count a cycle twice.
    stable_policy = bool(state.get('optimizer_features', {}).get('stability_policy_version'))
    observed = [row for row in finalists if _finite_number(row.get('robust_score')) is not None
                and not (stable_policy and (row.get('decision') == 'REJECT' or
                         row.get('robustness_audit', {}).get('hard_failure')))]
    metrics = [row.get('stage_metrics', {}).get('final', {}) for row in observed]
    returns = [_finite_number(row.get('total_profit_percent')) for row in metrics]
    returns = [value for value in returns if value is not None]
    best = max(returns) if returns else None
    previous = progress['best_final_return']
    progress.setdefault('meaningful_final_return', previous)
    minimum = float(state.get('config', {}).get('stagnation_min_improvement', .1))
    anchor = progress.get('meaningful_final_return', previous)
    improved = best is not None and (anchor is None or best > anchor + max(1e-9, minimum))
    observations = [(value, abs(dd)) for row in metrics
                    if (value := _finite_number(row.get('total_profit_percent'))) is not None
                    and (dd := _finite_number(row.get('maximum_drawdown'))) is not None]
    drawdown = min((dd for value, dd in observations if best is not None and value == best), default=None)
    previous_dd = progress.get('meaningful_final_drawdown')
    comparable_dd = min((dd for value, dd in observations
                         if anchor is not None and value >= anchor - minimum), default=None)
    risk_improved = (comparable_dd is not None and previous_dd is not None
                     and comparable_dd < previous_dd - .5)
    if improved:
        progress['meaningful_final_return'] = best
        progress['meaningful_final_drawdown'] = drawdown
    elif risk_improved:
        # Keep the return anchor: repeated risk gains must not ratchet profit down.
        progress['meaningful_final_drawdown'] = comparable_dd
    elif previous_dd is None and anchor is not None and best is not None and best >= anchor - minimum:
        progress['meaningful_final_drawdown'] = drawdown
    improved = improved or risk_improved
    if stable_policy:
        stable_best = max((_finite_number(row.get('robust_score')) for row in observed), default=None)
        anchor_score = progress.get('meaningful_stability_score')
        stability_improved = stable_best is not None and (anchor_score is None or stable_best > anchor_score + .25)
        if stability_improved:
            progress['meaningful_stability_score'] = stable_best
        progress['stability_improved'] = stability_improved
        improved = improved or stability_improved
    if best is not None and (previous is None or best > previous):
        progress['best_final_return'] = best
    progress['stalled_cycles'] = 0 if improved else progress['stalled_cycles'] + 1
    accepted = sum(row.get('decision') == 'ACCEPT' for row in finalists)
    progress['history'].append(dict(cycle=cycle, improved=improved, best_before=previous, best_final_return=progress['best_final_return'],
                                    accepted_candidates=accepted, seconds=elapsed_seconds, evaluations=evaluations))
    progress['history'] = progress['history'][-50:]
    progress['windows'] = {}
    for width in (20, 50):
        rows = progress['history'][-width:]
        count = sum(row['accepted_candidates'] for row in rows)
        first, last = rows[0].get('best_before'), rows[-1]['best_final_return']
        progress['windows'][str(width)] = dict(observed_cycles=len(rows), complete=len(rows) == width,
            improvements=sum(row['improved'] for row in rows), accepted_candidates=count,
            return_improvement_percentage_points=last-first if first is not None and last is not None else None,
            evaluations=sum(row['evaluations'] for row in rows), elapsed_seconds=sum(row['seconds'] for row in rows),
            seconds_per_accepted_candidate=sum(row['seconds'] for row in rows)/count if count else None)
    progress['random_boost'] = min(.20, .05 * (progress['stalled_cycles'] // 20))
    progress['repeat_recovery'] = int(state.get('config', {}).get('stagnation_stop_cycles', 100)) == 0
    progress['recovery_active'] = recovery_active(progress)
    if progress['recovery_active']:
        progress['random_boost'] = .20
    progress['status'] = ('recovering' if progress['recovery_active'] else
                          'stalled' if progress['random_boost'] else 'observing')
    progress['minimum_return_improvement_percentage_points'] = minimum
    progress['stop_due'] = stagnation_stop_due(progress, int(state.get('config', {}).get('stagnation_stop_cycles', 100)))
    progress['metric'] = 'best gated Final net return on the same saved window; not market OOS'
    if stable_policy:
        progress['metric'] = 'gated Final return, drawdown or monthly-stability utility on the saved window; not market OOS'
    progress['timing_scope'] = 'time in this process for completed cycles; interrupted work before resume is not included'
    state['search_progress'] = progress
    return progress
