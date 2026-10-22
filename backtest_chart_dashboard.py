"""Four-panel Excel presentation of recorded backtest account observations."""
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.series import SeriesLabel
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from excel_charts import cache_chart_data, style_native_chart
from monthly_equity import finite_number


def add_backtest_chart_dashboard(book, capital, direction, result, reason=''):
    """Populate Charts without inventing comparisons or intramonth risk data.

    This view consumes the shared account calendar and reconciled directional
    ledger. No strategy-specific fields or independent-side simulations enter
    its calculations. Return coverage for the shared report manifest.
    """
    sheet = book['Charts'] if 'Charts' in book.sheetnames else book.create_sheet('Charts')
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 75
    sheet.freeze_panes = None
    for col in range(1, 26):
        sheet.column_dimensions[get_column_letter(col)].width = 10
    sheet.column_dimensions['M'].width = 3
    for row in range(1, 54):
        sheet.row_dimensions[row].height = 16
    sheet['A2'] = 'Account growth and monthly performance'
    sheet['A2'].font = Font(name='Arial', size=16, bold=True, color='17365D')
    sheet['A3'] = 'UTC months. Cash values use account currency. Account equity includes open P/L.'
    sheet['A3'].font = Font(name='Arial', size=11, color='52647A')
    sheet['V2'] = 'Back to dashboard'
    sheet['V2'].hyperlink = "#'Dashboard'!A1"
    sheet['V2'].font = Font(name='Arial', size=11, color='147D92', underline='single')
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = sheet.page_setup.fitToHeight = 1
    sheet.print_area = 'A1:Y53'
    source = book.create_sheet('Chart Data')
    source.append(['Month (UTC)', 'Account equity (MTM)', 'Account return',
        'Long closed P/L', 'Short closed P/L', 'Account change (MTM)',
        'Initial + Long closed P/L', 'Initial + Short closed P/L',
        'Month-end drawdown', 'Month-end running peak'])
    source.sheet_state = 'hidden'

    if not capital:
        # A journal-only export cannot supply account equity or dated returns.
        # Keep its existing diagnostics, arranged in a grid, and explain why.
        sheet['A4'] = 'Monthly account history was not supplied. Available trade diagnostics are shown below.'
        for i, chart in enumerate(sheet._charts):
            chart.width, chart.height = 22.5, 11.5
            chart.anchor = f'{"A" if i % 2 == 0 else "N"}{6 + 23 * (i // 2)}'
        return []

    sheet._charts.clear()
    initial = finite_number(capital[0].get('opening_equity'))
    source.append(['Start', initial, None, None, None, None,
                   initial if direction else None, initial if direction else None,
                   0 if initial is not None and initial > 0 else None, initial])
    cached = {}
    sides = {row['month']: row for row in direction}
    peak = initial
    for index, row in enumerate(capital, 3):
        side = sides.get(row['month'], {})
        closing = finite_number(row.get('closing_equity'))
        percent = finite_number(row.get('net_return_percent'))
        source.append([row['month'], closing, percent / 100 if percent is not None else None,
            side.get('long_profit'), side.get('short_profit'), row.get('net_profit')])
        for column, key in (('G', 'long_attributed_capital'), ('H', 'short_attributed_capital')):
            if finite_number(side.get(key)) is not None:
                profit_column = 'D' if column == 'G' else 'E'
                source[f'{column}{index}'] = f'=$B$2+SUM({profit_column}$3:{profit_column}{index})'
                cached[(source.title, f'{column}{index}')] = side[key]
        if closing is not None and peak is not None and peak > 0:
            peak = max(peak, closing)
            source[f'J{index}'] = f'=MAX(J{index-1},B{index})'
            source[f'I{index}'] = f'=1-B{index}/J{index}'
            cached[(source.title, f'J{index}')] = peak
            cached[(source.title, f'I{index}')] = 1 - closing / peak
        else:
            # A missing observation invalidates subsequent historical peaks.
            peak = None
    last = len(capital) + 2
    for row in source.iter_rows(min_row=2, max_row=last, max_col=10):
        for cell in row[1:]:
            cell.number_format = '0.00%' if cell.column in (3, 9) else '#,##0.00'
    source.sheet_state = 'hidden'
    coverage = []

    def plot(key, kind, columns, labels, colors, first, anchor, title, units):
        columns_available = [c for c in columns if any(
            finite_number(cached.get((source.title, source.cell(r, c).coordinate), source.cell(r, c).value)) is not None
            for r in range(first, last + 1))]
        made = bool(columns_available)
        coverage.append(dict(chart=key, status='GENERATED' if made else 'UNAVAILABLE',
            reason='' if made else reason or 'Required account observations were not supplied.',
            sheet='Charts', basis='month_end_equity' if key.endswith('drawdown') else 'recorded_account_and_closed_trades'))
        if not made:
            cell = sheet[anchor]
            cell.value = title + ': unavailable. ' + (reason or 'Required observations were not supplied.')
            cell.font = Font(name='Arial', size=11, color='9C5700')
            cell.alignment = Alignment(wrap_text=True, vertical='top')
            return
        chart = BarChart() if kind == 'bar' else LineChart()
        if kind == 'bar':
            chart.type, chart.grouping, chart.overlap, chart.gapWidth = 'col', 'clustered', 0, 65
        chart.title = title
        chart.width, chart.height = 22.5, 11.5
        chart.x_axis.title = 'Month (UTC)'
        chart.y_axis.title = units
        for column, label, color in zip(columns, labels, colors):
            if column not in columns_available:
                continue
            chart.add_data(Reference(source, min_col=column, min_row=first, max_row=last))
            series = chart.series[-1]
            series.tx = SeriesLabel(v=label)
            series.graphicalProperties.solidFill = color
            series.graphicalProperties.line.solidFill = color
            if kind == 'line':
                series.graphicalProperties.line.width = 24000
                series.smooth = False
        chart.set_categories(Reference(source, min_col=1, min_row=first, max_row=last))
        style_native_chart(chart, points=last-first+1,
                           number_format='0.0%' if units == 'Percent' else '#,##0')
        if kind == 'bar' or key.endswith('drawdown'):
            values = [cached.get((source.title, source.cell(r, c).coordinate), source.cell(r, c).value)
                      for c in columns_available for r in range(first, last+1)]
            values = [v for v in values if finite_number(v) is not None]
            if values and min(values) >= 0:
                chart.y_axis.scaling.min = 0
            if kind == 'bar' and values and max(values) <= 0:
                chart.y_axis.scaling.max = 0
        cache_chart_data(book, chart, formula_values=cached)
        chart.visible_cells_only = False
        sheet.add_chart(chart, anchor)

    plot('charts_equity', 'line', (2, 7, 8), ('Account (MTM)', 'Initial + Long closed P/L', 'Initial + Short closed P/L'),
         ('147D92', '33946F', 'D28A39'), 2, 'A6', 'Month-end account equity and side contributions', 'Account currency')
    plot('charts_monthly_return', 'bar', (3,), ('Account return',), ('147D92',),
         3, 'N6', 'Monthly account return (%)', 'Percent')
    plot('charts_monthly_profit', 'bar', (4, 5, 6), ('Long closed P/L', 'Short closed P/L', 'Account change (MTM)'),
         ('33946F', 'D28A39', '147D92'), 3, 'A29', 'Monthly side profit and account change', 'Account currency')
    plot('charts_month_end_drawdown', 'line', (9,), ('Month-end observations',), ('9B4B67',),
         2, 'N29', 'Drawdown at month end (%)', 'Percent')
    sheet['A51'] = 'Long / Short are contributions to one shared account. Closed P/L is booked in the UTC close month.'
    sheet['A52'] = 'Month-end drawdown excludes intramonth falls. See Dashboard for the full-path maximum drawdown.'
    if not direction:
        sheet['A50'] = reason
        sheet['A50'].font = Font(name='Arial', size=11, color='9C5700')
    for address in ('A51', 'A52'):
        sheet[address].font = Font(name='Arial', size=11, color='52647A')
    return coverage
