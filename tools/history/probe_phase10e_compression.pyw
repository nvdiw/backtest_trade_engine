"""Compression-only comparison on exact exported bytes; no candidate work."""
import gzip
import json
from pathlib import Path
import time
import zipfile

ROOT=Path(__file__).resolve().parents[2]
d=json.loads((ROOT/'outputs/phase10e/baseline_archive_1.json').read_text())
raw=gzip.decompress((Path(d['output'])/'candidates.csv.gz').read_bytes())
rows=[]
for level in [3,1,3,1]:
    began=time.perf_counter();payload=gzip.compress(raw,compresslevel=level,mtime=0)
    rows.append(dict(kind='lossless_csv_gzip',level=level,seconds=time.perf_counter()-began,bytes=len(payload)))
    assert gzip.decompress(payload)==raw
del raw,payload
with zipfile.ZipFile(d['workbook']) as source:
    sheet=source.read('xl/worksheets/sheet11.xml')
for level in [6,3,1,6,3,1]:
    p=ROOT/f'outputs/phase10e/zip_probe_level{level}.zip'
    began=time.perf_counter()
    with zipfile.ZipFile(p,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=level) as target:
        target.writestr('sheet.xml',sheet)
    rows.append(dict(kind='largest_sheet_zip',level=level,seconds=time.perf_counter()-began,bytes=p.stat().st_size))
    with zipfile.ZipFile(p) as archive:assert archive.read('sheet.xml')==sheet
(ROOT/'outputs/phase10e/compression_probe.json').write_text(json.dumps(rows,indent=2))
print(json.dumps(rows,indent=2))
