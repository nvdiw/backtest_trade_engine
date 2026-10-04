"""Bounded available-library comparison; largest sheet only, never production migration."""
import json,sys,time,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
import openpyxl,xlsxwriter,ctypes
from ctypes import wintypes
class Memory(ctypes.Structure):
    _fields_=[("cb",wintypes.DWORD),("PageFaultCount",wintypes.DWORD)]+[(key,ctypes.c_size_t) for key in ("PeakWorkingSetSize","WorkingSetSize","QuotaPeakPagedPoolUsage","QuotaPagedPoolUsage","QuotaPeakNonPagedPoolUsage","QuotaNonPagedPoolUsage","PagefileUsage","PeakPagefileUsage","PrivateUsage")]
kernel=ctypes.WinDLL("kernel32");kernel.GetCurrentProcess.restype=wintypes.HANDLE
psapi=ctypes.WinDLL("psapi");psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Memory),wintypes.DWORD]
def current_rss():
    value=Memory();value.cb=ctypes.sizeof(value)
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(value),value.cb):raise ctypes.WinError()
    return value.WorkingSetSize
from openpyxl.xml import LXML
from analytics_dashboard import write_table
from report_style import style_report
from live_progress import LiveProgress
out=ROOT/'outputs/phase10e';record=json.loads((out/'final_archive_after_2.json').read_text())
source=openpyxl.load_workbook(record['workbook'],read_only=True);sheet=source['All Results']
iterator=sheet.iter_rows();headers=[cell.value for cell in next(iterator)];data=[];formats=['General']*len(headers)
for row in iterator:
    values=[]
    for index,cell in enumerate(row):
        value=cell.value;values.append(value)
        if isinstance(value,(int,float)) and not isinstance(value,bool):formats[index]=cell.number_format
    data.append(values)
source.close();frame=pd.DataFrame(data,columns=headers);results=[]
for repetition in range(2):
 for backend in ('openpyxl_lxml','xlsxwriter'):
    path=out/f'library_{backend}_{repetition}.xlsx';rss=[];stop=threading.Event();process=None
    def sample():
        while not stop.wait(.1):rss.append(current_rss())
    thread=threading.Thread(target=sample,daemon=True);thread.start();started=time.perf_counter()
    if backend=='openpyxl_lxml':
        book=openpyxl.Workbook();book.remove(book.active)
        sheet=write_table(book,'All Results',frame,final_formats=True,progress=LiveProgress())
        style_report(book,preformatted_sheets=('All Results',));built=time.perf_counter()
        book.save(path);finished=time.perf_counter();book.close()
    else:
        book=xlsxwriter.Workbook(path,{'strings_to_formulas':False,'strings_to_urls':False})
        sheet=book.add_worksheet('All Results');sheet.freeze_panes(1,0);sheet.hide_gridlines(2)
        number_formats={fmt:book.add_format({'num_format':fmt}) for fmt in set(formats)}
        sheet.set_row(0,46)
        header_formats={color:book.add_format({'bold':True,'font_color':'white','bg_color':color,'text_wrap':True,'align':'center','valign':'vcenter','font_size':11}) for color in ['#217346','#B54758','#75549B','#17365D']}
        for column,header in enumerate(headers):
            text=header.lower();color='#217346' if 'long' in text else '#B54758' if 'short' in text else '#75549B' if 'drawdown' in text or 'liquidation' in text else '#17365D'
            sheet.write(0,column,header,header_formats[color]);width=min(38,max(16,max(len(str(value or '')) for value in [header]+[row[column] for row in data[:50]])+2))
            sheet.set_column(column,column,26 if header=='candidate_id' else width)
        progress=LiveProgress();progress.phase('XlsxWriter All Results')
        for row_index,row in enumerate(data,1):
            for column,value in enumerate(row):
                if isinstance(value,(int,float)) and not isinstance(value,bool):sheet.write_number(row_index,column,value,number_formats[formats[column]])
                else:sheet.write(row_index,column,value)
            if row_index%2000==0:progress.progress('XlsxWriter All Results',row_index,len(data))
        sheet.add_table(0,0,len(data),len(headers)-1,{'name':'Report_1','style':'Table Style Medium 2','columns':[{'header':header} for header in headers]})
        for column,header in enumerate(headers):
            if header in ['total_profit_percent','score','maximum_drawdown']:
                sheet.conditional_format(1,column,len(data),column,{'type':'3_color_scale','min_color':'#FBE3DF','mid_color':'#FFF5D9','max_color':'#DCEFE3'})
            if any(word in header for word in ['profit','net_return','expectancy']) and not any(word in header for word in ['factor','months','ratio','target']):
                for criterion,color,font in [('<','#FCE4D6','#9C0006'),('>','#E2F0D9','#006100')]:
                    sheet.conditional_format(1,column,len(data),column,{'type':'cell','criteria':criterion,'value':0,'format':book.add_format({'bg_color':color,'font_color':font})})
        built=time.perf_counter();book.close();finished=time.perf_counter()
    stop.set();thread.join()
    opened=openpyxl.load_workbook(path,read_only=True);values=opened['All Results'].iter_rows(values_only=True);assert list(next(values))==headers
    mismatches=0;max_numeric_delta=0.
    for expected,actual in zip(data,values):
        for a,b in zip(expected,actual):
            if a!=b:
                mismatches+=1
                if isinstance(a,(int,float)) and isinstance(b,(int,float)):max_numeric_delta=max(max_numeric_delta,abs(a-b))
    opened.close()
    result=dict(backend=backend,repetition=repetition,build_seconds=built-started,save_seconds=finished-built,total_seconds=finished-started,
        bytes=path.stat().st_size,peak_rss_mb=max(rss,default=current_rss())/2**20,value_mismatches=mismatches,max_numeric_delta=max_numeric_delta)
    print(result,flush=True);results.append(result)
(out/'library_probe.json').write_text(json.dumps(dict(scope='Largest raw sheet only; same bundled interpreter, not complete Dashboard parity; input loading/reopen excluded; no migration.',
    python=sys.version,openpyxl=openpyxl.__version__,xlsxwriter=xlsxwriter.__version__,lxml=LXML,rows=len(data),columns=len(headers),runs=results),indent=2))
