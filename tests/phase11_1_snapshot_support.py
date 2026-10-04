"""Deterministic replay of stored real observations, without evaluating strategies."""
import contextlib
import io
import json
from pathlib import Path
import types
from live_progress import StageConsole, LiveProgress
from optimizer_progress import StageProgress

ROOT=Path(__file__).resolve().parent/'fixtures/phase11_1'

def normal_snapshot(label):
    if label=='analytics':
        stream=io.StringIO();p=LiveProgress(stream=stream,clock=lambda:0)
        p.emit('RUN_STARTED','MAGNAL ANALYTICS')
        p.progress('Loading results',12,12,force=True)
        p.phase('Building analytics')
        p.progress('Building analytics',3,4,force=True)
        p.phase('Writing sheet: Dashboard');p.phase('Writing sheet: All Results')
        p.phase('Saving XLSX');p.emit('RUN_COMPLETED','ANALYTICS COMPLETE | 12 observations')
        return stream.getvalue()
    rows=json.loads((ROOT/'observations.json').read_text())[label]
    stream=io.StringIO();now=[0.]
    with contextlib.redirect_stdout(stream):
        print('MAGNAL OPTIMIZER | '+label)
        c=StageConsole(types.SimpleNamespace(log_every=10),'discovery',len(rows),0,8,clock=lambda:now[0])
        e=StageProgress(0,None)
        for i,r in enumerate(rows,1):
            now[0]=float(i)
            e.observe(r)
            score=r.get('objective_score');c.completed(r,i,e,score is not None and (c.best_score is None or score>c.best_score),score)
        c.finish(len(rows))
    return stream.getvalue()
