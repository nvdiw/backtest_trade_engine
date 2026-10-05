"""Bounded real-source comparison, without changing any campaign input."""
import argparse
import csv
import gzip
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from optimization_persistence import source_files,load_candidates
from optimization_analytics import build_report
from optimization_ranking import AnalysisConfig
from report_options import ReportOptions


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('--rows',type=int,default=500)
    parser.add_argument('--output',type=Path,default=ROOT/'outputs/summary_benchmark')
    args=parser.parse_args()
    if args.rows<1:parser.error('--rows must be positive')
    root=args.output
    root.mkdir(parents=True,exist_ok=True)
    campaign=root/'sample'
    stage=campaign/'cycles/cycle_000001'
    stage.mkdir(parents=True,exist_ok=True)
    state=json.loads((args.source/'auto_state.json').read_text())
    state['config'].pop('data_file',None) # Isolate report work from dataset coverage reads.
    state['total_evaluations']=args.rows
    paths=source_files(args.source)
    with (stage/'discovery_results.csv').open('w',encoding='utf-8',newline='') as target:
        writer=None
        count=0
        for path in paths:
            with (gzip.open if path.suffix=='.gz' else open)(path,'rt',encoding='utf-8',newline='') as handle:
                reader=csv.DictReader(handle)
                if writer is None:
                    writer=csv.DictWriter(target,fieldnames=reader.fieldnames);writer.writeheader()
                for row in reader:
                    writer.writerow(row);count+=1
                    if count>=args.rows:break
            if count>=args.rows:break
    state['total_evaluations']=count
    (campaign/'auto_state.json').write_text(json.dumps(state),encoding='utf-8')
    results=[]
    for mode in ('full','summary'):
        began=time.perf_counter()
        frame,_,_=load_candidates(campaign,AnalysisConfig(),compact=mode=='summary')
        load_seconds=time.perf_counter()-began
        memory=int(frame.memory_usage(deep=True).sum())
        del frame
        began=time.perf_counter()
        output=build_report(campaign,options=ReportOptions(mode=mode,row_limit=100))
        seconds=time.perf_counter()-began
        xlsx=output/'report/optimization_report.xlsx'
        item=dict(mode=mode,rows=count,load_seconds=load_seconds,dataframe_bytes=memory,
                  total_seconds=seconds,xlsx_bytes=xlsx.stat().st_size,
                  output_bytes=sum(p.stat().st_size for p in output.rglob('*') if p.is_file()),
                  output=str(output.resolve()))
        results.append(item)
        print(json.dumps(item),flush=True)
    (root/'measurements.json').write_text(json.dumps(dict(source=str(args.source),
        scope='Bounded real-source sample; market coverage read excluded; not a full-campaign ETA',
        results=results),indent=2),encoding='utf-8')


if __name__=='__main__':main()
