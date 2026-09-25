"""Pair the existing deterministic benchmark against archived baseline sources.

Alternates run order, checks complete result equality, and reports medians.
Creates a new directory and never writes to the source optimizer campaign.
"""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--campaign', type=Path, required=True)
    parser.add_argument('--baseline-ma', type=Path, required=True)
    parser.add_argument('--baseline-engine', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=3)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error('--rounds must be positive')
    root = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    campaign = args.campaign.resolve()
    if campaign == output or campaign in output.parents:
        parser.error('output must be outside the source campaign')
    output.mkdir(parents=True, exist_ok=False)
    for iteration in range(args.rounds):
        versions = ('before', 'after') if iteration % 2 == 0 else ('after', 'before')
        for version in versions:
            for mode in ('benchmark', 'strategy'):
                name = f'{iteration}_{version}_{mode}'
                command = [sys.executable, str(root / 'optimizer_performance_audit.py'),
                           '--campaign', str(campaign), '--output', str(output / name), '--mode', mode]
                if version == 'before':
                    command += ['--baseline-ma', str(args.baseline_ma.resolve()),
                                '--baseline-engine', str(args.baseline_engine.resolve())]
                with (output / (name + '.log')).open('w', encoding='utf-8') as stream:
                    subprocess.run(command, cwd=root, stdout=stream, stderr=subprocess.STDOUT, check=True)
        for mode in ('benchmark', 'strategy'):
            before = json.loads((output / f'{iteration}_before_{mode}/results.json').read_text())
            after = json.loads((output / f'{iteration}_after_{mode}/results.json').read_text())
            if before != after:
                raise AssertionError(f'complete result mismatch: round {iteration}, mode {mode}')
        print(f'Paired round {iteration + 1}: results exactly equal', flush=True)
    report = {'rounds': args.rounds, 'complete_results_equal': True}
    for version in ('before', 'after'):
        stages = [json.loads((output / f'{i}_{version}_benchmark/summary.json').read_text())
                  for i in range(args.rounds)]
        warm = [timing['wall'] for i in range(args.rounds)
                for timing in json.loads((output / f'{i}_{version}_strategy/timings.json').read_text())[1:]]
        report[version] = {key: statistics.median(stage[key] for stage in stages)
                           for key in ('seconds', 'seconds_per_evaluation', 'evaluations_per_minute')}
        report[version]['warm_cache_seconds'] = statistics.median(warm)
        report[version]['warm_samples'] = warm
    report['delta_percent'] = {
        key: (report['after'][key] / report['before'][key] - 1) * 100
        for key in report['before'] if key != 'warm_samples'
    }
    (output / 'comparison.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
