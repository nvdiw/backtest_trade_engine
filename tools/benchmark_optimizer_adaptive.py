"""Bounded paired MA process/cache benchmark; writes only below outputs/.

This replays fixed candidates on an initial slice of a supplied CSV. It measures
execution overhead and financial parity, not search quality or future profit.
"""
import argparse
import copy
import csv
import hashlib
import itertools
import json
import multiprocessing
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-file', type=Path, default=ROOT/'data_candle/btc_15m_data_2018_to_2026.csv')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--candles', type=int, default=2000)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to((ROOT/'outputs').resolve()):
        parser.error('Output must be below this repository outputs/.')
    if min(args.repeats, args.workers, args.candles) < 1:
        parser.error('repeats, workers and candles must be positive')
    output.mkdir(parents=True, exist_ok=False)
    temporary = ROOT/'outputs/_tmp'
    temporary.mkdir(parents=True, exist_ok=True)
    os.environ['TEMP'] = os.environ['TMP'] = str(temporary)
    sample = output/'input_candles.csv'
    with args.data_file.open(encoding='utf-8-sig', newline='') as source, sample.open('w', encoding='utf-8', newline='') as dest:
        reader, writer = csv.reader(source), csv.writer(dest)
        writer.writerow(next(reader))
        count = 0
        for row in itertools.islice(reader, args.candles + 2200):
            writer.writerow(row)
            count += 1
    if count < args.candles + 1600:
        parser.error('Input CSV is too short for the fixed benchmark windows')
    os.environ['BTE_DATA_FILE'], os.environ['BTE_TIMEFRAME'] = str(sample), '15m'
    import optimize
    from optimizer_performance import CampaignWorkers
    from market_data_audit import fingerprint_config
    core = ('score', 'closed_trades', 'total_profit', 'total_profit_percent', 'maximum_drawdown',
            'final_balance', 'total_fees', 'estimated_slippage', 'funding_cost', 'liquidations',
            'long_trades', 'short_trades', 'long_profit', 'short_profit', 'monthly_returns',
            'monthly_observed_months', 'monthly_full_months', 'calendar_months', 'indicator_model_version')
    tasks = [(f'fixed-{i}', {'entry_score_threshold': 6. + i}) for i in range(4)]
    stages = [(1000, False), (1600, False), (1000, True), (1000, False)]
    def arm(persistent):
        began = time.perf_counter()
        observations = {}
        manager = CampaignWorkers()
        pools = 0
        try:
            for stage, (start, detail) in enumerate(stages):
                context_args = (start, start + args.candles, {}, True, True, 'ma', detail, 650, None)
                if persistent:
                    evaluated = manager.evaluate(optimize._evaluate_persistent_auto_task, tasks,
                        (fingerprint_config(context_args), context_args), args.workers, 1)
                    for cid, params, result, duration, error, _, _ in evaluated:
                        if error:
                            raise RuntimeError(error)
                        observations[f'{stage}:{cid}'] = {key: result.get(key) for key in core}
                else:
                    pool = multiprocessing.Pool(args.workers, initializer=optimize._init_worker, initargs=context_args)
                    try:
                        pools += 1
                        for cid, params, result, duration, error, _, _ in pool.imap_unordered(optimize._evaluate_auto_task, tasks, chunksize=1):
                            if error:
                                raise RuntimeError(error)
                            observations[f'{stage}:{cid}'] = {key: result.get(key) for key in core}
                    finally:
                        pool.close()
                        pool.join()
        finally:
            manager.close()
        return dict(mode='persistent' if persistent else 'per_stage', wall_seconds=time.perf_counter()-began,
                    pools_created=manager.report['pools_created'] if persistent else pools,
                    worker_metrics=copy.deepcopy(manager.report) if persistent else None,
                    observations=observations)
    runs = []
    for repeat in range(args.repeats):
        pair = {}
        for mode in ([False, True] if repeat % 2 == 0 else [True, False]):
            result = arm(mode)
            pair[result['mode']] = result
        if pair['persistent']['observations'] != pair['per_stage']['observations']:
            raise AssertionError('Persistent workers changed financial observations')
        runs.append(dict(repeat=repeat + 1, financial_parity=True, **pair))
    cold = statistics.median(r['per_stage']['wall_seconds'] for r in runs)
    persistent = statistics.median(r['persistent']['wall_seconds'] for r in runs)
    report = dict(protocol='fixed-ma-stage-worker-parity-v1', workers=args.workers,
                  source=str(args.data_file.resolve()), sample_rows=count,
                  sample_sha256=hashlib.sha256(sample.read_bytes()).hexdigest(),
                  scope='bounded fixed-candidate runtime; no optimization-quality or future-profit claim',
                  stages=stages, candles_per_stage=args.candles, candidates_per_stage=len(tasks),
                  median_per_stage_seconds=cold, median_persistent_seconds=persistent,
                  measured_speed_ratio=cold/persistent, financial_parity=True, runs=runs,
                  source_sha256={name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
                    ('optimize.py', 'optimizer_performance.py', 'strategies/ma/strategy.py', 'strategies/ma/backtest.py')})
    (output/'benchmark.json').write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('runs', 'source_sha256')}, indent=2))


if __name__ == '__main__':
    main()
