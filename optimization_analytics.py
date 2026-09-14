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

import numpy as np
import pandas as pd

from optimization_persistence import export_candidates, load_candidates, read_json, write_json
from optimization_ranking import AnalysisConfig, directional_safety, number


RANK_COLUMNS = ['cohort_id', 'evaluation_id', 'candidate_id', 'configuration_id', 'cycle', 'stage',
                'direction_group', 'total_profit_percent', 'maximum_drawdown', 'closed_trades',
                'profit_factor', 'sample_confidence', 'research_robust_score', 'research_safe',
                'eligible', 'primary_rejection_reason', 'objective_score', 'score']


def numeric(frame, column):
    return pd.to_numeric(frame.get(column, pd.Series(index=frame.index, dtype=float)), errors='coerce').replace([np.inf, -np.inf], np.nan)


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


def parameter_analysis(frame, keys, config):
    importance, regions = [], []
    for cohort, original in frame.groupby('cohort_id'):
        # Repeated search visits are not independent evidence of robustness.
        group = original.drop_duplicates('configuration_id', keep='last').copy()
        params = group.parameters_json.map(json.loads)
        for key in keys:
            values = params.map(lambda p: p.get(key))
            observed = values.dropna()
            is_numeric = bool(len(observed)) and observed.map(
                lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)).all()
            targets = ['total_profit_percent', 'maximum_drawdown', 'closed_trades',
                       'profit_factor', 'research_robust_score', 'eligible']
            for target in targets:
                y = numeric(group, target)
                if target == 'maximum_drawdown':
                    y = y.abs()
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
            if not is_numeric or observed.nunique() < 2:
                continue
            numbers = pd.to_numeric(values, errors='coerce')
            labels = pd.cut(numbers, bins=min(config.bins, observed.nunique()), duplicates='drop')
            for label in labels.dropna().unique():
                mask = labels == label
                subset = group[mask]
                metrics = summary(subset)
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
                                    sample_count=len(subset), stability_score=stability,
                                    stable=stable, evidence_scope='marginal_exploratory_not_joint_or_oos', **metrics))
    return (pd.DataFrame(importance, columns=['cohort_id', 'parameter', 'target_metric', 'importance', 'correlation', 'sample_count', 'method']),
            pd.DataFrame(regions, columns=['cohort_id', 'parameter', 'stable_min', 'stable_max', 'sample_count', 'stability_score',
                                         'stable', 'evidence_scope', 'evaluation_count', 'configuration_count', 'median_return',
                                         'mean_return', 'median_drawdown', 'median_profit_factor', 'median_trade_count',
                                         'positive_rate', 'eligible_rate', 'finite_return_count']))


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


def recommendations(frame, leaders):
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
                                 parameters=json.loads(row.parameters_json),
                                 metrics={key: row.get(key) for key in ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'profit_factor')},
                                 research_robust_score=row.research_robust_score, sample_confidence=row.sample_confidence,
                                 stage_eligible=bool(row.eligible), status='research_candidate',
                                 why_selected=role + ' within comparable stage/date cohort; not trading approval')
        output.append(dict(cohort_id=cohort, stage=group.stage.iloc[0], roles=entries))
    return output


def build_report(directory, config=AnalysisConfig(), excel=True):
    directory = Path(directory)
    frame, metadata, keys = load_candidates(directory, config)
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
    metadata['dataset_export'] = export_candidates(frame, output)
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
    valid = frame[~frame.error.astype(bool)].copy()
    funnel = rejection_funnel(frame)
    leaders = direction_leaders(valid, config)
    importance, stability = parameter_analysis(valid, keys, config)
    pareto = pareto_frontier(valid)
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
    for name, table in tables.items():
        table.to_csv(analysis / (name + '.csv'), index=False)
    choices = recommendations(valid, leaders)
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
        'Excel shows at most 5000 rows per sheet; complete research tables are in analysis CSVs.',
        'All-reason rejection percentages can sum above 100%; primary reasons form the exclusive funnel.',
        'Gross profit/loss and expectancy retain the engine closed-trade accounting; net profit includes open PnL.',
    ]
    write_json(output / 'run_metadata.json', clean(metadata))
    if excel:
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
        with pd.ExcelWriter(report / 'optimization_report.xlsx', engine='openpyxl') as writer:
            cohort_labels = {item['cohort_id']: 'C' + str(index).zfill(2) for index, item in enumerate(cohort_rows, 1)}
            for name, table in sheets:
                # Excel is a bounded summary; complete rows stay in CSV/Parquet.
                display = table.drop(columns=['raw_result_json', 'parameters_json'], errors='ignore').head(5000)
                if 'cohort_id' in display:
                    display = display.copy()
                    display['cohort'] = display.cohort_id.map(cohort_labels)
                    display = display.drop(columns=['cohort_id', 'configuration_id', 'evaluation_id'], errors='ignore')
                    display = display[['cohort', *[key for key in display if key != 'cohort']]]
                if display.empty:
                    display = pd.DataFrame({'Status': ['No qualifying observations for this view.']})
                display.to_excel(writer, sheet_name=name, index=False)
                sheet = writer.sheets[name]
                sheet.freeze_panes = 'A2'
                sheet.auto_filter.ref = sheet.dimensions
                for column in sheet.columns:
                    width = max(len(str(cell.value or '')) for cell in column[:101]) + 2
                    sheet.column_dimensions[column[0].column_letter].width = min(65, max(14, width))
            from report_style import style_report
            style_report(writer.book)
            from openpyxl.styles import Alignment
            for sheet in writer.book.worksheets:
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
    # Publish pointer only after every artifact succeeds.
    write_json(directory / 'analytics_latest.json', dict(path=str(output.resolve()), generated_at=metadata['generated_at']))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign', type=Path)
    parser.add_argument('--config', type=Path, help='JSON overrides for AnalysisConfig')
    parser.add_argument('--no-excel', action='store_true')
    args = parser.parse_args()
    config = AnalysisConfig(**(read_json(args.config, {}) if args.config else {}))
    print(build_report(args.campaign, config, excel=not args.no_excel))


if __name__ == '__main__':
    main()
