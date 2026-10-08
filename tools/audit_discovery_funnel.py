"""Read-only measured funnel audit. Unobserved counterfactuals remain unknown."""
import argparse
import csv
import gzip
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optimizer_discovery import funnel_metrics
from optimizer_evidence import finite
from optimization_persistence import source_files


def audit(directory, cycles=4):
    directory = Path(directory)
    paths = list(source_files(directory))
    selected = sorted({p.parent.name for p in paths})[:cycles]
    stages, sources, provenance = {}, {}, {}
    for cycle in selected:
        path = directory/'cycles'/cycle/'surrogate_search.json'
        if path.exists():
            data = json.loads(path.read_text(encoding='utf-8'))
            for row in data.get('selection_provenance', []):
                provenance[row.get('candidate_id')] = row.get('source', 'unknown')
    for path in paths:
        if path.parent.name not in selected:
            continue
        stage = path.name.split('_results')[0]
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt', encoding='utf-8') as stream:
            for row in csv.DictReader(stream):
                record = dict(candidate_id=row['candidate_id'], objective_score=finite(row.get('objective_score'), None),
                    duration=finite(row.get('duration_s')), result=dict(total_profit_percent=finite(row.get('total_profit_percent'), None)))
                stages.setdefault(stage, []).append(record)
                name = provenance.get(row['candidate_id'], 'unattributed')
                source = sources.setdefault(name, {})
                source[stage] = source.get(stage, 0)+1
    order = sorted(stages, key=lambda s: (0 if 'rung' in s else
        {'discovery':1, 'validation':2, 'stress':3, 'final':5}.get(s, 4), s))
    result = funnel_metrics({s: stages[s] for s in order})
    result.update(source=str(directory), cycles=selected, source_yield=sources,
                  temporal_accept_observed=False, accepted_per_1000=None,
                  source_proposed_counts=None, counterfactual_compute_saved=None,
                  compatibility='Within stored campaign only; historical labels are not imported into current learning',
                  limitations='Selected survivors only; per-fold WF evaluations counted as work, not independent confirmation. No historical temporal audits or source attribution for all rejected proposals.')
    for stage in result['stages'].values():
        stage['temporal_accepted'] = None
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign')
    parser.add_argument('--cycles', type=int, default=4)
    parser.add_argument('--output', default='docs/measurements/optimizer_discovery_measurements.json')
    args = parser.parse_args()
    result = audit(args.campaign, args.cycles)
    Path(args.output).write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('source_yield', 'stages')}, indent=2))
