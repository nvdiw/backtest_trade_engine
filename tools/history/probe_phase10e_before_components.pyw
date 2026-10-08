"""Diagnostic phase attribution of the frozen pre-change rich-sheet writer."""
import importlib.machinery,importlib.util,json,pickle,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
out=ROOT/'outputs/phase10e'
def load(name,path):
    loader=importlib.machinery.SourceFileLoader(name,str(path));spec=importlib.util.spec_from_loader(name,loader)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module;loader.exec_module(module);return module
module=load('fine_baseline_dashboard',out/'baseline_dashboard.pyw');style=load('fine_baseline_style',out/'baseline_style.pyw')
text=(out/'baseline_dashboard.pyw').read_text(encoding='utf-8');start=text.index('def write_table(');end=text.index('\n\ndef chart(',start);source=text[start:end]
source=source.replace("    sheet = book.create_sheet(name)","    started=time.perf_counter()\n    costs=dict(write=0.,table=0.,width=0.,number_format=0.,conditional_formatting=0.)\n    sheet = book.create_sheet(name)")
source=source.replace("    sheet.freeze_panes = 'A2'","    costs['write']=time.perf_counter()-started\n    started=time.perf_counter()\n    sheet.freeze_panes = 'A2'")
source=source.replace("    for column in sheet.iter_cols():","    costs['table']=time.perf_counter()-started\n    iterator=iter(sheet.iter_cols())\n    for _ in range(sheet.max_column):\n        started=time.perf_counter()\n        column=next(iterator)")
source=source.replace("        fmt = (","        costs['width']+=time.perf_counter()-started\n        started=time.perf_counter()\n        fmt = (")
source=source.replace("        if header in ('total_profit_percent', 'score', 'maximum_drawdown')", "        costs['number_format']+=time.perf_counter()-started\n        started=time.perf_counter()\n        if header in ('total_profit_percent', 'score', 'maximum_drawdown')")
source=source.replace("                mid_color='FFF5D9', end_type='max', end_color='DCEFE3'))", "                mid_color='FFF5D9', end_type='max', end_color='DCEFE3'))\n        costs['conditional_formatting']+=time.perf_counter()-started")
source=source.replace("    return sheet", "    book._fine_timings.append(dict(sheet=name,rows=len(table),columns=len(table.columns),**costs))\n    return sheet")
exec(compile(source,'fine_baseline_dashboard.pyw','exec'),module.__dict__)
from openpyxl import Workbook
from live_progress import LiveProgress
with (out/'archive_snapshot.pkl').open('rb') as handle:snapshot=pickle.load(handle)
book=Workbook();book.remove(book.active);book._fine_timings=[]
module.write_dashboard(book,snapshot,progress=LiveProgress())
started=time.perf_counter();style.style_report(book,excluded_sheets=('Dashboard',));styles=time.perf_counter()-started
(out/'baseline_sheet_components.json').write_text(json.dumps(dict(sheets=book._fine_timings,subsequent_styles_seconds=styles,
    scope='Diagnostic isolated rich sheets only; not an acceptance wall-time benchmark'),indent=2))
print('Finished baseline sheet phase attribution')
