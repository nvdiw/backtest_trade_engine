import subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
for workload,repetitions in [('ma',3),('pulse',3),('archive',2)]:
    for repeat in range(1,repetitions+1):
        for variant in ['before','after']:
            run=f'final_{workload}_{variant}_{repeat}'
            subprocess.run([sys.executable,str(root/'tools/history/benchmark_phase10e.pyw'),variant,workload,run],check=True,cwd=root)
