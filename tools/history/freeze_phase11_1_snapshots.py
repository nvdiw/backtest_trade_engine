"""Freeze reporting fixtures from the measured real runs."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from tests.phase11_1_snapshot_support import normal_snapshot, ROOT as fixtures
fixtures.mkdir(exist_ok=True)
data={}
for label in ('ma','pulse','generic'):
    root=ROOT/'outputs/phase11_1'/f'pipeline_before_{label}'
    rows=json.loads((root/'parity.json').read_text())['results']
    observations=[]
    for row in [r for r in rows if r['stage']=='discovery'][:6]:
        result=json.loads(row.get('result_json') or '{}')
        value=row.get('time_normalized_score') or row.get('objective_score')
        observations.append(dict(candidate_id=row['candidate_id'],objective_score=float(value) if value else None,
                                 result=result,error=row.get('error')))
    data[label]=observations
(fixtures/'observations.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
for label in ('ma','pulse','generic','analytics'):
    (fixtures/(label+'_normal.txt')).write_text(normal_snapshot(label),encoding='utf-8')
