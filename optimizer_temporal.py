"""Periodic protocol for the existing random-window audit and Auto executor.

Temporal observations are selection data, not independent holdout probabilities.
No strategy execution, accounting, or multiprocessing implementation lives here.
"""
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import random
import statistics
import time

from optimizer_evidence import finite


@dataclass(frozen=True)
class TemporalPolicy:
    version: int = 1
    cycle_interval: int = 25
    top: int = 20
    windows: int = 12
    recent_months: int = 36
    min_months: int = 3
    max_months: int = 9
    min_positive_ratio: float = .7
    min_qualified_ratio: float = .7
    min_trades: int = 30
    max_drawdown: float = 40.
    max_liquidations: int = 0
    max_overlap: float = .9
    sample_mode: str = 'fixed'
    minimum_per_month: float = 2.5
    directional_per_month: float = 1.25
    sample_source: str = 'legacy_fixed'

    def __post_init__(self):
        if self.version not in (1, 2) or min(self.cycle_interval, self.top, self.windows,
                                    self.recent_months, self.min_months, self.min_trades) < 1:
            raise ValueError('Invalid temporal audit protocol or positive count')
        if not self.min_months <= self.max_months <= self.recent_months:
            raise ValueError('Temporal durations must fit inside the recent history horizon')
        if not 0 < self.max_overlap <= 1 or not 0 < self.max_drawdown < math.inf or self.max_liquidations < 0:
            raise ValueError('Invalid temporal risk/overlap limits')
        if any(not 0 < value <= 1 for value in (self.min_positive_ratio, self.min_qualified_ratio)):
            raise ValueError('Temporal acceptance ratios must be in (0, 1]')
        if self.sample_mode not in ('fixed', 'duration') or any(
                not 0 < x < math.inf for x in (self.minimum_per_month, self.directional_per_month)):
            raise ValueError('Invalid temporal sample policy')


def policy_from_args(args):
    saved = getattr(args, '_saved_temporal_policy', None)
    if saved:
        return TemporalPolicy(**saved)
    from optimizer_policy import resolve_sample_policy
    adapter = getattr(args, '_strategy_adapter', None)
    sample = resolve_sample_policy(adapter, getattr(args, 'sample_min_trades_per_month', None),
                                   getattr(args, 'sample_directional_trades_per_month', None))
    values = {key: getattr(args, 'temporal_audit_' + key, value)
              for key, value in asdict(TemporalPolicy()).items()
              if key not in ('version', 'sample_mode', 'minimum_per_month', 'directional_per_month', 'sample_source')}
    return TemporalPolicy(**values, version=2, sample_mode=getattr(args, 'temporal_sample_policy', 'duration'),
                          minimum_per_month=sample['minimum_per_month'],
                          directional_per_month=sample['directional_per_month'], sample_source=sample['source'])


def sample_policy(policy):
    return dict(mode=policy.sample_mode, minimum_trades=policy.min_trades,
                minimum_per_month=policy.minimum_per_month, directional_per_month=policy.directional_per_month)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
                                     separators=(',', ':')).encode()).hexdigest()


def audit_due(cycle, policy):
    return cycle > 0 and cycle % policy.cycle_interval == 0


def environment_identity(state):
    """Search grids/budgets do not change a fully specified backtest observation."""
    config, features = state['config'], state.get('optimizer_features') or {}
    fingerprints = state.get('temporal_fingerprints') or {}
    return digest(dict(fingerprints={key:fingerprints.get(key) for key in ('code_sha256','data_sha256','strategy_code_sha256')},
        execution={key:config.get(key) for key in ('strategy','timeframe','data_file','indicator_warmup',
                                                  'minimum_trades','maximum_allowed_drawdown')}
            | ({'max_drawdown_termination_limit':config['max_drawdown_termination_limit']}
               if config.get('max_drawdown_termination_limit') is not None else {}),
        reference_ranges={key:config.get('ranges', {}).get(key) for key in ('discovery','final')},
        sample_policy={key:features.get(key) for key in ('minimum_trades_per_day','minimum_trades_policy')},
        policy=state['temporal_policy'], protocol=state.get('date_protocol')))


def calendar_windows(earliest, end, count, seed, min_months, max_months, max_overlap=.9):
    """Uniform discrete feasible calendar durations; bounded overlap rejection.

    Start times are uniform whole days relative to the pool start. Pairwise Jaccard
    overlap is bounded, not intersection/min(duration), which would exclude useful
    shorter windows. Return fewer windows explicitly if the pool cannot support them.
    """
    from optimize import _shift_calendar_months
    lower, upper = datetime.fromisoformat(str(earliest)), datetime.fromisoformat(str(end))
    if lower >= upper:
        raise ValueError('Temporal pool must have positive duration')
    durations = [m for m in range(min_months, max_months + 1)
                 if _shift_calendar_months(lower, m) <= upper]
    rng, windows, seen = random.Random(seed), [], set()
    for _ in range(max(1000, count * 500)):
        if len(windows) >= count or not durations:
            break
        months = rng.choice(durations)
        latest = _shift_calendar_months(upper, -months)
        start = lower + timedelta(days=rng.randint(0, max(0, (latest-lower).days)))
        finish = _shift_calendar_months(start, months)
        if finish > upper or (start, finish) in seen:
            continue
        if any(overlap(start, finish, datetime.fromisoformat(w['start']),
                       datetime.fromisoformat(w['end'])) > max_overlap for w in windows):
            continue
        seen.add((start, finish))
        windows.append(dict(window_id=len(windows)+1, tier='recent', months=months,
                            start=start.isoformat(sep=' '), end=finish.isoformat(sep=' '),
                            start_label=start.isoformat(sep=' '), end_label=finish.isoformat(sep=' ')))
    return windows


def overlap(a, b, c, d):
    intersection = max(0., (min(b, d)-max(a, c)).total_seconds())
    return intersection / max(1., (max(b, d)-min(a, c)).total_seconds())


def eligible_pool(state, coverage, policy):
    from optimize import _format_range_bound, _shift_calendar_months
    protocol = state.get('date_protocol') or {}
    def date(value):
        return datetime.fromisoformat(_format_range_bound(value))
    if protocol.get('selection_scope') in ('recent_chronological', 'long_history_recent_folds'):
        # Auto already uses the latest candles for selection. Its periodic
        # audit is also selection evidence, not the separate sealed holdout.
        end = min(date(coverage['end_exclusive']), date(protocol['development_end']))
        requested = max(date(protocol['development_start']),
                        _shift_calendar_months(end, -policy.recent_months))
        start = max(date(coverage['first_candle']), requested)
        if start >= end:
            raise ValueError('No recent Auto temporal history')
        return dict(start=start.isoformat(sep=' '), end=end.isoformat(sep=' '),
                    history_clipped=start > requested, holdout_start=None)
    boundaries = [date(protocol[key]) for key in ('research_end', 'holdout_start', 'sealed_holdout_start')
                  if protocol.get(key) is not None]
    # A fixed Final range may be older than explicitly eligible research data.
    # Use its end only when no independent research/holdout boundary was saved.
    if not boundaries:
        boundaries = [date(state['config']['ranges']['final'][1])]
    end = min(date(coverage['end_exclusive']), *boundaries)
    requested = _shift_calendar_months(end, -policy.recent_months)
    start = max(date(coverage['first_candle']), requested)
    if start >= end:
        raise ValueError('No eligible temporal research history before sealed holdout')
    return dict(start=start.isoformat(sep=' '), end=end.isoformat(sep=' '),
                history_clipped=start > requested,
                holdout_start=protocol.get('sealed_holdout_start', protocol.get('holdout_start')))


def parameter_distance(left, right, grid):
    """Domain ordinal distance for numerics; unordered mismatch for categories."""
    from research_statistics import grid_ordinal_position
    distances = []
    for key, values in grid.items():
        if len(values) < 2:
            continue
        a, b = left.get(key), right.get(key)
        numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)
        if numeric:
            x, y = grid_ordinal_position(values, a), grid_ordinal_position(values, b)
            distances.append(min(1., abs(x-y)/max(1, len(values)-1)) if x is not None and y is not None else float(a != b))
        else:
            distances.append(float(a != b))
    return max(distances, default=0.)


def select_candidates(records, grid, base, adapter, top):
    from optimizer_selection import _auto_candidate_decision, _auto_candidate_rank_key
    unique, selected, deferred = set(), [], []
    for row in sorted(records, key=_auto_candidate_rank_key, reverse=True):
        stages = row.get('stage_metrics') or {}
        from evaluation_termination import hard_rejected
        if hard_rejected(row):
            continue
        normal = {k: v for k, v in row.items() if k not in ('temporal_evidence', 'temporal_required')}
        if 'final' not in stages or _auto_candidate_decision(normal)['decision'] == 'REJECT':
            continue
        final = stages['final']
        if any(finite(final.get(key), None) is None for key in
               ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'liquidations')):
            continue
        if finite(row.get('robust_score'), None) is None:
            continue
        effective = adapter.canonicalize_candidate(
            adapter.default_values(row.get('effective_params') or {**base, **row.get('params', {})}),
            adapter.default_values(base))
        if not adapter.validate_candidate(effective):
            continue
        signature = digest(effective)
        if signature in unique:
            continue
        unique.add(signature)
        candidate = {**row, 'effective_params': effective, 'evidence_id': signature}
        if any(parameter_distance(effective, old['effective_params'], grid) < .125 for old in selected):
            deferred.append(candidate)
        else:
            selected.append(candidate)
        if len(selected) == top:
            break
    return (selected + deferred)[:top]


def window_evidence(record, policy):
    from research_quality import frequency_quality
    from optimizer_policy import sample_evidence
    result = record.get('result') or {}
    values = {key: finite(result.get(key), None) for key in
              ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'liquidations')}
    reasons = []
    from evaluation_termination import hard_rejected
    if hard_rejected(result):
        reasons.append('evaluation_hard_risk_termination')
    if record.get('error') or any(v is None for v in values.values()):
        reasons.append('invalid_or_missing_result')
    ret, dd, trades, liquidations = values.values()
    sample = sample_evidence(result, sample_policy(policy), record.get('params'), record.get('start'), record.get('end'))
    minimum = max(sample['required_trades'] or 0, record.get('minimum_trades_required') or 0)
    if policy.sample_mode == 'duration' and sample['sample_status'] != 'SUFFICIENT':
        reasons.append('insufficient_sample')
    if ret is not None and ret <= 0:
        reasons.append('nonpositive_return')
    if trades is not None and trades < minimum:
        reasons.append('insufficient_trades')
    if dd is not None and abs(dd) > policy.max_drawdown:
        reasons.append('excessive_drawdown')
    if liquidations is not None and liquidations > policy.max_liquidations:
        reasons.append('liquidation')
    if finite(record.get('objective_score'), None) is None:
        reasons.append('research_gate')
    if result.get('research_quality_policy') and all(v is not None for v in values.values()):
        reasons.extend(frequency_quality(result, result['research_quality_policy'])['reasons'])
    invalid_observed = not record.get('error') and any(
        key in result and finite(result[key], None) is None for key in values)
    invalid_observed = invalid_observed or any(v is not None and v < 0 for v in (trades, liquidations))
    return dict(positive=ret is not None and ret > 0, qualified=not reasons,
                reasons=sorted(set(reasons)), minimum_trades=minimum, sample_quality=sample,
                hard_invalid=invalid_observed, **values)


def aggregate_temporal(records, expected_windows, policy, *, require_complete=True):
    # A pair is counted once even when present in multiple completed audit matrices.
    unique = {row.get('pair_id', (row.get('start'), row.get('end'), row.get('window_id'))): row for row in records}
    evidence = [window_evidence(row, policy) for row in unique.values()]
    denominator = max(expected_windows, len(evidence), 1)
    def values(key, absolute=False):
        return [abs(e[key]) if absolute else e[key] for e in evidence if e[key] is not None]
    returns, dd, trades, liqs = values('total_profit_percent'), values('maximum_drawdown', True), values('closed_trades'), values('liquidations')
    positive = sum(e['positive'] for e in evidence)
    qualified = sum(e['qualified'] for e in evidence)
    failed = sum('invalid_or_missing_result' in e['reasons'] for e in evidence) + max(0, expected_windows-len(evidence))
    hard = (bool(dd) and max(dd) > policy.max_drawdown) or (bool(liqs) and
        (sum(liqs) if policy.version == 1 else max(liqs)) > policy.max_liquidations)
    hard = hard or any('evaluation_hard_risk_termination' in e['reasons'] for e in evidence)
    if policy.version >= 2:
        hard = hard or any(e['hard_invalid'] or any(reason in e['reasons'] for reason in
                        ('extreme_trade_frequency', 'excessive_drawdown', 'evaluation_hard_risk_termination')) for e in evidence)
    valid_count = sum('invalid_or_missing_result' not in e['reasons'] for e in evidence)
    sufficient = valid_count >= policy.windows and expected_windows >= policy.windows and (not require_complete or not failed)
    strong = sufficient and positive/denominator >= policy.min_positive_ratio and qualified/denominator >= policy.min_qualified_ratio
    # Mixed/one unlucky matrix is WATCH. Repeated very poor evidence is REJECT.
    repeated_negative = (len(evidence) >= 2*policy.windows and qualified/denominator < .25) if policy.version == 1 else False
    status = 'REJECT' if hard or repeated_negative else 'ACCEPT' if strong else 'WATCH'
    return dict(status=status, windows_evaluated=len(evidence), expected_windows=expected_windows,
                hard_failure=hard,
                positive_window_count=positive, positive_window_ratio=positive/denominator,
                qualified_window_count=qualified, qualified_window_ratio=qualified/denominator,
                median_return=statistics.median(returns) if returns else None,
                mean_return=statistics.fmean(returns) if returns else None,
                worst_return=min(returns) if returns else None,
                median_drawdown=statistics.median(dd) if dd else None,
                worst_drawdown=max(dd) if dd else None,
                median_trade_count=statistics.median(trades) if trades else None,
                insufficient_trade_windows=sum(e['closed_trades'] is None or e['closed_trades'] < e['minimum_trades'] for e in evidence),
                insufficient_sample_windows=sum(e['sample_quality']['sample_status'] != 'SUFFICIENT' for e in evidence),
                liquidation_windows=sum(v > 0 for v in liqs), total_liquidations=sum(liqs) if liqs else None,
                performance_dispersion=statistics.pstdev(returns) if len(returns) > 1 else None,
                failed_window_count=failed, scope='repeated selection evidence; overlapping windows are not independent')


def transition_temporal(previous, lifetime, latest, cycle, audit_id, novel_windows=True):
    """Version-2 lifecycle: sample weakness is recoverable; hard safety is sticky."""
    previous = previous or {}
    if previous.get('transition_history') and previous['transition_history'][-1]['audit_id'] == audit_id:
        return {key: previous[key] for key in ('status', 'transition_history', 'negative_audit_streak',
                                              'irreversible_failure', 'transition_reason')}
    irreversible = bool(previous.get('irreversible_failure') or lifetime.get('hard_failure') or latest.get('hard_failure'))
    # Material loss is economic, never inferred from low trade counts/qualification.
    material = (latest.get('median_return') is not None and latest['median_return'] < -max(1., latest.get('median_drawdown') or 1.)
                and latest.get('positive_window_ratio', 1) < .25
                and latest.get('failed_window_count', 0) == 0
                and latest.get('insufficient_sample_windows', 0) == 0)
    streak = (previous.get('negative_audit_streak', 0) + 1 if material else 0) if novel_windows else previous.get('negative_audit_streak', 0)
    if irreversible:
        status, reason = 'REJECT', 'hard_safety_failure'
    elif streak >= 2:
        status, reason = 'REJECT', 'repeated_material_negative_matrices'
    elif latest['status'] != 'ACCEPT':
        status, reason = 'WATCH', 'latest_evidence_weak_or_insufficient'
    elif lifetime['status'] == 'ACCEPT':
        status, reason = 'ACCEPT', 'latest_and_lifetime_sufficient'
    else:
        status, reason = 'WATCH', 'lifetime_evidence_not_yet_sufficient'
    history = list(previous.get('transition_history', []))
    entry = dict(previous_status=previous.get('status', 'WATCH'), new_status=status,
                 reason=reason, cycle=cycle, audit_id=audit_id)
    if not history or history[-1]['audit_id'] != audit_id:
        history.append(entry)
    return dict(status=status, transition_history=history, negative_audit_streak=streak,
                irreversible_failure=irreversible, transition_reason=reason)


def apply_evidence(records, evidence, adapter, base, environment):
    from optimizer_selection import _auto_candidate_decision
    for row in records:
        effective = adapter.canonicalize_candidate(
            adapter.default_values(row.get('effective_params') or {**base, **row.get('params', {})}), adapter.default_values(base))
        row['temporal_required'] = True
        summary = evidence.get(digest(effective))
        row['temporal_evidence'] = summary if summary and summary.get('environment') == environment else None
        if row['temporal_evidence'] and summary.get('sample_policy'):
            row['sample_policy'] = summary['sample_policy']
        row.update(_auto_candidate_decision(row))


def extended_path(path):
    """Keep long cache paths usable for writes and directory cleanup on Windows."""
    root = Path(path)
    if os.name == 'nt':
        # Full environment/window hashes can push CSV paths past MAX_PATH.
        # Use the same directories through Win32's extended-length namespace,
        # retaining existing cache identities and interrupted audit checkpoints.
        absolute = str(root.resolve())
        if not absolute.startswith('\\\\?\\'):
            absolute = ('\\\\?\\UNC\\' + absolute[2:] if absolute.startswith('\\\\')
                        else '\\\\?\\' + absolute)
        root = Path(absolute)
    return root


def run_periodic_audit(args, records, output_dir, cycle, state, grid, adapter, base):
    """Extend the existing random audit using its Auto stage executor and CSV resume.

    All cached CSVs are scoped by exact fingerprints, execution config, policy,
    canonical parameters and date bounds. Missing fingerprints disable acceptance.
    """
    import optimize as opt
    policy = TemporalPolicy(**state['temporal_policy'])
    root = extended_path(Path(output_dir) / 'temporal_audit')
    root.mkdir(parents=True, exist_ok=True)
    fingerprints = (state.get('temporal_fingerprints') or {})
    environment = environment_identity(state)
    evidence_path = root / environment / 'evidence.json'
    evidence = opt._load_json(evidence_path, {}) or {}
    apply_evidence(records, evidence, adapter, base, environment)
    if not audit_due(cycle, policy):
        return None
    directory = root / environment / f'cycle_{cycle:06d}'
    directory.mkdir(parents=True, exist_ok=True)
    report_path = directory / 'report.json'
    saved = opt._load_json(report_path)
    if saved and saved.get('completed'):
        state.setdefault('temporal_audits', {})[str(cycle)] = saved['compute']
        return saved
    if not all(fingerprints.get(key) for key in ('code_sha256', 'data_sha256')):
        report = dict(completed=False, reason='missing code/data fingerprints; cannot validate temporal evidence', cycle=cycle)
        opt._write_json(report_path, report)
        return report
    plan_path = directory / 'plan.json'
    plan = opt._load_json(plan_path)
    if plan is None:
        pool = eligible_pool(state, opt._market_data_coverage(), policy)
        seed = int(digest([state['config']['seed'], cycle, policy.version])[:16], 16)
        windows = opt._generate_random_audit_windows(pool['start'], pool['start'], pool['end'],
            policy.windows, 1., seed, policy.min_months, policy.max_months,
            calendar_months=True, max_overlap=policy.max_overlap)
        selected = select_candidates(records, grid, base, adapter, policy.top)
        plan = dict(cycle=cycle, seed=seed, pool=pool, windows=windows, candidates=selected,
                    environment=environment, policy=asdict(policy))
        opt._write_json(plan_path, plan)
    else:
        # Revalidate frozen windows before any execution, including data extension/resume.
        pool = eligible_pool(state, opt._market_data_coverage(), policy)
        if any(w['start'] < pool['start'] or w['end'] > pool['end'] for w in plan['windows']):
            raise ValueError('Saved temporal windows violate current eligible research boundary')
    selected, windows = plan['candidates'], plan['windows']
    started = time.perf_counter()
    observations = opt._load_json(directory / 'observations.json', {}) or {}
    compute = opt._load_json(directory / 'compute.json', {}) or dict(evaluations_executed=0, evaluations_reused=0, wall_time=0.)
    for window in windows:
        window_key = digest([window['start'], window['end']])
        if window_key in observations:
            continue
        cache_dir = root / environment / 'windows' / window_key
        cache_dir.mkdir(parents=True, exist_ok=True)
        candidates = [dict(candidate_id=c['evidence_id'], params=c['effective_params']) for c in selected]
        cache_state_path = cache_dir / 'state.json'
        local = opt._load_json(cache_state_path) or dict(config=state['config'], optimizer_features=state.get('optimizer_features', {}),
                                                      total_evaluations=0, cycle=cycle)
        local.setdefault('temporal_fingerprints', fingerprints)
        # Fix warmup to the entire candidate plan and include it in the cache stage identity.
        # Per-candidate warmup executes via the existing worker infrastructure; no shared
        # candidate-dependent maximum may change an observation on cache replay.
        warmup = max((adapter.warmup_candles(c['params']) for c in candidates), default=0) if state['config'].get('indicator_warmup') else 0
        stage = 'temporal_' + str(warmup)
        rows, interrupted = opt._run_auto_stage(args, cycle, stage, candidates, window['start'], window['end'],
            {}, cache_dir, local, cache_state_path, fixed_warmup_override=warmup)
        opt._write_json(cache_state_path, local)
        if interrupted:
            compute['wall_time'] += time.perf_counter()-started
            opt._write_json(directory / 'compute.json', compute)
            raise KeyboardInterrupt()
        # Count persisted executions exactly once, including work before an interruption.
        for row in rows:
            row.update(window_id=window['window_id'], start=window['start'], end=window['end'],
                       minimum_trades_required=max(policy.min_trades if policy.sample_mode == 'fixed' else 0, opt.duration_trade_requirement(
                           args.min_trades, opt._range_candle_count(window['start'], window['end']),
                           opt._range_candle_count(*state['config']['ranges']['discovery']))),
                       pair_id=digest([environment, row['candidate_id'], window_key, warmup]))
        observations[window_key] = rows
        opt._write_json(directory / 'observations.json', observations)
        compute['wall_time'] += time.perf_counter()-started
        started = time.perf_counter()
        opt._write_json(directory / 'compute.json', compute)
    all_pairs = opt._load_json(root / environment / 'pairs.json', {}) or {}
    for rows in observations.values():
        for row in rows:
            all_pairs.setdefault(row['pair_id'], {**row, 'first_audit_cycle': cycle})
    compute['evaluations_executed'] = sum(all_pairs[row['pair_id']].get('first_audit_cycle') == cycle
                                        for rows in observations.values() for row in rows)
    compute['evaluations_reused'] = sum(len(rows) for rows in observations.values())-compute['evaluations_executed']
    compute['evaluation_service_seconds'] = sum(finite(row.get('duration'))
        for rows in observations.values() for row in rows
        if all_pairs[row['pair_id']].get('first_audit_cycle') == cycle)
    for candidate in selected:
        cid = candidate['evidence_id']
        history = [r for r in all_pairs.values() if r['candidate_id'] == cid]
        summary = opt._aggregate_random_audit(history, [{'candidate_id': cid}],
            max(policy.windows, len(history)), temporal_policy=policy, temporal_accumulated=True)[0]
        # Current matrix must itself be sufficiently strong; old successes cannot hide degradation.
        current = aggregate_temporal([r for rows in observations.values() for r in rows if r['candidate_id'] == cid], policy.windows, policy)
        lifetime = dict(summary)
        if policy.version >= 2:
            novel = sum(r.get('first_audit_cycle') == cycle for r in history) >= policy.windows
            summary.update(transition_temporal(evidence.get(cid), lifetime, current, cycle, digest([environment, cycle, cid]), novel))
        elif current['status'] != 'ACCEPT':
            summary['status'] = current['status'] if current['status'] == 'REJECT' else 'WATCH'
        summary.update(environment=environment, last_audit_cycle=cycle, current_matrix=current,
                       lifetime_evidence=lifetime, sample_policy=sample_policy(policy))
        evidence[cid] = summary
    opt._write_json(evidence_path, evidence)
    # Commit pairs after report: interrupted publication can reconstruct the same counts.
    report = {**plan, 'completed': True, 'windows_requested': policy.windows, 'windows_generated': len(windows),
              'candidate_count': len(selected), 'candidate_evidence': {c['evidence_id']: evidence[c['evidence_id']] for c in selected},
              'max_pair_overlap': max((overlap(datetime.fromisoformat(a['start']), datetime.fromisoformat(a['end']),
                  datetime.fromisoformat(b['start']), datetime.fromisoformat(b['end'])) for i, a in enumerate(windows) for b in windows[i+1:]), default=0.),
              'compute': compute}
    opt._write_json(root / environment / 'pairs.json', all_pairs)
    opt._write_json(report_path, report)
    state.setdefault('temporal_audits', {})[str(cycle)] = compute
    apply_evidence(records, evidence, adapter, base, environment)
    print(f"Temporal audit cycle {cycle}: {len(selected)} candidates x {len(windows)} windows; "
          f"executed={compute['evaluations_executed']} reused={compute['evaluations_reused']}", flush=True)
    return report
