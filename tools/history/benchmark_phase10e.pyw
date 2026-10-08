"""Read-only completed-campaign replay with normal UX and semantic workbook audit."""
import argparse
import contextlib
import cProfile
import hashlib
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import pstats
import sys
import threading
import time
import zipfile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))


def load(name,path):
    loader=importlib.machinery.SourceFileLoader(name,str(path));spec=importlib.util.spec_from_loader(name,loader)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module;loader.exec_module(module);return module


def main():
    parser=argparse.ArgumentParser();parser.add_argument('variant',choices=['before','after']);parser.add_argument('workload',choices=['ma','pulse','archive'])
    parser.add_argument('run_id');parser.add_argument('--profile',action='store_true');parser.add_argument('--capture-snapshot',action='store_true');args=parser.parse_args()
    out=ROOT/'outputs/phase10e';out.mkdir(exist_ok=True)
    if args.variant=='before':
        persistence=load('optimization_persistence',out/'baseline_persistence.pyw')
        dashboard=load('analytics_dashboard',out/'baseline_dashboard.pyw')
        style=load('report_style',out/'baseline_style.pyw')
        module=load('phase10e_baseline_analytics',out/'baseline_analytics.pyw')
    else:
        import optimization_analytics as module
        import analytics_dashboard as dashboard
        import report_style as style
    target=ROOT/'outputs/phase10c'/args.workload
    protected=[*target.glob('cycles/cycle_*/*'),*[target/x for x in ['auto_state.json','hall_of_fame.json','best_params.json','campaign_config.json']]]
    hashes=lambda:{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in protected if p.is_file()}
    original=hashes();timers={};sheets=[];charts=[]
    def wrap(owner,name):
        fn=getattr(owner,name)
        def measured(*a,**k):
            started=time.perf_counter()
            try:
                value=fn(*a,**k)
                if name=='build_snapshot' and args.capture_snapshot:
                    import pickle
                    with (out/'archive_snapshot.pkl').open('wb') as handle:pickle.dump(value,handle,protocol=5)
                return value
            finally:
                seconds=time.perf_counter()-started
                entry=timers.setdefault(name,dict(seconds=0.,calls=0));entry['seconds']+=seconds;entry['calls']+=1
                if name=='write_table':sheets.append(dict(sheet=a[1],rows=len(a[2]),columns=len(a[2].columns),seconds=seconds))
                if name=='chart':charts.append(dict(title=a[5],source_sheet=a[2].title,source_rows=a[2].max_row,seconds=seconds))
        setattr(owner,name,measured)
    for name in ['write_table','write_dashboard','chart','build_snapshot']:wrap(dashboard,name)
    wrap(style,'style_report')
    for name in ['load_candidates','export_candidates','parameter_analysis','pareto_frontier','rejection_funnel']:wrap(module,name)
    import psutil
    process=psutil.Process();rss=[];stop=threading.Event()
    def sample():
        while not stop.wait(.1):rss.append(process.memory_info().rss)
    thread=threading.Thread(target=sample,daemon=True);thread.start()
    from live_progress import LiveProgress
    profile=cProfile.Profile();began=time.perf_counter()
    with (out/(args.run_id+'.log')).open('w',encoding='utf-8') as log,contextlib.redirect_stdout(log):
        if args.profile:profile.enable()
        try:destination=module.build_report(target,progress=LiveProgress())
        finally:
            if args.profile:profile.disable()
            stop.set();thread.join()
    wall=time.perf_counter()-began
    workbook=destination/'report/optimization_report.xlsx'
    stats={};ns={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(workbook) as archive:
        names=archive.namelist()
        stats['styles']=len(ET.fromstring(archive.read('xl/styles.xml')).find('m:cellXfs',ns))
        stats['sheets']=sum(x.startswith('xl/worksheets/sheet') and x.endswith('.xml') for x in names)
        stats['charts']=sum(x.startswith('xl/charts/chart') and x.endswith('.xml') for x in names)
        stats['tables']=sum(x.startswith('xl/tables/table') and x.endswith('.xml') for x in names)
        stats['zip_integrity']=archive.testzip() is None
        stats['zip_members']=[dict(name=x.filename,compressed=x.compress_size,uncompressed=x.file_size) for x in archive.infolist()]
    csv_hashes={x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in (destination/'analysis').glob('*.csv')}
    value=dict(variant=args.variant,workload=args.workload,run_id=args.run_id,total_seconds=wall,
        timings=json.loads((destination/'report_performance.json').read_text()),timers=timers,
        sheet_timings=sheets,chart_timings=charts,peak_rss_mb=max(rss,default=process.memory_info().rss)/2**20,
        workbook=str(workbook),output=str(destination),bytes=workbook.stat().st_size,
        workbook_stats=stats,csv_hashes=csv_hashes,production_files_unchanged=original==hashes(),new_backtests=0)
    (out/(args.run_id+'.json')).write_text(json.dumps(value,indent=2),encoding='utf-8')
    if args.profile:
        with (out/(args.run_id+'_profile.txt')).open('w',encoding='utf-8') as handle:pstats.Stats(profile,stream=handle).sort_stats('cumulative').print_stats(70)
    print(args.run_id,round(wall,3),round(value['peak_rss_mb'],1),flush=True)


if __name__=='__main__':main()
