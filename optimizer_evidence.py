"""Bounded learning targets using measured net results on selection data only."""
import math
import statistics
from dataclasses import dataclass, field, asdict


@dataclass
class CandidateEvidence:
    """Serializable observations, separate from eligibility, learning and rank.

    None means unmeasured; overlapping stage counts are never pooled as samples.
    """
    profitability: dict = field(default_factory=dict)
    risk: dict = field(default_factory=dict)
    sample_quality: dict = field(default_factory=dict)
    generalization: dict = field(default_factory=dict)
    stability: dict = field(default_factory=dict)
    cost_robustness: dict = field(default_factory=dict)
    statistical: dict = field(default_factory=dict)

    @classmethod
    def from_record(cls, record):
        from optimizer_policy import sample_evidence
        stages = record.get('stage_metrics') or {}
        final = stages.get('final') or {}
        def measured(*keys):
            return {key: finite(final.get(key), None) for key in keys}
        return cls(measured('total_profit_percent', 'profit_factor', 'expectancy_percent'),
                   measured('maximum_drawdown', 'liquidations'),
                   sample_evidence(final, record.get('sample_policy'), record.get('effective_params') or record.get('params'),
                                   final.get('range_start'), final.get('range_end')),
                   dict(stage_returns={stage: finite(metrics.get('total_profit_percent'), None)
                                       for stage, metrics in stages.items()},
                        temporal=record.get('temporal_evidence')),
                   dict(stage_consistency=record.get('stage_consistency_score'),
                        parameter_neighborhood=record.get('plateau_stability')),
                   measured('total_fees', 'estimated_slippage', 'trades_per_day'),
                   {key: record.get(key) for key in ('bootstrap', 'psr', 'dsr', 'pbo')})

    def to_dict(self):
        return asdict(self)


DIRECTIONAL_MIN_TRADES = 30


def directional_evidence(result, parameters=None, minimum=DIRECTIONAL_MIN_TRADES):
    """Per-side sample coverage, not a probability or independent validation.

    Use one evaluation window only, never sum overlapping funnel trade counts.
    Disabled directions do not need evidence.
    """
    parameters = parameters or {}
    evidence = {}
    for side in ('long', 'short'):
        default_enabled = (result.get('directional_evidence', {}).get(side, {}).get('status') != 'DISABLED')
        enabled = parameters.get('enable_' + side, parameters.get(side + '_enabled', default_enabled)) is not False
        count = finite(result.get(side + '_trades'), None)
        profit = finite(result.get(side + '_profit'), None)
        if not enabled:
            status = 'DISABLED'
        elif count is None or count < 0 or profit is None:
            status = 'MISSING'
        elif count < minimum:
            status = 'INSUFFICIENT'
        else:
            status = 'SUFFICIENT'
        evidence[side] = dict(status=status, trades=count, minimum_trades=minimum,
                              net_profit=profit, profitable=profit is not None and profit > 0,
                              liquidations=result.get(side + '_liquidations'))
    return evidence


def directional_evidence_columns(evidence):
    return {f'{side}_evidence_{key}': values[key] for side, values in evidence.items()
            for key in ('status', 'trades', 'minimum_trades', 'net_profit', 'profitable')}


def finite(value, default=0.0):
    try:
        number = float(value)
        return number if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default


def profit_evidence(result):
    """0..1 target; sub-target profits stay below neutral in a weak batch.

    Compounded monthly net return already includes execution costs: do not
    subtract fees twice. Monthly downside, worst month and trade count reduce
    trust in fragile positive returns without accumulating annual profits.
    With monthly observations, the absolute economic objective supplies this
    signal, using zero raw-score credit. Legacy plug-ins without a monthly
    series retain their old signal; they cannot pass economic acceptance.
    This is a search heuristic, not a probability or an independent validation.
    """
    from evaluation_termination import hard_rejected
    if hard_rejected(result):
        return 0.0
    trades = max(0, finite(result.get('closed_trades')))
    if not trades or finite(result.get('liquidations')) > 0:
        return 0.0
    from optimizer_targets import economic_evidence
    economic = economic_evidence(result)
    if economic['economic_observed']:
        from optimizer_objective import objective_score
        # Absolute financial feedback must not inherit the strategy's arbitrary
        # raw-score scale or accumulate that scale over longer test windows.
        score = objective_score(result, 0.)
        if not math.isfinite(score):
            return 0.0
        signal = math.tanh(score / 50)
        if not economic['economic_qualified']:
            # A continuous search score is not economic acceptance. Keep a
            # gradient below neutral, even near the hard qualification boundary.
            signal = -1 / (1 + math.exp(max(-700., min(700., score / 25))))
        # Weak positive profits stay below neutral; low support never makes a
        # negative observation look better than a fully measured loss.
        if signal > 0:
            signal *= min(1., math.sqrt(trades / 100))
        return .5 + .5 * signal
    from optimizer_objective import monthly_net_return
    profit = finite(monthly_net_return(result))
    drawdown = abs(finite(result.get('maximum_drawdown')))
    months = [finite(value) * 100 for value in result.get('monthly_returns', []) or []]
    downside = math.sqrt(statistics.fmean([min(0, value) ** 2 for value in months])) if months else 0
    worst = abs(min(0., min(months))) if months else 0.
    signal = math.tanh(profit / max(1, drawdown + downside + worst))
    confidence = min(1.0, math.sqrt(trades / 100))
    if profit > 0:
        # Missing monthly evidence cannot receive the maximum confidence.
        consistency = sum(value > 0 for value in months) / len(months) if months else .5
        signal *= confidence * (.5 + .5 * consistency)
    return .5 + .5 * signal


def apply_profit_learning(history, stage_records, weights):
    """Combine absolute economic evidence with existing relative funnel ranks."""
    observations = {}
    for stage, records in stage_records.items():
        if stage not in weights:
            continue
        for record in records:
            if record.get('error') or not record.get('result'):
                continue  # Infrastructure failures are not economic observations.
            qualified = ('objective_score' not in record or
                         math.isfinite(finite(record['objective_score'], float('nan'))))
            observations.setdefault(record['candidate_id'], []).append(
                (weights[stage], profit_evidence(record['result']) if qualified else 0.0))
    for record in history:
        evidence = observations.get(record.get('candidate_id'))
        if not evidence:
            continue
        weighted = sum(weight * value for weight, value in evidence) / sum(weight for weight, _ in evidence)
        # Emphasize the weakest observed regime as well as the weighted average.
        quality = .7 * weighted + .3 * min(value for _, value in evidence)
        rank = finite(record.get('learning_score'))
        record['learning_score'] = .35 * rank + .65 * quality
        record['learning_source'] = 'profit_evidence_v1'
    return history


def chronological_probe_indices(history):
    """Hold out whole latest search cycles; never use market OOS/holdout data."""
    cycles = {}
    for index, row in enumerate(history):
        candidate = str(row.get('candidate_id', ''))
        prefix = candidate.split('-', 1)[0]
        if not prefix.startswith('c') or not prefix[1:].isdigit():
            return None
        cycles.setdefault(int(prefix[1:]), []).append(index)
    if len(cycles) < 3:
        return None
    held_cycles = sorted(cycles)[-max(1, len(cycles) // 5):]
    validation = [index for cycle in held_cycles for index in cycles[cycle]]
    fit = [index for cycle in sorted(cycles) if cycle not in held_cycles for index in cycles[cycle]]
    return (validation, fit) if len(validation) >= 4 and len(fit) >= 8 else None


def temporal_learning_evidence(summary, mode='bounded'):
    """Bounded observed support, never a return target or confidence probability."""
    if not summary:
        return dict(observed=False, value=None, reason='NOT_OBSERVED')
    latest = summary.get('current_matrix') or summary
    if (not latest.get('windows_evaluated') or latest.get('failed_window_count') or
            (mode == 'completed' and latest.get('windows_evaluated', 0) < latest.get('expected_windows', 1))):
        return dict(observed=False, value=None, reason='INCOMPLETE')
    positive = finite(latest.get('positive_window_ratio'), None)
    qualified = finite(latest.get('qualified_window_ratio'), None)
    if positive is None or qualified is None:
        return dict(observed=False, value=None, reason='NOT_OBSERVED')
    # Missing samples are uncertainty, not evidence of an economic loss.
    if latest.get('insufficient_sample_windows', 0):
        return dict(observed=False, value=None, reason='INSUFFICIENT_SAMPLE')
    value = .5 * max(0., min(1., positive)) + .5 * max(0., min(1., qualified))
    value = .7 * value + (.3 if latest.get('status') == 'ACCEPT' else 0.)
    if latest.get('hard_failure') or summary.get('irreversible_failure'):
        value = 0.
    return dict(observed=True, value=value, reason='OBSERVED',
                scope='bounded search guidance; overlapping windows do not increase confidence')


def temporal_learning_overlay(history, summaries, adapter, base, environment, mode='off'):
    """Ephemeral labels: leave persisted funnel labels and missing rows unchanged.

    Rebuild from exact compatible temporal evidence each selection, including resume.
    No temporally modified labels enter generic history transfer/cache.
    """
    from optimizer_temporal import digest
    output = []
    for row in history:
        updated = dict(row)
        if mode != 'off':
            params = adapter.canonicalize_candidate(adapter.default_values({**base, **row.get('params', {})}),
                                                     adapter.default_values(base))
            summary = summaries.get(digest(params))
            summary = summary if summary and summary.get('environment') == environment else None
            evidence = temporal_learning_evidence(summary, mode)
            updated['temporal_learning_evidence'] = evidence
            if evidence['observed'] and finite(row.get('learning_score'), None) is not None:
                updated['funnel_learning_score'] = row['learning_score']
                updated['learning_score'] = max(0., min(1., row['learning_score'] + .2*(evidence['value']-.5)))
                updated['learning_source'] = 'temporal_overlay_v1'
        output.append(updated)
    return output
