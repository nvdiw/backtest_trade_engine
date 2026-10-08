"""Read-only source freeze for parity benchmarks in a concurrently edited tree."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[2]
target=ROOT/'outputs/phase10c'/('execution_snapshot_'+sys.argv[1] if len(sys.argv)>1 else 'execution_snapshot')

def digest(paths):
    return {str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}

def main():
    files=sorted(ROOT.glob('*.py'))+sorted((ROOT/'param_grids').glob('*.json'))
    files += [ROOT/'tools/history/benchmark_phase10b.pyw',ROOT/'tools/history/full_run_phase10c.pyw',ROOT/'tools/benchmark_runtime.py',
              ROOT/'outputs/phase10c/baseline_analytics.pyw',ROOT/'outputs/phase10c/baseline_persistence.pyw']
    before=digest(files)
    if (target/'freeze_manifest.json').exists():
        print('REUSE immutable execution snapshot');return
    for source in files:
        destination=target/source.relative_to(ROOT)
        destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,destination)
    if before != digest(files): raise RuntimeError('Concurrent edit during source freeze; snapshot not published')
    manifest=dict(files=before,scope='Current source revision; not the historical Phase10B execution revision',
                  fingerprint=hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest())
    (target/'freeze_manifest.json').write_text(json.dumps(manifest,indent=2))
    print('Frozen',len(files),'source files',manifest['fingerprint'])

if __name__=='__main__':main()
