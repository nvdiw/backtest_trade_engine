"""Read-only modern analytics CLI proof for real MA/Pulse campaigns."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]

def main():
    rows=[]
    for strategy in ('ma','pulse'):
        campaign=ROOT/'outputs/phase11'/f'after_quiet_{strategy}'
        def protected():
            paths=[*campaign.glob('cycles/cycle_*/*'),*[campaign/name for name in
                ('auto_state.json','hall_of_fame.json','best_params.json','campaign_config.json')]]
            return {str(p.relative_to(campaign)):hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in paths if p.is_file()}
        before=protected();started=time.perf_counter()
        with (campaign/'analytics_cli.txt').open('w',encoding='utf-8') as handle:
            result=subprocess.run([sys.executable,str(ROOT/'optimization_analytics.py'),str(campaign),
                '--runtime-events',str(campaign/'analytics_events.jsonl')],cwd=ROOT,
                stdout=handle,stderr=subprocess.STDOUT,timeout=120)
        assert result.returncode==0,campaign
        assert before==protected()
        log=(campaign/'analytics_cli.txt').read_text(encoding='utf-8')
        assert 'MAGNAL ANALYTICS' in log and 'ANALYTICS COMPLETE' in log
        rows.append(dict(strategy=strategy,seconds=time.perf_counter()-started,
            campaign_sources_unchanged=True,log=str(campaign/'analytics_cli.txt')))
        print(strategy,'analytics CLI verified',flush=True)
    (ROOT/'outputs/phase11/analytics_cli.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')

if __name__=='__main__':main()
