"""Shared readable chart layout for optimizer, audit and trade workbooks."""

import math


def style_native_chart(chart, *, points=0, number_format='#,##0'):
    """Explicit Office drawing settings, shared with the offline preview.

    Avoid per-point automatic label inheritance: some Excel versions display
    category/series names even when a renderer only shows the value.
    """
    from openpyxl.chart.axis import ChartLines
    from openpyxl.chart.label import DataLabelList
    from openpyxl.chart.shapes import GraphicalProperties
    from openpyxl.chart.text import RichText
    from openpyxl.drawing.line import LineProperties
    from openpyxl.drawing.text import (CharacterProperties, Font, Paragraph,
                                       ParagraphProperties)

    def text(size=1100, color='52647A', bold=False):
        return RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=CharacterProperties(
            sz=size, b=bold, solidFill=color, latin=Font(typeface='Arial'),
            ea=Font(typeface='Arial'), cs=Font(typeface='Arial'))))])

    def title_style(title, size):
        if title is None:
            return
        title.txPr = text(size, '17365D')
        if title.tx and title.tx.rich:
            for paragraph in title.tx.rich.p:
                paragraph.pPr = text(size, '17365D').p[0].pPr
                for run in paragraph.r:
                    run.rPr = CharacterProperties(sz=size, solidFill='17365D',
                        latin=Font(typeface='Arial'), ea=Font(typeface='Arial'), cs=Font(typeface='Arial'))
        title.overlay = False

    chart.style = None
    chart.roundedCorners = False
    chart.txPr = text()
    chart.graphical_properties = GraphicalProperties(solidFill='FFFFFF',
        ln=LineProperties(noFill=True))
    chart.plot_area.spPr = GraphicalProperties(solidFill='FFFFFF', ln=LineProperties(noFill=True))
    chart.display_blanks = 'gap'
    title_style(chart.title, 1400)
    chart.y_axis.numFmt = number_format
    chart.y_axis.numFmt.sourceLinked = False
    chart.x_axis.majorGridlines = None
    chart.y_axis.majorGridlines = ChartLines(spPr=GraphicalProperties(
        ln=LineProperties(solidFill='E2E8EF', w=9525, prstDash='dash')))
    for axis in (chart.x_axis, chart.y_axis):
        axis.txPr = text()
        axis.delete = False
        axis.majorTickMark = axis.minorTickMark = 'none'
        axis.spPr = GraphicalProperties(ln=LineProperties(solidFill='CFD8E3', w=9525))
        title_style(axis.title, 1100)
    chart.x_axis.tickLblPos = 'low'
    chart.y_axis.axPos = 'l'
    if hasattr(chart.x_axis, 'tickLblSkip'):
        chart.x_axis.tickLblSkip = max(1, math.ceil(points / 12))
        chart.x_axis.tickMarkSkip = chart.x_axis.tickLblSkip
    chart.dLbls = DataLabelList(showVal=False, showSerName=False, showCatName=False,
        showLegendKey=False, showPercent=False, showBubbleSize=False, showLeaderLines=False,
        txPr=text(1000), numFmt=number_format)
    for series in chart.series:
        series.dLbls = None
    if chart.legend:
        chart.legend.position = 'b'
        chart.legend.overlay = False
        chart.legend.txPr = text()


def cache_chart_data(workbook, chart, *, formula_values=None):
    """Store ordinary values and text categories for Excel's first paint.

    Text months must use strRef/strCache, not an empty numerical category
    reference. Formula sources are left to Excel's calculation engine.
    """
    from openpyxl.chart.data_source import AxDataSource, NumData, NumVal, StrData, StrRef, StrVal
    from openpyxl.utils.cell import range_boundaries

    def cells(formula):
        name, address = formula.rsplit('!', 1)
        name = name.strip("'").replace("''", "'")
        if name not in workbook.sheetnames:
            return []
        left, first, right, last = range_boundaries(address)
        return [(formula_values or {}).get((name, c.coordinate), c.value)
                for row in workbook[name].iter_rows(min_col=left, max_col=right,
                min_row=first, max_row=last) for c in row]

    for series in chart.series:
        ref = getattr(series.cat, 'numRef', None) or getattr(series.cat, 'strRef', None)
        if ref and ref.f:
            values = cells(ref.f)
            if values and all(isinstance(v, str) and not v.startswith('=') for v in values):
                series.cat = AxDataSource(strRef=StrRef(f=ref.f, strCache=StrData(
                    ptCount=len(values), pt=[StrVal(idx=i, v=v) for i, v in enumerate(values)])))
        ref = getattr(series.val, 'numRef', None)
        if ref and ref.f:
            values = cells(ref.f)
            if all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)
                                and math.isfinite(v)) for v in values):
                ref.numCache = NumData(formatCode=chart.y_axis.numFmt.formatCode,
                    ptCount=len(values), pt=[NumVal(idx=i, v=v) for i, v in enumerate(values) if v is not None])


def add_report_chart(workbook, chart, *, x_title=None, y_title=None):
    sheet = workbook['Charts'] if 'Charts' in workbook.sheetnames else workbook.create_sheet('Charts')
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = 'A2'
    chart.width, chart.height = 24, 11
    if x_title:
        chart.x_axis.title = x_title
    if y_title:
        chart.y_axis.title = y_title
    points = 0
    values = []
    for series in chart.series:
        reference = getattr(getattr(series, 'val', None), 'numRef', None)
        if reference and reference.f:
            from openpyxl.utils.cell import range_boundaries
            left, first, right, last = range_boundaries(reference.f.split('!')[-1])
            points = max(points, last-first+1)
            name = reference.f.rsplit('!', 1)[0].strip("'").replace("''", "'")
            if name in workbook.sheetnames:
                for cells in workbook[name].iter_rows(min_row=first, max_row=last, min_col=left, max_col=right):
                    values.extend(c.value for c in cells if isinstance(c.value, (int, float))
                                  and not isinstance(c.value, bool) and math.isfinite(c.value))
    from openpyxl.chart import BarChart
    if isinstance(chart, BarChart) and values:
        if min(values) >= 0:
            chart.y_axis.scaling.min = 0
        if max(values) <= 0:
            chart.y_axis.scaling.max = 0
    # Keep this layout consistent with the dashboard's native Excel charts.
    number_format = getattr(getattr(chart.y_axis, 'numFmt', None), 'formatCode', None) or '#,##0.0'
    style_native_chart(chart, points=points, number_format=number_format)
    if len(chart.series) == 1 and points <= 6:
        chart.dLbls.showVal = True
    cache_chart_data(workbook, chart)
    chart_number = len(sheet._charts)
    anchor_row = 2 + chart_number * 24
    for row in range(anchor_row, anchor_row+24):
        sheet.row_dimensions[row].height = 16
    sheet.add_chart(chart, f'A{anchor_row}')
