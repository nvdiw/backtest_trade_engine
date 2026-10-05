"""Offline, versioned optimizer research reports; no trading or search mutations.

Usage: python optimization_analytics.py CAMPAIGN [--config analysis_config.json]
Each invocation publishes a new snapshot under CAMPAIGN/analytics_runs/.
"""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import uuid
import time

import numpy as np
import pandas as pd

from optimization_persistence import export_candidates, load_candidates, read_json, write_json
from optimization_ranking import AnalysisConfig, directional_safety, number


RANK_COLUMNS = ['cohort_id', 'evaluation_id', 'candidate_id', 'configuration_id', 'cycle', 'stage',
                'direction_group', 'total_profit_percent', 'maximum_drawdown', 'closed_trades',
                'profit_factor', 'sample_confidence', 'research_robust_score', 'research_safe',
                'eligible', 'primary_rejection_reason', 'objective_score', 'score']


def numeric(frame, column):
    source = frame[column] if column in frame else pd.Series(index=frame.index, dtype=float)
    return pd.to_numeric(source, errors='coerce').replace([np.inf, -np.inf], np.nan)


def summary(frame):
    errors = frame.get('error', pd.Series('', index=frame.index)).fillna('').astype(bool)
    observed = frame[~errors]
    returns = numeric(observed, 'total_profit_percent')
    return dict(evaluation_count=len(frame), configuration_count=frame.configuration_id.nunique(),
                median_return=returns.median(), mean_return=returns.mean(),
                median_drawdown=numeric(observed, 'maximum_drawdown').abs().median(),
                median_profit_factor=numeric(observed, 'profit_factor').median(),
                median_trade_count=numeric(observed, 'closed_trades').median(),
                positive_rate=float((returns.dropna() > 0).mean()) if returns.notna().any() else None,
                eligible_rate=float(frame.eligible.mean()),
                finite_return_count=int(returns.notna().sum()))


def clean(value):
    """Convert pandas/numpy missing values to portable JSON null."""
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def rejection_funnel(frame):
    rows = []
    for (cohort, cycle), group in frame.groupby(['cohort_id', 'cycle'], dropna=False):
        rejected = group[~group.eligible & ~group.error.fillna('').astype(bool)]
        for kind in ('primary', 'all'):
            counts = {}
            for _, row in rejected.iterrows():
                reasons = json.loads(row.all_rejection_reasons)
                for reason in (reasons[:1] if kind == 'primary' else reasons):
                    counts[reason] = counts.get(reason, 0) + 1
            for reason, count in counts.items():
                rows.append(dict(cohort_id=cohort, cycle=cycle, stage=group.stage.iloc[0],
                                 reason_kind=kind, reason=reason, count=count,
                                 percentage_of_all=100 * count / len(group),
                                 percentage_of_rejected=100 * count / max(1, len(rejected)),
                                 total_evaluations=len(group), rejected_evaluations=len(rejected)))
    return pd.DataFrame(rows, columns=['cohort_id', 'cycle', 'stage', 'reason_kind', 'reason', 'count',
                                      'percentage_of_all', 'percentage_of_rejected', 'total_evaluations', 'rejected_evaluations'])


def pareto_frontier(frame):
    """Exact non-dominated set of safe, stage-eligible observations per cohort.

    Missing/infinite objectives are excluded explicitly. Equal vectors retain
    their identities. Sorting on return limits comparisons to earlier returns.
    """
    output = []
    for _, group in frame.groupby('cohort_id'):
        group = group[group.research_safe & group.eligible].copy()
        objectives = pd.DataFrame({
            'return': numeric(group, 'total_profit_percent'),
            'negative_drawdown': -numeric(group, 'maximum_drawdown').abs(),
            'robust': numeric(group, 'research_robust_score'),
            'pf': numeric(group, 'profit_factor'),
        }).dropna().sort_values('return', ascending=False)
        frontier = []
        for index, vector in objectives.iterrows():
            values = vector.to_numpy()
            if any(np.all(other >= values) and np.any(other > values) for _, other in frontier):
                continue
            frontier = [(i, other) for i, other in frontier
                        if not (np.all(values >= other) and np.any(values > other))]
            frontier.append((index, values))
        output.extend(index for index, _ in frontier)
    return frame.loc[output].copy()


def parameter_analysis(frame, keys, config, progress=None, parameter_base=None):
    importance, regions = [], []
    processed = 0
    progress_total = frame.cohort_id.nunique() * len(keys)
    for cohort, original in frame.groupby('cohort_id'):
        # Repeated search visits are not independent evidence of robustness.
        group = original.drop_duplicates('configuration_id', keep='last').copy()
        params = group.parameters_json.map(json.loads)
        targets = ['total_profit_percent', 'maximum_drawdown', 'closed_trades',
                   'profit_factor', 'research_robust_score', 'eligible']
        target_values = {target: numeric(group, target) for target in targets}
        target_values['maximum_drawdown'] = target_values['maximum_drawdown'].abs()
        reuse_columns = {target for target in targets[:4] if target not in group or group[target].dtype != object
                         or group[target].map(lambda value: isinstance(value, float) or value is None
                             or isinstance(value, int) and value == 0
                             or isinstance(value, str) and value.lower() in ('', 'inf', '-inf', '+inf', 'nan', 'infinity', '-infinity')).all()}
        # Many inherited/directional parameters induce identical partitions.
        # Reuse statistics only within this immutable cohort, never across runs.
        bin_summaries = {}
        parameter_cache = {}
        observed_rows = ~group.error.fillna('').astype(bool) if 'error' in group else pd.Series(True, index=group.index)
        arrays = {target: target_values[target].to_numpy() for target in targets[:4]}
        observed_array = observed_rows.to_numpy()
        eligible_array = group.eligible.to_numpy()
        configuration_present = group.configuration_id.notna().to_numpy()
        def bin_summary(mask):
            identity = tuple(np.flatnonzero(mask.to_numpy()))
            if identity not in bin_summaries:
                evidence = mask & observed_rows
                if all(target in reuse_columns for target in targets[:4]):
                    indices = np.asarray(identity, dtype=int)
                    observed_indices = indices[observed_array[indices]]
                    returns = arrays['total_profit_percent'][observed_indices]
                    present = ~pd.isna(returns)
                    finite_count = int(present.sum())
                    def median(target):
                        values = arrays[target][observed_indices]
                        return np.nanmedian(values) if (~pd.isna(values)).any() else np.nan
                    # pandas nanmean sums a zero-filled array in original order.
                    # Preserve integer accumulation through its existing reducer.
                    mean = (np.where(present, returns, 0).sum() / finite_count
                            if finite_count and returns.dtype.kind == 'f' else
                            target_values['total_profit_percent'][evidence].mean())
                    bin_summaries[identity] = dict(
                        evaluation_count=len(indices), configuration_count=int(configuration_present[indices].sum()),
                        median_return=median('total_profit_percent'), mean_return=mean,
                        median_drawdown=median('maximum_drawdown'), median_profit_factor=median('profit_factor'),
                        median_trade_count=median('closed_trades'),
                        positive_rate=float((returns[present] > 0).mean()) if finite_count else None,
                        eligible_rate=float(eligible_array[indices].mean()), finite_return_count=finite_count)
                    return bin_summaries[identity]
                def metric(target):
                    # Retain subset-specific inference for legacy mixed columns.
                    if target not in reuse_columns:
                        return numeric(group.loc[evidence, [target]], target)
                    return target_values[target][evidence]
                returns = metric('total_profit_percent')
                bin_summaries[identity] = dict(
                    evaluation_count=int(mask.sum()), configuration_count=group.configuration_id[mask].nunique(),
                    median_return=returns.median(), mean_return=returns.mean(),
                    median_drawdown=metric('maximum_drawdown').abs().median(),
                    median_profit_factor=metric('profit_factor').median(),
                    median_trade_count=metric('closed_trades').median(),
                    positive_rate=float((returns.dropna() > 0).mean()) if returns.notna().any() else None,
                    eligible_rate=float(group.eligible[mask].mean()), finite_return_count=int(returns.notna().sum()))
            return bin_summaries[identity]
        for key in keys:
            processed += 1
            if progress:
                progress.progress('Parameter analysis', processed-1, progress_total)
            values = params.map(lambda p: p.get(key, (parameter_base or {}).get(key)))
            identity = tuple(json.dumps(p.get(key), sort_keys=True) for p in params)
            if identity in parameter_cache:
                cached_importance, cached_regions = parameter_cache[identity]
                importance.extend(dict(row, parameter=key) for row in cached_importance)
                regions.extend(dict(row, parameter=key) for row in cached_regions)
                continue
            importance_start, regions_start = len(importance), len(regions)
            observed = values.dropna()
            is_numeric = bool(len(observed)) and observed.map(
                lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)).all()
            for target in targets:
                y = target_values[target]
                valid = values.notna() & y.notna()
                count = int(valid.sum())
                if count < config.minimum_region_samples or values[valid].nunique() < 2:
                    continue
                if is_numeric:
                    x_rank, y_rank = values[valid].astype(float).rank(), y[valid].rank()
                    correlation = x_rank.corr(y_rank) if y_rank.nunique() > 1 else None
                    effect = abs(correlation) if correlation is not None else None
                    method = 'spearman_descriptive'
                else:
                    labels = values[valid].map(lambda v: json.dumps(v, sort_keys=True))
                    means = y[valid].groupby(labels).transform('mean')
                    total = ((y[valid] - y[valid].mean()) ** 2).sum()
                    effect = float(((means - y[valid].mean()) ** 2).sum() / total) if total else 0
                    correlation, method = None, 'grouped_variance_descriptive'
                importance.append(dict(cohort_id=cohort, parameter=key, target_metric=target,
                                       importance=effect, correlation=correlation, sample_count=count, method=method))
            if not is_numeric:
                # Categorical/boolean domains have values, not numeric bins.
                # Reuse the same cohort evidence aggregation; never coerce
                # labels to numbers or fabricate a numeric stability interval.
                labels = values.map(lambda value: json.dumps(value, sort_keys=True))
                for label in labels[values.notna()].unique():
                    mask = labels == label
                    metrics = bin_summary(mask)
                    regions.append(dict(cohort_id=cohort, parameter=key,
                        parameter_value=label, sample_count=int(mask.sum()),
                        stability_score=None, stable=None,
                        evidence_scope='categorical_descriptive_not_joint_or_oos', **metrics))
                parameter_cache[identity] = (importance[importance_start:], regions[regions_start:])
                continue
            if observed.nunique() < 2:
                parameter_cache[identity] = (importance[importance_start:], [])
                continue
            numbers = pd.to_numeric(values, errors='coerce')
            labels = pd.cut(numbers, bins=min(config.bins, observed.nunique()), duplicates='drop')
            for label in labels.dropna().unique():
                mask = labels == label
                metrics = bin_summary(mask)
                support = min(1.0, metrics['finite_return_count'] / config.minimum_region_samples)
                stability = metrics['positive_rate'] * support if metrics['positive_rate'] is not None else None
                stable = (metrics['finite_return_count'] >= config.minimum_region_samples
                          and metrics['positive_rate'] is not None
                          and metrics['positive_rate'] >= config.minimum_positive_rate
                          and metrics['eligible_rate'] >= config.minimum_eligible_rate
                          and metrics['median_return'] > 0
                          and metrics['median_drawdown'] <= config.maximum_drawdown
                          and metrics['median_trade_count'] >= config.minimum_trades)
                regions.append(dict(cohort_id=cohort, parameter=key,
                                    stable_min=numbers[mask].min(), stable_max=numbers[mask].max(),
                                    sample_count=int(mask.sum()), stability_score=stability,
                                    stable=stable, evidence_scope='marginal_exploratory_not_joint_or_oos', **metrics))
            parameter_cache[identity] = (importance[importance_start:], regions[regions_start:])
    if progress:
        progress.progress('Parameter analysis', processed, progress_total, force=True)
    return (pd.DataFrame(importance, columns=['cohort_id', 'parameter', 'target_metric', 'importance', 'correlation', 'sample_count', 'method']),
            pd.DataFrame(regions, columns=['cohort_id', 'parameter', 'stable_min', 'stable_max', 'sample_count', 'stability_score',
                                         'stable', 'evidence_scope', 'evaluation_count', 'configuration_count', 'median_return',
                                         'mean_return', 'median_drawdown', 'median_profit_factor', 'median_trade_count',
                                         'positive_rate', 'eligible_rate', 'finite_return_count'] +
                         (['parameter_value'] if any('parameter_value' in row for row in regions) else [])))


def direction_leaders(frame, config):
    rows = []
    for cohort, group in frame.groupby('cohort_id'):
        for side in ('long', 'short'):
            candidates = group[numeric(group, side + '_trades') > 0].copy()
            candidates['side_profit'] = numeric(candidates, side + '_profit')
            candidates = candidates.dropna(subset=['side_profit'])
            if candidates.empty:
                continue
            reasons = candidates.apply(lambda row: directional_safety(row.to_dict(), side, config), axis=1)
            candidates['direction_safety_reasons'] = reasons.map(json.dumps)
            for role, pool, sort_key in (
                ('best_raw_' + side, candidates, 'side_profit'),
                ('best_robust_' + side, candidates[reasons.map(len).eq(0) & candidates.eligible], 'research_robust_score'),
            ):
                if not pool.empty:
                    row = pool.sort_values(sort_key, ascending=False).iloc[0].to_dict()
                    rows.append(dict(row, role=role, scope='side contribution within tested portfolio'))
    return pd.DataFrame(rows)


def window_analysis(frame):
    """Report observed window metrics without pretending funnel stages are OOS."""
    columns = ['configuration_id', 'candidate_id', 'cycle', 'stage', 'range_start', 'range_end',
               'total_profit_percent', 'maximum_drawdown', 'closed_trades', 'eligible']
    result = frame.reindex(columns=columns).copy()
    result['evidence_scope'] = 'optimizer_selection_data_not_independent_oos'
    return result


def recommendations(frame, leaders, base_parameters=None):
    output = []
    for cohort, group in frame.groupby('cohort_id'):
        safe = group[group.research_safe & group.eligible]
        roles = [('best_raw_return', group, 'total_profit_percent', False),
                 ('best_robust', safe, 'research_robust_score', False),
                 ('lowest_drawdown', safe, 'absolute_drawdown', True)]
        for label in ('LONG_ONLY', 'SHORT_ONLY', 'COMBINED'):
            roles.append(('best_' + label.lower(), safe[safe.direction_group.eq(label)], 'research_robust_score', False))
        for side in ('long', 'short'):
            for kind in ('raw', 'robust'):
                role = 'best_' + kind + '_' + side
                pool = (leaders[leaders.cohort_id.eq(cohort) & leaders.role.eq(role)]
                        if not leaders.empty else group.iloc[:0])
                roles.append((role, pool, side + '_profit', False))
        entries = {}
        for role, pool, key, ascending in roles:
            pool = pool.assign(_sort=numeric(pool, key)).dropna(subset=['_sort'])
            if pool.empty:
                entries[role] = None
                continue
            row = pool.sort_values('_sort', ascending=ascending).iloc[0]
            entries[role] = dict(candidate_id=row.candidate_id, evaluation_id=row.evaluation_id,
                                 parameters={**(base_parameters or {}), **json.loads(row.parameters_json)},
                                 metrics={key: row.get(key) for key in ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'profit_factor')},
                                 research_robust_score=row.research_robust_score, sample_confidence=row.sample_confidence,
                                 stage_eligible=bool(row.eligible), status='research_candidate',
                                 why_selected=role + ' within comparable stage/date cohort; not trading approval')
        output.append(dict(cohort_id=cohort, stage=group.stage.iloc[0], roles=entries))
    return output


def build_report(directory, config=AnalysisConfig(), excel=True, runtime_summary=None, progress=None, options=None):
    """Library calls remain quiet; CLI callers opt into parent-only live UX."""
    from reporting_job import ReportJob
    job = ReportJob(directory, progress)
    if progress is None:
        return job.publish_analytics(config, excel, runtime_summary, options)
    with progress.watch():
        try:
            return job.publish_analytics(config, excel, runtime_summary, options)
        except KeyboardInterrupt:
            progress.emit('INTERRUPTED', 'Analytics interrupted. Optimizer state was not changed; partial report artifacts may remain.')
            raise


def _build_report(directory, config, excel, runtime_summary, progress, options=None):
    began = time.perf_counter()
    timings = {}
    debug = bool(runtime_summary and runtime_summary.get('report_debug'))
    if debug:
        print('Building analytics model...', flush=True)
    directory = Path(directory)
    from report_options import ReportOptions
    options = options or ReportOptions()
    compact = options.compact(directory)
    deep = not compact or options.deep_analysis
    if progress:
        progress.phase('Scanning and loading results')
    if compact:
        frame, metadata, keys = load_candidates(directory, config, progress=progress, compact=True)
    else:
        frame, metadata, keys = (load_candidates(directory, config, progress=progress)
                                 if progress else load_candidates(directory, config))
    timings['raw_result_loading_seconds'] = time.perf_counter() - began
    if frame.empty:
        raise ValueError('No completed evaluation rows found in this campaign')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ') + '_' + uuid.uuid4().hex[:6]
    output = directory / 'analytics_runs' / stamp
    output.mkdir(parents=True, exist_ok=False)
    analysis = output / 'analysis'
    analysis.mkdir()
    frame['error'] = frame.get('error', pd.Series('', index=frame.index)).fillna('')
    frame['absolute_drawdown'] = numeric(frame, 'maximum_drawdown').abs()
    metadata.update(generated_at=datetime.now(timezone.utc).isoformat(), analysis_config=asdict(config),
                    evaluation_count=len(frame), configuration_count=frame.configuration_id.nunique(),
                    score_version='research_robust_v1', eligibility_scope='stage gate; not approved finalist')
    metadata['report_policy'] = dict(mode='summary' if compact else 'full',
        row_limit=options.row_limit if compact else None, deep_analysis=deep,
        aggregate_scope='All recorded evaluations; detail tables may be bounded',
        parameter_encoding='base_tune plus per-row delta' if compact else 'complete per-row mapping')
    if progress:
        progress.phase('Indexing original result files (no archive copy)' if compact else 'Exporting lossless candidate dataset')
    if compact:
        metadata['dataset_export'] = dict(primary=None, fallback=None,
            mode='source_reference', source_directory=str(directory.resolve()),
            manifest='source_dataset.json', reason='Original result files retain complete evidence; no duplicate archive')
        write_json(output/'source_dataset.json', dict(source_directory=str(directory.resolve()),
            source_files=metadata['source_files'], evaluations=len(frame)))
    else:
        metadata['dataset_export'] = export_candidates(frame, output, progress=progress) if progress else export_candidates(frame, output)
    try:
        metadata['report_code_git_commit'] = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=Path(__file__).parent, text=True, stderr=subprocess.DEVNULL).strip()
        metadata['report_code_dirty'] = bool(subprocess.check_output(
            ['git', 'status', '--porcelain'], cwd=Path(__file__).parent, text=True))
    except (OSError, subprocess.CalledProcessError):
        metadata['report_code_git_commit'] = None
    metadata['original_run_git_commit'] = metadata['source_state'].get('git_commit')
    data_file = metadata['optimizer_config'].get('data_file')
    if data_file and Path(data_file).is_file():
        from market_data import MarketDataSource, clear_market_data_cache
        clear_market_data_cache()
        metadata['current_data_coverage'] = MarketDataSource(Path(data_file), metadata['optimizer_config'].get('timeframe')).coverage()
        metadata['current_data_file_stat'] = dict(bytes=Path(data_file).stat().st_size, modified_ns=Path(data_file).stat().st_mtime_ns)
    if progress:
        progress.phase('Aggregating candidate and rejection evidence')
    valid = frame[~frame.error.astype(bool)].copy()
    funnel = rejection_funnel(frame)
    leaders = direction_leaders(valid, config)
    if progress:
        progress.phase('Parameter analysis' if deep else 'Skipping expensive parameter analysis (summary)')
    if deep:
        if compact:
            importance, stability = parameter_analysis(valid, keys, config, progress=progress,
                parameter_base=metadata['optimizer_config'].get('base_tune',{}))
        else:
            importance, stability = (parameter_analysis(valid, keys, config, progress=progress)
                                     if progress else parameter_analysis(valid, keys, config))
    else:
        importance, stability = parameter_analysis(valid.iloc[:0], keys, config)
    if progress:
        progress.phase('Pareto, cohort and window aggregation' if deep else 'Aggregating cohorts and windows (summary)')
    pareto = pareto_frontier(valid) if deep else valid.iloc[:0]
    cohort_rows, cycle_rows, direction_rows = [], [], []
    for cohort, group in frame.groupby('cohort_id'):
        entry = dict(cohort_id=cohort, strategy=group.strategy.iloc[0], timeframe=group.timeframe.iloc[0],
                     stage=group.stage.iloc[0], range_start=group.get('range_start', pd.Series([None])).iloc[0],
                     range_end=group.get('range_end', pd.Series([None])).iloc[0], **summary(group))
        entry['error_count'] = int(group.error.astype(bool).sum())
        thresholds = numeric(group, 'required_trades').fillna(metadata['optimizer_config'].get('minimum_trades', 0))
        too_few = (numeric(group, 'closed_trades') < thresholds) | numeric(group, 'closed_trades').eq(0)
        entry['insufficient_activity_rate'] = float(too_few.mean())
        entry['activity_warning'] = bool(too_few.mean() > config.activity_warning_fraction)
        reasons = group.loc[~group.eligible & ~group.error.astype(bool), 'primary_rejection_reason'].dropna()
        entry['main_rejection_reason'] = reasons.value_counts().index[0] if len(reasons) else None
        cohort_rows.append(entry)
        for cycle, subset in group.groupby('cycle'):
            cycle_rows.append(dict(cohort_id=cohort, cycle=cycle, **summary(subset)))
        for direction, subset in group.groupby('direction_group'):
            direction_rows.append(dict(cohort_id=cohort, direction=direction, **summary(subset)))
    rankings = valid.sort_values(['cohort_id', 'research_safe', 'research_robust_score'], ascending=[True, False, False])
    tables = {'candidate_rankings': rankings.reindex(columns=RANK_COLUMNS), 'rejection_analysis': funnel,
              'direction_analysis': pd.DataFrame(direction_rows), 'cycle_analysis': pd.DataFrame(cycle_rows),
              'cohort_summary': pd.DataFrame(cohort_rows), 'direction_leaders': leaders.reindex(columns=[
                  'role', *RANK_COLUMNS, 'long_trades', 'long_profit', 'short_trades', 'short_profit',
                  'direction_safety_reasons', 'scope']),
              'parameter_importance': importance, 'parameter_stability': stability,
              'stable_regions': stability[stability.stable.eq(True)], 'pareto_frontier': pareto.reindex(columns=RANK_COLUMNS),
              'window_analysis': window_analysis(frame)}
    coverage = {}
    for name, table in tables.items():
        display = table.head(options.row_limit) if compact else table
        display.to_csv(analysis / (name + '.csv'), index=False)
        coverage[name] = dict(total_rows=len(table), exported_rows=len(display),
                             scope='bounded detail' if len(display)<len(table) else 'complete table')
    choices = recommendations(valid, leaders, metadata['optimizer_config'].get('base_tune',{})) if compact else recommendations(valid, leaders)
    write_json(output / 'best_candidates.json', clean(dict(
        scope='research only; original optimizer decisions remain authoritative',
        cohorts=choices)))
    # Preserve original approval evidence separately; never promote a research rank.
    original_hall = read_json(directory / 'hall_of_fame.json', [])
    write_json(output / 'optimizer_finalists.json', clean(original_hall))
    from optimizer_selection import _auto_candidate_decision
    approved = sum(_auto_candidate_decision(row)['decision'] == 'ACCEPT' for row in original_hall)
    metadata['qualified_finalists'] = approved
    metadata['source_state_evaluations'] = metadata['source_state'].get('total_evaluations')
    metadata['source_count_matches_state'] = metadata['source_state_evaluations'] == len(frame)
    metadata['source_changed_during_export'] = any(
        not (directory / item['path']).is_file() or
        (directory / item['path']).stat().st_mtime_ns != item['modified_ns']
        for item in metadata['source_files'])
    validation_paths = [directory / 'walk_forward_research/walk_forward_report.json',
                        directory / 'walk_forward_report.json', directory / 'sealed_holdout/holdout_report.json',
                        *directory.glob('sealed_holdout/*/holdout_report.json')]
    metadata['independent_validation_reports'] = [str(path.relative_to(directory)) for path in validation_paths if path.is_file()]
    metadata['limitations'] = [
        'Sample confidence is a coverage heuristic, not a statistical probability.',
        'Importance and parameter bins are descriptive, adaptively sampled and not causal.',
        'Stable regions are marginal exploratory bins, not joint or out-of-sample validation.',
        'Overlapping stage trades must not be summed as independent evidence.',
        'Stage eligibility does not imply final approval; no research ranking approves trading.',
        'Historical missing metrics/timestamps cannot be reconstructed; raw source rows are retained.',
        'Current dataset coverage is observed now, not proof of the original dataset contents.',
        'Nested walk-forward/holdout results remain in their original reports; they do not feed research rankings.',
        'Summary reports bound detail sheets/CSVs; aggregate statistics include all evaluations. Full mode retains full detail.',
        'All Results uses a fixed primary schema; plugin scalar extensions remain in typed JSON.',
        'Nested payloads remain in original source files; full mode also creates a duplicate lossless dataset.',
        'All-reason rejection percentages can sum above 100%; primary reasons form the exclusive funnel.',
        'Gross profit/loss and expectancy retain the engine closed-trade accounting; net profit includes open PnL.',
    ]
    if not deep:
        metadata['limitations'].append('Parameter importance/stability and exact Pareto analysis deferred; use --deep-analysis or --full.')
    write_json(output / 'run_metadata.json', clean(metadata))
    from analytics_dashboard import build_snapshot, write_dashboard, chart_tables
    if progress:
        progress.phase('Building AnalyticsSnapshot')
    snapshot = build_snapshot(frame, metadata, tables, original_hall, directory,
                              row_limit=options.row_limit if compact else None)
    from reporting_contract import SCHEMA_VERSION, METRICS
    write_json(output / 'output_contract.json', dict(schema_version=SCHEMA_VERSION,
        report_kind='optimization', metrics=METRICS,
        report_policy=metadata['report_policy'],
        parameter_base=metadata['optimizer_config'].get('base_tune',{}) if compact else None,
        missing_data_policy='Unavailable evidence is explicit; no synthetic zeroes'))
    if runtime_summary is not None:
        snapshot.runtime = runtime_summary
    sources = chart_tables(snapshot)
    for name, table in sources.items():
        if len(table.columns):
            display = table.head(options.row_limit) if compact else table
            display.to_csv(analysis / (name+'.csv'), index=False)
            coverage[name] = dict(total_rows=len(table), exported_rows=len(display),
                scope='bounded detail' if len(display)<len(table) else 'complete table')
            if name=='job_results' and compact:
                coverage[name].update(total_rows=len(frame), scope='bounded detail' if len(table)<len(frame) else 'complete table')
    inventory = []
    for name, table in {**tables, **sources}.items():
        if not len(table.columns):
            continue
        inventory.append(dict(filename=name+'.csv', rows=coverage[name]['exported_rows'],
            total_rows=coverage[name]['total_rows'], scope=coverage[name]['scope'], columns=list(table),
            purpose=name.replace('_',' '), consumer='XLSX and external analysis',
            usefulness='Chart source' if name in sources else 'Bounded analytical view' if compact else 'Full analytical evidence',
            duplicate_of='parameter_stability.csv subset' if name == 'stable_regions' else None))
    write_json(output/'csv_inventory.json', inventory)
    metadata['table_coverage'] = coverage
    write_json(output/'run_metadata.json', clean(metadata))
    timings['analytics_build_seconds'] = time.perf_counter() - began
    json_started = time.perf_counter()
    write_json(output / 'analytics_summary.json', clean(dict(
        schema_version=1, run_summary={key: metadata.get(key) for key in
            ('run_id', 'evaluation_count', 'configuration_count', 'qualified_finalists', 'generated_at')},
        top_candidates=snapshot.top_candidates.to_dict('records'),
        cycle_progress=snapshot.progress.to_dict('records'), stage_summary=snapshot.stages.to_dict('records'),
        runtime_summary=snapshot.runtime, diagnostics=snapshot.diagnostics.to_dict('records'))))
    timings['json_report_seconds'] = time.perf_counter() - json_started
    if excel:
        xlsx_started = time.perf_counter()
        report = output / 'report'
        report.mkdir()
        campaign_summary = pd.DataFrame([
            ('Evaluations exported', len(frame)), ('Unique configurations', frame.configuration_id.nunique()),
            ('Qualified optimizer finalists', approved), ('Strategy', metadata['optimizer_config'].get('strategy')),
            ('Timeframe', metadata['optimizer_config'].get('timeframe')),
            ('Latest candle in current data', metadata.get('current_data_coverage', {}).get('last_candle')),
            ('Snapshot export time UTC', metadata['generated_at']),
            ('Source changed during export', 'Yes' if metadata['source_changed_during_export'] else 'No'),
            ('Source count matches checkpoint', 'Yes' if metadata['source_count_matches_state'] else 'No'),
            ('Evaluations in checkpoint', metadata['source_state_evaluations']),
            ('Rows ahead of checkpoint', len(frame) - (metadata['source_state_evaluations'] or 0)),
            ('Independent validation reports available', len(metadata['independent_validation_reports'])),
            ('Research rank is trading approval', 'No'),
        ], columns=['Metric', 'Value'])
        selected = []
        for item in choices:
            for role, entry in item['roles'].items():
                selected.append(dict(cohort_id=item['cohort_id'], role=role,
                    candidate_id=entry['candidate_id'] if entry else None,
                    status='research_candidate' if entry else 'NO_QUALIFYING_RESEARCH_CANDIDATE',
                    **(entry['metrics'] if entry else {})))
        sheets = [('Executive Summary', campaign_summary), ('Stage Summary', pd.DataFrame(cohort_rows)),
                  ('Research Selections', pd.DataFrame(selected)),
                  ('Top Robust Candidates', rankings[rankings.research_safe & rankings.eligible].groupby('cohort_id').head(config.top_rows).reindex(columns=RANK_COLUMNS)),
                  ('Direction Leaders', tables['direction_leaders']), ('Direction Analysis', tables['direction_analysis']),
                  ('Rejection Funnel', funnel), ('Cycle Analysis', tables['cycle_analysis']),
                  ('Pareto Frontier', tables['pareto_frontier']), ('Stable Regions', tables['stable_regions']),
                  ('Parameter Importance', importance),
                  ('Limitations', pd.DataFrame({'Note': metadata['limitations']}))]
        from analytics_export import atomic_export_path
        with atomic_export_path(report / 'optimization_report.xlsx') as workbook_path, \
                pd.ExcelWriter(workbook_path, engine='openpyxl') as writer:
            if debug:
                print('Preparing Dashboard and detailed analysis sheets...', flush=True)
            if progress:
                progress.phase('Building Dashboard and detailed sheets')
            write_dashboard(writer.book, snapshot, progress=progress)
            cohort_labels = {item['cohort_id']: 'C' + str(index).zfill(2) for index, item in enumerate(cohort_rows, 1)}
            for name, table in sheets:
                sheet_started = time.perf_counter()
                if progress:
                    progress.phase('Writing sheet: '+name)
                # Excel is a bounded summary; complete rows stay in CSV/Parquet.
                display = table.drop(columns=['raw_result_json', 'parameters_json'], errors='ignore').head(options.row_limit if compact else 5000)
                if 'cohort_id' in display:
                    display = display.copy()
                    display['cohort'] = display.cohort_id.map(cohort_labels)
                    display = display.drop(columns=['cohort_id', 'configuration_id', 'evaluation_id'], errors='ignore')
                    display = display[['cohort', *[key for key in display if key != 'cohort']]]
                if display.empty:
                    display = pd.DataFrame({'Status': ['No qualifying observations for this view.']})
                prepared = time.perf_counter()-sheet_started
                write_started = time.perf_counter()
                display.to_excel(writer, sheet_name=name, index=False)
                cell_seconds = time.perf_counter()-write_started
                sheet = writer.sheets[name]
                sheet.freeze_panes = 'A2'
                sheet.auto_filter.ref = sheet.dimensions
                width_started = time.perf_counter()
                for column in sheet.iter_cols(max_row=min(sheet.max_row, 101)):
                    width = max(len(str(cell.value or '')) for cell in column[:101]) + 2
                    sheet.column_dimensions[column[0].column_letter].width = min(65, max(14, width))
                writer.book._export_timings.append(dict(sheet=name, rows=len(display), columns=len(display.columns),
                    prepare_seconds=prepared, write_and_number_format_seconds=cell_seconds,
                    width_seconds=time.perf_counter()-width_started, table_seconds=0.,
                    conditional_formatting_seconds=0., total_seconds=time.perf_counter()-sheet_started))
            if 'Parameter Charts' in writer.book.sheetnames:
                temporary = writer.book['Parameter Charts']
                for plot in temporary._charts:
                    writer.book['Parameter Importance'].add_chart(plot, 'I2')
                for item in writer.book._chart_manifest:
                    if item['sheet'] == 'Parameter Charts':
                        item.update(sheet='Parameter Importance', anchor='I2')
                writer.book.remove(temporary)
            write_json(output/'chart_manifest.json', getattr(writer.book,'_chart_manifest',[]))
            write_json(output/'chart_coverage.json', writer.book._chart_coverage)
            pd.DataFrame(writer.book._chart_coverage).to_csv(analysis/'chart_coverage.csv', index=False)
            from report_style import style_report
            if progress:
                progress.phase('Formatting workbook and charts')
            style_started = time.perf_counter()
            style_report(writer.book, excluded_sheets=('Dashboard',),
                         preformatted_sheets=tuple(name for name in writer.book.sheetnames if name not in {name for name, _ in sheets}))
            header_style_seconds = time.perf_counter()-style_started
            formatting_started = time.perf_counter()
            from openpyxl.styles import Alignment
            for sheet in writer.book.worksheets:
                if sheet.title not in {name for name, _ in sheets}:
                    continue
                for column in sheet.columns:
                    name = str(column[0].value or '')
                    width = sheet.column_dimensions[column[0].column_letter].width
                    for cell in column[1:]:
                        if isinstance(cell.value, str) and len(cell.value) > width - 2:
                            import math
                            cell.alignment = Alignment(wrap_text=True, vertical='center')
                            sheet.row_dimensions[cell.row].height = max(sheet.row_dimensions[cell.row].height or 15,
                                15 * math.ceil(len(cell.value) / max(1, width - 2)))
                        if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                            if name.endswith('_rate') or name == 'sample_confidence':
                                cell.number_format = '0.0%'
                            elif name.startswith('percentage_') or name in ('total_profit_percent', 'maximum_drawdown'):
                                cell.number_format = '0.00"%"'
                            elif name.endswith('_count') or name in ('cycle', 'closed_trades', 'long_trades', 'short_trades'):
                                cell.number_format = '#,##0'
                            else:
                                cell.number_format = '#,##0.00'
                if sheet.title in ('Executive Summary', 'Limitations'):
                    sheet.column_dimensions['A'].width = 52 if sheet.title == 'Executive Summary' else 110
                    sheet.column_dimensions['B'].width = 65
                    for row in sheet.iter_rows(min_row=2):
                        sheet.row_dimensions[row[0].row].height = 32
                        for cell in row:
                            cell.alignment = Alignment(wrap_text=True, vertical='center')
                    if sheet.title == 'Executive Summary':
                        for cell in sheet['B'][1:]:
                            if isinstance(cell.value, (int, float)):
                                cell.number_format = '#,##0'
            legacy_format_seconds = time.perf_counter()-formatting_started
            timings['xlsx_build_seconds'] = time.perf_counter() - xlsx_started
            order = ['Dashboard', 'Top Candidates', 'Optimization Progress', 'Stage Funnel',
                     'Parameter Analysis', 'Parameter Importance', 'Monthly Performance', 'Long vs Short',
                     'Runtime Performance', 'Diagnostics']
            for index, name in enumerate(order):
                if name in writer.book.sheetnames:
                    writer.book.move_sheet(name, offset=index-writer.book.sheetnames.index(name))
            save_started = time.perf_counter()
            if progress:
                progress.phase('Saving workbook (ZIP serialization)')
            if debug:
                print('Saving analytics workbook...', flush=True)
        timings['xlsx_save_seconds'] = time.perf_counter() - save_started
    if excel:
        write_json(output / 'xlsx_performance.json', dict(schema_version=1,
            sheet_timings=getattr(writer.book, '_export_timings', []),
            xlsx_total_seconds=timings['xlsx_build_seconds']+timings['xlsx_save_seconds'],
            xlsx_prepare_seconds=sum(row['prepare_seconds'] for row in writer.book._export_timings),
            xlsx_write_seconds=sum(row['write_and_number_format_seconds'] for row in writer.book._export_timings),
            xlsx_style_seconds=header_style_seconds+legacy_format_seconds,
            xlsx_chart_seconds=sum(row['seconds'] for row in getattr(writer.book, '_export_chart_timings', [])),
            xlsx_width_seconds=sum(row['width_seconds'] for row in writer.book._export_timings),
            xlsx_rows=len(frame),
            xlsx_columns=max(row['columns'] for row in writer.book._export_timings),
            xlsx_cells_estimated=68*12+sum((row['rows']+1)*row['columns'] for row in writer.book._export_timings),
            timing_scope='Cell write includes number formats; style is subsequent header/legacy formatting. Dashboard assembly is residual build time.',
            header_style_and_conditional_formatting_seconds=header_style_seconds,
            legacy_number_format_and_wrap_seconds=legacy_format_seconds,
            chart_timings=getattr(writer.book, '_export_chart_timings', []),
            width_policy='header_and_first_50_dashboard_or_100_legacy_rows',
            scatter_policy='existing_one_comparable_cohort_max_2000_points',
            xlsx_build_seconds=timings['xlsx_build_seconds'],
            xlsx_save_seconds=timings['xlsx_save_seconds'],
            xlsx_file_size_bytes=(report / 'optimization_report.xlsx').stat().st_size,
            xlsx_sheets=len(writer.book.worksheets),
            xlsx_charts=sum(len(sheet._charts) for sheet in writer.book.worksheets),
            xlsx_tables=sum(len(sheet.tables) for sheet in writer.book.worksheets)))
    if not excel:
        from analytics_dashboard import chart_coverage
        coverage = chart_coverage(None)
        for row in coverage:
            row.update(status='DISABLED', reason='Excel generation was disabled for this report job')
        write_json(output/'chart_coverage.json', coverage)
        pd.DataFrame(coverage).to_csv(analysis/'chart_coverage.csv', index=False)
    timings['total_reporting_seconds'] = time.perf_counter() - began
    write_json(output / 'report_performance.json', timings)
    from reporting_job import ReportJob
    ReportJob(output).publish_index('optimization')
    # Publish pointer only after every artifact succeeds.
    write_json(directory / 'analytics_latest.json', dict(path=str(output.resolve()), generated_at=metadata['generated_at']))
    if progress:
        from live_progress import duration
        book_metrics = (f' | {len(writer.book.worksheets)} sheets | '
                        f'{sum(len(sheet._charts) for sheet in writer.book.worksheets)} charts') if excel else ''
        progress.label = None
        progress.emit('RUN_COMPLETED', f'\nANALYTICS COMPLETE | {len(frame):,} observations{book_metrics}\n'
                      f'Total {duration(timings["total_reporting_seconds"])} | '
                      f'Load {duration(timings["raw_result_loading_seconds"])} | '
                      f'XLSX build {duration(timings.get("xlsx_build_seconds"))} | '
                      f'Save {duration(timings.get("xlsx_save_seconds"))}\n'
                      f'Output: {output}' + (f'\nXLSX: {report / "optimization_report.xlsx"}' if excel else ''),
                      timings=timings)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign', type=Path)
    parser.add_argument('--config', type=Path, help='JSON overrides for AnalysisConfig')
    parser.add_argument('--no-excel', action='store_true')
    parser.add_argument('--quiet', action='store_true', help='disable live reporting status')
    parser.add_argument('--runtime-events', type=Path, help='optional reporting-only JSONL events')
    parser.add_argument('--full', action='store_true', help='explicit heavy archive: full dataset and all detail rows')
    parser.add_argument('--detail-rows', type=int, default=5000, help='maximum rows per summary CSV/detail sheet (default: 5000)')
    parser.add_argument('--deep-analysis', action='store_true', help='compute expensive parameter/Pareto analysis while keeping files bounded')
    args = parser.parse_args()
    if args.detail_rows < 1:
        parser.error('--detail-rows must be positive')
    config = AnalysisConfig(**(read_json(args.config, {}) if args.config else {}))
    from live_progress import LiveProgress
    progress = LiveProgress(enabled=not args.quiet, events_path=args.runtime_events)
    progress.emit('RUN_STARTED', f'MAGNAL ANALYTICS\nLoading optimization: {args.campaign}')
    try:
        from report_options import ReportOptions
        output = build_report(args.campaign, config, excel=not args.no_excel, progress=progress,
            options=ReportOptions(mode='full' if args.full else 'summary',
                                  row_limit=args.detail_rows, deep_analysis=args.deep_analysis))
        if args.quiet:
            print(output)
    except KeyboardInterrupt:
        raise SystemExit(130)


if __name__ == '__main__':
    main()
