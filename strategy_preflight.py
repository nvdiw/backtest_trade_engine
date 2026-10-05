"""Cheap opt-in author validation; never creates a production campaign."""
import argparse
from collections.abc import Mapping
import itertools
import json
import math
import os
from numbers import Real
from pathlib import Path
import sys

from strategy_adapter import resolve_strategy
from strategy_output import portable
from runtime_settings import runtime_session

COMMON_REPORT_METRICS = ('total_profit_percent', 'maximum_drawdown', 'wins', 'losses',
    'win_rate', 'long_trades', 'short_trades', 'long_profit', 'short_profit')

def validate_result(result, identifier):
    if not isinstance(result, Mapping):
        raise TypeError(f'{identifier}: result must be a mapping')
    for key in ('score', 'closed_trades'):
        value = result.get(key)
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError(f'{identifier}: required metric {key} must be numeric')
        if not math.isfinite(value):
            raise ValueError(f'{identifier}: required metric {key} must be finite for a completed smoke result')
    if result['closed_trades'] < 0 or int(result['closed_trades']) != result['closed_trades']:
        raise ValueError(f'{identifier}: closed_trades must be a nonnegative integer')
    portable(result)
    from reporting_contract import metric_rows
    invalid = [row for row in metric_rows(result) if row['status'] == 'INVALID'
               and row['metric'] in result and result[row['metric']] is not None]
    if invalid:
        raise ValueError(f"{identifier}: invalid report metric {invalid[0]['metric']}: {invalid[0]['reason']}")
    return {key: 'AVAILABLE' if key in result and result[key] is not None else 'NA'
            for key in COMMON_REPORT_METRICS}

def preflight(strategy, profile='focused', *, start=None, end=None, smoke=False):
    adapter = resolve_strategy(strategy)
    profiles = adapter.discovered_profiles()
    if profile not in profiles:
        raise ValueError(f'{adapter.identifier}: unknown profile {profile!r}; available: {list(profiles)}')
    grid = profiles[profile]
    baseline = adapter.default_values()
    configs = []
    # Bounded representative changes, not Cartesian search-space enumeration.
    for tune in itertools.chain([baseline], ({**baseline, key:value} for key, values in grid.items() for value in values)):
        canonical = adapter.canonicalize_candidate(tune, baseline)
        if adapter.validate_candidate(canonical):
            config = adapter.build_config(canonical)
            if callable(getattr(adapter.module, 'create_strategy', None)):
                instance = adapter.create(config)
                missing=[name for name in ('on_start','on_candle','on_finish')
                         if not callable(getattr(instance,name,None))]
                if missing:
                    raise TypeError(f'{adapter.identifier}: native strategy missing callbacks: {", ".join(missing)}')
            configs.append(canonical)
        if len(configs) >= 16:
            break
    if not configs:
        raise ValueError(f'{adapter.identifier}: no valid representative configuration')
    report = dict(strategy=adapter.identifier, profile=profile, parameters=list(grid),
        configurations_checked=len(configs), smoke_executed=False, metrics={})
    if smoke:
        if start is None or end is None:
            raise ValueError('Smoke execution requires explicit --start and --end bounds')
        tune = configs[0]
        result = adapter.evaluate(tune=tune,start=start,end=end)
        report['metrics'] = validate_result(result, adapter.identifier)
        # Determinism concerns economic values; exclude no metrics silently.
        repeated = adapter.evaluate(tune=tune,start=start,end=end)
        if portable(result) != portable(repeated):
            raise ValueError(f'{adapter.identifier}: repeated smoke results differ')
        report.update(smoke_executed=True, result=portable(result))
    return report

@runtime_session
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--strategy', required=True)
    parser.add_argument('--profile', default='focused')
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--start')
    parser.add_argument('--end')
    parser.add_argument('--data-file', type=Path)
    parser.add_argument('--timeframe', help='explicit interval or auto; smoke data override only')
    args=parser.parse_args(argv)
    from optimize import _parse_bound
    try:
        if args.data_file:
            if not args.data_file.is_file(): raise ValueError(f'data file not found: {args.data_file}')
            os.environ['BTE_DATA_FILE']=str(args.data_file.resolve())
        if args.timeframe: os.environ['BTE_TIMEFRAME']=args.timeframe
        report=preflight(args.strategy,args.profile,smoke=args.smoke,
            start=_parse_bound(args.start) if args.start else None,
            end=_parse_bound(args.end) if args.end else None)
    except (ValueError, TypeError, ImportError, OSError) as error:
        print(f'STRATEGY PREFLIGHT FAILED\nStrategy: {args.strategy}\nProfile: {args.profile}\nReason: {error}\nOptimization did not start.',file=sys.stderr)
        return 2
    print('STRATEGY PREFLIGHT PASSED\n'+json.dumps(report,indent=2,ensure_ascii=False))
    return 0

if __name__=='__main__': raise SystemExit(main())
