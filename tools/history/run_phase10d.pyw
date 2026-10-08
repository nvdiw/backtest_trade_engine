"""Sequential interleaved runs, reusable only with exact implementation identity."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]


def main():
    folder=ROOT/'outputs/phase10d';folder.mkdir(parents=True,exist_ok=True)
    paths=[ROOT/name for name in ['optimize.py','live_progress.py','optimization_analytics.py',
           'optimization_persistence.py','optimizer_cli.py','optimizer_progress.py','analytics_dashboard.py',
           'ma_strategy_config.py','tools/history/benchmark_phase10d.pyw']]
    identity=hashlib.sha256(b''.join(path.read_bytes() for path in paths)).hexdigest()
    runs=[(mode,f'{mode}_{i}',1) for i in range(1,4) for mode in ('minimal','normal')]
    runs += [('verbose','verbose_1',1),('debug','debug_1',1),('normal','normal_workers2',2)]
    for mode,name,workers in runs:
        marker=folder/(name+'_identity.json')
        if marker.exists() and json.loads(marker.read_text()).get('fingerprint')==identity:
            print('REUSE',name,flush=True);continue
        # Unique fresh folder on code mismatch, never reinterpret a checkpoint.
        actual=name+'_'+identity[:8]
        result=subprocess.run([sys.executable,str(ROOT/'tools/history/benchmark_phase10d.pyw'),mode,actual,str(workers)],cwd=ROOT)
        if result.returncode:raise SystemExit(result.returncode)
        marker.write_text(json.dumps(dict(fingerprint=identity,folder=actual,mode=mode,workers=workers)))


if __name__=='__main__':main()
