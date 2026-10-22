"""Verify completed run counts, fixed leverage and frozen source bytes."""
import json
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, SEEDS, initialize, dump, sha, audit_engine


def run():
    rows, source_errors, leverage_errors = [], [], []
    for stage in range(1, 9):
        directory = CAMPAIGN/f'stage_{stage:02d}'
        frozen = json.loads((directory/'frozen.json').read_text(encoding='utf-8'))
        for relative, expected in frozen['source_sha256'].items():
            if sha(directory/'source'/relative) != expected:
                source_errors.append(f'{stage}:{relative}')
        if frozen.get('active_grid_sha256') and sha(directory/'source/active_grid.json') != frozen['active_grid_sha256']:
            source_errors.append(f'{stage}:active_grid')
        for seed in SEEDS:
            out = directory/f'seed_{seed}'
            if not (out/'completed.json').exists():
                raise ValueError(f'Not completed: stage {stage}, seed {seed}')
            frame = pd.read_csv(out/'optimization_results.csv')
            if len(frame) != frozen['tests_per_seed']:
                raise ValueError(f'Unexpected evaluation count: {stage}/{seed}/{len(frame)}')
            for value in frame.parameters_json:
                params = json.loads(value)
                if params.get('leverage') != 5:
                    leverage_errors.append(f'{stage}:{seed}')
            for name in ('optimization_results.xlsx', 'best_params.json', 'command.json'):
                if not (out/name).is_file():
                    raise ValueError(f'Missing platform output: {out/name}')
            rows.append(dict(stage=stage, seed=seed, evaluated=len(frame),
                errors=int(frame.error.fillna('').astype(str).ne('').sum()) if 'error' in frame else 0))
    evidence = {'completed_optimizer_runs': len(rows),
        'training_evaluations': sum(row['evaluated'] for row in rows),
        'source_snapshot_mismatches': source_errors, 'leverage_mismatches': leverage_errors,
        'all_leverage_five': not leverage_errors, 'optimizer_errors': sum(row['errors'] for row in rows),
        'five_seeds_each_stage': True, 'rows': rows,
        'note': 'Evaluation count includes training candidates, not validation replays, sensitivity tests or a claim of global uniqueness across seeds.'}
    dump(CAMPAIGN/'campaign_audit.json', evidence)
    if source_errors or leverage_errors or evidence['optimizer_errors']:
        raise AssertionError('Campaign audit failed')
    audit_engine()
    print(json.dumps({key: value for key, value in evidence.items() if key != 'rows'}), flush=True)


if __name__ == '__main__':
    initialize()
    run()
