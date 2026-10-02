"""Pulse / RollingRangeBreakout1m research hypothesis, not a profitability claim.

Prior-bar channels, SMA(TR,20), closed-bar signals and next-open execution.
Optional causal entry filters and close-updated ATR trailing. See docs/PULSE_GUIDE_FA.md.
"""
from __future__ import annotations
import argparse
from collections import OrderedDict
from dataclasses import asdict
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from runtime_settings import add_runtime_arguments, configure_runtime, market_selection, runtime_session, add_chart_arguments, chart_options
from strategy_workspace import output_session
from pulse_features import rolling_features, raw_breakouts, atr_expansion, quality_features
from pulse_strategy_config import (
    PulseConfig, SIGNAL_KEYS, ENHANCEMENT_KEYS, SIZING_KEYS, SHARED_PARAM_GRID, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES,
    STAGED_PHASES, EXECUTION_SCENARIOS,
    OPTIMIZER_PARAMETER_GROUPS, OPTIMIZER_MUTATION_BUNDLES,
    AUTO_DATE_DEFAULTS, OPTIMIZER_DEFAULTS, IDENTIFIER, side_value, build_strategy_config,
    load_strategy_tune, is_valid_candidate, validate_parameter_grid, search_parameter_bounds, optimizer_parameter_profiles,
)

DISPLAY_NAME = 'Pulse / RollingRangeBreakout'
SYMBOL = None  # Optional explicit market label; otherwise derived from DATA_FILE.
STRATEGY_READY = True
DATA_FILE = Path(__file__).resolve().parent / 'data_candle' / 'btc_1m_data_2025_to_2026.csv'
TIMEFRAME = '1m'
ALLOW_CONTINUOUS_REFINEMENT = True
MINUTE_NS = 60_000_000_000

def required_indicator_warmup(config):
    cfg = config if isinstance(config,PulseConfig) else build_strategy_config(config)
    if cfg.signal_timeframe_minutes:
        return (max(cfg.signal_ema_period, side_value(cfg,'long',SIGNAL_KEYS[0]),
                    side_value(cfg,'short',SIGNAL_KEYS[0]),20)+1)*cfg.signal_timeframe_minutes
    return max(side_value(cfg,'long',SIGNAL_KEYS[0]),side_value(cfg,'short',SIGNAL_KEYS[0]),20,
               80 if any(side_value(cfg, side, 'max_atr_expansion') for side in ('long', 'short')) else 0,
               side_value(cfg,'long','trend_ma_bars'),side_value(cfg,'short','trend_ma_bars')) + 1

def maximum_optimizer_warmup(grid,base_tune=None):
    base_tune = {**dict(base_tune or {}), **{key: values[0] for key, values in grid.items() if len(values) == 1}}
    values = [required_indicator_warmup(base_tune)]
    for key,options in grid.items():
        if key.split('_', 1)[-1] in SIZING_KEYS or key in SIZING_KEYS:
            continue
        values.extend(required_indicator_warmup({**dict(base_tune or {}),key:value}) for value in options)
    return max(values)

_FEATURE_CACHE = OrderedDict()


def _prepare(market,cfg,now,interval_ns=MINUTE_NS):
    ns = market['history_open_time_ns']
    length = int(np.searchsorted(ns + interval_ns,now.value,side='right'))
    offset = market['warmup_offset']
    if length <= offset:
        raise ValueError('No completed candles after warmup')
    ns = ns[:length]
    prices = [market[f'history_{key}_prices'][:length] for key in ('open','high','low','close')]
    opens,high,low,close = prices
    stat = Path(market['data_file']).stat()
    key = (market['data_file'],stat.st_mtime_ns,stat.st_size,market['data_start'],market['end'],length,interval_ns,
           side_value(cfg,'long','breakout_channel_wick_weight'),side_value(cfg,'short','breakout_channel_wick_weight'),
           side_value(cfg,'long',SIGNAL_KEYS[0]),side_value(cfg,'short',SIGNAL_KEYS[0]),
           side_value(cfg,'long','trend_ma_bars'),side_value(cfg,'short','trend_ma_bars'))
    if cfg.signal_timeframe_minutes:
        key += (cfg.signal_timeframe_minutes, cfg.signal_ema_period)
    if key not in _FEATURE_CACHE:
        if (np.diff(ns) <= 0).any() or (np.diff(ns) % interval_ns != 0).any():
            raise ValueError('Pulse requires increasing timestamps aligned to the selected timeframe')
        if (not all(np.isfinite(x).all() and (x > 0).all() for x in prices) or
            (high < np.maximum(opens,close)).any() or (low > np.minimum(opens,close)).any() or (high < low).any()):
            raise ValueError('Invalid positive finite OHLC geometry')
        close_ns = pd.to_datetime(market['history_close_times'][:length],utc=True).as_unit('ns').asi8
        if not np.array_equal(close_ns,ns + interval_ns):
            raise ValueError('Close time must use the inclusive millisecond convention for the selected timeframe')
        volume = market['history_volume_prices'][:length]
        if not np.isfinite(volume).all() or (volume < 0).any():
            raise ValueError('Pulse requires finite nonnegative volume')
        if cfg.signal_timeframe_minutes:
            from pulse_multiframe import signal_features
            _FEATURE_CACHE[key] = signal_features(prices, ns, interval_ns, cfg)
        else:
            _FEATURE_CACHE[key] = (*rolling_features(high,low,close,ns,key[-4],key[-3],interval_ns,key[-6],key[-5]),
                                  quality_features(close,volume,ns,key[-2],key[-1],interval_ns))
            _FEATURE_CACHE[key][4]['atr_expansion'] = atr_expansion(_FEATURE_CACHE[key][2], ns, interval_ns)
        while len(_FEATURE_CACHE) > (2 if cfg.signal_timeframe_minutes else 8):
            _FEATURE_CACHE.popitem(last=False)
    _FEATURE_CACHE.move_to_end(key)
    return prices,ns,_FEATURE_CACHE[key],offset

from pulse_logic import PulseStrategy
from pulse_backtest import prepare_pulse_backtest as prepare_backtest


def create_strategy(config):
    return PulseStrategy(config)


def validate_saved_result(params, result):
    """Fail closed when an old ledger/ranking contract is resumed."""
    from pulse_diagnostics import research_policy
    cfg = build_strategy_config(params)
    if result.get('strategy_contract_version') != 'pulse_generic_v1':
        raise ValueError('Stale Pulse evidence predates pulse_generic_v1; start a new campaign and re-evaluate candidates')
    if result.get('timeframe') == '1m' and not cfg.signal_timeframe_minutes:
        if result.get('research_quality_policy') != research_policy(cfg):
            raise ValueError('Stale Pulse frequency/robustness policy; re-evaluate this campaign')


def validate_resume_campaign(directory, saved, state):
    """Validate frozen params and hall evidence before resuming any search mode."""
    directory = Path(directory)
    config = state.get('config', {})
    base = saved.get('frozen_base_tune', config.get('base_tune', {})) or {}
    build_strategy_config(base)
    best = directory / 'best_params.json'
    if best.is_file():
        build_strategy_config(json.loads(best.read_text(encoding='utf-8')))
    hall = directory / 'hall_of_fame.json'
    if hall.is_file():
        for row in json.loads(hall.read_text(encoding='utf-8')):
            params = row.get('effective_params') or {**base, **row.get('params', {})}
            build_strategy_config(params)
            for stage, result in row.get('stage_metrics', {}).items():
                if stage != 'walk_forward':
                    validate_saved_result(params, result)
                    continue
                # Aggregates contain numeric metrics, not a backtest contract.
                # Validate their persisted native fold evidence instead.
                import csv
                from strategy_output import open_csv
                cycle_dir = directory / 'cycles' / f"cycle_{int(row.get('cycle', 0)):06d}"
                folds = list({p.name.removesuffix('.gz'): p for p in
                    sorted(cycle_dir.glob('walk_forward_fold_*_results.csv*'))
                    if p.name.endswith(('.csv', '.csv.gz'))}.values())
                expected = state.get('optimizer_features', {}).get('walk_forward_folds')
                if len(folds) < 2 or (expected is not None and len(folds) != expected):
                    raise ValueError('Missing Pulse walk-forward fold evidence; start a new campaign and re-evaluate candidates')
                for path in folds:
                    with open_csv(path) as handle:
                        matches = [raw for raw in csv.DictReader(handle)
                                   if raw.get('candidate_id') == row.get('candidate_id')]
                    if len(matches) != 1 or json.loads(matches[0].get('parameters_json') or '{}') != params:
                        raise ValueError('Missing or mismatched Pulse walk-forward candidate evidence; start a new campaign and re-evaluate candidates')
                    validate_saved_result(params, json.loads(matches[0].get('result_json') or '{}'))


@output_session
def pulse_strategy(tune=None,start='2025-01-01',end='latest',*,use_indicator_warmup=True,
                   indicator_warmup_candles=None,research=False,output_dir='outputs/pulse/backtest',
                   data_file=None,timeframe=None,write_excel=True,trace=False,now=None,
                   show_chart=None,chart_file=None,write_chart=True,plot_max_candles=500,verbose=None):
    config = build_strategy_config(tune)
    job = prepare_backtest(config, start, end, use_indicator_warmup=use_indicator_warmup,
        indicator_warmup_candles=indicator_warmup_candles, research=research,
        output_dir=output_dir, data_file=data_file, timeframe=timeframe, write_excel=write_excel,
        trace=trace, now=now, show_chart=show_chart, chart_file=chart_file,
        write_chart=write_chart, plot_max_candles=plot_max_candles, verbose=verbose)
    return job.run(create_strategy(config))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start')
    parser.add_argument('--end')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--params-file')
    source.add_argument('--campaign', help='replay a ranked candidate using the stored market and stage dates')
    parser.add_argument('--params-source', choices=('config', 'best', 'file'), default=None,
                        help='optional: --params-file alone automatically selects file')
    parser.add_argument('--best-params', default='outputs/pulse/optimize/best_params.json')
    parser.add_argument('--rank', type=int, default=1)
    parser.add_argument('--stage', choices=('final', 'discovery', 'validation', 'stress'), default='final')
    parser.add_argument('--set',action='append',default=[],metavar='KEY=VALUE')
    parser.add_argument('--output-dir',default='outputs/pulse/backtest')
    parser.add_argument('--no-excel',action='store_true')
    parser.add_argument('--quiet', action='store_true', help='suppress trade and final console logs; keep output files')
    add_chart_arguments(parser)
    parser.add_argument('--plot-max-candles', type=int, default=500)
    parser.add_argument('--trace',action='store_true')
    add_runtime_arguments(parser)
    return parser

@runtime_session
def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.campaign and args.params_source:
            parser.error('--campaign already selects the parameter source; omit --params-source')
        if args.params_source == 'best':
            if args.params_file:
                parser.error('use --params-file FILE alone, or --params-source best')
            args.params_file = args.best_params
        elif args.params_source == 'file' and not args.params_file:
            parser.error('--params-source file requires --params-file FILE')
        elif args.params_source == 'config' and args.params_file:
            parser.error('use --params-file FILE alone, or --params-source config alone')
        replay = None
        if args.campaign:
            from pulse_replay import load_campaign_replay
            replay = load_campaign_replay(args.campaign, args.rank, args.stage)
            if not args.data_file:
                args.data_file = replay['data_file']
            if args.timeframe == 'auto':
                args.timeframe = replay['timeframe']
        args.start = args.start or (replay['start'] if replay else '2025-01-01')
        args.end = args.end or (replay['end'] if replay else '2025-01-03')
        configure_runtime(args,argv)
        tune = dict(replay['params']) if replay else load_strategy_tune(args.params_file) if args.params_file else {}
        for item in args.set:
            key,value = item.split('=',1)
            tune[key] = json.loads(value)
        tune['optimize'] = False
        if not args.quiet:
            print(f"Pulse parameters: {args.campaign or args.params_file or 'defaults (no parameter file selected)'} | {args.start} -> {args.end}")
        bound = lambda value: int(value) if value.isdigit() else value
        result = pulse_strategy(tune,bound(args.start),bound(args.end),output_dir=args.output_dir,
                                use_indicator_warmup=replay['use_indicator_warmup'] if replay else True,
                                write_excel=not args.no_excel,trace=args.trace,verbose=not args.quiet,
                                write_chart=not args.no_chart, **chart_options(args), plot_max_candles=args.plot_max_candles)
        if replay:
            keys = ('long_trades', 'short_trades', 'closed_trades', 'total_profit_percent', 'maximum_drawdown')
            comparison = dict(candidate_id=replay['candidate_id'], source=replay['source'], stage=replay['stage'],
                              actual={key: result.get(key) for key in keys},
                              expected={key: replay['expected'].get(key) for key in keys})
            comparison['matches'] = all(comparison['expected'][key] is not None and np.isclose(
                comparison['actual'][key], comparison['expected'][key], rtol=1e-8, atol=1e-6) for key in keys)
            (Path(args.output_dir) / 'replay_comparison.json').write_text(json.dumps(comparison, indent=2), encoding='utf-8')
            if not args.quiet:
                print('Campaign replay: ' + ('MATCH' if comparison['matches'] else 'DIFFERENT (check overrides, data or code changes)'))
    except (ValueError,TypeError,OSError) as exc:
        parser.error(str(exc))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())


# Legacy imports delegate to lazy, detached config views.
def __getattr__(name):
    if name in {"FULL_PARAM_GRID", "FOCUSED_PARAM_GRID", "LEGACY_FOCUSED_PARAM_GRID", "PARAMETER_PROFILES", "PHASE_A_GRID", "param_grid"}:
        import pulse_strategy_config as config
        return getattr(config, name)
    raise AttributeError(name)

from pulse_strategy_config import OPTIMIZER_CAPABILITIES

REQUIRES_PROFILE_SOURCES = True

from pulse_strategy_config import optimizer_inherited_parameter, optimizer_scope_search
from pulse_strategy_config import optimizer_candidate_defaults
