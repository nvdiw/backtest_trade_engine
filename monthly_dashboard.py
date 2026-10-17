"""The same monthly capital table and two charts in native and plugin reports."""
import html
import math

from monthly_equity import EQUITY_COLUMNS, finite_number

NAVY, GREEN, RED, GRAY = '17365D', '167D68', 'C0504D', '8797AB'
CASH_FORMAT = '#,##0.00;[Red](#,##0.00);"–"'
PERCENT_FORMAT = '0.000"%";[Red](0.000"%");"–"'


def add_monthly_dashboard(book, rows, *, sheet=None, start_row=2, trade_rows=None, result=None):
    """Extend the existing project Excel writer, preserving its other sheets."""
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.chart.marker import DataPoint
    from openpyxl.chart.series import SeriesLabel
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.utils import get_column_letter

    new_dashboard = sheet is None
    if new_dashboard:
        sheet = book.create_sheet('Dashboard', 0)
    source = book.create_sheet('Monthly Capital')
    source.append(EQUITY_COLUMNS)
    for row in rows:
        source.append([row.get(key) for key in EQUITY_COLUMNS])
    # The capital curve includes the opening account value, followed by each
    # month end. Missing observations remain gaps in the chart.
    source.cell(1, 15, 'Capital timeline')
    source.cell(1, 16, 'Net account equity (account currency)')
    source.cell(2, 15, 'Start')
    source.cell(2, 16, rows[0]['opening_equity'] if rows else None)
    for index, row in enumerate(rows, 3):
        source.cell(index, 15, row['month'])
        source.cell(index, 16, row['closing_equity'])
    source.freeze_panes = 'E2'
    source.auto_filter.ref = f'A1:M{max(1, len(rows)+1)}'
    for ws in (sheet, source):
        ws.sheet_view.showGridLines = False
    for cell in source[1]:
        if cell.value is not None:
            cell.fill = PatternFill('solid', fgColor=NAVY)
            cell.font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    source.row_dimensions[1].height = 42
    for column in range(1, 17):
        source.column_dimensions[get_column_letter(column)].width = 22 if column not in (2, 3, 13) else 35
    source.column_dimensions['N'].width = 3
    for cells in source.iter_rows(min_row=2):
        for cell in cells:
            cell.font = Font(name='Calibri', size=11)
            cell.alignment = Alignment(vertical='center')
            if isinstance(cell.value, str):
                cell.data_type = 's'
            if cell.column in (5, 6, 7, 9, 16):
                cell.number_format = CASH_FORMAT
            elif cell.column in (8, 10):
                cell.number_format = PERCENT_FORMAT
            if cell.column == 13:
                cell.alignment = Alignment(vertical='center', wrap_text=True)
        source.row_dimensions[cells[0].row].height = 34
    sheet.cell(start_row, 1, 'Monthly capital and profit')
    sheet.cell(start_row, 1).font = Font(name='Calibri', size=16, bold=True, color=NAVY)
    sheet.row_dimensions[start_row].height = 28
    sheet.cell(start_row+1, 1, 'Net account equity including open P/L, after fees and modeled costs. Partial months are marked *.')
    sheet.cell(start_row+1, 1).font = Font(name='Calibri', size=11, italic=True, color='52647A')
    period = (f"{rows[0].get('observed_start') or rows[0]['month']} to "
              f"{rows[-1].get('observed_end_exclusive') or rows[-1]['month']}" if rows else 'Not supplied')
    sheet.cell(start_row+2, 1, f'Period: {period} | UTC; end exclusive. Cash values use account currency units.')
    sheet.cell(start_row+2, 1).font = Font(name='Calibri', size=11, color='52647A')
    last = len(rows) + 1
    first_equity = rows[0]['opening_equity'] if rows else None
    final_equity = rows[-1]['closing_equity'] if rows else None
    summary = [('Initial equity', first_equity), ('Ending equity', final_equity),
               ('Net change', rows[-1]['cumulative_profit'] if rows else None),
               ('Positive months', f"{sum(r['outcome']=='PROFIT' for r in rows)} / {len(rows)}")]
    for index, (title, value) in enumerate(summary):
        column = 1 + index * 2
        sheet.cell(start_row+3, column, title).font = Font(name='Calibri', size=11, bold=True, color=NAVY)
        cell = sheet.cell(start_row+4, column, value if value is not None else 'n.a.')
        cell.font = Font(name='Calibri', size=13, bold=True, color=NAVY)
        if index < 3:
            cell.number_format = CASH_FORMAT
    header_row = start_row + 6
    headers = ('Month', 'Opening equity', 'Closing equity', 'Net change', 'Return %', 'Cumulative profit', 'Cumulative %', 'Result')
    for column, title in enumerate(headers, 1):
        cell = sheet.cell(header_row, column, title)
        cell.fill = PatternFill('solid', fgColor=NAVY)
        cell.font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        sheet.column_dimensions[get_column_letter(column)].width = max(18, sheet.column_dimensions[get_column_letter(column)].width or 0)
    sheet.row_dimensions[header_row].height = 36
    source_columns = (1, 5, 6, 7, 8, 9, 10, 11)
    for index, row in enumerate(rows, 2):
        target = header_row + index - 1
        for column, original in enumerate(source_columns, 1):
            ref = f"'Monthly Capital'!{get_column_letter(original)}{index}"
            cell = sheet.cell(target, column, f'=IF({ref}="","",{ref})')
            if column == 1:
                # Preserve a readable label even in previews without formula caches.
                cell.value = row['month'] + (' *' if row.get('partial_month') else '')
                cell.data_type = 's'
            cell.font = Font(name='Calibri', size=11, color=NAVY)
            cell.alignment = Alignment(horizontal='left' if column in (1, 8) else 'right', vertical='center')
            if column in (2, 3, 4, 6):
                cell.number_format = CASH_FORMAT
            elif column in (5, 7):
                cell.number_format = PERCENT_FORMAT
        sheet.row_dimensions[target].height = 24
    if rows:
        for column in ('D', 'E'):
            span = f'{column}{header_row+1}:{column}{header_row+len(rows)}'
            for operator, fill, color in [('lessThan', 'FCE4D6', '9C0006'), ('greaterThan', 'E2F0D9', '006100')]:
                sheet.conditional_formatting.add(span, CellIsRule(operator=operator, formula=['0'],
                    fill=PatternFill('solid', fgColor=fill), font=Font(color=color)))
    reason = ('Monthly returns do not reconcile with reported final equity.' if any(r['capital_status']=='UNRECONCILED' for r in rows)
              else 'Starting equity or a monthly observation was not supplied.' if any(r['capital_status']=='UNKNOWN' for r in rows)
              else 'No monthly account observations were supplied.' if not rows else '')
    if reason:
        sheet.cell(start_row+5, 1, reason).font = Font(name='Calibri', size=11, color='9C5700')
    if new_dashboard:
        for column in range(10, 18):
            sheet.column_dimensions[get_column_letter(column)].width = 17
    from monthly_directional import directional_months
    direction, direction_reason = directional_months(rows, trade_rows, result=result)
    if direction:
        return _add_directional_charts(book, sheet, rows, direction, start_row, header_row)
    if trade_rows is not None and direction_reason:
        note_row = header_row + len(rows) + 2
        sheet.cell(note_row, 1, direction_reason).font = Font(name='Arial', size=11, color='9C5700')
    coverage = []
    for key, title, kind, column, first, end, anchor in (
        ('monthly_returns', 'Monthly net return (%)', 'bar', 8, 2, last, header_row),
        ('monthly_capital', 'Account equity by month (cash)', 'line', 16, 2, last+1, header_row+19)):
        available = any(finite_number(source.cell(r, column).value) is not None for r in range(first, end+1))
        coverage.append(dict(chart=key, status='GENERATED' if available else 'UNAVAILABLE',
                             reason='' if available else reason or 'No finite monthly observations were supplied.'))
        if not available:
            continue
        chart = BarChart() if kind == 'bar' else LineChart()
        if kind == 'bar':
            chart.type = 'col'
        chart.title, chart.style = title, 13
        chart.width, chart.height = 26, 10
        chart.legend = None
        chart.display_blanks = 'gap'
        chart.add_data(Reference(source, min_col=column, min_row=1, max_row=end), titles_from_data=True)
        chart.set_categories(Reference(source, min_col=1 if kind=='bar' else 15, min_row=first, max_row=end))
        chart.y_axis.numFmt = '0.0"%"' if kind=='bar' else '#,##0.00'
        chart.x_axis.title = 'Month (UTC; YYYY-MM)' if kind=='bar' else 'Month end (UTC); first point = opening equity'
        chart.y_axis.title = 'Net return (%)' if kind=='bar' else 'Net account equity (account currency)'
        chart.x_axis.tickLblSkip = max(1, math.ceil((end-first+1)/10))
        chart.x_axis.tickMarkSkip = chart.x_axis.tickLblSkip
        chart.x_axis.tickLblPos = 'low'
        series = chart.series[0]
        series.tx = SeriesLabel(v='Net monthly return (%)' if kind=='bar' else 'Net account equity (account currency)')
        values = [finite_number(source.cell(r, column).value) for r in range(first, end+1)]
        # Exact figures are available in the table and native hover tooltips.
        # Explicit labels/fonts avoid automatic Office per-point inheritance.
        if kind == 'bar':
            series.graphicalProperties.solidFill = GREEN
            series.graphicalProperties.line.noFill = True
            for index, row in enumerate(rows):
                point = DataPoint(idx=index)
                point.graphicalProperties.solidFill = RED if row['outcome']=='LOSS' else GREEN if row['outcome']=='PROFIT' else GRAY
                point.graphicalProperties.line.noFill = True
                series.dPt.append(point)
        else:
            chart.smooth = False
            series.smooth = False
            series.graphicalProperties.line.solidFill = '167D8D'
            series.graphicalProperties.line.width = 26000
            series.marker.symbol = 'circle'
            series.marker.size = 3
            series.marker.graphicalProperties.solidFill = '167D8D'
            series.marker.graphicalProperties.line.solidFill = '167D8D'
        from excel_charts import cache_chart_data, style_native_chart
        style_native_chart(chart, points=len(values), number_format=chart.y_axis.numFmt.formatCode)
        if kind == 'bar':
            if all(v is None or v >= 0 for v in values):
                chart.y_axis.scaling.min = 0
            if all(v is None or v <= 0 for v in values):
                chart.y_axis.scaling.max = 0
        cache_chart_data(book, chart)
        # Fixed row heights keep chart objects apart at the default 100% zoom.
        for row in range(anchor, anchor+19):
            sheet.row_dimensions[row].height = max(16, sheet.row_dimensions[row].height or 16)
        sheet.add_chart(chart, f'J{anchor}')
    return coverage


def _add_directional_charts(book, sheet, capital, direction, start_row, header_row):
    """Two reference-style charts using the same closed-trade attribution."""
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.chart.series import SeriesLabel
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from excel_charts import cache_chart_data, style_native_chart

    source = book.create_sheet('Monthly Direction')
    source.sheet_view.showGridLines = False
    source.freeze_panes = 'B2'
    headers = ('Month (UTC)', 'Total net profit', 'Long net profit', 'Short net profit',
        'Total cumulative profit', 'Long cumulative profit', 'Short cumulative profit',
        'Total closed capital', 'Initial + Long contribution', 'Initial + Short contribution')
    source.append(headers)
    initial = capital[0]['opening_equity']
    source.append(['Start', None, None, None, 0, 0, 0, initial, initial, initial])
    cached = {}
    for index, row in enumerate(direction, 3):
        source.append([row['month'], row['total_profit'], row['long_profit'], row['short_profit'],
            f'=E{index-1}+B{index}', f'=F{index-1}+C{index}', f'=G{index-1}+D{index}',
            f'=$H$2+E{index}' if initial is not None else None,
            f'=$H$2+F{index}' if initial is not None else None,
            f'=$H$2+G{index}' if initial is not None else None])
        for column, key in enumerate(('total_cumulative_profit','long_cumulative_profit',
                'short_cumulative_profit','total_closed_capital','long_attributed_capital',
                'short_attributed_capital'), 5):
            cached[(source.title, f'{get_column_letter(column)}{index}')] = row[key]
    source.auto_filter.ref = f'A1:J{source.max_row}'
    for column in range(1, 11):
        source.column_dimensions[get_column_letter(column)].width = 24
    for cell in source[1]:
        cell.fill = PatternFill('solid', fgColor=NAVY)
        cell.font = Font(name='Arial', size=11, bold=True, color='FFFFFF')
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    source.row_dimensions[1].height = 34
    for cells in source.iter_rows(min_row=2):
        source.row_dimensions[cells[0].row].height = 22
        for cell in cells:
            cell.font = Font(name='Arial', size=11)
            cell.alignment = Alignment(vertical='center')
            if cell.column > 1:
                cell.number_format = CASH_FORMAT
    positive = sum(row['total_profit'] > 0 for row in direction)
    note = (f'Closed-trade charts: {positive}/{len(direction)} positive close months, net of costs. '
            'Account table includes open P/L.')
    sheet.cell(start_row+5, 1, note).font = Font(name='Arial', size=11, italic=True, color='52647A')
    notes_row = max(header_row+len(capital)+2, header_row+40)
    for offset, text in enumerate((
        'Long / Short lines = initial capital + that direction\'s cumulative profit in this same backtest.',
        'These are contributions, not independent accounts. Total = Long + Short - initial capital.',
        'The account table includes open P/L. Charts settle the entire trade in its close month.')):
        sheet.cell(notes_row+offset, 1, text).font = Font(name='Arial', size=11, italic=True, color='52647A')
    coverage = []
    for key, kind, columns, first, anchor, title in (
        ('monthly_returns', 'bar', (2, 3, 4), 3, header_row,
         'Monthly net profit: Total, Long, Short'),
        ('monthly_capital', 'line', (8, 9, 10), 2, header_row+18,
         'Capital growth from closed trades')):
        available = kind == 'bar' or initial is not None
        coverage.append(dict(chart=key, status='GENERATED' if available else 'UNAVAILABLE',
            reason='' if available else 'Starting equity was not supplied.',
            basis='closed_trade_net_profit', series=['Total', 'Long', 'Short']))
        if not available:
            continue
        chart = BarChart() if kind == 'bar' else LineChart()
        if kind == 'bar':
            chart.type, chart.grouping, chart.overlap, chart.gapWidth = 'col', 'clustered', 0, 65
        chart.title = title
        chart.width, chart.height = 25, 11
        chart.x_axis.title = 'Close month (UTC)' if kind == 'bar' else 'Month end (UTC); Start = initial capital'
        chart.y_axis.title = 'Net profit (account currency)' if kind == 'bar' else 'Capital (account currency)'
        for column in columns:
            chart.add_data(Reference(source, min_col=column, min_row=first,
                max_row=source.max_row), titles_from_data=False)
        chart.set_categories(Reference(source, min_col=1, min_row=first, max_row=source.max_row))
        for series, label, color in zip(chart.series, ('Total', 'Long', 'Short'),
                                       ('147D92', '33946F', 'D28A39')):
            series.tx = SeriesLabel(v=label)
            series.graphicalProperties.solidFill = color
            if kind == 'bar':
                series.graphicalProperties.line.noFill = True
                series.invertIfNegative = False
            else:
                series.smooth = False
                series.graphicalProperties.line.solidFill = color
                series.graphicalProperties.line.width = 28575 if label == 'Total' else 19050
                series.graphicalProperties.line.prstDash = 'solid' if label == 'Total' else 'dash'
                series.marker.symbol = 'none'
        style_native_chart(chart, points=source.max_row-first+1)
        if kind == 'bar':
            values = [r[k] for r in direction for k in ('total_profit', 'long_profit', 'short_profit')]
            if min(values) >= 0:
                chart.y_axis.scaling.min = 0
            if max(values) <= 0:
                chart.y_axis.scaling.max = 0
        cache_chart_data(book, chart, formula_values=cached)
        for row in range(anchor, anchor+18):
            sheet.row_dimensions[row].height = max(17, sheet.row_dimensions[row].height or 17)
        sheet.add_chart(chart, f'J{anchor}')
    return coverage


def _number(value, percent=False):
    return 'ناموجود' if value is None else f'{value:+,.3f}٪' if percent else f'{value:,.2f}'


def _svg(rows, *, capital=False):
    """Offline SVG; gaps stay gaps, all bar axes include zero."""
    values = ([rows[0]['opening_equity']] + [r['closing_equity'] for r in rows]) if capital and rows else [r['net_return_percent'] for r in rows]
    labels = (['شروع'] + [r['month'] for r in rows]) if capital and rows else [r['month'] for r in rows]
    valid = [v for v in values if v is not None]
    if not valid:
        return '<p class="missing">دادهٔ کافی برای این نمودار موجود نیست.</p>'
    width, height, left, top, bottom = 820, 330, 78, 22, 286
    lo, hi = min(0, min(valid)), max(0, max(valid))
    span = hi-lo or 1
    lo -= span*.07
    hi += span*.07
    y = lambda v: top+(hi-v)/(hi-lo)*(bottom-top)
    step = (width-left-18)/max(1, len(values))
    x = lambda i: left+step*(i+.5)
    parts = ['<svg viewBox="0 0 820 330" role="img" xmlns="http://www.w3.org/2000/svg">',
             '<title>'+('ارزش خالص حساب در پایان هر ماه' if capital else 'درصد سود و زیان ماهانه')+'</title>']
    for i in range(5):
        value = lo+(hi-lo)*i/4
        pos = y(value)
        label = f'{value:,.0f}' if capital else f'{value:.1f}%'
        parts += [f'<line x1="{left}" y1="{pos:.2f}" x2="802" y2="{pos:.2f}" stroke="#e6edf3"/>',
                  f'<text x="{left-9}" y="{pos+4:.2f}" text-anchor="end">{label}</text>']
    if capital:
        segment = []
        for i, value in enumerate(values):
            if value is None:
                if segment:
                    parts.append('<polyline fill="none" stroke="#167d8d" stroke-width="2.5" points="'+' '.join(segment)+'"/>')
                segment = []
                continue
            segment.append(f'{x(i):.2f},{y(value):.2f}')
            parts.append(f'<circle cx="{x(i):.2f}" cy="{y(value):.2f}" r="2.3" fill="#167d8d"><title>{html.escape(labels[i])}: {_number(value)}</title></circle>')
        if segment:
            parts.append('<polyline fill="none" stroke="#167d8d" stroke-width="2.5" points="'+' '.join(segment)+'"/>')
    else:
        parts.append(f'<line x1="{left}" y1="{y(0):.2f}" x2="802" y2="{y(0):.2f}" stroke="#8797ab"/>')
        for i, value in enumerate(values):
            if value is None:
                continue
            color = '#167d68' if value>0 else '#c0504d' if value<0 else '#8797ab'
            parts.append(f'<rect x="{x(i)-step*.32:.2f}" y="{min(y(0),y(value)):.2f}" width="{step*.64:.2f}" height="{max(.8,abs(y(value)-y(0))):.2f}" fill="{color}"><title>{html.escape(labels[i])}: {_number(value,True)}</title></rect>')
    for i, label in enumerate(labels):
        if i % max(1, math.ceil(len(values)/8)) == 0 or i==len(values)-1:
            parts.append(f'<text x="{x(i):.2f}" y="312" text-anchor="middle">{html.escape(label)}</text>')
    return ''.join(parts)+'</svg>'


def monthly_dashboard_html(rows, result):
    name = html.escape(str(result.get('strategy_name') or 'Strategy'))
    start = html.escape(str(result.get('backtest_start') or result.get('range_start') or ''))
    end = html.escape(str(result.get('backtest_end_exclusive') or result.get('range_end') or ''))
    positive = sum(r['outcome']=='PROFIT' for r in rows)
    headings = ['ماه میلادی', 'سرمایهٔ ابتدا', 'سرمایهٔ انتها', 'سود یا زیان', 'بازده ماه', 'سود انباشته', 'بازده انباشته']
    table = []
    for row in rows:
        color = 'profit' if row['outcome']=='PROFIT' else 'loss' if row['outcome']=='LOSS' else ''
        values = [html.escape(row['month'])+(' *' if row.get('partial_month') else ''), _number(row['opening_equity']),
            _number(row['closing_equity']), _number(row['net_profit']), _number(row['net_return_percent'],True),
            _number(row['cumulative_profit']), _number(row['cumulative_return_percent'],True)]
        table.append('<tr>'+''.join(f'<td class="{color if i in (3,4) else ""}">{v}</td>' for i,v in enumerate(values))+'</tr>')
    warning = ('<p class="missing">بازده ماه‌ها با سرمایهٔ نهایی گزارش‌شده تطبیق ندارد؛ مبالغ و نمودار سرمایه نمایش داده نشده‌اند.</p>'
               if any(r['capital_status']=='UNRECONCILED' for r in rows) else
               '<p class="missing">بخشی از اطلاعات سرمایه یا بازده ماهانه موجود نیست. دادهٔ ناموجود با صفر جایگزین نشده است.</p>'
               if any(r['capital_status']=='UNKNOWN' for r in rows) else '')
    return ('<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>سرمایه و سود ماهانه '+name+'</title><style>'
        'body{font:15px Tahoma,Arial,sans-serif;color:#17365d;background:#f5f7fa;margin:0;padding:28px}'
        'main{max-width:1400px;margin:auto}h1{font-size:24px}h2{font-size:18px}.context{color:#52647a;line-height:1.9}'
        '.cards,.plots{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin:24px 0}'
        '.cards{grid-template-columns:repeat(4,minmax(0,1fr))}.card,section{background:white;border:1px solid #e0e7ef;border-radius:9px;padding:18px}'
        '.card strong{display:block;font-size:23px;margin-top:12px;direction:ltr;text-align:right}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}'
        'th{background:#17365d;color:white;padding:15px 12px}td{padding:12px;border-bottom:1px solid #e6edf3;text-align:center;direction:ltr;font-variant-numeric:tabular-nums}'
        '.profit{color:#167d68;background:#edf7f0}.loss{color:#a33136;background:#fff0ea}.missing{color:#9c5700}'
        'svg{width:100%;height:auto;direction:ltr;font:12px Arial,sans-serif;fill:#52647a}'
        '@media(max-width:850px){.plots{grid-template-columns:1fr}.cards{grid-template-columns:repeat(2,1fr)}body{padding:14px}}</style>'
        '<main><h1>سرمایه و سود ماهانه '+name+'</h1><p class="context">'+start+' تا '+end+'، پایان انحصاری<br>'
        'مبنای محاسبه ارزش خالص حساب شامل سود و زیان معاملات باز، پس از هزینه‌هاست. مبالغ در واحد پول حساب هستند. ماه ناقص با * مشخص شده است.</p>'
        '<div class="cards">'+''.join('<div class="card">'+title+'<strong>'+value+'</strong></div>' for title,value in [
            ('سرمایهٔ ابتدا',_number(rows[0]['opening_equity'] if rows else None)),
            ('سرمایهٔ انتها',_number(rows[-1]['closing_equity'] if rows else None)),
            ('سود یا زیان کل',_number(rows[-1]['cumulative_profit'] if rows else None)),('ماه سودده',f'{positive} / {len(rows)}')])+'</div>'+warning+
        '<div class="plots"><section><h2>سود و زیان هر ماه</h2>'+_svg(rows)+'</section><section><h2>تغییر سرمایه در طول ماه‌ها</h2>'+_svg(rows,capital=True)+'</section></div>'
        '<section class="scroll"><table><thead><tr>'+''.join('<th>'+v+'</th>' for v in headings)+'</tr></thead><tbody>'+''.join(table)+
        '</tbody></table></section><p class="context"><a href="monthly/monthly_equity.csv">دریافت جدول CSV</a> · <a href="report_index.html">همهٔ خروجی‌ها</a></p></main></html>')
