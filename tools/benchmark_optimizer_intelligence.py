"""Run the deterministic optimizer benchmark without touching real campaigns."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optimizer_experiments import synthetic_intelligence_benchmark

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', default='outputs/optimizer_intelligence_benchmark')
    parser.add_argument('--budget', type=int, default=128)
    parser.add_argument('--seeds', type=int, nargs='+', default=[11,29,47])
    args = parser.parse_args()
    if args.budget < 64 or args.budget % 32:
        parser.error('budget must be a multiple of 32 and at least 64')
    result = synthetic_intelligence_benchmark(args.output_dir, args.seeds, args.budget)
    for row in result['runs']:
        print(f"seed={row['seed']} {row['method']}: {row['qualified']}/{row['candidate_evaluations']} qualified; "
              f"first={row['first_qualified']}; regions={row['regions_covered']}; winner={row['accepted_winner']}")
