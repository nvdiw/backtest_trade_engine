"""Reporting-only console replay, CSV inventory, manifest and parity evidence."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import random
import statistics
import sys
import time
import zipfile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
OUT=ROOT/'outputs/phase11_1'

def replay(module,total=2000,tty=False,fixture=False):
    from optimizer_progress import StageProgress
    import types
    class Stream(io.StringIO):
        def isatty(self): return tty
    stream=Stream();now=[0.];histories=[];displayed=0
    with contextlib.redirect_stdout(stream):
        stages=[('Discovery',500),('Validation',500),('Stress',250),('walk_forward_fold_01',150),('walk_forward_fold_02',150),('walk_forward_fold_03',150),('Final',100)] if fixture else [('Discovery',total)]
        for stage,size in stages:
            c=module.StageConsole(types.SimpleNamespace(log_every=10),stage,size,0,8,clock=lambda:now[0]);e=StageProgress(0,None)
            for i in range(1,size+1):
                now[0]+=.01
                r=dict(candidate_id=f'{stage}-{i}',objective_score=100+i*.00001,
                       result=dict(score=100+i*.00001,total_profit_percent=i*.1,maximum_drawdown=-10.,closed_trades=100))
                e.observe(r);c.completed(r,i,e,True,r['objective_score'])
            c.finish(size);histories.extend(c.live.history)
            displayed+=getattr(c.live,'displayed_bests',len(c.live.history))
    return dict(lines=len(stream.getvalue().splitlines()),internal_bests=len(histories),displayed_bests=displayed,
                samples=stream.getvalue().count('SAMPLE'),text=stream.getvalue(),history=histories)

def main():
    import live_progress as after
    spec=importlib.util.spec_from_file_location('before_live',OUT/'live_progress.py');before=importlib.util.module_from_spec(spec);spec.loader.exec_module(before)
    result=dict(console={},reports={},pipelines={})
    rng=random.getstate()
    for arm,module in [('before',before),('after',after)]:
        data=replay(module)
        (OUT/f'normal_{arm}_2000.txt').write_text(data.pop('text'),encoding='utf-8')
        fixture=replay(module,fixture=True)
        (OUT/f'normal_{arm}_stage_fixture.txt').write_text(fixture.pop('text'),encoding='utf-8')
        for value in (data,fixture):
            value['history_sha256']=hashlib.sha256(json.dumps(value.pop('history'),sort_keys=True).encode()).hexdigest()
        times=[]
        for _ in range(5):
            began=time.perf_counter();replay(module);times.append(time.perf_counter()-began)
        result['console'][arm]=dict(**data,stage_fixture=fixture,overhead_seconds=times,median_seconds=statistics.median(times))
    tty=replay(after,tty=True)
    (OUT/'tty_raw.txt').write_text(tty.pop('text'),encoding='utf-8')
    tty.pop('history');tty['persistent_event_lines']=tty['displayed_bests']+tty['samples']+2
    result['console']['tty']=tty
    result['rng_unchanged']=rng==random.getstate()
    inventories={};manifests={}
    for workload in ('ma','pulse','generic','archive'):
        a=json.loads((OUT/f'before_{workload}.json').read_text());b=json.loads((OUT/f'after_{workload}.json').read_text())
        ao,bo=Path(a['output']),Path(b['output'])
        existing={p.name:p.read_bytes()==(bo/'analysis'/p.name).read_bytes() for p in (ao/'analysis').glob('*.csv')}
        import pandas as pd
        inventories[workload]={'before':[dict(filename=p.name,rows=len(frame),columns=list(frame),purpose=p.stem.replace('_',' '),consumer='Legacy analytical sheets / external analysis',usefulness='Analytical evidence',duplicate_of='parameter_stability.csv subset' if p.stem=='stable_regions' else None)
            for p in (ao/'analysis').glob('*.csv') for frame in [pd.read_csv(p)]],
            'after':json.loads((bo/'csv_inventory.json').read_text())}
        manifests[workload]=json.loads((bo/'chart_manifest.json').read_text())
        workbook=bo/'report/optimization_report.xlsx'
        with zipfile.ZipFile(workbook) as z:
            charts=[n for n in z.namelist() if n.startswith('xl/charts/chart') and n.endswith('.xml')]
            xml_charts=[ET.fromstring(z.read(n)) for n in charts]
            ns={'c':'http://schemas.openxmlformats.org/drawingml/2006/chart','a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
            for item in manifests[workload]:
                match=[node for node in xml_charts if item['title'] in [''.join(t.itertext()) for t in node.findall('.//c:title//a:t',ns)]]
                assert len(match)==1,item
                assert item['y_range'] in [r.text for r in match[0].findall('.//c:f',ns)],item
            integrity=z.testzip() is None
        result['reports'][workload]=dict(before=a,after=b,existing_csv_exact=existing,
            manifest_count=len(manifests[workload]),chart_xml_count=len(charts),zip_integrity=integrity)
        if workload=='archive':
            from openpyxl import load_workbook
            book=load_workbook(workbook,read_only=True)
            rows=sum(1 for _ in book['All Results'].iter_rows(min_row=2,values_only=True));book.close()
            assert rows==12900;result['reports'][workload]['all_results_rows']=rows
    for strategy in ('ma','pulse','generic','example'):
        def path(arm):
            retry=OUT/f'pipeline_{arm}_{strategy}_retry'
            return retry if (retry/'parity.json').exists() else OUT/f'pipeline_{arm}_{strategy}'
        a=json.loads((path('before')/'parity.json').read_text());b=json.loads((path('after')/'parity.json').read_text())
        timing_fields={'evaluation_service_seconds','service_seconds_per_finalist','service_seconds_per_qualified',
                       'service_seconds_per_accept','observed_final_reject_compute_percent'}
        def decisions(value):
            if isinstance(value,dict):return {k:decisions(v) for k,v in value.items() if k not in timing_fields}
            if isinstance(value,list):return [decisions(v) for v in value]
            return value
        a['promotion']=decisions(a['promotion']);b['promotion']=decisions(b['promotion'])
        parity={k:a[k]==b[k] for k in ('results','promotion','hall_of_fame','best_params')}
        def order(root):
            import csv
            from strategy_output import open_csv
            values={}
            for source in sorted((root/'campaign').glob('cycles/cycle_*/*_results.csv*')):
                with open_csv(source) as handle:
                    values[str(source.relative_to(root/'campaign'))]=[row['candidate_id'] for row in csv.DictReader(handle)]
            return values
        parity['candidate_order']=order(path('before'))==order(path('after'))
        result['pipelines'][strategy]=dict(parity=parity,rng_unchanged=a['rng_unchanged'] and b['rng_unchanged'],
            before_lines=a['normal_lines'],after_lines=b['normal_lines'],before_seconds=a['seconds'],after_seconds=b['seconds'])
        for arm in ('before','after'):
            events=path(arm)/'events.jsonl'
            values=[json.loads(line) for line in events.read_text().splitlines()]
            result['pipelines'][strategy][arm+'_best_events']=sum(e['type']=='NEW_BEST' for e in values)
    for name,value in [('phase_11_1_measurements',result),('chart_manifest',manifests),('csv_inventory',inventories)]:
        (ROOT/'docs'/f'{name}.json').write_text(json.dumps(value,indent=2),encoding='utf-8')
    print(json.dumps({s:r['parity'] for s,r in result['pipelines'].items()},indent=2))

if __name__=='__main__':main()
