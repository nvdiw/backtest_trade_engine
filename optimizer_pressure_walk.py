"""Paired Pressure research on native Smart Walk-forward folds.

The first reporting month uses the frozen default. Both searches are sealed
before each subsequent reporting period. Every selector trades its own ledger.
"""
from pathlib import Path
import csv
import gzip
import hashlib
import html
import json
import math
import shutil
from datetime import time

from optimizer_monthly import (calendar_plan, clean, date, digest, file_hash, isolated_stage,
                               optimizer, read, replace_with_retry, search_fold, shift, stamp, write)

WINDOWS = ('expanding', 'trailing')
SELECTORS = ('stable', 'monthly', 'profit', 'recent')
LOCKED = {'balance', 'trade_amount_percent', 'leverage', 'position_notional', 'size_from_equity',
          'fee_rate', 'slippage_rate', 'funding_rate_per_8h', 'enable_long', 'enable_short',
          'execution_model', 'volume_filter', 'side_drawdown_trigger_pct', 'side_drawdown_size_factor',
          'optimize', 'defaults_version'}


def plan(start, end, first, trailing):
    """Report the last partial month separately, never train on a partial month."""
    a, b, origin = map(date, (start, end, first))
    if (origin.day != 1 or origin.time() != time.min or
            b <= shift(a, 1) or trailing < 12 or shift(a, 1 - trailing) < origin):
        raise ValueError('Need a full anchor month and enough trailing training history')
    stop = b.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    folds = calendar_plan(start, stop if stop == b else shift(stop, 1), trailing, 0)
    folds[-1]['partial'] = stop != b
    folds[-1]['test'][1] = b.isoformat(sep=' ')
    return {window: [dict(f, train=[origin.isoformat(sep=' ') if window == 'expanding'
                    else f['train'][0], f['test'][0]]) for f in folds] for window in WINDOWS}


def freeze(path, value):
    if path.exists():
        if digest(read(path)) != digest(value):
            raise ValueError(f'Frozen evidence changed: {path}')
    else:
        write(path, value)


def compress(path):
    """Keep the original table until its complete gzip round trip is verified."""
    target = path.with_suffix('.csv.gz')
    if not path.exists():
        if not target.is_file():
            raise FileNotFoundError(target)
        return
    temporary = target.with_suffix('.gz.tmp')
    checksum = file_hash(path)
    with path.open('rb') as src, temporary.open('wb') as raw, gzip.GzipFile(
            filename='', mode='wb', fileobj=raw, compresslevel=2, mtime=0) as dst:
        shutil.copyfileobj(src, dst, 1024**2)
    with gzip.open(temporary, 'rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != checksum:
            raise ValueError('Compressed observations did not reconcile')
    replace_with_retry(temporary, target)
    freeze(path.with_suffix('.archive.json'), dict(raw_sha256=checksum, gzip_sha256=file_hash(target),
           raw_bytes=path.stat().st_size, compressed_bytes=target.stat().st_size))
    path.unlink()


def verify_selected(params, metrics, fold, data):
    from strategies.pressure.strategy import run
    actual = run(params, *fold['train'], data_file=data, timeframe='15m', optimize=True)
    for k in ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'total_fees',
              'long_trades', 'short_trades', 'monthly_returns', 'monthly_return_months'):
        if clean(actual[k]) != clean(metrics[k]):
            raise ValueError(f'Training replay mismatch for {k}')
    for k, expected in zip(('backtest_start', 'backtest_end_exclusive'), fold['train']):
        if date(actual[k]) != date(expected):
            raise ValueError(f'Invalid training boundary: {k}')


def select(args, folder, fold, parents, protocol, window):
    """Parents contain only frozen parameters, never evaluation returns."""
    grid = protocol['grid']
    signature = dict(protocol=protocol['hash'], fold=fold, window=window, parents=digest(parents))
    seal = folder/'selection.json'
    table = folder/'search/optimization_results.csv'
    if seal.exists():
        saved = read(seal)
        if saved.pop('hash') != digest(saved) or saved['inputs'] != signature:
            raise ValueError('Invalid selection seal or parent chain')
        if (file_hash(folder/'inputs/training.csv') != saved['training_csv']
                or saved['tests'] != args.tests
                or (table.exists() and file_hash(table) != saved['table_hash'])):
            raise ValueError('Frozen training inputs or search evidence changed')
        compress(table)
        archive = read(table.with_suffix('.archive.json'))
        if (archive['raw_sha256'] != saved['table_hash'] or
                file_hash(table.with_suffix('.csv.gz')) != archive['gzip_sha256']):
            raise ValueError('Archived search results changed')
        return saved['choices']
    if shutil.disk_usage(folder).free < max(4 * 1024**3, args.tests * 120000):
        raise OSError('Insufficient free space before next search')
    seeds = []
    for key in SELECTORS:
        point = {k: parents[key][k] for k in grid}
        if point not in seeds:
            seeds.append(point)
    with isolated_stage(args, fold, folder, protocol['warmup'], 'training', protocol['data_hash']) as child:
        child._training_seeds = seeds
        months = len(optimizer()._robust_months(*fold['train']))
        child.min_trades = max(args.min_trades or 0, math.ceil(months * protocol['trades_per_month']))
        child.compact_reports = True
        child.excel_top = 0
        winner = search_fold(child, fold, folder, parents['stable'], grid, protocol['warmup'])
        summary = read(folder/'search/optimization_summary.json')
        if not summary.get('search_finished') or summary['completed_tests'] != args.tests or summary['failed_tests']:
            raise ValueError('Incomplete training budget')
        audit_path = folder/'search/parameter_neighborhood.json'
        audit = read(audit_path) if audit_path.is_file() else {}
        if any(o.get('error') for o in audit.get('observations', [])):
            raise ValueError('A neighbor evaluation failed')
        if winner:
            evidence = winner['selection_evidence']
            choices = dict(winner['controls'], stable=dict(index=evidence['candidate_index'],
                           score=evidence['score'], params=winner['params']))
        else:
            # There is no new admissible model. Retain the prior mandate,
            # including all existing risk controls. This is not a cash month.
            choices = {k: dict(index=None, score=None, params=v) for k,v in parents.items()}
        if set(choices) != set(SELECTORS):
            raise ValueError('Incomplete selector comparison')
        wanted = {v['index']:v['params'] for v in choices.values() if v['index']}
        seen = set()
        csv.field_size_limit(32000000)
        with table.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                index = int(row['test_index'])
                if index in seen or row.get('error'):
                    raise ValueError('Invalid or duplicate observation')
                seen.add(index)
                if index <= len(seeds) or index in wanted:
                    params = json.loads(row['parameters_json'])
                    if index <= len(seeds) and any(params[k] != v for k,v in seeds[index-1].items()):
                        raise ValueError('Previous winner missing from training')
                    if index in wanted:
                        if params != wanted[index]:
                            raise ValueError('Winner is not the observed candidate')
                        verify_selected(params, json.loads(row['result_json']), fold, child.data_file)
        if seen != set(range(1, args.tests + 1)) or not wanted.keys() <= seen:
            raise ValueError('Training history is missing observations')
        for choice in choices.values():
            if any(choice['params'][k] != v for k,v in protocol['base'].items() if k not in grid):
                raise ValueError('Unexpected parameter outside the frozen search space')
    saved = dict(inputs=signature, choices=choices, sealed=stamp(), tests=args.tests,
                 neighbors=audit.get('evaluated',0), table_hash=file_hash(table),
                 training_csv=read(folder/'inputs/training.json')['csv_sha256'],
                 status='selected' if winner else 'retained_no_eligible_candidate')
    write(seal, dict(saved, hash=digest(saved)))
    compress(table)
    return choices


def report(root, state, accounts, calendar):
    """Provide one compact, offline table with a separate column for each ledger."""
    write(root/'progress.json', state)
    names = list(accounts)
    head = ''.join(f'<th>{html.escape(k).replace("/", "<br>")}</th>' for k in names)
    def cell(x):
        return f'<td class="{"up" if x>0 else "down" if x<0 else ""}">{x:+.2f}%</td>'
    body = []
    for i, fold in enumerate(calendar[:state['reported']]):
        label = fold['month'] + (' *' if fold.get('partial') else '')
        body.append('<tr><th>'+label+'</th>'+''.join(cell(accounts[k]['rows'][i]['percent']) for k in names)+'</tr>')
    for key, label in [('total_profit_percent','Net return'),('maximum_drawdown','Drawdown')]:
        body.append('<tr><th>'+label+'</th>'+''.join(cell(accounts[k]['metrics'][key]) for k in names)+'</tr>')
    page = f"""<!doctype html><meta charset="utf-8"><title>Pressure · Walk-forward</title>
<style>body{{background:#0b1220;color:#e3eaf4;font:15px system-ui;margin:4%}} table{{border-collapse:collapse;width:100%;background:#111c2e}}
td,th{{text-align:right;padding:10px;border-bottom:1px solid #293549}}th{{color:#aec4df}}.up{{color:#58d4a1}}.down{{color:#ff8499}}p{{color:#bccbdd}}</style>
<h1>Pressure &nbsp; / &nbsp; BTCUSDT 15m</h1><p>{state['status']} · {state['tests']:,} / {state['budget']:,} training trials · {state['neighbors']:,} additional neighbor checks</p>
<p>Continuous accounts · Net returns after trading costs · First month shared · * Partial month through {calendar[-1]['test'][1]} UTC (exclusive)</p>
<table><tr><th>Month</th>{head}</tr>{''.join(body)}</table>
<p>Stable uses quarterly and monthly performance with a neighborhood penalty. Monthly scores consistency.
Profit ranks by net return. Recent combines the monthly score and the last six months with equal weights.</p>"""
    tmp = root/'report.tmp'
    tmp.write_text(page, encoding='utf-8')
    replace_with_retry(tmp, root/'report.html')

def code_hash():
    from market_data_audit import fingerprint_code
    root = Path(__file__).resolve().parent
    files = [*root.glob('*.py'), root/'strategies/pressure', root/'strategies/_shared']
    return fingerprint_code(files, root=root, exclude_dirs=('__pycache__',))


def run_continuous(args):
    from strategy_workspace import _run_lock
    from market_data import MarketDataSource
    from strategies.pressure.walk_forward import replay
    from strategies.pressure.strategy import IDENTIFIER
    import pandas as pd
    op = optimizer()
    adapter = op._adapter_from_args(args)
    if (adapter.identifier != IDENTIFIER or args.mode != 'walk-forward' or args.tests < 4
            or not args.robust_monthly or args.neighbor_tests < 1 or args.neighbor_top < 1
            or args.max_drawdown_termination_limit is not None):
        raise ValueError('Continuous Pressure requires robust Smart, neighbors and full candidate evaluations')
    source = Path(op._strategy_data_file(args)).resolve()
    times = MarketDataSource(source, '15m').open_times()
    end = times.iloc[-1] + pd.Timedelta(minutes=15) if args.end == 'latest' else date(args.end)
    if (times.diff().iloc[1:].ne(pd.Timedelta(minutes=15)).any()
            or end > times.iloc[-1] + pd.Timedelta(minutes=15)
            or end > pd.Timestamp.now(tz='UTC').tz_localize(None)
            or pd.Timestamp(end).floor('15min') != end):
        raise ValueError('Missing, duplicate, incomplete or misaligned 15m candles')
    calendar = plan(args.start, end, times.iloc[0], args.monthly_train_months)
    folds = calendar['expanding']
    base, _ = op._load_base_tune(args)
    base = op._freeze_strategy_tune(adapter, base)
    grid, base = adapter.materialize_search_space(op._profiles_from_args(args)[args.profile], base)
    if not base['enable_long'] or not base['enable_short'] or base['optimize']:
        raise ValueError('Both sides must be enabled in the baseline')
    if LOCKED.intersection(grid) or any(base.get(k) not in v for k,v in grid.items()):
        raise ValueError('Require a focused grid containing the baseline and fixed account settings')
    if op.grid_size(grid) < args.tests:
        raise ValueError('Grid smaller than the requested budget')
    root = Path(args.output_dir).resolve()
    protocol = dict(version=1, workflow='pressure-continuous', strategy=IDENTIFIER,
        source=str(source), data_hash=file_hash(source), warmup=len(times), code=code_hash(),
        calendar=calendar, base=base, grid=grid, ordered_keys=list(grid),
        selectors=SELECTORS, recent_weight=.5, recent_months=6, tests=args.tests,
        trades_per_month=args.sample_min_trades_per_month or 0,
        settings={k:v for k,v in vars(args).items() if not k.startswith('_')
                  and k not in ('resume','dry_run','runtime_events','output_dir')
                  and isinstance(v,(str,float,int,bool,type(None)))})
    protocol['hash'] = digest(protocol)
    budget = (len(folds)-1) * len(WINDOWS) * args.tests
    if args.dry_run:
        print('Planned',budget,'trials',len(folds),'periods',protocol['hash'])
        return
    root.mkdir(exist_ok=True, parents=True)
    with _run_lock(root):
        manifest = root/'protocol.json'
        if manifest.exists() != bool(args.resume):
            raise ValueError('Use --resume only with an existing frozen continuous run')
        if not manifest.exists() and any((root/k).exists() for k in ('months','progress.json','strategy_workspace.json')):
            raise FileExistsError('Refusing to overwrite an existing study')
        freeze(manifest, protocol)
        freeze(root/'strategy_workspace.json',dict(strategy=IDENTIFIER, workflow='pressure-continuous'))
        op._run_research_preflight(args, root, protocol)
        state = dict(status='running', budget=budget, tests=0, neighbors=0, reported=0,
                     started=stamp(), protocol=protocol['hash'])
        if args.resume and (root/'progress.json').is_file():
            state['started'] = read(root/'progress.json')['started']
        schedules = {'fixed': {}}
        parents = {w:{s:base for s in SELECTORS} for w in WINDOWS}
        for window in WINDOWS:
            schedules.update({window+'/'+key:{} for key in SELECTORS})
        accounts = {}
        chain = protocol['hash']
        try:
            for i, fold in enumerate(folds):
                month = fold['month']
                folder = root/'months'/month
                folder.mkdir(parents=True, exist_ok=True)
                schedules['fixed'][month] = base
                seals = {}
                for window in WINDOWS:
                    if i:
                        if code_hash() != protocol['code'] or file_hash(source) != protocol['data_hash']:
                            raise ValueError('Code or input changed after the protocol was frozen')
                        target = folder/window
                        target.mkdir(exist_ok=True)
                        state.update(active=month, window=window, updated=stamp(), search=str(target/'search'))
                        write(root/'progress.json', state)
                        print(stamp(),month,window,calendar[window][i]['train'],flush=True)
                        choices = select(args, target, calendar[window][i], parents[window], protocol, window)
                        parents[window] = {k:v['params'] for k,v in choices.items()}
                        sealed = read(target/'selection.json')
                        seals[window] = sealed['hash']
                        state['tests'] += args.tests
                        state['neighbors'] += sealed['neighbors']
                    for key in SELECTORS:
                        schedules[window+'/'+key][month] = parents[window][key]
                # All choices are locked before revealing this reporting slice.
                lock = dict(prior=chain, month=month, selections=seals, schedules=digest(schedules))
                freeze(folder/'locked.json',lock)
                state.update(window='replay', active=month, search=None, updated=stamp())
                write(root/'progress.json',state)
                checkpoint = folder/'completed.json'
                if checkpoint.exists():
                    completed = read(checkpoint)
                    if (completed['lock'] != lock or file_hash(folder/'inputs/evaluation.csv') != completed['csv']
                            or completed['hash'] != digest([lock, completed['accounts'], completed['csv']])):
                        raise ValueError('Monthly account history or schedule changed')
                    accounts = completed['accounts']
                else:
                    history = dict(fold, test=[folds[0]['test'][0],fold['test'][1]])
                    cache = {}
                    with isolated_stage(args, history, folder, len(times), 'evaluation', protocol['data_hash']) as child:
                        for name, schedule in schedules.items():
                            key = digest(schedule)
                            if key not in cache:
                                cache[key] = clean(replay(child.data_file, *history['test'], schedule))
                            result = cache[key]
                            if result['rows'][:-1] != accounts.get(name,{}).get('rows',[]):
                                raise ValueError('Prior fills, equity or state changed during replay: '+name)
                            accounts[name] = result
                    checksum = file_hash(folder/'inputs/evaluation.csv')
                    completed = dict(lock=lock, accounts=accounts, csv=checksum,
                                     hash=digest([lock,accounts,checksum]), finished=stamp())
                    write(checkpoint, completed)
                chain = completed['hash']
                state.update(reported=i+1, last_month=month, updated=stamp(), chain=chain,
                             metrics={k:v['metrics'] for k,v in accounts.items()})
                report(root,state,accounts,folds)
            if state['tests'] != budget:
                raise ValueError('Trial budget mismatch')
            write(root/'schedules.json',schedules)
            write(root/'results.json',accounts)
            state.update(status='complete',active=None,window=None,finished=stamp())
            report(root,state,accounts,folds)
            print('Continuous Pressure complete:', root/'report.html', flush=True)
        except BaseException as exc:
            state.update(status='interrupted' if isinstance(exc, KeyboardInterrupt) else 'failed',
                         error=repr(exc), updated=stamp())
            write(root/'progress.json',state)
            raise
