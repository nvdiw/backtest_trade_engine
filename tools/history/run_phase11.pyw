"""Cross-strategy CLI evidence, copied-plugin freeze and export isolation."""
import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
OUT=ROOT/'outputs/phase11'

def run(command,log):
    start=time.perf_counter()
    with log.open('w',encoding='utf-8') as handle:
        result=subprocess.run([sys.executable,*command],cwd=ROOT,stdout=handle,stderr=subprocess.STDOUT,timeout=180)
    if result.returncode: raise RuntimeError(f'{log}: command exited {result.returncode}')
    return time.perf_counter()-start

def protected(root):
    paths=[*root.glob('cycles/cycle_*/*'),*[root/name for name in
        ('auto_state.json','hall_of_fame.json','best_params.json','campaign_config.json','temporal_state.json')]]
    return {str(path.relative_to(root)):hashlib.sha256(path.read_bytes()).hexdigest() for path in paths if path.is_file()}

def main():
    from openpyxl import load_workbook
    loader=importlib.machinery.SourceFileLoader('phase11_fixture',str(ROOT/'tests/test_phase11_contract.pyw'))
    spec=importlib.util.spec_from_loader(loader.name,loader);fixture=importlib.util.module_from_spec(spec);loader.exec_module(fixture)
    frozen=json.loads((OUT/'generic_freeze_final.json').read_text())
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==value for name,value in frozen.items())
    suffix=sys.argv[1] if len(sys.argv)>1 else ''
    plugins=OUT/'plugins';plugins.mkdir(exist_ok=True)
    # Added AFTER generic freeze: only author implementation/config/profile.
    source=(ROOT/'tests/fixtures/generic_contract_probe.py').read_text()
    plugin_name='unseen_copy'+suffix
    (plugins/(plugin_name+'.py')).write_text(source.replace('GenericContractProbe','UnseenCopiedStrategy'),encoding='utf-8')
    rows=[]
    for label,strategy in [('example','example'),('probe',fixture.SPEC),('unseen_copy',f'outputs.phase11.plugins.{plugin_name}:run')]:
        root=OUT/(label+suffix);root.mkdir(exist_ok=False);fixture.data(root)
        argv=fixture.args(root,strategy)
        run_seconds=run(['optimize.py',*argv],root/'normal.txt')
        campaign=root/'campaign';state=json.loads((campaign/'auto_state.json').read_text())
        before=protected(campaign)
        debug_seconds=run(['optimize.py','resume',str(campaign),'--cycles','1','-w','1',
            '--debug-optimize','--profile-optimize',str(campaign/'optimizer_performance.json')],root/'debug_resume.txt')
        resumed=json.loads((campaign/'auto_state.json').read_text())
        assert resumed['total_evaluations']==state['total_evaluations']
        # Resume may refresh command metadata, but every candidate/result remains unchanged.
        for name,value in before.items():
            if name.startswith('cycles/') or name=='best_params.json':
                assert protected(campaign)[name]==value,name
        original=protected(campaign)
        analytics_seconds=run(['optimization_analytics.py',str(campaign),'--runtime-events',str(root/'analytics_events.jsonl')],root/'analytics.txt')
        assert original==protected(campaign),'analytics changed campaign source'
        reports=sorted(campaign.glob('analytics_runs/*/report/optimization_report.xlsx'))
        book=load_workbook(reports[-1]);assert fixture.REQUIRED.issubset(book.sheetnames)
        events=[json.loads(line) for line in (root/'events.jsonl').read_text().splitlines()]
        rows.append(dict(strategy=strategy,label=label,output_directory=str(campaign),
            run_seconds=run_seconds,debug_resume_seconds=debug_seconds,analytics_seconds=analytics_seconds,
            evaluations=state['total_evaluations'],resume_new_evaluations=0,
            analytics_new_backtests=0,source_hashes_unchanged=True,
            sheets=book.sheetnames,chart_count=sum(len(s._charts) for s in book),
            table_count=sum(len(s.tables) for s in book),xlsx=str(reports[-1]),
            event_types=sorted({e['type'] for e in events}),
            json_files=[p.name for p in campaign.glob('*.json')],
            candidate_result_files=[str(p.relative_to(campaign)) for p in campaign.glob('cycles/cycle_*/*_results.csv*')]))
        book.close()
        print(label,'verified',flush=True)
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==value for name,value in frozen.items())
    (OUT/('pipeline_measurements'+suffix+'.json')).write_text(json.dumps(dict(strategies=rows,
        generic_files_changed_for_unseen_copy=0,generic_freeze_verified=True,
        original_campaigns_modified=False),indent=2),encoding='utf-8')

if __name__=='__main__':main()
