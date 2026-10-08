"""Isolated rich-dashboard writer profile using the frozen real AnalyticsSnapshot."""
import importlib.machinery,importlib.util,json,pickle,sys,time,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from openpyxl import Workbook
from analytics_dashboard import write_dashboard
from report_style import style_report
from live_progress import LiveProgress
out=ROOT/'outputs/phase10e'
with (out/'archive_snapshot.pkl').open('rb') as handle:snapshot=pickle.load(handle)
book=Workbook();book.remove(book.active)
started=time.perf_counter();write_dashboard(book,snapshot,progress=LiveProgress());build=time.perf_counter()-started
started=time.perf_counter();style_report(book,excluded_sheets=('Dashboard',),preformatted_sheets=book.sheetnames);style=time.perf_counter()-started
# Only rich snapshot sheets: legacy sheets measured separately by the full replay.
started=time.perf_counter();book.save(out/'isolated_writer.xlsx');save=time.perf_counter()-started
result=dict(build=build,style=style,save=save,sheets=book._export_timings,charts=book._export_chart_timings)
(out/'isolated_writer.json').write_text(json.dumps(result,indent=2))
print(build,style,save)
