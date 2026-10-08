import sys,time,json,gzip,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import pandas as pd
from analytics_export import export_gzip_csv
out=Path('outputs/phase10e')
record=json.loads((out/'baseline_archive_1.json').read_text())
frame=pd.read_csv(Path(record['output'])/'candidates.csv.gz',low_memory=False)
results=[]
for mode in ['before','after','before','after']:
    path=out/(mode+'_csv_probe.csv.gz');started=time.perf_counter()
    if mode=='before':frame.to_csv(path,index=False,compression={'method':'gzip','compresslevel':3})
    else:export_gzip_csv(frame,path)
    seconds=time.perf_counter()-started
    with gzip.open(path,'rb') as handle:
        digest=hashlib.file_digest(handle,'sha256').hexdigest()
    row=dict(mode=mode,seconds=seconds,bytes=path.stat().st_size,payload_sha256=digest)
    print(row,flush=True);results.append(row)
(out/'csv_pipeline_probe.json').write_text(json.dumps(results,indent=2))
