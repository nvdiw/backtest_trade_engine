"""Run matched adaptive evidence experiments without market/holdout access."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from optimizer_experiments import adaptive_evidence_benchmark

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', default='docs')
    parser.add_argument('--budget', type=int, default=128)
    args=parser.parse_args()
    result=adaptive_evidence_benchmark(args.output_dir, budget=args.budget)
    for row in result['learning']:
        print(row)
