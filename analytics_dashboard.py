"""Reporting snapshot and Excel presentation; never an optimizer decision source."""
from dataclasses import dataclass
from pathlib import Path
import time
import json

import numpy as np
import pandas as pd

from optimization_persistence import read_json

TOP_LABELS = {'rank':'Rank', 'candidate_id':'Candidate ID', 'score':'Score',
    'total_profit_percent':'Profit %', 'maximum_drawdown':'Max DD %', 'win_rate':'Win Rate %',
    'closed_trades':'Closed Trades', 'long_trades':'Long Trades', 'short_trades':'Short Trades',
    'long_wins':'Long Wins', 'short_wins':'Short Wins', 'long_profit':'Long Profit', 'short_profit':'Short Profit',
    'long_win_rate':'Long Win Rate %', 'short_win_rate':'Short Win Rate %',
    'discovery_score':'Discovery Score', 'validation_score':'Validation Score', 'stress_score':'Stress Score',
    'walk_forward_score':'WF Score', 'final_score':'Final Score'}

CORE_RESULT_COLUMNS = ['candidate_id','cycle','stage','configuration_id','evaluation_id','cohort_id',
    'objective_score','score','eligible','error','primary_rejection_reason',
    'total_profit_percent','total_profit','maximum_drawdown','closed_trades','wins','losses','win_rate',
    'profit_factor','long_trades','short_trades','long_wins','short_wins','long_profit','short_profit',
    'long_win_rate','short_win_rate','liquidations','total_fees','realized_profit','unrealized_profit',
    'gross_profit','gross_loss','final_balance','open_positions','required_trades','required_directional_trades',
    'long_evidence_status','short_evidence_status','research_robust_score','research_safe','sample_confidence',
    'range_start','range_end','duration_s','evaluation_timestamp','direction_group','strategy','timeframe',
    'parameters_json','source_file','source_row']

TOP_METRICS = ('total_profit_percent', 'maximum_drawdown', 'win_rate', 'closed_trades',
    'long_trades', 'short_trades', 'long_wins', 'short_wins', 'long_profit', 'short_profit',
    'long_win_rate', 'short_win_rate', 'long_evidence_status', 'short_evidence_status', 'liquidations')

def candidate_months(candidate_id, metrics, scope='Final only; partial months retained'):
    """One selected candidate's recorded months, never overlapping stage sums."""
    months=metrics.get('monthly_results')
    if isinstance(months,list):
        return [{**item, 'candidate_id': candidate_id, 'evidence_scope': item.get('evidence_scope', scope)}
                for item in months if isinstance(item,dict)]
    if isinstance(metrics.get('monthly_returns'),list):
        start=metrics.get('backtest_start') or metrics.get('range_start')
        labels=metrics.get('monthly_return_months')
        return [dict(candidate_id=candidate_id,
            month=labels[index] if labels is not None and index<len(labels) else
                  str(pd.Period(start,freq='M')+index) if start else f'Observed month {index+1}',
            return_fraction=value,evidence_scope=scope)
            for index,value in enumerate(metrics['monthly_returns'])]
    return []


@dataclass
class AnalyticsSnapshot:
    """One report session's canonical tables, with original decisions separate."""
    metadata: dict
    tables: dict
    top_candidates: pd.DataFrame
    progress: pd.DataFrame
    stages: pd.DataFrame
    runtime: dict
    diagnostics: pd.DataFrame
    all_results: pd.DataFrame
    monthly: pd.DataFrame
    directions: pd.DataFrame


def build_snapshot(frame, metadata, tables, hall, directory, row_limit=None):
    from optimizer_selection import _auto_candidate_rank_key
    # Exactly the production comparator; stable ties retain persisted HOF order.
    ordered = sorted(hall, key=_auto_candidate_rank_key, reverse=True)
    generation = {}
    promotion = {}
    for path in sorted(Path(directory).glob('cycles/cycle_*/candidate_generation.json')):
        generation[int(path.parent.name.split('_')[-1])] = read_json(path, {})
    for path in sorted(Path(directory).glob('cycles/cycle_*/funnel_yield.json')):
        for stage, evidence in read_json(path, {}).get('stages', {}).items():
            promotion.setdefault(stage, []).append(evidence)
    top = []
    monthly = []
    for rank, record in enumerate(ordered, 1):
        metrics = record.get('stage_metrics', {}).get('final', {})
        row = dict(rank=rank, candidate_id=record.get('candidate_id'),
                   score=record.get('robust_score'), HOF=True, decision=record.get('decision'))
        for key in TOP_METRICS:
            if key in metrics: row[key] = metrics[key]
        for stage, value in record.get('stage_scores', {}).items():
            row[stage + '_score'] = value
        top.append(row)
        # Per-candidate monthly results, never summed across overlapping stages.
        monthly.extend(candidate_months(record.get('candidate_id'),metrics))
    top = pd.DataFrame(top)
    selected = metadata.get('source_state', {})
    if top.empty and selected.get('report_mode') in ('grid','smart') and selected.get('best_metrics'):
        # The persisted production selection, never a research-rank substitute.
        winner = read_json(Path(directory)/'best_params_manifest.json', {})
        metrics = selected['best_metrics']
        top = pd.DataFrame([dict(rank=1, candidate_id=winner.get('candidate_id'),
            score=winner.get('key_metrics',{}).get('objective_score'), HOF=False,
            decision=winner.get('status'),selection_scope=selected['report_mode'],
            **{key:metrics[key] for key in TOP_METRICS if key in metrics})])
        monthly.extend(candidate_months(winner.get('candidate_id'),metrics,'Selected window only; partial months retained'))
    if top.empty:
        top = pd.DataFrame({'Status': ['No persisted optimizer finalists; research rankings are on legacy sheets.']})
    numeric_keys = ('objective_score', 'total_profit_percent', 'maximum_drawdown')
    values = {key: pd.to_numeric(frame.get(key, pd.Series(np.nan, index=frame.index)),
              errors='coerce').replace([np.inf, -np.inf], np.nan) for key in numeric_keys}
    progress = []
    for cycle, group in frame.groupby('cycle', sort=True):
        row = dict(cycle=cycle, evaluated=len(group), unique_candidates=group.candidate_id.nunique())
        source = generation.get(cycle, {})
        row.update(generated_proposals=source.get('proposed'), canonical_unique=source.get('canonical_unique'),
                   selected_candidates=source.get('selected'))
        retained = next((record for record in ordered if record.get('cycle') == cycle), None)
        row['retained_hof_best_score'] = retained.get('robust_score') if retained else None
        for key, series in values.items():
            data = series.loc[group.index]
            row['best_' + key] = data.max() if key != 'maximum_drawdown' else data.abs().min()
            row['median_' + key] = data.median()
        progress.append(row)
    stages = []
    for stage, group in frame.groupby('stage', sort=False):
        # Eligibility is not promotion; promotion counts require decision records.
        evidence = promotion.get(stage, [])
        promoted = sum(item['promoted'] for item in evidence) if evidence and all(item.get('promoted') is not None for item in evidence) else None
        entered = sum(item['evaluated'] for item in evidence) if evidence and all(item.get('evaluated') is not None for item in evidence) else len(group)
        stages.append(dict(stage=stage, entered=entered, observed_rows=len(group), promoted=promoted,
                           not_promoted=entered-promoted if promoted is not None else None,
                           promotion_rate=promoted/entered if promoted is not None and entered else None,
                           eligible=int(group.eligible.sum()),
                           ineligible=int((~group.eligible).sum()), eligible_rate=float(group.eligible.mean()),
                           median_score=values['objective_score'].loc[group.index].median(),
                           best_score=values['objective_score'].loc[group.index].max()))
    if 'walk_forward' in promotion:
        fold_rows = [row for row in stages if row['stage'].startswith('walk_forward_fold_')]
        if fold_rows:
            records = promotion['walk_forward']
            entered = sum(row['evaluated'] for row in records)
            passed = sum(row['promoted'] for row in records) if all(row.get('promoted') is not None for row in records) else None
            stages = [row for row in stages if not row['stage'].startswith('walk_forward_fold_')]
            stages.append(dict(stage='walk_forward',entered=entered,
                observed_rows=sum(row['observed_rows'] for row in fold_rows), promoted=passed,
                not_promoted=entered-passed if passed is not None else None,
                promotion_rate=passed/entered if passed is not None and entered else None))
    if generation and all('selected' in row for row in generation.values()):
        stages.append(dict(stage='generated', entered=sum(row['selected'] for row in generation.values())))
    if hall:
        stages.append(dict(stage='HOF', entered=len(hall)))
    stage_order = {'generated':0,'discovery_rung_01':1,'discovery_rung_02':2,'discovery':3,
                   'validation':4,'stress':5,'walk_forward':6,'final':7,'HOF':8}
    stages.sort(key=lambda row:stage_order.get(row['stage'],6))
    runtime = read_json(Path(directory) / 'optimizer_performance.json', {})
    if not runtime:
        budget = read_json(Path(directory) / 'compute_budget.json', metadata['source_state'].get('compute_budget', {})) if 'source_state' in metadata else {}
        recorded = list(budget.get('stages', budget).values())
        recorded = [row for row in recorded if isinstance(row, dict) and 'stage' in row]
        runtime = dict(stages=[dict(row, evaluations_per_second=row['evaluations']/row['wall_seconds']
                        if row.get('wall_seconds') else None) for row in recorded],
                       workers=metadata['optimizer_config'].get('resolved_cli_config', {}).get('workers'),
                       telemetry_scope='Persisted stage budget; total run and cache counters unavailable') if recorded else {}
    # Explicit benchmark data is separate from live run telemetry.
    diagnostics = pd.DataFrame([
        ('Execution error rows', int(frame.error.fillna('').astype(bool).sum())),
        ('Nonfinite objective rows', int(values['objective_score'].isna().sum())),
        ('Observed stage-ineligible rows', int((~frame.eligible).sum())),
        ('Duplicate proposals', None), ('Canonical duplicate proposals', None),
        ('Invalid proposals', sum(row['invalid'] for row in generation.values()) if generation and all('invalid' in row for row in generation.values()) else None),
        ('Worker retries', runtime.get('retries')), ('Serialization errors', None),
    ], columns=['Metric', 'Value'])
    # Full scalar metrics and parameters remain in Excel. Nested payloads stay
    # in the lossless dataset rather than serializing trade arrays a second time.
    details = frame
    if row_limit is not None and len(frame) > row_limit:
        # Protect persisted winner rows first, then cover every comparable
        # cohort with its strongest descriptive observations within one bound.
        ids = set(top.get('candidate_id', []))
        protected = frame[frame.candidate_id.isin(ids)].drop_duplicates('candidate_id', keep='last').head(row_limit)
        ordered = frame.sort_values('research_robust_score', ascending=False, kind='stable', na_position='last')
        ordered = ordered.assign(_within_cohort=ordered.groupby('cohort_id', sort=False).cumcount())
        ordered = ordered.sort_values('_within_cohort', kind='stable').drop(columns='_within_cohort')
        details = pd.concat([protected, ordered.drop(index=protected.index)]).head(row_limit)
        metadata['detail_view'] = dict(total_rows=len(frame), displayed_rows=len(details),
            policy='Persisted winners first, then cohort-balanced descriptive leaders; not trading approval')
    blobs = [key for key in details if key.endswith('_json') and key != 'parameters_json']
    # Parameter values remain losslessly accessible in parameters_json; avoid
    # duplicating hundreds of the same tune fields as separate Excel columns.
    blobs.extend(metadata['optimizer_config'].get('parameter_grid', {}).keys())
    blobs.extend(key for key in details if details[key].map(lambda value: isinstance(value, (list, dict, tuple))).any())
    raw = details.drop(columns=blobs, errors='ignore')
    # One sortable schema for every plugin. Extension metrics have a fixed
    # JSON column, while the lossless source still retains every original field.
    additional = [key for key in raw if key not in CORE_RESULT_COLUMNS]
    packed = [json.dumps({key:cell_value(value) for key,value in zip(additional,row)},
                       ensure_ascii=False,separators=(',',':'))
              for row in raw[additional].itertuples(index=False,name=None)] if additional else ['{}']*len(raw)
    raw = raw.reindex(columns=CORE_RESULT_COLUMNS).copy()
    raw['additional_scalar_metrics_json'] = packed
    from reporting_contract import DIRECTION_COLUMNS, MONTH_COLUMNS, normalize_months
    directions = top.reindex(columns=DIRECTION_COLUMNS) if 'candidate_id' in top else pd.DataFrame(columns=DIRECTION_COLUMNS)
    return AnalyticsSnapshot(metadata, tables, top, pd.DataFrame(progress), pd.DataFrame(stages),
                             runtime, diagnostics, raw,
                             pd.DataFrame(normalize_months(monthly), columns=MONTH_COLUMNS), directions)


def cell_value(value):
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, np.generic): value = value.item()
    if isinstance(value, float) and not np.isfinite(value): return None
    if value is None or value is pd.NA: return None
    return value


def chart_tables(snapshot):
    """Shared chart sources: full analytical exports, bounded scatter display only."""
    raw = snapshot.all_results
    risk = pd.DataFrame(columns=['candidate_id','cohort_id','stage','objective_score',
        'total_profit_percent','maximum_drawdown','closed_trades','drawdown_magnitude_percent','hof','finalist'])
    if {'maximum_drawdown','total_profit_percent','cohort_id','configuration_id','stage'} <= set(raw):
        final = raw[raw.stage.eq('final')]
        population = final if not final.empty else raw
        if not population.empty:
            cohort = population.groupby('cohort_id', sort=False).size().idxmax()
            risk = population[population.cohort_id.eq(cohort)].drop_duplicates('configuration_id', keep='last')
            cols = [c for c in ('candidate_id','cohort_id','stage','objective_score','total_profit_percent','maximum_drawdown','closed_trades') if c in risk]
            risk = risk[cols].copy()
            for key in ('maximum_drawdown','total_profit_percent','objective_score'):
                if key in risk:
                    risk[key] = pd.to_numeric(risk[key], errors='coerce').replace([np.inf,-np.inf],np.nan)
            risk = risk.dropna(subset=['maximum_drawdown','total_profit_percent'])
            risk['drawdown_magnitude_percent'] = risk.maximum_drawdown.abs()
            ids = set(snapshot.top_candidates.get('candidate_id', []))
            risk['hof'] = risk.candidate_id.isin(ids) if 'candidate_id' in risk else False
            risk['finalist'] = risk.stage.eq('final')
    runtime = pd.DataFrame(snapshot.runtime.get('stages', [])).reindex(columns=[
        'stage','cycle','wall_seconds','evaluations','evaluations_per_second'])
    summaries = []
    if {'stage','wall_seconds'} <= set(runtime):
        total = pd.to_numeric(runtime.wall_seconds,errors='coerce').sum(min_count=1)
        for grain,key in [('stage','stage'),('cycle','cycle')]:
            if key not in runtime: continue
            for label,group in runtime.groupby(key,sort=True):
                seconds=pd.to_numeric(group.wall_seconds,errors='coerce').sum(min_count=1)
                evaluations=pd.to_numeric(group.evaluations,errors='coerce').sum(min_count=1) if 'evaluations' in group else None
                summaries.append(dict(grain=grain,component=label,seconds=seconds,
                    share_percent=100*seconds/total if total else None,evaluations=evaluations,
                    eval_per_second=evaluations/seconds if evaluations is not None and seconds else None))
    return {'job_results': snapshot.all_results,
            'optimization_progress': snapshot.progress, 'stage_funnel': snapshot.stages,
            'candidate_risk_reward': risk, 'monthly_performance': snapshot.monthly,
            'directional_performance': snapshot.directions,
            'runtime_stages': runtime, 'runtime_summary': pd.DataFrame(summaries,
                columns=['grain','component','seconds','share_percent','evaluations','eval_per_second'])}


def write_table(book, name, table, *, final_formats=False, progress=None):
    """Write each scalar/format once and measure only bounded presentation work."""
    from openpyxl.cell.cell import Cell
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo
    from openpyxl.formatting.rule import ColorScaleRule
    from report_style import metric_number_format
    began = time.perf_counter()
    sheet = book.create_sheet(name)
    if table.empty:
        if len(table.columns):
            # Keep the same headers even when a plugin supplies no evidence.
            table = table.copy()
            table.loc[0] = [None] * len(table.columns)
            table.iloc[0, 0] = 'NA — no compatible observations recorded.'
        else:
            table = pd.DataFrame({'Status': ['NA — no compatible observations recorded.']})
    headers = [str(key) for key in table.columns]
    canonical = {label:key for key,label in TOP_LABELS.items()}
    keys = [canonical.get(header, header) for header in headers]
    formats = []
    for header, key in zip(headers, keys):
        fmt = ('0.00"%"' if key in ('total_profit_percent', 'maximum_drawdown', 'win_rate', 'long_win_rate', 'short_win_rate', 'median_return', 'mean_return', 'median_drawdown') else
               '0.00%' if key.endswith('_rate') or key == 'return_fraction' else
               '#,##0' if key in ('cycle', 'rank', 'entered', 'eligible', 'ineligible', 'evaluated', 'unique_candidates', 'sample_count', 'liquidations') or key.endswith(('_trades', '_wins', '_count')) else
               '0.########' if key in ('stable_min', 'stable_max') else '0.00')
        formats.append((metric_number_format(header) if final_formats else None) or fmt)
    widths = [len(header) for header in headers]
    prepare = time.perf_counter()-began
    sheet.append(headers)
    started = time.perf_counter()
    for index, row in enumerate(table.itertuples(index=False, name=None), 2):
        cells = []
        for column, (value, fmt) in enumerate(zip(row, formats), 1):
            value = cell_value(value)
            cell = Cell(sheet, row=index, column=column, value=value)
            # Plugin text is source data, not an Excel formula.
            if isinstance(value, str):
                cell.data_type = 's'
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.number_format = fmt
            cells.append(cell)
            if index <= 51:
                widths[column-1] = max(widths[column-1], len(str(cell.value or '')))
        sheet.append(cells)
        if progress and index % 2000 == 0:
            progress.progress(name+' rows', index-1, len(table))
    write = time.perf_counter()-started
    last_row = len(table)+1
    reference = f'A1:{get_column_letter(len(headers))}{last_row}'
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = reference
    started = time.perf_counter()
    structured = Table(displayName='Report_'+str(len(book.worksheets)), ref=reference)
    structured.tableStyleInfo = TableStyleInfo(name='TableStyleMedium2', showRowStripes=True)
    sheet.add_table(structured)
    tables = time.perf_counter()-started
    started = time.perf_counter()
    for index, (key, width) in enumerate(zip(keys, widths), 1):
        sheet.column_dimensions[get_column_letter(index)].width = 26 if key == 'candidate_id' else min(38, max(16, width+2))
    width_seconds = time.perf_counter()-started
    started = time.perf_counter()
    for index, key in enumerate(keys, 1):
        if key in ('total_profit_percent', 'score', 'maximum_drawdown'):
            letter = get_column_letter(index)
            sheet.conditional_formatting.add(f'{letter}2:{letter}{last_row}', ColorScaleRule(
                start_type='min', start_color='FBE3DF', mid_type='percentile', mid_value=50,
                mid_color='FFF5D9', end_type='max', end_color='DCEFE3'))
    formatting = time.perf_counter()-started
    if not hasattr(book, '_export_timings'): book._export_timings = []
    book._export_timings.append(dict(sheet=name, rows=len(table), columns=len(headers),
        prepare_seconds=prepare, write_and_number_format_seconds=write,
        table_seconds=tables, width_seconds=width_seconds,
        conditional_formatting_seconds=formatting, total_seconds=time.perf_counter()-began))
    if progress and len(table)>=2000:
        progress.progress(name+' rows', len(table), len(table), force=True)
    return sheet


def chart(book, target, sheet, x, y, title, anchor, kind='bar', limit=None):
    started = time.perf_counter()
    from openpyxl.chart import BarChart, LineChart, ScatterChart, Reference, Series
    if sheet.max_row < 2 or x is None or y is None: return
    last = min(sheet.max_row, limit + 1) if limit else sheet.max_row
    if not any(isinstance(sheet.cell(row,y).value,(int,float)) and
               np.isfinite(sheet.cell(row,y).value) for row in range(2,last+1)):
        return
    plot = ScatterChart() if kind == 'scatter' else LineChart() if kind == 'line' else BarChart()
    plot.title, plot.style = title, 13
    plot.width, plot.height = 14, 7
    if kind == 'scatter':
        plot.scatterStyle = 'marker'
        series = Series(Reference(sheet, min_col=y, min_row=2, max_row=last),
                        Reference(sheet, min_col=x, min_row=2, max_row=last), title='Observed candidates')
        series.marker.symbol = 'circle'
        series.marker.size = 3
        series.graphicalProperties.line.noFill = True
        plot.series.append(series)
    else:
        plot.add_data(Reference(sheet, min_col=y, min_row=1, max_row=last), titles_from_data=True)
        plot.set_categories(Reference(sheet, min_col=x, min_row=2, max_row=last))
        if kind == 'line':
            for series in plot.series:
                series.marker.symbol = 'circle'
                series.marker.size = 4
        elif kind == 'horizontal':
            plot.type = 'bar'
    plot.legend = None
    labels = {'drawdown_magnitude_percent':'Max drawdown magnitude (%)',
              'total_profit_percent':'Profit (%)','return_fraction':'Monthly return (%)',
              'importance':'Importance (%)','seconds':'Seconds','component':'Stage / cycle',
              'eval_per_second':'Evaluations / second','entered':'Candidates',
              'profit':'Profit (cash)'}
    plot.x_axis.title = labels.get(sheet.cell(1,x).value,str(sheet.cell(1,x).value))
    plot.y_axis.title = labels.get(sheet.cell(1,y).value,str(sheet.cell(1,y).value))
    if kind == 'scatter':
        plot.x_axis.axPos, plot.y_axis.axPos = 'b', 'l'
    if sheet.cell(1,y).value in ('return_fraction','importance'):
        plot.y_axis.numFmt = '0.0%'
    elif 'percent' in str(sheet.cell(1,y).value) or sheet.cell(1,y).value == 'Profit %':
        plot.y_axis.numFmt = '0.0"%"'
    if sheet.cell(1,x).value == 'drawdown_magnitude_percent':
        plot.x_axis.numFmt = '0.0"%"'
    target.add_chart(plot, anchor)
    from openpyxl.utils import get_column_letter
    if not hasattr(book, '_chart_manifest'): book._chart_manifest = []
    units = lambda metric: ('percent' if metric and ('percent' in str(metric) or metric in ('Profit %','Max DD %')) else
                            'fraction' if metric in ('return_fraction','importance') else
                            'seconds' if metric in ('seconds','wall_seconds') else
                            'evaluations/second' if metric in ('eval_per_second','evaluations_per_second') else
                            'cash' if metric == 'profit' else 'score' if 'score' in str(metric).lower() else 'count/category')
    book._chart_manifest.append(dict(chart_id=f'chart_{len(book._chart_manifest)+1:02}',
        sheet=target.title,title=title,chart_type=kind,anchor=anchor,width_cm=14,height_cm=7,
        source_sheet=sheet.title,source_range=f"'{sheet.title}'!A1:{get_column_letter(sheet.max_column)}{last}",
        x_range=str(Reference(sheet,min_col=x,min_row=2,max_row=last)),
        y_range=str(Reference(sheet,min_col=y,min_row=2,max_row=last)),
        point_count=last-1,x_metric=sheet.cell(1,x).value,y_metric=sheet.cell(1,y).value,
        x_unit=units(sheet.cell(1,x).value),y_unit=units(sheet.cell(1,y).value)))
    if not hasattr(book, '_export_chart_timings'): book._export_chart_timings = []
    book._export_chart_timings.append(dict(title=title, source_sheet=sheet.title,
        source_rows=last-1, source_columns=2, seconds=time.perf_counter()-started))


def write_dashboard(book, snapshot, progress=None):
    """Add requested views before legacy sheets; charts use worksheet ranges."""
    from openpyxl.styles import Font, Alignment
    table_writer = globals()['write_table']
    def write_table(book, name, table):
        return table_writer(book, name, table, final_formats=True, progress=progress)
    started = time.perf_counter()
    dash = book.create_sheet('Dashboard', 0)
    dash.sheet_view.showGridLines = False
    for key in 'ABCDEFGHIJKLMNOPQRST': dash.column_dimensions[key].width = 11
    dash.merge_cells('A2:L2')
    dash['A2'] = 'Optimizer run dashboard'
    dash['A2'].font = Font(size=22, bold=True, color='183153')
    dash.row_dimensions[2].height = 32
    config = snapshot.metadata['optimizer_config']
    first = snapshot.top_candidates.iloc[0].to_dict() if 'candidate_id' in snapshot.top_candidates else {}
    run = snapshot.runtime
    selected_scope = snapshot.metadata.get('source_state',{}).get('report_mode')
    metric_prefix = 'Selected' if selected_scope else 'Final'
    kpis = [('Strategy', config.get('strategy')), ('Profile', config.get('profile')),
            ('Best Candidate ID', first.get('candidate_id')), ('Best Score', first.get('score')),
            (metric_prefix+' Profit %', first.get('total_profit_percent')), (metric_prefix+' Max DD %', first.get('maximum_drawdown')),
            (metric_prefix+' Win Rate %', first.get('win_rate')), (metric_prefix+' Closed Trades', first.get('closed_trades')),
            ('Unique Configurations', snapshot.metadata['configuration_count']),
            ('Evaluated Rows', snapshot.metadata.get('evaluation_count',len(snapshot.all_results))),
            ('HOF Count', len(snapshot.top_candidates) if first.get('HOF') else 0), ('Workers', run.get('workers')),
            ('Elapsed before report (sec)' if 'runtime_scope' in run else 'Total Runtime (seconds)', run.get('total_wall_seconds')),
            ('Evaluations/sec', run.get('evaluations_per_second')),
            ('Reuse Count', run.get('reused_candidates')), ('Campaign ID', snapshot.metadata.get('run_id'))]
    for index, (label, value) in enumerate(kpis):
        row, col = 4 + (index // 4) * 3, 1 + (index % 4) * 3
        dash.cell(row, col, label).font = Font(size=10, color='53677C')
        dash.merge_cells(start_row=row, start_column=col, end_row=row, end_column=col+2)
        dash.merge_cells(start_row=row+1, start_column=col, end_row=row+1, end_column=col+2)
        cell = dash.cell(row+1, col, cell_value(value) if value is not None else 'NA')
        long_label = isinstance(value,str) and len(value) > 28
        cell.font = Font(size=10 if long_label else 14 if isinstance(value, str) else 20, bold=True, color='183153')
        cell.alignment = Alignment(horizontal='left', vertical='center', wrap_text=long_label)
        dash.row_dimensions[row].height = 18
        dash.row_dimensions[row+1].height = 30
        cell.number_format = '0.00"%"' if '%' in label else '#,##0.00' if isinstance(value, float) else '#,##0'
    dash.merge_cells('A17:L17')
    dash['A17'] = ('Winner: persisted optimizer selection; no HOF for this search mode.' if selected_scope else
                   'Winner order: canonical optimizer HOF ranking. Stage eligibility is not promotion.')
    dash['A17'].font = Font(size=10, italic=True, color='53677C')
    dash.merge_cells('A16:L16')
    dash['A16'] = f'Winner triage: {first.get("decision", "NA")}. Final long sample: {first.get("long_evidence_status", "NA")}; short sample: {first.get("short_evidence_status", "NA")}.'
    dash['A16'].font = Font(size=10, color='9C5700')
    top_columns = ['rank','candidate_id','score','HOF','decision',*TOP_METRICS,
                   'discovery_score','validation_score','stress_score','walk_forward_score','final_score']
    top_view = snapshot.top_candidates.head(20).reindex(columns=top_columns).copy()
    if 'candidate_id' not in snapshot.top_candidates:
        top_view['candidate_id'] = 'No persisted optimizer finalists'
    views = [('Top Candidates', top_view.rename(columns=TOP_LABELS)), ('Optimization Progress', snapshot.progress),
             ('Stage Funnel', snapshot.stages), ('Parameter Analysis', snapshot.tables['parameter_stability']),
             ('Monthly Performance', snapshot.monthly), ('Long vs Short', snapshot.directions),
             ('Runtime Performance', pd.DataFrame([(key, value) for key, value in run.items()
                 if value is None or isinstance(value, (str, int, float))], columns=['Metric', 'Value'])),
             ('Diagnostics', snapshot.diagnostics)]
    sheets = {}
    for name, table in views:
        if name == 'Parameter Analysis' and 'parameter_value' in table:
            headers = list(table)
            headers.remove('parameter_value')
            headers.insert(headers.index('parameter')+1,'parameter_value')
            table = table[headers]
        if progress:
            progress.phase('Writing sheet: '+name)
        sheets[name] = write_table(book, name, table)
    # Excel's row limit is respected without dropping raw observations.
    for start in range(0, len(snapshot.all_results), 1_048_575):
        base_name = ('Candidate Details' if snapshot.metadata.get('report_policy',{}).get('mode')=='summary' else 'All Results')
        name = base_name if start == 0 else f'{base_name} {start // 1_048_575 + 1}'
        if progress:
            progress.phase('Writing sheet: '+name)
        write_table(book, name, snapshot.all_results.iloc[start:start+1_048_575])
    progress_sheet = sheets['Optimization Progress']
    headers = [cell.value for cell in progress_sheet[1]]
    if 'best_objective_score' in headers:
        retained = snapshot.progress.retained_hof_best_score.notna().any()
        metric = 'retained_hof_best_score' if retained else 'best_objective_score'
        title = 'Retained HOF best score by cycle' if retained else 'Best stage objective by cycle'
        chart(book, dash, progress_sheet, 1, headers.index(metric)+1, title, 'A19', 'line')
    top = sheets['Top Candidates']
    if 'score' in snapshot.top_candidates:
        headers=[cell.value for cell in top[1]]
        chart(book, dash, top, headers.index('Rank')+1, headers.index('Score')+1,
              'Top optimizer candidates by rank', 'I34', limit=10)
    chart(book, dash, sheets['Stage Funnel'], 1, 2, 'Candidate funnel (includes reuse)', 'A34', 'horizontal')
    if 'maximum_drawdown' in snapshot.all_results and 'total_profit_percent' in snapshot.all_results:
        # Bounded visualization only; full rows and ranking remain untouched.
        comparable = chart_tables(snapshot)['candidate_risk_reward']
        points = comparable
        if len(points) > 2000:
            leaders = points.sort_values('objective_score',ascending=False).head(20) if 'objective_score' in points else points.head(20)
            protected = pd.concat([leaders, points[points.hof | points.finalist]]).drop_duplicates()
            background = points.drop(index=protected.index)
            count = max(0, 2000-len(protected))
            sample = background.iloc[np.linspace(0,len(background)-1,min(count,len(background)),dtype=int)] if count and len(background) else background.iloc[:0]
            points = pd.concat([protected,sample]).sort_index()
        scatter = write_table(book, 'Chart Data', points[['drawdown_magnitude_percent','total_profit_percent']])
        chart(book, dash, scatter, 1, 2, 'Profit vs drawdown: one comparable window (%)', 'I19', 'scatter')
        scatter.sheet_state = 'hidden'
    runtime_stages = pd.DataFrame(run.get('stages', []))
    if not runtime_stages.empty and 'wall_seconds' in runtime_stages:
        stage_sheet = write_table(book, 'Runtime Stages', runtime_stages)
        summary = chart_tables(snapshot)['runtime_summary']
        if not summary.empty:
            stages = write_table(book,'Runtime Chart Data',summary[summary.grain.eq('stage')])
            headers = list(summary)
            chart(book, sheets['Runtime Performance'], stages, headers.index('component')+1, headers.index('seconds')+1,
                  'Recorded runtime by stage (seconds)', 'D2', 'horizontal')
            cycles = summary[summary.grain.eq('cycle')]
            if not cycles.empty:
                rate = write_table(book,'Throughput Chart Data',cycles)
                chart(book, progress_sheet, rate, headers.index('component')+1, headers.index('eval_per_second')+1,
                      'Recorded evaluations per second by cycle', 'U32', 'line')
                rate.sheet_state='hidden'
            stages.sheet_state='hidden'
    importance = snapshot.tables['parameter_importance']
    if not importance.empty:
        final_cohorts = set(snapshot.all_results.loc[snapshot.all_results.stage.eq('final'), 'cohort_id'])
        eligible = importance[importance.target_metric.eq('research_robust_score') & importance.cohort_id.isin(final_cohorts)]
        if eligible.empty:
            eligible = importance[importance.target_metric.eq('research_robust_score')]
        if not eligible.empty:
            # One comparable cohort, one target; never mix stages into an importance score.
            cohort = eligible.cohort_id.iloc[0]
            shown = eligible[eligible.cohort_id.eq(cohort)].sort_values('importance', ascending=False).head(15)
            stage = snapshot.all_results[snapshot.all_results.cohort_id.eq(cohort)].stage.iloc[0]
            evidence = write_table(book, 'Importance Chart Data', shown)
            # The legacy Parameter Importance sheet is appended later by the caller.
            target = book.create_sheet('Parameter Charts')
            chart(book, target, evidence, list(shown).index('parameter')+1, list(shown).index('importance')+1,
                  f'{stage}: research-score importance', 'A2', 'horizontal')
            evidence.sheet_state = 'hidden'
    if not snapshot.monthly.empty:
        center = first.get('candidate_id')
        observations = snapshot.monthly[snapshot.monthly.candidate_id.eq(center)]
        monthly = write_table(book, 'Monthly Chart Data', observations)
        headers = [c.value for c in monthly[1]]
        metric = ('return_fraction' if pd.to_numeric(observations.return_fraction, errors='coerce').notna().any()
                  else 'net_return_percent')
        chart(book, sheets['Monthly Performance'], monthly, headers.index('month')+1, headers.index(metric)+1,
              f'Best optimizer candidate: {"Selected" if selected_scope else "Final"} monthly returns ({"fraction" if metric == "return_fraction" else "percent"})', 'J2')
        monthly.sheet_state = 'hidden'
    for metric, title, anchor in [('best_objective_score','Best stage objective score by cycle','U2'),
                                  ('best_total_profit_percent','Best observed profit by cycle (%)','U17')]:
        headers = list(snapshot.progress)
        if metric in headers:
            chart(book, progress_sheet, progress_sheet, headers.index('cycle')+1, headers.index(metric)+1,title,anchor,'line')
    if {'long_profit','short_profit'} <= set(snapshot.directions) and not snapshot.directions.empty:
        winner = snapshot.directions.iloc[0]
        direction = write_table(book,'Direction Chart Data',pd.DataFrame([
            {'direction':'Long','profit':winner.long_profit}, {'direction':'Short','profit':winner.short_profit}]))
        chart(book,sheets['Long vs Short'],direction,1,2,'Selected candidate directional profit (cash)','J2')
        direction.sheet_state = 'hidden'
    dash['A65'] = 'Generated UTC'
    dash['C65'] = snapshot.metadata.get('generated_at')
    dash['A66'] = 'Run ID'
    dash['C66'] = snapshot.metadata.get('run_id')
    dash['A67'] = 'Best triage'
    dash['C67'] = first.get('decision', 'NA')
    dash['A68'] = 'Risk chart'
    dash['C68'] = f'{comparable.stage.iloc[0]}: one cohort; {len(points)} plotted; drawdown magnitude on X, profit % on Y' if 'points' in locals() and not comparable.empty else 'NA'
    if snapshot.metadata.get('detail_view'):
        view = snapshot.metadata['detail_view']
        dash['A69'] = 'Detail rows'
        dash.merge_cells('C69:L69')
        dash['C69'] = f"{view['displayed_rows']:,} of {view['total_rows']:,}; complete observations remain in source files"
        dash['C69'].alignment = Alignment(wrap_text=True)
        dash.row_dimensions[69].height = 30
    dash.freeze_panes = 'A4'
    dash.sheet_properties.pageSetUpPr.fitToPage = True
    dash.page_setup.orientation = 'landscape'
    dash.page_setup.paperSize = dash.PAPERSIZE_A3
    dash.page_setup.fitToWidth = 1
    coverage = chart_coverage(book)
    coverage_sheet = write_table(book, 'Chart Coverage', pd.DataFrame(coverage))
    for cells in coverage_sheet.iter_rows(min_row=2):
        cells[3].alignment = Alignment(wrap_text=True, vertical='center')
        coverage_sheet.row_dimensions[cells[0].row].height = 42
    book._chart_coverage = coverage
    if snapshot.metadata.get('report_policy',{}).get('deep_analysis') is False:
        for row in coverage:
            if row['chart']=='parameter_importance' and row['status']=='UNAVAILABLE':
                row['reason']='Deferred in summary mode; use --deep-analysis or --full'
        # Update the rendered coverage as well as the manifest.
        for index,row in enumerate(coverage,2):
            coverage_sheet.cell(index,4,row['reason'])
    return time.perf_counter()-started


def chart_coverage(book):
    """A stable registry: missing charts remain explicit rather than disappearing."""
    specifications = [
        ('retained_best', 'Dashboard', 'best score by cycle', 'Persisted HOF or stage objective scores'),
        ('top_candidates', 'Dashboard', 'Top optimizer candidates', 'Persisted optimizer winner/ranking'),
        ('stage_funnel', 'Dashboard', 'Candidate funnel', 'Recorded stage entries'),
        ('risk_reward', 'Dashboard', 'Profit vs drawdown', 'Finite profit and drawdown in one comparable cohort'),
        ('runtime_stage', 'Runtime Performance', 'Recorded runtime by stage', 'Recorded stage wall time'),
        ('runtime_cycle', 'Optimization Progress', 'Recorded evaluations per second', 'Recorded cycle evaluations and wall time'),
        ('parameter_importance', 'Parameter Importance', 'research-score importance', 'Comparable research-score parameter importance'),
        ('monthly_returns', 'Monthly Performance', 'monthly returns', 'Selected candidate recorded monthly fraction or percent returns'),
        ('objective_progress', 'Optimization Progress', 'Best stage objective score', 'Finite stage objective scores'),
        ('profit_progress', 'Optimization Progress', 'Best observed profit', 'Recorded profit percent'),
        ('directional_profit', 'Long vs Short', 'directional profit', 'Recorded long/short cash profit'),
    ]
    manifest = getattr(book, '_chart_manifest', [])
    rows = []
    for key, sheet, fragment, requirement in specifications:
        matches = [item for item in manifest if fragment.lower() in item['title'].lower()]
        # The retained view falls back to the explicitly labelled stage objective.
        if key == 'retained_best' and not matches:
            matches = [item for item in manifest if item['sheet'] == 'Dashboard'
                       and 'Best stage objective by cycle' in item['title']]
        rows.append(dict(chart=key, sheet=sheet, status='GENERATED' if matches else 'UNAVAILABLE',
                         reason='' if matches else 'Required evidence unavailable: '+requirement,
                         title=matches[0]['title'] if matches else None,
                         source=matches[0]['source_range'] if matches else None))
    return rows
