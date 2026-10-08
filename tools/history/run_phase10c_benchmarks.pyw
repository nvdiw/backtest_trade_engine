"""Sequential interleaved real report benchmarks with compatible reuse."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
fingerprint = hashlib.sha256(b''.join((ROOT/name).read_bytes() for name in
    ('optimization_analytics.py','optimization_persistence.py','analytics_dashboard.py','optimizer_performance.py','report_style.py'))).hexdigest()
out = ROOT/'outputs/phase10c'

def main():
    for workload, repetitions in (('ma',3),('pulse',3),('archive',2)):
        source = out/workload
        paths = [*source.glob('cycles/cycle_*/*'), *[source/name for name in
                 ('auto_state.json','campaign_config.json','hall_of_fame.json','compute_budget.json')]]
        source_fingerprint = hashlib.sha256(b''.join(path.read_bytes() for path in sorted(paths) if path.is_file())).hexdigest()
        identity = hashlib.sha256((fingerprint+source_fingerprint).encode()).hexdigest()
        for repetition in range(1,repetitions+1):
            for variant in ('before','after'):
                record = out/f'matched_{workload}_{variant}_{repetition}.json'
                if record.exists() and json.loads(record.read_text()).get('experiment_fingerprint') == identity:
                    print('REUSE',record.name,flush=True); continue
                result = subprocess.run([sys.executable,str(ROOT/'tools/history/benchmark_phase10c.pyw'),variant,workload],
                    cwd=ROOT,text=True,capture_output=True)
                if result.returncode: raise RuntimeError(result.stderr)
                value = json.loads(result.stdout.strip().splitlines()[-1])
                value['experiment_fingerprint'] = identity
                value['source_fingerprint'] = source_fingerprint
                value['workload'] = workload
                value['variant'] = variant
                value['repetition'] = repetition
                record.write_text(json.dumps(value,indent=2))
                print(record.name,round(value['total'],3),flush=True)

if __name__ == '__main__': main()
