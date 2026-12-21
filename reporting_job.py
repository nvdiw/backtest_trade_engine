"""Shared report consumer for native jobs and external result-producing plugins.

Plugins supply data; this parent-side job owns schemas, presentation and artifacts.
No strategy registry, optimization decisions or RNG are consulted here.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import html
import json
from pathlib import Path
from urllib.parse import quote

from analytics_export import atomic_export_path
from reporting_contract import SCHEMA_VERSION, SUMMARY_COLUMNS, metric_rows, summary_row
from strategy_output import atomic_csv, portable


_result_publications = ContextVar('result_publications', default=None)


@contextmanager
def track_result_publications():
    """Track finished reports for the current CLI invocation, including nested runs."""
    published = set()
    token = _result_publications.set(published)
    try:
        yield published
    finally:
        _result_publications.reset(token)


def write_json(path, value):
    with atomic_export_path(Path(path)) as temporary:
        temporary.write_text(json.dumps(portable(value), ensure_ascii=False, indent=2,
                                       allow_nan=False) + '\n', encoding='utf-8')


@dataclass
class ReportJob:
    directory: Path
    progress: object = None

    def __post_init__(self):
        self.directory = Path(self.directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def publish_result(self, result, parameters, *, excel=True, trade_rows=None,
                       market=None, temporal_config=None):
        """Accept any result mapping; preserve the complete payload alongside a fixed view."""
        from collections.abc import Mapping
        if not isinstance(result, Mapping) or not isinstance(parameters, Mapping):
            raise TypeError('ReportJob requires result and parameters mappings')
        rows = metric_rows(result)
        # Serialize/validate everything before replacing any existing artifact.
        payload, params = portable(result), portable(parameters)
        summary = portable(summary_row(result))
        from monthly_equity import EQUITY_COLUMNS, result_monthly_equity
        from monthly_dashboard import monthly_dashboard_html
        capital = result_monthly_equity(result, parameters)
        # An older completion index must not advertise a partially refreshed set.
        for name in ('artifact_manifest.json', 'report_index.html'):
            (self.directory / name).unlink(missing_ok=True)
        write_json(self.directory / 'result.json', payload)
        write_json(self.directory / 'params.json', params)
        atomic_csv(self.directory / 'run_summary.csv', SUMMARY_COLUMNS, [summary])
        atomic_csv(self.directory / 'metric_availability.csv',
                   ('metric', 'value', 'unit', 'status', 'reason'), portable(rows))
        atomic_csv(self.directory / 'monthly/monthly_equity.csv', EQUITY_COLUMNS, capital)
        with atomic_export_path(self.directory / 'monthly_dashboard.html') as temporary:
            temporary.write_text(monthly_dashboard_html(capital, result), encoding='utf-8')
        write_json(self.directory / 'output_contract.json', dict(schema_version=SCHEMA_VERSION,
                   report_kind='backtest', columns=list(SUMMARY_COLUMNS), metrics=rows))
        log = '\n'.join(['REPORT JOB | backtest | schema '+str(SCHEMA_VERSION),
            *[f"{row['metric']}: {row['value'] if row['status'] == 'AVAILABLE' else row['status']} "
              f"[{row['unit']}]" + (f" | {row['reason']}" if row['reason'] else '') for row in rows]])+'\n'
        with atomic_export_path(self.directory / 'job.log') as temporary:
            temporary.write_text(log, encoding='utf-8')
        if trade_rows is None:
            # Offline re-publication may use the journal saved beside this
            # result; each consumer exposes whether its totals reconcile.
            journal = self.directory / 'trades/data_orders.csv'
            from monthly_equity import finite_number
            if (journal.is_file() and finite_number(result.get('closed_trades')) is not None
                    and finite_number(result.get('realized_profit')) is not None):
                import csv
                with journal.open(encoding='utf-8-sig', newline='') as file:
                    trade_rows = list(csv.DictReader(file))
        from temporal_reporting import publish_for_result
        publish_for_result(self.directory, result, trade_rows, market=market, config=temporal_config)
        if excel:
            self._result_workbook(summary, rows, payload, params, capital, trade_rows)
        else:
            (self.directory / 'run_report.xlsx').unlink(missing_ok=True)
            coverage = [dict(chart=key, status='DISABLED', reason='Excel generation was disabled for this report job')
                        for key in ('monthly_returns','directional_profit','monthly_capital')]
            write_json(self.directory / 'chart_coverage.json', coverage)
        self.publish_index('backtest')
        if (published := _result_publications.get()) is not None:
            published.add(self.directory.resolve())

    def _result_workbook(self, summary, rows, result, parameters, capital, trade_rows=None):
        """Use the project's shared Excel renderer and palette, including for minimal plugins."""
        import pandas as pd
        from openpyxl import Workbook
        from analytics_dashboard import write_table, chart, candidate_months
        from reporting_contract import MONTH_COLUMNS, normalize_months
        from report_style import style_report
        book = Workbook()
        book.remove(book.active)
        metrics = pd.DataFrame(portable(rows))
        write_table(book, 'Run', pd.DataFrame([{'Field': key, 'Value': summary[key]} for key in
                    ('output_schema_version', 'strategy_name', 'symbol', 'timeframe',
                     'backtest_start', 'backtest_end_exclusive', 'chart_file', 'data_file')]), final_formats=True)
        metric_sheet = write_table(book, 'Metrics', metrics, final_formats=True)
        write_table(book, 'Parameters', pd.DataFrame([{'Parameter': key, 'Value': value}
                    for key, value in sorted(parameters.items())], columns=['Parameter', 'Value']))
        months = pd.DataFrame(normalize_months(candidate_months(None, result,
            'Backtest window only; partial months retained')), columns=MONTH_COLUMNS)
        monthly = write_table(book, 'Monthly Performance', months, final_formats=True)
        sides = pd.DataFrame([dict(direction=side.title(), profit=result.get(side+'_profit'),
                    trades=result.get(side+'_trades')) for side in ('long', 'short')])
        direction = write_table(book, 'Long vs Short', sides, final_formats=True)
        extensions = json.loads(summary['plugin_metrics_json'])
        extra_rows = []
        for key, value in extensions.items():
            text = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
            if isinstance(text, str) and len(text) > 2000:
                text = 'Full value available in result.json: '+key
            extra_rows.append({'Field': key, 'Value': text})
        write_table(book, 'Plugin Data', pd.DataFrame(extra_rows, columns=['Field', 'Value']))
        from monthly_dashboard import add_monthly_dashboard
        capital_coverage = add_monthly_dashboard(book, capital, trade_rows=trade_rows, result=result)
        coverage = [capital_coverage[0]]
        for key, title, sheet, frame, x, y in (
                ('directional_profit', 'Recorded directional profit (cash)', direction, sides, 'direction', 'profit'),):
            prior = len(getattr(book, '_chart_manifest', []))
            chart(book, sheet, sheet, list(frame).index(x)+1, list(frame).index(y)+1, title, 'J2')
            made = len(getattr(book, '_chart_manifest', [])) > prior
            coverage.append(dict(chart=key, status='GENERATED' if made else 'UNAVAILABLE',
                                 reason='' if made else 'No finite recorded observations for '+y))
        coverage.append(capital_coverage[1])
        write_table(book, 'Chart Coverage', pd.DataFrame(coverage))
        style_report(book, excluded_sheets=('Dashboard', 'Monthly Capital'))
        from openpyxl.styles import Font, Alignment
        import math
        for name in ('Run', 'Parameters', 'Plugin Data'):
            sheet = book[name]
            width = sheet.column_dimensions['B'].width
            for cells in sheet.iter_rows(min_row=2):
                cell = cells[1]
                if isinstance(cell.value, str):
                    cell.alignment = Alignment(wrap_text=True, vertical='center')
                    lines = sum(max(1, math.ceil(len(line)/max(1, width-3)))
                                for line in cell.value.splitlines())
                    sheet.row_dimensions[cell.row].height = min(409, max(20, lines*16))
                elif isinstance(cell.value, int) and not isinstance(cell.value, bool):
                    cell.number_format = '#,##0'
        for cell in direction['C'][1:]:
            cell.number_format = '#,##0'
        coverage_sheet = book['Chart Coverage']
        for cells in coverage_sheet.iter_rows(min_row=2):
            cells[1].font = Font(color='217346' if cells[1].value=='GENERATED' else '9C5700')
            cells[2].alignment = Alignment(wrap_text=True, vertical='center')
            coverage_sheet.row_dimensions[cells[0].row].height = 32
        for index, row in enumerate(rows, 2):
            metric_sheet.cell(index, 2).number_format = ('#,##0' if row['unit'] == 'count' else
                '0.00"%";[Red]-0.00"%"' if row['unit'] == 'percent' else '#,##0.00;[Red]-#,##0.00')
            metric_sheet.cell(index, 4).font = Font(color='217346' if row['status']=='AVAILABLE' else
                '9C0006' if row['status']=='INVALID' else '9C5700')
            metric_sheet.cell(index, 5).alignment = Alignment(wrap_text=True, vertical='center')
            metric_sheet.row_dimensions[index].height = 30
        from backtest_workbook_layout import organize_backtest_workbook
        dashboard_coverage = organize_backtest_workbook(book, capital, result, trade_rows=trade_rows)
        coverage += dashboard_coverage
        for item in dashboard_coverage:
            coverage_sheet.append([item['chart'], item['status'], item['reason']])
        with atomic_export_path(self.directory / 'run_report.xlsx') as temporary:
            book.save(temporary)
        write_json(self.directory / 'chart_coverage.json', coverage)

    def publish_analytics(self, config, excel=True, runtime_summary=None, options=None):
        from optimization_analytics import _build_report
        return _build_report(self.directory, config, excel, runtime_summary, self.progress, options)

    def publish_monthly_evaluation(self, document):
        """Export the saved out-of-sample results and the selections that preceded them."""
        import pandas as pd
        from openpyxl import Workbook
        from analytics_dashboard import chart, write_table
        from report_style import style_report

        protocol, folds, summary = (document[key] for key in ('protocol', 'folds', 'summary'))
        book = Workbook()
        book.remove(book.active)
        dashboard = write_table(book, 'Dashboard', pd.DataFrame([
            ('Strategy', protocol['strategy']),
            ('Profile', protocol['profile']),
            ('Account model', 'Each month starts independently. The 12-month equity path compounds the observed returns.'),
            *[(key, value) for key, value in summary.items() if key != 'year'],
        ], columns=['Metric', 'Value']))
        dashboard.column_dimensions['A'].width = 28
        dashboard.column_dimensions['B'].width = 58
        for cell, value in dashboard.iter_rows(min_row=2, max_col=2):
            if cell.value in ('median_month_return', 'worst_month_return', 'worst_month_drawdown', 'year_return_percent'):
                value.number_format = '0.00"%";[Red]-0.00"%"'
        metrics = ('total_profit_percent', 'total_profit', 'maximum_drawdown', 'closed_trades',
                   'win_rate', 'profit_factor', 'total_fees', 'long_trades', 'long_profit',
                   'short_trades', 'short_profit')
        results, windows, parameters = [], [], []
        for fold in folds:
            identity = {key: fold[key] for key in ('month', 'status')}
            result = fold.get('result') or {}
            results.append({**identity, **{key: result.get(key) for key in metrics}})
            window = {**identity, 'params_sha256': fold.get('params_sha256')}
            for stage, bounds in (('training', 'train'), ('validation', 'validation'), ('evaluation', 'test')):
                window[f'{stage}_start'], window[f'{stage}_end_exclusive'] = fold[bounds]
                if stage != 'evaluation':
                    stage_result = fold.get(f'{stage}_result') or {}
                    window[f'{stage}_return_percent'] = stage_result.get('total_profit_percent')
            windows.append(window)
            if fold['status'] == 'completed':
                path = self.directory / 'months' / fold['month'] / 'selected_params.json'
                chosen = json.loads(path.read_text(encoding='utf-8'))
                parameters.extend((fold['month'], name, value) for name, value in sorted(chosen.items()))

        monthly = write_table(book, 'Monthly Results', pd.DataFrame(results), final_formats=True)
        window_sheet = write_table(book, 'Selection Windows', pd.DataFrame(windows), final_formats=True)
        for cells in window_sheet.iter_rows(min_row=2):
            for cell in cells:
                if window_sheet.cell(1, cell.column).value.endswith('_return_percent'):
                    cell.number_format = '0.00"%";[Red]-0.00"%"'
        write_table(book, 'Selected Parameters', pd.DataFrame(parameters, columns=['month', 'parameter', 'value']))
        equity = write_table(book, 'Normalized Equity', pd.DataFrame(summary['year']), final_formats=True)
        write_table(book, 'Protocol', pd.DataFrame(protocol.items(), columns=['Field', 'Value']))
        chart(book, dashboard, monthly, 1, 3, 'Monthly out-of-sample return (%)', 'D2')
        chart(book, dashboard, equity, 1, 3, 'Normalized equity', 'D17', kind='line')
        style_report(book, preformatted_sheets=book.sheetnames)
        path = self.directory / 'monthly_evaluation.xlsx'
        with atomic_export_path(path) as temporary:
            book.save(temporary)
        return path

    def publish_index(self, kind):
        """Publish navigation last; raw evidence stays in its original artifact."""
        artifacts = [dict(path=path.relative_to(self.directory).as_posix(), bytes=path.stat().st_size)
                     for path in sorted(self.directory.rglob('*')) if path.is_file()
                     and path.name not in ('report_index.html', 'artifact_manifest.json')
                     and '.tmp' not in path.name]
        write_json(self.directory / 'artifact_manifest.json',
                   dict(schema_version=SCHEMA_VERSION, report_kind=kind, artifacts=artifacts))
        links = ''.join('<li><a href="'+quote(item['path'], safe='/')+'">'+html.escape(item['path'])+
                        '</a> <span>'+f"{item['bytes']:,}"+' bytes</span></li>' for item in artifacts)
        monthly_link = ('<p><a href="monthly_dashboard.html">Monthly capital and profit dashboard</a></p>'
                        if (self.directory / 'monthly_dashboard.html').is_file() else '')
        temporal_link = ('<p><a href="temporal_report.html">اطلس زمانی بازار و عملکرد استراتژی | Temporal atlas</a></p>'
                         if (self.directory / 'temporal_report.html').is_file() else '')
        page = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>Report outputs</title>'
                '<style>body{font:16px system-ui;max-width:1000px;margin:40px auto;padding:20px;'
                'color:#183153}a{color:#1463a5}li{padding:7px}span{color:#53677c}</style>'
                '<h1>Report outputs</h1><p>'+html.escape(kind)+' | schema '+str(SCHEMA_VERSION)+
                '</p>'+monthly_link+temporal_link+'<ul>'+links+'</ul></html>')
        with atomic_export_path(self.directory / 'report_index.html') as temporary:
            temporary.write_text(page, encoding='utf-8')


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result', required=True, type=Path)
    parser.add_argument('--params', type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--no-excel', action='store_true')
    args = parser.parse_args(argv)
    result = json.loads(args.result.read_text(encoding='utf-8'))
    params = json.loads(args.params.read_text(encoding='utf-8')) if args.params else {}
    ReportJob(args.output_dir).publish_result(result, params, excel=not args.no_excel)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
