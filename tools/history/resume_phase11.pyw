"""Zero-evaluation DEBUG resume and output inventory for real MA/Pulse smokes."""
import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

def main():
    from openpyxl import load_workbook
    loader=importlib.machinery.SourceFileLoader('phase11_hashes',str(ROOT/'tools/history/benchmark_phase10b.pyw'))
    spec=importlib.util.spec_from_loader(loader.name,loader)
    module=importlib.util.module_from_spec(spec);loader.exec_module(module)
    rows=[]
    for strategy in ('ma','pulse'):
        campaign=ROOT/'outputs/phase11'/f'after_quiet_{strategy}'
        state=json.loads((campaign/'auto_state.json').read_text())
        before=module.hashes(campaign)
        source=lambda:{str(p.relative_to(campaign)):hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in campaign.glob('cycles/cycle_*/*') if p.is_file()}
        saved=source();started=time.perf_counter()
        with (campaign/'debug_resume.txt').open('w',encoding='utf-8') as handle:
            result=subprocess.run([sys.executable,str(ROOT/'optimize.py'),'resume',str(campaign),
                '--cycles','1','-w','1','--debug-optimize','--profile-optimize',
                str(campaign/'resume_performance.json')],cwd=ROOT,stdout=handle,stderr=subprocess.STDOUT,timeout=120)
        assert result.returncode==0,campaign
        resumed=json.loads((campaign/'auto_state.json').read_text())
        assert resumed['total_evaluations']==state['total_evaluations']
        assert before==module.hashes(campaign)
        assert saved==source()
        bookpath=sorted(campaign.glob('analytics_runs/*/report/optimization_report.xlsx'))[-1]
        book=load_workbook(bookpath)
        rows.append(dict(strategy=strategy,output_directory=str(campaign),
            new_evaluations=0,debug_resume_seconds=time.perf_counter()-started,
            semantic_hashes_unchanged=True,completed_stage_sources_unchanged=True,
            workbook=str(bookpath),sheets=book.sheetnames,
            chart_count=sum(len(sheet._charts) for sheet in book),
            table_count=sum(len(sheet.tables) for sheet in book),
            json_files=[p.name for p in campaign.glob('*.json')],
            candidate_result_files=[str(p.relative_to(campaign)) for p in campaign.glob('cycles/cycle_*/*_results.csv*')]))
        book.close()
        print(strategy,'DEBUG zero-evaluation resume verified',flush=True)
    (ROOT/'outputs/phase11/real_resume.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')

if __name__=='__main__':main()
