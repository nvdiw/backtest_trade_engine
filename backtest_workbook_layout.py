"""Reader-facing backtest views over the unchanged reporting evidence sheets."""
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.formatting.rule import CellIsRule
from openpyxl.utils import get_column_letter

from monthly_equity import finite_number
from monthly_directional import directional_months

NAVY, MUTED, TEAL = '17365D', '52647A', '147D92'
CASH = '#,##0.00;[Red](#,##0.00);"–"'
POINTS = '0.00"%";[Red](0.00"%");"–"'
FRACTION = '0.00%;[Red](0.00%);"–"'


def _font(size=11, **kwargs):
    return Font(name='Arial', size=size, **kwargs)


def _header(sheet, row, labels):
    for col, label in enumerate(labels, 1):
        cell = sheet.cell(row, col, label)
        cell.font = _font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor=NAVY)
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    sheet.row_dimensions[row].height = 34


def _link(sheet, address, target, label):
    cell = sheet[address]
    cell.value = label
    cell.hyperlink = f"#'{target}'!A1"
    cell.font = _font(color=TEAL, underline='single')


def _reference(sheet, column, row, *, fraction=False):
    ref = f"'{sheet}'!{column}{row}"
    return f'=IF(ISNUMBER({ref}),{ref}{"/100" if fraction else ""},"n.a.")'


def _page(sheet, end_column, end_row):
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 90
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_options.horizontalCentered = True
    sheet.print_area = f'A1:{end_column}{end_row}'


def _display_time(value):
    if value is None:
        return 'n.a.'
    import pandas as pd
    try:
        stamp=pd.Timestamp(value)
        if pd.isna(stamp):
            return 'n.a.'
        if stamp.tzinfo is not None:
            stamp=stamp.tz_convert('UTC')
        return stamp.strftime('%Y-%m-%d') if stamp==stamp.normalize() else str(stamp)
    except (TypeError,ValueError,OverflowError):
        return str(value)


def _reader_months(book, capital, direction):
    sheet = book.create_sheet('Monthly Report')
    _page(sheet, 'I', max(10, len(capital)+10))
    sheet.freeze_panes = 'B6'
    sheet.cell(2, 1, 'Monthly results').font = _font(16, bold=True, color=NAVY)
    _link(sheet, 'H2', 'Dashboard', 'Back to dashboard')
    sheet.merge_cells('H2:I2')
    sheet.merge_cells('A3:I3')
    sheet['A3'] = 'Account columns include open P/L. Direction columns use net closed-trade profit.'
    sheet['A3'].font = _font(color=MUTED)
    labels = ('Month (UTC)', 'Account equity', 'Account change', 'Account return %',
              'Long profit', 'Short profit', 'Total closed profit', 'Cumulative return %', 'Closed trades')
    _header(sheet, 5, labels)
    direction_source = 'Monthly Direction' in book.sheetnames
    counts = {r['month']: r.get('total_trades') for r in direction}
    for row_index, row in enumerate(capital, 6):
        source_row = row_index-4
        values = [row['month']+(' *' if row.get('partial_month') else ''),
            _reference('Monthly Capital','F',source_row),
            _reference('Monthly Capital','G',source_row),
            _reference('Monthly Capital','H',source_row,fraction=True),
            _reference('Monthly Direction','C',source_row+1) if direction_source else 'n.a.',
            _reference('Monthly Direction','D',source_row+1) if direction_source else 'n.a.',
            _reference('Monthly Direction','B',source_row+1) if direction_source else 'n.a.',
            _reference('Monthly Capital','J',source_row,fraction=True), counts.get(row['month'], 'n.a.')]
        for col, value in enumerate(values, 1):
            cell = sheet.cell(row_index, col, value)
            cell.font = _font(color=NAVY)
            cell.alignment = Alignment(vertical='center', horizontal='left' if col==1 else 'right')
            cell.number_format = FRACTION if col in (4,8) else '#,##0' if col==9 else CASH
            if row_index % 2:
                cell.fill = PatternFill('solid', fgColor='F3F6FA')
        sheet.row_dimensions[row_index].height = 24
    last = len(capital)+5
    if capital:
        sheet.auto_filter.ref = f'A5:I{last}'
        for col in ('D','E','F','G'):
            sheet.conditional_formatting.add(f'{col}6:{col}{last}', CellIsRule(
                operator='lessThan', formula=['0'], fill=PatternFill('solid', fgColor='FCE4D6'),
                font=_font(color='9C0006')))
    else:
        sheet.cell(6, 1, 'No monthly account observations supplied.').font = _font(color=MUTED)
    sheet.merge_cells(start_row=last+3, start_column=1, end_row=last+3, end_column=9)
    sheet.cell(last+3, 1, '* Partial calendar month. n.a. = unavailable; a dash is a recorded zero.').font = _font(color=MUTED)
    for col in range(1,10):
        sheet.column_dimensions[get_column_letter(col)].width = 15 if col==1 else 20
    sheet.print_title_rows = '1:5'
    return sheet


def _performance(book, result):
    sheet = book.create_sheet('Performance')
    _page(sheet, 'C', 34)
    sheet.cell(2,1,'Performance details').font = _font(16,bold=True,color=NAVY)
    _link(sheet,'C2','Dashboard','Back to dashboard')
    sheet.merge_cells('A3:C3')
    sheet['A3']='Cash amounts use account currency. Durations are in days.'
    sheet['A3'].font=_font(color=MUTED)
    _header(sheet,5,('Group','Metric','Value'))
    specs = (
        ('Return','Net profit','total_profit','cash'),
        ('Return','Total return','total_profit_percent','%'),
        ('Return','Annual equivalent return','annual_equivalent_return_percent','%'),
        ('Return','Realized profit','realized_profit','cash'),
        ('Return','Open profit / loss','unrealized_profit','cash'),
        ('Costs','Total fees','total_fees','cash'),
        ('Risk','Maximum account drawdown','maximum_drawdown','%'),
        ('Risk','Longest drawdown duration','drawdown_duration_days','days'),
        ('Risk','Unrecovered drawdown duration','unrecovered_drawdown_days','days'),
        ('Risk','Liquidations','liquidations','trades'),
        ('Trading','Closed trades','closed_trades','trades'),
        ('Trading','Winning trades','wins','trades'),
        ('Trading','Losing trades','losses','trades'),
        ('Trading','Win rate','win_rate','%'),
        ('Trading','Profit factor','profit_factor','ratio'),
        ('Monthly','Observed months','calendar_months','months'),
        ('Monthly','Profitable account months','monthly_positive_months','months'),
        ('Monthly','Losing account months','monthly_loss_months','months'),
        ('Monthly','Flat account months','monthly_flat_months','months'),
        ('Monthly','Longest losing month streak','monthly_loss_streak','months'),
        ('Monthly','Monthly reliability (0–100)','monthly_reliability_score','/100'))
    references = {row[0].value: row[0].row for row in book['Metrics'].iter_rows(min_row=2)}
    for row_index, (group,label,key,unit) in enumerate(specs,6):
        value = result.get(key)
        if finite_number(value) is not None:
            value = _reference('Metrics','B',references[key])
        elif key=='profit_factor' and str(value) in ('inf','-inf'):
            value = '∞' if str(value)=='inf' else '-∞'
        else:
            value = 'n.a.'
        for col, content in enumerate((group,label,value),1):
            cell = sheet.cell(row_index,col,content)
            cell.font = _font(color=NAVY if col==3 else MUTED)
            cell.alignment = Alignment(vertical='center',horizontal='right' if col==3 else 'left')
            if row_index%2:
                cell.fill = PatternFill('solid',fgColor='F3F6FA')
        sheet.cell(row_index,3).number_format = POINTS if unit=='%' else '#,##0' if unit in ('months','trades') else CASH
        sheet.row_dimensions[row_index].height = 24
    for col,width in zip('ABC',(18,42,24)):
        sheet.column_dimensions[col].width = width
    sheet.freeze_panes = 'C6'
    sheet.auto_filter.ref = f'A5:C{len(specs)+5}'
    sheet.cell(len(specs)+8,1,'n.a. = not supplied by this run.').font = _font(color=MUTED)


def organize_backtest_workbook(book, capital, result, *, trade_rows=None, side_summary=None, trade_book=False):
    """Replace cluttered presentation only; retain every evidence sheet."""
    direction, reason = directional_months(capital, trade_rows, result=result)
    old = book['Dashboard']
    charts = list(old._charts)
    book.remove(old)
    sheet = book.create_sheet('Dashboard',0)
    _page(sheet,'P',39)
    for row in range(1,40):
        sheet.row_dimensions[row].height = 18
    for col,width in [('A',30),('B',16),('C',19),('D',16),('E',3)]:
        sheet.column_dimensions[col].width = width
    for col in range(6,17):
        sheet.column_dimensions[get_column_letter(col)].width = 11
    sheet.merge_cells('A2:D2')
    sheet['A2'] = 'Backtest overview'
    sheet['A2'].font = _font(16,bold=True,color=NAVY)
    sheet.merge_cells('A3:D3')
    sheet['A3'] = ', '.join(str(result[k]) for k in ('strategy_name','symbol','timeframe') if result.get(k)) or 'Backtest results'
    sheet['A3'].font = _font(color=MUTED)
    sheet.merge_cells('A4:O4')
    sheet['A4'] = f"Period: {_display_time(result.get('backtest_start'))} to {_display_time(result.get('backtest_end_exclusive'))}. UTC; end exclusive."
    sheet['A4'].font = _font(color=MUTED)
    _reader_months(book, capital, direction)
    from backtest_chart_dashboard import add_backtest_chart_dashboard
    chart_coverage = add_backtest_chart_dashboard(book, capital, direction, result, reason)
    visible = ['Dashboard','Monthly Report']
    if not trade_book:
        _performance(book,result)
        visible += ['Performance','Parameters','Charts']
    else:
        visible += ['All Trades','Exit Reasons','Charts']
    for address,target,label in [('F2','Monthly Report','Monthly results'),
            ('I2','All Trades' if trade_book else 'Performance','Trade journal' if trade_book else 'Performance'),
            ('L2','Charts','More charts')]:
        _link(sheet,address,target,label)
    for row,title in ((6,'Account results'),(16,'Direction comparison')):
        sheet.merge_cells(start_row=row,start_column=1,end_row=row,end_column=4)
        cell=sheet.cell(row,1,title)
        cell.fill=PatternFill('solid',fgColor=NAVY)
        cell.font=_font(bold=True,color='FFFFFF')
    initial = capital[0]['opening_equity'] if capital else result.get('initial_balance')
    finite_returns = [r['net_return_percent'] for r in capital if r['net_return_percent'] is not None]
    account_positive = f"{sum(v>0 for v in finite_returns)} / {len(finite_returns)}" if finite_returns else 'n.a.'
    closed_positive = f"{sum(r['total_profit']>0 for r in direction)} / {len(direction)}" if direction else 'n.a.'
    pairs = (
        ('Initial capital',initial,CASH,'Ending capital',result.get('final_balance'),CASH),
        ('Net profit',result.get('total_profit'),CASH,'Return %',result.get('total_profit_percent'),POINTS),
        ('Annual equivalent %',result.get('annual_equivalent_return_percent'),POINTS,'Max drawdown %',result.get('maximum_drawdown'),POINTS),
        ('Closed trades',result.get('closed_trades'),'#,##0','Total fees',result.get('total_fees'),CASH),
        ('Positive account months',account_positive,None,'Closed + months',closed_positive,None),
        ('Best account month',max(finite_returns) if finite_returns else None,POINTS,
         'Worst month',min(finite_returns) if finite_returns else None,POINTS),
        ('Profit factor',result.get('profit_factor'),CASH,'Win rate %',result.get('win_rate'),POINTS))
    for row, pair in enumerate(pairs,8):
        for offset in (0,3):
            label,value,fmt = pair[offset:offset+3]
            col = 1 if offset==0 else 3
            sheet.cell(row,col,label).font = _font(color=MUTED)
            sheet.cell(row,col).alignment = Alignment(vertical='center', indent=1 if col==3 else 0)
            if value is None:
                value='n.a.'
            elif str(value) in ('inf','-inf'):
                value='∞' if str(value)=='inf' else '-∞'
            elif isinstance(value,(int,float)) and finite_number(value) is None:
                value='∞' if value>0 else 'n.a.'
            cell=sheet.cell(row,col+1,value)
            cell.font=_font(12,bold=True,color=NAVY)
            cell.alignment=Alignment(horizontal='right',vertical='center')
            if fmt:
                cell.number_format=fmt
    _header(sheet,17,('Metric','Total','Long','Short'))
    scopes={str(r['scope']).upper():r for r in (side_summary or [])}
    specs=(('Net profit','net_profit','profit',CASH),('Closed trades','closed_trades','trades','#,##0'),
           ('Win rate %','win_rate_percent','win_rate',POINTS),('Total fees','total_fees','total_fees',CASH),
           ('Profit / trade','expectancy','expectancy',CASH),('Profit factor','profit_factor','profit_factor',CASH))
    for row,(label,side_key,key,fmt) in enumerate(specs,18):
        sheet.cell(row,1,label).font=_font(color=MUTED)
        for col,side in enumerate(('TOTAL','LONG','SHORT'),2):
            if scopes:
                value=scopes.get(side,{}).get(side_key)
            else:
                lookup = (dict(profit='total_profit',trades='closed_trades').get(key,key)
                          if side=='TOTAL' else side.lower()+'_'+key)
                value=result.get(lookup)
                if side=='TOTAL' and key=='expectancy' and value is None:
                    realized=finite_number(result.get('realized_profit'))
                    count=finite_number(result.get('closed_trades'))
                    if realized is not None and count is not None and count>0:
                        value=realized/count
            if value is None:
                value='n.a.'
            elif str(value) in ('inf','-inf'):
                value='∞' if str(value)=='inf' else '-∞'
            elif finite_number(value) is None:
                value='n.a.'
            cell=sheet.cell(row,col,value)
            cell.font=_font(color=NAVY)
            cell.number_format=fmt
            cell.alignment=Alignment(horizontal='right',vertical='center')
            if row%2==0:
                cell.fill=PatternFill('solid',fgColor='F3F6FA')
    sheet.merge_cells('A27:D30')
    sheet['A27']='Account results include open P/L.\nCharts use net closed-trade profit.\nLong / Short lines show each direction\'s contribution on the same starting capital.' if direction else 'Monthly charts show recorded account returns and equity.\nn.a. = not supplied; a dash is a recorded zero.'
    sheet['A27'].font=_font(color=MUTED)
    sheet['A27'].alignment=Alignment(wrap_text=True,vertical='top')
    warnings=[]
    if any(r['capital_status']=='UNRECONCILED' for r in capital):
        warnings.append('Monthly returns do not reconcile with final account equity.')
    if trade_rows is not None and reason:
        warnings.append(reason)
    if warnings:
        sheet.merge_cells('A32:D36')
        sheet['A32']='\n'.join(warnings)
        sheet['A32'].font=_font(color='9C0006')
        sheet['A32'].alignment=Alignment(wrap_text=True,vertical='top')
    sheet.merge_cells('A39:O39')
    sheet['A39']='Additional diagnostics and duplicate views are hidden. Use Excel Unhide Sheet to inspect them.'
    sheet['A39'].font=_font(10,color=MUTED)
    for index,chart in enumerate(charts):
        chart.width,chart.height=22.5,8.5
        chart.visible_cells_only=False
        if chart.series and hasattr(chart.x_axis,'tickLblSkip'):
            categories=getattr(getattr(chart.series[0].cat,'strRef',None),'strCache',None)
            if categories is not None:
                import math
                chart.x_axis.tickLblSkip=max(1,math.ceil(len(categories.pt)/10))
                chart.x_axis.tickMarkSkip=chart.x_axis.tickLblSkip
        sheet.add_chart(chart, f'F{7+15*index}')
    for ws in book:
        ws.sheet_state='visible' if ws.title in visible else 'hidden'
        ws.sheet_view.tabSelected = ws.title=='Dashboard'
        ws.sheet_properties.tabColor = NAVY if ws.title=='Dashboard' else TEAL if ws.title in visible else None
        # The chart sources may be hidden sheets; data must still be plotted.
        for chart in ws._charts:
            chart.visible_cells_only=False
    for position,name in enumerate(visible):
        if name in book.sheetnames:
            book.move_sheet(name,offset=position-book.sheetnames.index(name))
    book.active=0
    if 'All Trades' in book.sheetnames:
        trades=book['All Trades']
        if trades.max_column>9:
            trades.column_dimensions.group('J',get_column_letter(trades.max_column),hidden=True)
            trades.sheet_properties.outlinePr.summaryRight=False
        trades.column_dimensions['A'].width=30
        for col in ('F','G'):
            trades.column_dimensions[col].width=30
        trades.column_dimensions['H'].width=38
        trades.freeze_panes='D2'
        _page(trades,'I',trades.max_row)
        trades.print_title_rows='1:1'
        for row in trades.iter_rows(min_row=2,max_col=9):
            for cell in row:
                cell.fill=PatternFill('solid',fgColor='F3F6FA' if cell.row%2 else 'FFFFFF')
                cell.font=_font(color=NAVY)
                cell.alignment=Alignment(vertical='center',horizontal='right' if isinstance(cell.value,(int,float)) else 'left')
            profit=finite_number(row[3].value)
            if profit is not None and profit<0:
                for cell in (row[2],row[3],row[4]):
                    cell.fill=PatternFill('solid',fgColor='FCE4D6')
                    cell.font=_font(color='9C0006')
            row[7].alignment=Alignment(vertical='center',wrap_text=True)
            trades.row_dimensions[row[0].row].height=30
    if 'Parameters' in book.sheetnames:
        book['Parameters'].column_dimensions['A'].width=52
        book['Parameters'].column_dimensions['B'].width=32
    return chart_coverage


def trade_result_view(summary, overview, count):
    """Use explicitly reported account metrics, never closed-only risk as MTM."""
    aliases={'strategy_name':('Run','Strategy'),'symbol':('Run','Symbol'),
        'timeframe':('Run','Timeframe'),'maximum_drawdown':('Performance','Maximum drawdown %'),
        'annual_equivalent_return_percent':('Performance','Annual equivalent return %'),
        'win_rate':('Performance','Win rate %'),'profit_factor':('Performance','Profit factor')}
    result={key:overview.get(section,{}).get(label) for key,(section,label) in aliases.items()}
    result.update(initial_balance=summary.get('balance_before'),final_balance=summary.get('balance_after'),
        total_profit=summary.get('profit'),total_profit_percent=summary.get('profit_percent'),
        total_fees=summary.get('fee_paid'),closed_trades=count,
        backtest_start=summary.get('open_time'),backtest_end_exclusive=summary.get('close_time'))
    if finite_number(result['annual_equivalent_return_percent']) is None:
        result['annual_equivalent_return_percent']=next((metrics['annual_equivalent_return_percent']
            for metrics in overview.values() if finite_number(metrics.get('annual_equivalent_return_percent')) is not None), None)
    return result
