"""Bounded, resumable search progress; only compares a fixed Final window."""
import json

from optimizer_learning import _finite_number


def update_search_progress(state, finalists, cycle, elapsed_seconds, evaluations):
    scope = json.dumps(state.get('config', {}).get('ranges', {}).get('final'), sort_keys=True)
    progress = state.get('search_progress', {})
    if progress.get('scope') != scope:
        progress = {'scope': scope, 'history': [], 'best_final_return': None, 'stalled_cycles': 0}
    if progress['history'] and progress['history'][-1]['cycle'] >= cycle:
        return progress  # A resumed boundary must not count a cycle twice.
    returns = [_finite_number(row.get('stage_metrics', {}).get('final', {}).get('total_profit_percent'))
               for row in finalists if _finite_number(row.get('robust_score')) is not None]
    returns = [value for value in returns if value is not None]
    best = max(returns) if returns else None
    previous = progress['best_final_return']
    improved = best is not None and (previous is None or best > previous + 1e-9)
    if improved:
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
    progress['status'] = 'stalled' if progress['random_boost'] else 'observing'
    progress['metric'] = 'best gated Final net return on the same saved window; not market OOS'
    progress['timing_scope'] = 'time in this process for completed cycles; interrupted work before resume is not included'
    state['search_progress'] = progress
    return progress
