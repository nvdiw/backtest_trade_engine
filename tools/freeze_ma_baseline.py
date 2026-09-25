"""One-shot baseline capture. Refuses to overwrite the checked-in oracle."""
import hashlib
import gzip
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.ma_parity_support import CASES, run_case, write_candles
from strategy_output import portable

target = Path('tests/fixtures/ma_architecture/baseline.json.gz')
if target.exists():
    raise SystemExit('Baseline already exists; refusing to replace the oracle')
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'candles.csv'
    write_candles(path)
    baseline = dict(source_sha256=hashlib.sha256(Path('ma_strategy.py').read_bytes()).hexdigest(),
                    data_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    cases={name: run_case(path, tune) for name, tune in CASES.items()})
target.write_bytes(gzip.compress(json.dumps(portable(baseline), indent=2).encode('utf-8'), mtime=0))
print({name: len(case['events']) for name, case in baseline['cases'].items()})
