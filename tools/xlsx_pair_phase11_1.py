"""Isolate changed rich-sheet writing on the same frozen 12,900-row snapshot."""
import importlib.util
import json
from pathlib import Path
import pickle
import statistics
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
OUT=ROOT/'outputs/phase11_1'

def main():
    import analytics_dashboard as after
    spec=importlib.util.spec_from_file_location('frozen_dashboard',OUT/'analytics_dashboard.py')
    before=importlib.util.module_from_spec(spec);sys.modules[spec.name]=before;spec.loader.exec_module(before)
    with (ROOT/'outputs/phase10e/archive_snapshot.pkl').open('rb') as handle: snapshot=pickle.load(handle)
    from openpyxl import Workbook
    from report_style import style_report
    runs=[]
    for index in range(3):
        for arm,module in ([('before',before),('after',after)] if index%2==0 else [('after',after),('before',before)]):
            began=time.perf_counter();book=Workbook();book.remove(book.active)
            module.write_dashboard(book,snapshot)
            style_report(book,excluded_sheets=('Dashboard',),preformatted_sheets=tuple(s.title for s in book if s.title!='Dashboard'))
            built=time.perf_counter();path=OUT/f'paired_rich_archive_{arm}.xlsx';book.save(path);saved=time.perf_counter()
            runs.append(dict(arm=arm,build_seconds=built-began,save_seconds=saved-built,
                total_seconds=saved-began,bytes=path.stat().st_size,rows=len(snapshot.all_results)))
            book.close();del book
            import gc;gc.collect()
            print(arm,index,runs[-1]['total_seconds'],flush=True)
    result=dict(scope='Rich-sheet XLSX component only, identical frozen snapshot, alternating order, three repetitions, no analytics/backtests/legacy sheets',runs=runs)
    result['medians']={arm:{metric:statistics.median(r[metric] for r in runs if r['arm']==arm)
        for metric in ('build_seconds','save_seconds','total_seconds','bytes')} for arm in ('before','after')}
    (OUT/'paired_xlsx.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
if __name__=='__main__':main()
