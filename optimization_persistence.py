"""Lossless source-row export; existing checkpoints remain the source of truth."""
import csv
import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path

import pandas as pd
from evaluation_termination import hard_rejected
from strategy_output import result_from_row

from optimization_ranking import enabled, number, rejection_reasons, research_metrics


EVALUATION_FIELDS = frozenset(('candidate_id', 'test_index', 'cycle', 'stage', 'range_start', 'range_end',
    'range_candles', 'duration_s', 'error', 'objective_score', 'time_normalized_score', 'search_stability_score',
    'search_stability_penalty', 'search_stability_json', 'required_trades', 'required_directional_trades',
    'maximum_allowed_drawdown', 'all_rejection_reasons', 'evaluation_timestamp', 'evaluation_started_at',
    'evaluation_finished_at', 'observation_reused_from', 'parameters_json', 'result_json', 'extra_metrics_json',
    'monthly_returns_json'))


def read_json(path, default=None):
    return json.loads(Path(path).read_text(encoding='utf-8')) if Path(path).is_file() else default


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:24]


def scalar(value):
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def canonical_metrics(row):
    """Explicit aliases; never label exposure sizing as time in market."""
    row.update(net_return_percent=number(row.get('total_profit_percent')),
               net_profit=number(row.get('total_profit')), fees=number(row.get('total_fees')),
               estimated_slippage=number(row.get('estimated_slippage')),
               time_in_market=number(row.get('time_in_market')))
    closed = number(row.get('closed_trades'), 0)
    realized = number(row.get('realized_profit'))
    average = realized / closed if realized is not None and closed > 0 else None
    row['average_trade'] = number(row.get('average_trade'), average)
    row['expectancy'] = number(row.get('expectancy'), average)
    for metric in ('gross_profit', 'gross_loss'):
        values = [number(row.get(side + '_' + metric)) for side in ('long', 'short')]
        row[metric] = number(row.get(metric), sum(values) if all(v is not None for v in values) else None)
    wins = number(row.get('wins'), 0)
    row['average_win'] = number(row.get('average_win'), row['gross_profit'] / wins if row['gross_profit'] is not None and wins > 0 else None)
    losses = number(row.get('losses'))
    breakevens = [number(row.get(side + '_breakeven_trades')) for side in ('long', 'short')]
    negative_count = losses - sum(breakevens) if losses is not None and all(v is not None for v in breakevens) else None
    row['average_loss'] = number(row.get('average_loss'), -row['gross_loss'] / negative_count if row['gross_loss'] is not None and negative_count and negative_count > 0 else None)
    for label, metric, operation in [('largest_win', 'best_trade', max), ('largest_loss', 'worst_trade', min)]:
        values = [number(row.get(side + '_' + metric)) for side in ('long', 'short')
                  if number(row.get(side + '_trades'), 0) > 0]
        row[label] = number(row.get(label), operation([0.0, *values]) if values and all(v is not None for v in values) else None)
    return row


def source_files(directory):
    files = sorted(Path(directory).glob('cycles/cycle_*/*_results.csv*'))
    if not files and not (Path(directory)/'auto_state.json').is_file():
        files = [path for path in (Path(directory)/'optimization_results.csv',
                                  Path(directory)/'optimization_results.csv.gz') if path.is_file()]
    # An interrupted compression may leave both representations. Read once.
    plain = {str(path) for path in files if path.suffix == '.csv'}
    return [path for path in files if path.suffix == '.csv' or
            (path.suffix == '.gz' and str(path)[:-3] not in plain)]


def load_candidates(directory, analysis_config, progress=None, *, compact=False):
    directory = Path(directory)
    state = read_json(directory / 'auto_state.json', {})
    config = state.get('config', {})
    campaign_config = read_json(directory / 'campaign_config.json', {})
    manifest = read_json(directory / 'research_manifest.json', {})
    if not state:
        summary = read_json(directory/'optimization_summary.json', {})
        profile = read_json(directory/'parameter_profile.json', {})
        if not summary or not source_files(directory):
            raise ValueError('Expected an Auto campaign or completed grid/smart results with optimization_summary.json')
        config = dict(campaign_config, strategy=summary.get('strategy',profile.get('strategy')),
            parameter_grid=profile.get('parameter_grid',{}), base_tune=summary.get('best_params') or {},
            minimum_trades=summary.get('minimum_trades',0),
            maximum_allowed_drawdown=summary.get('maximum_allowed_drawdown'))
        state = dict(summary,config=config,report_mode=summary.get('mode'))
    run_id = fingerprint([str(directory.resolve()), state.get('created_at'), config])
    keys = list(config.get('parameter_grid', {}))
    files = source_files(directory)
    records, provenance = [], []
    if compact:
        from analytics_dashboard import CORE_RESULT_COLUMNS
        from reporting_contract import METRICS
        projected = set(CORE_RESULT_COLUMNS) | set(METRICS) | {
            'enable_long','enable_short','required_trades','required_directional_trades',
            'maximum_allowed_drawdown','all_rejection_reasons','research_quality_policy',
            'evaluation_hard_rejected','evaluation_termination','termination_reason',
            'termination_status','termination_policy','evaluation_censored','evaluation_status',
            'backtest_days','range_candles','duration_days','exposure_time_fraction',
            'estimated_slippage','time_in_market','average_trade','expectancy',
            'largest_win','largest_loss','gross_profit','gross_loss',
            'long_gross_profit','short_gross_profit','long_gross_loss','short_gross_loss',
            'long_breakeven_trades','short_breakeven_trades','long_best_trade','short_best_trade',
            'long_worst_trade','short_worst_trade','test_index'}
        projected -= {'parameters_json'}
    # CSVs repeat immutable scalar strings millions of times in long campaigns.
    # This bounded cache lives only for this report. Nested JSON is deliberately
    # decoded separately so no mutable object is shared between observations.
    cached_scalar = lru_cache(maxsize=4096)(scalar)
    def decode(value):
        if isinstance(value, str) and len(value) <= 128 and not value.lstrip().startswith(('{', '[')):
            return cached_scalar(value)
        return scalar(value)
    for file_index, path in enumerate(files, 1):
        if progress:
            progress.progress('Loading result files', file_index-1, len(files), force=file_index == 1)
        relative = path.relative_to(directory).as_posix()
        provenance.append(dict(path=relative, bytes=path.stat().st_size,
                               modified_ns=path.stat().st_mtime_ns))
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt', encoding='utf-8', newline='') as handle:
            for ordinal, raw in enumerate(csv.DictReader(handle), 1):
                params = dict(config.get('base_tune', {}))
                params.update({key: decode(raw[key]) for key in keys if raw.get(key) not in (None, '')})
                if raw.get('parameters_json'):
                    params.update(json.loads(raw['parameters_json']))
                row = {key: decode(value) for key, value in raw.items()
                       if not compact or key in projected}
                if raw.get('extra_metrics_json'):
                    row.update({key: value for key, value in json.loads(raw['extra_metrics_json']).items()
                                if key not in raw and key not in EVALUATION_FIELDS and (not compact or key in projected)})
                if raw.get('result_json'):
                    # Keep evaluation identity/gates separate from arbitrary
                    # strategy keys while exposing its metrics to analysis.
                    for key, value in result_from_row(raw, ()).items():
                        if key not in EVALUATION_FIELDS and (not compact or key in projected) and (key not in raw or raw[key] in (None, '')
                                or key in ('score', 'closed_trades', 'total_profit_percent')):
                            row[key] = value
                # Preserve every original field, including infinities and blanks.
                if not compact:
                    row['raw_result_json'] = json.dumps(raw, ensure_ascii=False)
                row.update(run_id=run_id, strategy=config.get('strategy'),
                           timeframe=config.get('timeframe'), symbol=config.get('symbol') or campaign_config.get('symbol'),
                           random_seed=config.get('seed'), source_file=relative,
                           source_row=ordinal, parameters_json=json.dumps(
                               {key:value for key,value in params.items() if
                                key not in config.get('base_tune',{}) or
                                value != config.get('base_tune',{}).get(key)} if compact else params, sort_keys=True),
                           configuration_id=fingerprint([config.get('strategy'), config.get('timeframe'), params]))
                row['evaluation_id'] = fingerprint([run_id, relative.removesuffix('.gz'), ordinal])
                row.setdefault('evaluation_timestamp', None)
                row['cycle'] = row.get('cycle') or (1 if state.get('report_mode') else int(path.parent.name.split('_')[-1]))
                row['stage'] = row.get('stage') or state.get('report_mode') or path.name.split('_results.csv')[0]
                if state.get('report_mode'):
                    row.setdefault('candidate_id', f"test-{row.get('test_index',ordinal)}")
                for side in ('long', 'short'):
                    row['enable_' + side] = enabled(params.get('enable_' + side, row.get('enable_' + side)))
                row['direction_group'] = ('COMBINED' if row['enable_long'] and row['enable_short'] else
                                          'LONG_ONLY' if row['enable_long'] else
                                          'SHORT_ONLY' if row['enable_short'] else 'DISABLED')
                row['eligible'] = (number(row.get('objective_score')) is not None
                                   and not row.get('error') and not hard_rejected(row))
                reasons = (json.loads(raw['all_rejection_reasons']) if raw.get('all_rejection_reasons')
                           else rejection_reasons(row, config))
                row['primary_rejection_reason'] = reasons[0] if reasons else None
                row['all_rejection_reasons'] = json.dumps(reasons)
                row['rejection_provenance'] = 'recorded' if raw.get('all_rejection_reasons') else 'reconstructed_from_available_gates'
                row['cohort_id'] = fingerprint([row.get(key) for key in
                    ('strategy', 'timeframe', 'stage', 'range_start', 'range_end')])
                row.update(research_metrics(row, analysis_config))
                canonical_metrics(row)
                records.append(row)
                if progress and ordinal % 1000 == 0:
                    progress.progress('Reading '+relative, ordinal, None)
        if progress:
            progress.progress('Loading result files', file_index, len(files), force=True,
                              rows_loaded=len(records))
    if progress:
        progress.phase(f'Creating DataFrame ({len(records):,} rows)')
    return pd.DataFrame(records), dict(schema_version=1, run_id=run_id, source_directory=str(directory.resolve()),
                                      optimizer_config=config, source_state=state, source_files=provenance,
                                      campaign_config=campaign_config, original_research_manifest=manifest,
                                      load_mode='compact' if compact else 'lossless'), keys


def export_candidates(frame, directory, progress=None):
    """Prefer Parquet; fall back to losslessly compressed CSV without extra copies.

    Nested raw/parameter JSON strings preserve source types even when pandas
    infers nullable numeric columns. Raw nonfinite strings are not discarded.
    """
    directory = Path(directory)
    try:
        from analytics_export import atomic_export_path
        with atomic_export_path(directory/'candidates.parquet') as temporary:
            frame.to_parquet(temporary, index=False)
        return {'primary': 'candidates.parquet', 'fallback': None}
    except (ImportError, ValueError, TypeError) as error:
        # Reporting export only: retain the exact CSV bytes and compression level.
        # Large frames overlap CSV formatting with a bounded gzip consumer.
        if len(frame) >= 2000:
            from analytics_export import export_gzip_csv
            export_gzip_csv(frame, directory / 'candidates.csv.gz', progress=progress)
        else:
            frame.to_csv(directory / 'candidates.csv.gz', index=False, compression={'method': 'gzip', 'compresslevel': 3})
        return {'primary': 'candidates.csv.gz', 'fallback': str(error)}
