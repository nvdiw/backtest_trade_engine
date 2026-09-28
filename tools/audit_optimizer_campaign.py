"""Read-only measured stage costs and surrogate source yields from a campaign."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optimization_persistence import source_files


def audit(directory):
    directory = Path(directory)
    state = json.loads((directory/'auto_state.json').read_text(encoding='utf-8'))
    stages, duplicate_keys, duplicate_count = {}, set(), 0
    for path in source_files(directory):
        stage = path.name.split('_results')[0]
        summary = stages.setdefault(stage, dict(evaluations=0, eligible=0, errors=0, evaluation_seconds=0.))
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt', encoding='utf-8', newline='') as stream:
            for row in csv.DictReader(stream):
                summary['evaluations'] += 1
                summary['errors'] += bool(row.get('error'))
                try:
                    eligible = math.isfinite(float(row.get('objective_score', ''))) and not row.get('error')
                except (ValueError, TypeError):
                    eligible = False
                summary['eligible'] += bool(eligible)
                summary['evaluation_seconds'] += float(row.get('duration_s') or 0)
                params = row.get('parameters_json') or json.dumps({k:row.get(k) for k in state['config']['parameter_grid']}, sort_keys=True)
                signature = (stage, row.get('range_start'), row.get('range_end'), params)
                duplicate_count += signature in duplicate_keys
                duplicate_keys.add(signature)
    duration = sum(s['evaluation_seconds'] for s in stages.values())
    for item in stages.values():
        item['rejected'] = item['evaluations']-item['eligible']
        item['service_time_percentage'] = 100*item['evaluation_seconds']/duration if duration else None
    sources, cycles = {}, []
    for path in sorted((directory/'cycles').glob('cycle_*/surrogate_search.json')):
        data = json.loads(path.read_text(encoding='utf-8'))
        if not data.get('enabled'):
            continue
        counts = data.get('actual_selection_counts') or {}
        for name, count in counts.items():
            sources[name] = sources.get(name, 0)+count
        cycles.append(dict(cycle=path.parent.name, proposed=data.get('candidate_pool'),
                           selected=data.get('selected_candidates'), regions=data.get('diversity_buckets'),
                           actual_selection_counts=counts, configured_mix=data.get('selection_mix'),
                           outcomes=data.get('selection_outcomes')))
    return dict(source=str(directory), cycles_completed=state.get('cycles_completed'),
                stage_costs=stages, evaluation_service_seconds=duration,
                recorded_rows=sum(s['evaluations'] for s in stages.values()),
                repeated_same_stage_range_parameter_rows=duplicate_count,
                duplicate_scope='Stored parameter identity, not proof of matching code/execution fingerprints',
                surrogate_source_totals=sources, surrogate_cycles=cycles,
                wall_time=None, cpu_time=None,
                limitations='Historical worker elapsed durations overlap under multiprocessing; they are neither campaign wall time nor CPU time.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    report = audit(args.campaign)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k != 'surrogate_cycles'}, indent=2))
