"""Calendar walk-forward for Smart/Auto; evaluation outcomes are report-only.

By default searches start from the same frozen inputs. Past candles may enter a later
selection window, but no evaluation result, winner or learned search state is
passed to the next search. Monthly accounts start afresh; the year path is an
explicitly normalized illustration, not a continuous-position backtest.
The opt-in Pressure workflow delegates to optimizer_pressure_walk for
continuous ledgers and past-only parameter transfer.
"""
from __future__ import annotations

import copy
import csv
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time

from optimizer_monthly_selection import POLICY, ROLLING_POLICY, STABILITY_POLICY, monthly_evidence, selection_budget


def configure_walk_forward(args, arguments):
    if getattr(args, 'pressure_continuous', False) and (
            args.mode != 'walk-forward' or not args.robust_monthly):
        raise ValueError('--pressure-continuous requires --mode walk-forward --robust-monthly')
    if args.mode != 'walk-forward':
        return
    if args.auto or args.autopilot or args.directional or args.staged or args.research or args.sealed_holdout:
        raise ValueError('Walk-forward uses independent Smart selections; Auto/research/staged modes cannot be combined with it')
    if args.base_source == 'best':
        raise ValueError('Walk-forward requires config defaults or an explicitly frozen parameter file, not implicit best-file selection')
    explicit = {token.split('=', 1)[0] for token in arguments}
    if '--monthly-validation-months' in explicit and args.monthly_validation_months != 0:
        raise ValueError('Walk-forward selects from the trailing training window directly; --monthly-validation-months must be 0')
    args.monthly_evaluation = True
    args.monthly_validation_months = 0
    args.date_policy = 'fixed'


def file_hash(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1048576), b''):
            checksum.update(block)
    return checksum.hexdigest()


def isolated_csv(args, fold, folder, warmup, stage, source_sha256):
    """Copy raw CSV tokens, including only past warmup and this stage's candles."""
    from market_data import MarketDataSource
    from market_identity import validate_market_identity
    op = optimizer()
    source = Path(op._strategy_data_file(args))
    market = MarketDataSource(source, getattr(args, 'timeframe', 'auto'))
    times = market.open_times()
    bounds = ([fold['train'][0], fold['test'][0]] if stage == 'training' else fold['test'])
    first = int(times.searchsorted(date(bounds[0])))
    stop = int(times.searchsorted(date(bounds[1])))
    first = max(0, first - warmup)
    if stop - first < 2 or times.iloc[stop - 1] >= date(bounds[1]):
        raise ValueError('Isolated input has invalid calendar coverage')
    target = Path(folder) / 'inputs' / (stage + '.csv')
    manifest = target.with_suffix('.json')
    expected = dict(stage=stage, bounds=bounds, warmup=warmup, first_row=first,
                    end_row_exclusive=stop, source_sha256=source_sha256)
    if manifest.exists():
        saved = read(manifest)
        if (any(saved.get(k) != v for k, v in expected.items())
                or not target.exists() or file_hash(target) != saved.get('csv_sha256')):
            raise ValueError('Frozen isolated market input changed')
        return target
    identity = validate_market_identity(source, market.coverage()['timeframe'])
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix('.csv.tmp')
    with source.open('r', encoding='utf-8-sig', newline='') as raw, temporary.open('w', encoding='utf-8', newline='') as output:
        reader, writer = csv.reader(raw), csv.writer(output)
        writer.writerow(next(reader))
        count = 0
        for index, row in enumerate(reader):
            if index >= stop:
                break
            if index >= first:
                writer.writerow(row)
                count += 1
    if count != stop - first or file_hash(source) != source_sha256:
        raise ValueError('Source data changed while isolating the monthly input')
    replace_with_retry(temporary, target)
    checksum = file_hash(target)
    if identity['market_status'] == 'verified':
        write(target.with_suffix('.source.json'), dict(market=identity['market'],
            symbol=identity['market_symbol'], timeframe=identity['market_timeframe'],
            csv_sha256=checksum, source_sha256=source_sha256, bounds=bounds))
    write(manifest, dict(**expected, csv_sha256=checksum, rows=count), exclusive=True)
    return target


@contextmanager
def isolated_stage(args, fold, folder, warmup, stage, source_sha256):
    if args.mode != 'walk-forward':
        yield args
        return
    from runtime_settings import _clear_market_caches
    op = optimizer()
    path = isolated_csv(args, fold, folder, warmup, stage, source_sha256)
    child = copy.copy(args)
    child.data_file = str(path.resolve())
    previous_env = {key: os.environ.get(key) for key in ('BTE_DATA_FILE', 'BTE_TIMEFRAME')}
    previous_market = {k: getattr(op, k) for k in ('_ACTIVE_MARKET_DATA_SOURCE', '_ACTIVE_CANDLES_PER_YEAR')}
    try:
        os.environ['BTE_DATA_FILE'] = child.data_file
        os.environ['BTE_TIMEFRAME'] = getattr(args, '_detected_timeframe', args.timeframe)
        _clear_market_caches()
        op._activate_strategy_market_data(child)
        yield child
    finally:
        for key, value in previous_market.items():
            setattr(op, key, value)
        for key, value in previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        _clear_market_caches()


def optimizer():
    # CLI execution names optimize.py __main__; retain its activated data source.
    main = sys.modules.get('__main__')
    if main and Path(getattr(main, '__file__', '')).name == 'optimize.py':
        return main
    import optimize
    return optimize


def stamp():
    return datetime.now(timezone.utc).isoformat()


def clean(value):
    if hasattr(value, 'item') and callable(value.item):
        return clean(value.item())
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def digest(value):
    return hashlib.sha256(json.dumps(clean(value), sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value, *, exclusive=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(clean(value), ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    if exclusive:
        with path.open('x', encoding='utf-8') as handle:
            handle.write(text)
    else:
        temporary = path.with_suffix(path.suffix + '.tmp')
        temporary.write_text(text, encoding='utf-8')
        replace_with_retry(temporary,path)


def replace_with_retry(temporary,path,attempts=20):
    for attempt in range(attempts):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt+1==attempts:
                raise
            time.sleep(.025*(attempt+1))


def date(value):
    parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None
            else parsed.astimezone(timezone.utc)).replace(tzinfo=None)


def shift(value, months):
    index = value.year * 12 + value.month - 1 + months
    year, month = divmod(index, 12)
    return value.replace(year=year, month=month + 1)


def calendar_plan(start, end, train_months=12, validation_months=3):
    start, end = date(start), date(end)
    if any(v.day != 1 or v.time() != datetime.min.time() for v in (start, end)):
        raise ValueError('بازهٔ ارزیابی ماهانه باید از اول ماه تا اول ماه، ساعت ۰۰:۰۰ UTC باشد.')
    if start >= end:
        raise ValueError('پایان ارزیابی باید بعد از شروع باشد.')
    if (type(train_months) is not int or not 1 <= train_months <= 120
            or type(validation_months) is not int or not 0 <= validation_months <= 120):
        raise ValueError('جست‌وجو باید ۱ تا ۱۲۰ ماه و اعتبارسنجی ۰ تا ۱۲۰ ماه باشد.')
    count = (end.year - start.year) * 12 + end.month - start.month
    if count > 120:
        raise ValueError('حداکثر ۱۲۰ ماه ارزیابی در یک برنامه مجاز است.')
    folds = []
    for index in range(count):
        test = shift(start, index)
        validation = shift(test, -validation_months)
        training = shift(validation, -train_months)
        iso = lambda v: v.isoformat(sep=' ')
        folds.append(dict(fold=index + 1, month=test.strftime('%Y-%m'),
                          train=[iso(training), iso(validation)],
                          validation=[iso(validation), iso(test)],
                          test=[iso(test), iso(shift(test, 1))], status='planned'))
    return folds


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def summarize(folds, initial_balance=1000.):
    """Never turn pending/failed observations into zero or skip a missing month."""
    observed = [f for f in folds if f['status'] in ('completed', 'no_candidate')
                and finite((f.get('result') or {}).get('total_profit_percent'))]
    returns = [f['result']['total_profit_percent'] for f in observed]
    year, equity, blocked = [], float(initial_balance), False
    for fold in folds[:12]:
        value = (fold.get('result') or {}).get('total_profit_percent')
        available = fold in observed and not blocked
        if available:
            equity *= 1 + value / 100.
        else:
            blocked = True
        year.append(dict(month=fold['month'], return_percent=value if fold in observed else None,
                         normalized_equity=equity if available else None))
    drawdowns = [abs(f['result']['maximum_drawdown']) for f in observed
                 if finite(f['result'].get('maximum_drawdown'))]
    complete = len(year) == 12 and all(finite(r['normalized_equity']) for r in year)
    return dict(completed_months=len(observed), planned_months=len(folds),
                positive_months=sum(r > 0 for r in returns),
                loss_months=sum(r < 0 for r in returns), flat_months=sum(r == 0 for r in returns),
                cash_months=sum(f['status'] == 'no_candidate' for f in observed),
                median_month_return=statistics.median(returns) if returns else None,
                worst_month_return=min(returns) if returns else None,
                worst_month_drawdown=max(drawdowns) if drawdowns else None,
                closed_trades=sum((f.get('result') or {}).get('closed_trades', 0) for f in observed),
                initial_balance=initial_balance, year=year, year_complete=complete,
                year_end_equity=equity if complete else None,
                year_return_percent=(equity / initial_balance - 1) * 100 if complete else None)


def publish(directory, protocol, folds, phase, current=None, error=None):
    directory = Path(directory)
    document = dict(version=1, protocol=protocol, folds=folds, phase=phase, current_fold=current,
                    updated_at=stamp(), error=error,
                    summary=summarize(folds, protocol.get('initial_balance', 1000.)))
    write(directory / 'monthly_evaluation.json', document)
    columns = ['fold', 'month', 'status', 'total_profit_percent', 'maximum_drawdown', 'closed_trades', 'params_sha256']
    handle=io.StringIO(newline='')
    writer=csv.DictWriter(handle,fieldnames=columns)
    writer.writeheader()
    for fold in folds:
        writer.writerow({k:fold.get(k,(fold.get('result') or {}).get(k)) for k in columns})
    csv_path=directory/'monthly_evaluation.csv'
    csv_temporary=csv_path.with_suffix('.csv.tmp')
    csv_temporary.write_text(handle.getvalue(),encoding='utf-8-sig',newline='')
    replace_with_retry(csv_temporary,csv_path)
    assets = Path(__file__).parent / 'engine_ui/assets'
    # Inline the same renderer as the Desk so exported reports work offline.
    payload = json.dumps(clean(document), ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    css = (assets / 'monthly.css').read_text(encoding='utf-8')
    js = (assets / 'monthly.js').read_text(encoding='utf-8')
    html = ('<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>عملکرد ماه بعد · Magnal</title><style>' + css + '</style>'
            '<main id="monthly-root" class="monthly-standalone"></main><script>' + js + '\n'
            'MonthlyEvaluation.mount(document.getElementById("monthly-root"),' + payload + ');</script></html>')
    target = directory / 'monthly_evaluation.html'
    temporary = target.with_suffix('.html.tmp')
    temporary.write_text(html, encoding='utf-8')
    replace_with_retry(temporary,target)
    return document


def _walk_forward_selection(args):
    if getattr(args, 'robust_monthly', False):
        if args.monthly_train_months < 12:
            raise ValueError('--robust-monthly requires at least 12 training months')
        # A continuous training account preserves the order of losses. Explicit
        # neighbor replays have their own budget, outside the Smart trial count.
        return dict(policy=ROLLING_POLICY, search_tests=args.tests, finalist_limit=0,
                    replay_months=0, neighbor_limit=args.neighbor_tests * args.neighbor_top,
                    comparison_replay_limit=3)
    adapter = optimizer()._adapter_from_args(args)
    policy = adapter.optimizer_capability('walk_forward_selection_policy', POLICY)
    return selection_budget(args.tests, args.monthly_train_months, policy=policy)


def search_fold(args, fold, directory, base, grid, warmup):
    """Search training candles only. Optional seed parameters carry no scores."""
    op = optimizer()
    child = copy.copy(args)
    child.mode = 'smart'
    child.monthly_evaluation = False
    child.output_dir = Path(directory) / 'search'
    child.output_dir.mkdir(parents=True, exist_ok=True)
    child.start, child.end = fold['train']
    child.validation_start, child.validation_end = fold['validation']
    has_validation = child.validation_start != child.validation_end
    if not has_validation:
        child.validation_start = child.validation_end = None
    child.date_policy = 'fixed'
    child._scope_base_tune = dict(base)
    child.base_source = 'file'  # Disables implicit best-file bootstrap in Auto.
    child.seed = args.seed + fold['fold'] - 1
    child.runtime_events = child.output_dir / 'runtime_events.jsonl'
    child.resume = ((child.output_dir / ('auto_state.json' if args.auto else 'optimization_results.csv')).exists())
    selection = None
    if args.mode == 'walk-forward':
        selection = _walk_forward_selection(args)
        child.tests = selection['search_tests']
        child.top_n = max(child.top_n, 2 * selection['finalist_limit'])
        if selection['policy'] != ROLLING_POLICY:
            child.neighbor_tests = 0  # Replay reservations account for the entire extra budget.
        if selection['policy'] in (STABILITY_POLICY, ROLLING_POLICY):
            child._monthly_search_months = [
                month['month'] for month in calendar_plan(*fold['train'], train_months=1, validation_months=0)]
    if args.auto:
        child.auto_cycles = args.monthly_auto_cycles
        child.staged = False
        child.seed_campaign = None
        child.auto_end = fold['validation'][1]
        # Native chronological Auto reserves an older stress slice BEFORE
        # Discovery. Both lie inside the displayed historical search window.
        lower, upper = (date(v) for v in fold['train'])
        stress_end = (lower + (upper - lower) / 2).replace(hour=0, minute=0, second=0, microsecond=0).isoformat(sep=' ')
        child.auto_discovery_start = stress_end
        child.auto_validation_start = fold['validation'][0]
        child.auto_stress_start = fold['train'][0]
        child.auto_stress_end = stress_end
        child._date_protocol = dict(policy='fixed', selection_scope='recent_chronological',
            development_start=stress_end, development_end=fold['validation'][1],
            discovery_start=stress_end, discovery_end=fold['train'][1],
            validation_start=fold['validation'][0], validation_end=fold['validation'][1],
            walk_forward_start=fold['validation'][0], walk_forward_end=fold['validation'][1])
        child._scope_base_tune = dict(base)
        best = op.run_auto_optimization(child, grid)
        if (op._load_json(child.output_dir / 'auto_state.json', {}) or {}).get('status') == 'interrupted':
            raise KeyboardInterrupt('Monthly Auto search interrupted before selection')
        if not best or op._auto_candidate_decision(best)['decision'] == 'REJECT':
            return None
        return dict(params=op._freeze_strategy_tune(op._adapter_from_args(args), best.get('effective_params') or best['params']),
                    training_result=best.get('stage_metrics', {}).get('discovery'),
                    validation_result=best.get('stage_metrics', {}).get('validation'))
    child._date_protocol = dict(policy='fixed', search_start=child.start, search_end=child.end)
    best = op.run_optimization(child, grid)
    # A missing winner is not proof of a completed, valid no-trade selection.
    # Check completion before either the direct or inner-validation path.
    summary=op._load_json(child.output_dir/'optimization_summary.json',{}) or {}
    if not isinstance(summary,dict):
        raise ValueError('Invalid monthly search completion record')
    if (summary.get('interrupted') or summary.get('search_finished') is False
            or summary.get('completed_tests', 0) != min(child.tests, op.grid_size(grid))):
        raise KeyboardInterrupt('Monthly search did not finish its frozen candidate budget')
    if summary.get('failed_tests',0):
        raise RuntimeError('Monthly search contains worker failures; it cannot be reported as a valid cash month')
    if selection and selection['finalist_limit']:
        return select_monthly_finalist(args, fold, directory, base, warmup, selection, summary)
    if not has_validation:
        if not best or best.get('error'):
            return None
        if getattr(child, '_monthly_search_months', None):
            score = best.get('objective_score')
        else:
            score = op._objective_score(best.get('result'), min_trades=args.min_trades, max_drawdown=args.max_drawdown)
        if not finite(score):
            return None
        winner = dict(params=op._freeze_strategy_tune(op._adapter_from_args(args), best['params']),
                      training_result=best['result'], validation_result=None)
        if selection:
            winner['selection_evidence'] = dict(status='budget_too_small',
                search_tests=summary.get('completed_tests'), replay_tests=0)
            if selection['policy'] == STABILITY_POLICY:
                winner['selection_evidence'].update(policy=STABILITY_POLICY, score=score)
            elif selection['policy'] == ROLLING_POLICY:
                from optimizer_monthly_selection import paired_training_winners
                with (child.output_dir / 'optimization_results.csv').open(encoding='utf-8-sig', newline='') as source:
                    winner['controls'] = paired_training_winners(csv.DictReader(source), child._monthly_search_months,
                        min_trades=args.min_trades, max_drawdown=args.max_drawdown,
                        recent_instead_of_rolling=getattr(args, 'pressure_continuous', False))
                audit = summary.get('rolling_neighbor_selection') or {}
                winner['selection_evidence'].update(policy=ROLLING_POLICY, status='continuous_training',
                    score=audit.get('adjusted_score', score), neighbor_selection=audit,
                    candidate_index=best['index'])
        return winner
    # The legacy search can fall back to its training winner when validation
    # fails. Such a fallback must NEVER become a monthly selected candidate.
    validations = op._load_json(child.output_dir / 'validation_results.json', []) or []
    qualified = [r for r in validations if not r.get('error') and finite(r.get('robust_score'))]
    winner = next((r for r in qualified if best and r['index'] == best['index']), None)
    if winner is None:
        return None
    return dict(params=op._freeze_strategy_tune(op._adapter_from_args(args), winner['params']),
                training_result=winner.get('training_result'), validation_result=winner.get('result'))


def select_monthly_finalist(args, fold, directory, base, warmup, selection, summary):
    op = optimizer()
    directory = Path(directory)
    adapter = op._adapter_from_args(args)
    months = calendar_plan(*fold['train'], train_months=1, validation_months=0)
    if len(months) != selection['replay_months'] or months[-1]['test'][1] != fold['test'][0]:
        raise ValueError('Finalist replay must cover only the completed training months')

    finalists = [dict(index=None, params=dict(base), training_result=None)]
    base_signature = digest(base)
    seen = {base_signature}
    ranked = read(directory / 'search/top_results.json')
    for record in ranked:
        if record.get('error') or not finite(record.get('objective_score')):
            continue
        params = op._freeze_strategy_tune(adapter, record['params'])
        signature = digest(params)
        if signature in seen:
            if signature == base_signature:
                finalists[0].update(index=record['index'], training_result=record['result'])
            continue
        finalists.append(dict(index=record['index'], params=params, training_result=record['result']))
        seen.add(signature)
        if len(finalists) == selection['finalist_limit']:
            break

    for finalist in finalists:
        observations = []
        for past_month in months:
            result = evaluate_month(args, past_month, finalist['params'], warmup)
            observations.append(dict(month=past_month['month'], total_profit_percent=result['total_profit_percent'],
                                     maximum_drawdown=result['maximum_drawdown'], closed_trades=result['closed_trades'],
                                     liquidations=result.get('liquidations') or 0))
        finalist['months'] = observations
        finalist['evidence'] = monthly_evidence(observations, min_trades=args.min_trades,
                                               max_drawdown=args.max_drawdown, policy=selection['policy'])

    eligible = [item for item in finalists if item['evidence']['qualified']]
    winner = max(eligible, key=lambda item: (item['evidence']['score'],
                 item['evidence']['total_profit_percent']), default=finalists[0])
    evidence = dict(winner['evidence'], status='qualified' if eligible else 'frozen_base_fallback',
                    candidate_index=winner['index'], search_tests=summary['completed_tests'],
                    replay_tests=len(finalists) * len(months), finalist_count=len(finalists))
    write(directory / 'monthly_selection.json', dict(policy=selection, train=fold['train'],
        base_sha256=digest(base), selected_params_sha256=digest(winner['params']),
        evidence=evidence, finalists=finalists))
    return dict(params=winner['params'], training_result=winner['training_result'],
                validation_result=None, selection_evidence=evidence)


def evaluate_month(args, fold, params, warmup):
    op = optimizer()
    from evaluation_termination import set_policy, reset_policy
    token = set_policy()  # Report the whole month, including losses beyond search gates.
    try:
        _, _, result, _, error = op._evaluate_candidate(1, params, {}, *fold['test'],
            strategy_spec=op._adapter_from_args(args).identifier, research=True,
            indicator_warmup_candles=warmup)
    finally:
        reset_policy(token)
    if error:
        raise RuntimeError(error)
    result=validate_month_result(clean(result),fold)
    return result


def validate_month_result(result,fold):
    if (not isinstance(result, dict) or any(not finite(result.get(k)) for k in
            ('total_profit_percent', 'maximum_drawdown', 'closed_trades'))
            or result['total_profit_percent'] < -100 or result['closed_trades'] < 0
            or not float(result['closed_trades']).is_integer()):
        raise ValueError('Monthly evaluation returned invalid financial metrics')
    labels=result.get('monthly_return_months')
    if labels is not None and labels!=[fold['month']]:
        raise ValueError('Monthly evaluation returned a different calendar month')
    returns=result.get('monthly_returns')
    if returns is not None and (not isinstance(returns,(list,tuple)) or len(returns)!=1
            or not finite(returns[0]) or returns[0]<-1
            or not math.isclose(returns[0]*100,result['total_profit_percent'],abs_tol=1e-6,rel_tol=1e-9)):
        raise ValueError('Monthly evaluation return does not reconcile to the requested month')
    for key,bound in [('backtest_start',fold['test'][0]),('backtest_end_exclusive',fold['test'][1])]:
        if result.get(key) is not None and date(result[key])!=date(bound):
            raise ValueError('Monthly evaluation returned different date boundaries')
    for key,expected in [('calendar_months',1),('monthly_full_months',1),('monthly_partial_months',0)]:
        if result.get(key) is not None and result[key]!=expected:
            raise ValueError('Monthly evaluation has incomplete calendar coverage')
    return result


def run(args):
    op = optimizer()
    from market_data_audit import fingerprint_code
    from strategy_workspace import _run_lock
    adapter = op._adapter_from_args(args)
    if getattr(args, 'robust_monthly', False) and args.mode != 'walk-forward':
        raise ValueError('--robust-monthly with monthly evaluation requires --mode walk-forward')
    if args.mode not in ('smart', 'walk-forward') or args.research or args.sealed_holdout or args.staged:
        raise ValueError('Monthly evaluation supports existing Smart or non-staged Auto only')
    if args.mode == 'walk-forward' and (args.auto or args.monthly_validation_months != 0 or args.base_source == 'best'):
        raise ValueError('Walk-forward requires Smart, no separate validation window, and a fixed baseline')
    if args.auto and args.monthly_validation_months == 0:
        raise ValueError('Auto requires an inner validation window; use Smart for 12-month search followed directly by one reporting month')
    if getattr(args, 'seed_campaign', None) or getattr(args, 'research_seeds', None):
        raise ValueError('Monthly evaluation cannot import campaign learning or research winners')
    if min(args.workers, args.auto_tests if args.auto else args.tests, args.validation_top, args.monthly_auto_cycles) < 1:
        raise ValueError('Workers, candidate budget, validation count and monthly cycles must be positive')
    if getattr(args, 'pressure_continuous', False):
        from optimizer_pressure_walk import run_continuous
        return run_continuous(args)
    folds = calendar_plan(args.start, args.end, args.monthly_train_months, args.monthly_validation_months)
    if args.mode == 'walk-forward' and len(folds) > 12:
        raise ValueError('هر اجرای Walk-forward حداکثر یک چرخهٔ ۱۲ماهه است. برای چرخهٔ بعد پوشهٔ جدا تعریف کنید.')
    coverage = op._market_data_coverage()
    if date(folds[0]['train'][0]) < date(coverage['first_candle']) or date(args.end) > date(coverage['end_exclusive']):
        raise ValueError('داده برای کل ماه‌های ارزیابی و تاریخچهٔ جست‌وجو/اعتبارسنجی کافی نیست.')
    base, source = op._load_base_tune(args)
    saved_protocol = Path(args.output_dir) / 'monthly_protocol.json'
    if args.resume and saved_protocol.exists():
        source = read(saved_protocol)['base_source']
    base = op._freeze_strategy_tune(adapter, base)
    profiles = op._profiles_from_args(args)
    profile = args.profile or ('focused' if 'focused' in profiles else next(iter(profiles)))
    grid, base = adapter.materialize_search_space(profiles[profile], base)
    warmup = adapter.maximum_optimizer_warmup(grid, base)
    directory = Path(args.output_dir)
    root = Path(__file__).parent
    code_hash = fingerprint_code(root, root=root, exclude_dirs=('outputs', '.git', '.venv', 'venv', '__pycache__'))
    protocol = dict(version=1, algorithm='auto' if args.auto else 'smart', strategy=adapter.identifier,
        evaluation_start=folds[0]['test'][0], evaluation_end=folds[-1]['test'][1],
        train_months=args.monthly_train_months, validation_months=args.monthly_validation_months,
        test_months=1, step_months=1, budget_per_month=args.auto_tests if args.auto else args.tests,
        auto_cycles_per_month=args.monthly_auto_cycles if args.auto else None,
        initial_balance=base.get('balance', 1000.), profile=profile, warmup=warmup,
        data_sha256=op.fingerprint_data(op._strategy_data_file(args)), code_sha256=code_hash,
        base_sha256=digest(base), grid_sha256=digest(grid), seed=args.seed,
        base_source=source, historical_base_warning=source != f'defaults exposed by {adapter.module_name}',
        feedback='evaluation_outcomes_never_used', history_reuse='past_candles_on_frozen_schedule',
        account_model='independent_months_normalized_year_path',
        settings={key: clean(value) for key, value in vars(args).items()
                  if not key.startswith('_') and isinstance(value, (str, int, float, bool, type(None)))
                  and key not in ('output_dir', 'runtime_events', 'resume', 'dry_run')})
    if args.mode == 'walk-forward':
        protocol.update(workflow='walk-forward', data_isolation='per_stage_csv_with_past_warmup',
                        selection=_walk_forward_selection(args),
                        cycle_base_policy='fixed_starting_config_without_previous_cycle_transfer')
    protocol['sha256'] = digest(protocol)
    if args.dry_run:
        print(json.dumps(dict(protocol=protocol, folds=folds), ensure_ascii=False, indent=2))
        return
    directory.mkdir(parents=True, exist_ok=True)
    with _run_lock(directory):
        saved = directory / 'monthly_protocol.json'
        if saved.exists():
            if not args.resume or read(saved) != protocol:
                raise ValueError('Monthly protocol is frozen; resume identical inputs or use a new output directory')
            if (digest(read(directory/'monthly_base_params.json'))!=protocol['base_sha256'] or
                    digest(read(directory/'monthly_grid.json'))!=protocol['grid_sha256']):
                raise ValueError('Frozen monthly input snapshot changed')
        else:
            if args.resume:
                raise FileNotFoundError('Monthly protocol not found for resume')
            if any((directory / name).exists() for name in
                   ('optimization_results.csv', 'auto_state.json', 'staged_state.json', 'best_params.json', 'walk_forward_research',
                    'strategy_workspace.json','result.json','report_index.html','monthly_evaluation.json',
                    'monthly_base_params.json','monthly_grid.json','months')):
                raise FileExistsError('Choose a new monthly output directory; existing studies are preserved')
            write(saved, protocol, exclusive=True)
            write(directory / 'monthly_base_params.json', base, exclusive=True)
            write(directory / 'monthly_grid.json', grid, exclusive=True)
            write(directory / 'strategy_workspace.json', dict(strategy=adapter.identifier, workflow='monthly_evaluation'), exclusive=True)
        op._run_research_preflight(args, directory, protocol)
        publish(directory, protocol, folds, 'running')
        for fold in folds:
            folder = directory / 'months' / fold['month']
            folder.mkdir(parents=True, exist_ok=True)
            completed = folder / 'completed.json'
            try:
                if completed.exists():
                    restored = read(completed)
                    if restored.get('protocol_sha256') != protocol['sha256']:
                        raise ValueError('Monthly checkpoint belongs to a different protocol')
                    if any(restored['fold'].get(k) != fold[k] for k in ('fold','month','train','validation','test')):
                        raise ValueError('Monthly checkpoint calendar changed')
                    status=restored['fold'].get('status')
                    if status not in ('completed','no_candidate'):
                        raise ValueError('Monthly completed checkpoint has an unfinished status')
                    validate_month_result(restored['fold'].get('result'),fold)
                    if args.mode == 'walk-forward':
                        stages = ('training', 'evaluation') if status == 'completed' else ('training',)
                        for stage in stages:
                            if not (folder / 'inputs' / (stage + '.json')).exists():
                                raise ValueError('Completed walk-forward input evidence is missing')
                            isolated_csv(args, fold, folder, warmup, stage, protocol['data_sha256'])
                    fold.update(restored['fold'])
                    if status=='no_candidate':
                        if (any(fold['result'][key]!=0 for key in ('total_profit_percent','maximum_drawdown','closed_trades'))
                                or fold.get('params_sha256') or (folder/'evaluation_attempt.json').exists()
                                or (folder/'selection_seal.json').exists()):
                            raise ValueError('Invalid no-candidate cash checkpoint')
                    else:
                        seal = read(folder / 'selection_seal.json')
                        attempt=read(folder/'evaluation_attempt.json')
                        if 'controls_sha256' in seal:
                            controls = read(folder / 'control_params.json')
                            comparison = fold.get('score_comparison', {})
                            if (digest(controls) != seal['controls_sha256']
                                    or attempt.get('controls_sha256') != seal['controls_sha256']
                                    or set(comparison) != set(controls)
                                    or any(digest(row['params']) != comparison[label].get('params_sha256')
                                           for label, row in controls.items())):
                                raise ValueError('Frozen scoring controls changed')
                        if (seal['protocol_sha256'] != protocol['sha256'] or
                                attempt.get('protocol_sha256')!=protocol['sha256'] or
                                seal.get('params_sha256')!=fold.get('params_sha256') or
                                attempt.get('params_sha256')!=fold.get('params_sha256') or
                                digest(read(folder / 'selected_params.json')) != fold['params_sha256']):
                            raise ValueError('Frozen monthly parameters changed')
                        if not date(seal['sealed_at'])<=date(attempt['started_at'])<=date(fold['completed_at']):
                            raise ValueError('Monthly selection was not sealed before its evaluation attempt')
                        if digest(read(folder / 'evaluation_result.json')) != digest(fold['result']):
                            raise ValueError('Recorded monthly result changed')
                    publish(directory, protocol, folds, 'running', fold['fold'])
                    continue
                seal_path = folder / 'selection_seal.json'
                if not seal_path.exists():
                    fold['status'] = 'searching'
                    publish(directory, protocol, folds, 'running', fold['fold'])
                    with isolated_stage(args, fold, folder, warmup, 'training', protocol['data_sha256']) as child:
                        winner = search_fold(child, fold, folder, base, grid, warmup)
                    if winner is None:
                        fold.update(status='no_candidate', result=dict(total_profit_percent=0., maximum_drawdown=0., closed_trades=0))
                        write(completed, dict(protocol_sha256=protocol['sha256'], fold=fold), exclusive=True)
                        publish(directory, protocol, folds, 'running', fold['fold'])
                        continue
                    params = winner['params']
                    write(folder / 'selected_params.json', params, exclusive=True)
                    seal = dict(protocol_sha256=protocol['sha256'], params_sha256=digest(params),
                                sealed_at=stamp(), training_result=winner['training_result'],
                                validation_result=winner['validation_result'])
                    if 'selection_evidence' in winner:
                        seal['selection_evidence'] = winner['selection_evidence']
                    if 'controls' in winner:
                        seal['controls_sha256'] = digest(winner['controls'])
                        write(folder / 'control_params.json', winner['controls'], exclusive=True)
                    write(seal_path, seal, exclusive=True)
                seal, params = read(seal_path), read(folder / 'selected_params.json')
                if seal['protocol_sha256'] != protocol['sha256'] or digest(params) != seal['params_sha256']:
                    raise ValueError('Monthly selection seal mismatch')
                fold.update(status='testing', params_sha256=seal['params_sha256'], sealed_at=seal['sealed_at'],
                            training_result=seal['training_result'], validation_result=seal['validation_result'])
                if 'selection_evidence' in seal:
                    fold['selection_evidence'] = seal['selection_evidence']
                publish(directory, protocol, folds, 'running', fold['fold'])
                # A crash after this exclusive marker cannot silently peek twice.
                with isolated_stage(args, fold, folder, warmup, 'evaluation', protocol['data_sha256']) as child:
                    write(folder / 'evaluation_attempt.json', dict(started_at=stamp(), **seal), exclusive=True)
                    result = evaluate_month(child, fold, params, warmup)
                    if 'controls_sha256' in seal:
                        controls = read(folder / 'control_params.json')
                        if digest(controls) != seal['controls_sha256']:
                            raise ValueError('Frozen scoring controls changed')
                        observed = {seal['params_sha256']: result}
                        fold['score_comparison'] = {}
                        for label, control in controls.items():
                            signature = digest(control['params'])
                            if signature not in observed:
                                observed[signature] = evaluate_month(child, fold, control['params'], warmup)
                            values = observed[signature]
                            fold['score_comparison'][label] = dict(index=control['index'], params_sha256=signature,
                                total_profit_percent=values['total_profit_percent'],
                                maximum_drawdown=values['maximum_drawdown'], closed_trades=values['closed_trades'])
                        fold['control_replays'] = len(observed) - 1
                if digest(read(folder / 'selected_params.json')) != seal['params_sha256']:
                    raise ValueError('Parameters changed during monthly evaluation')
                write(folder / 'evaluation_result.json', result, exclusive=True)
                fold.update(status='completed', result=result, completed_at=stamp())
                write(completed, dict(protocol_sha256=protocol['sha256'], fold=fold), exclusive=True)
                publish(directory, protocol, folds, 'running', fold['fold'])
            except BaseException as exc:
                fold.update(status='error', error=str(exc))
                publish(directory, protocol, folds, 'interrupted' if isinstance(exc, KeyboardInterrupt) else 'failed', fold['fold'], str(exc))
                raise
        document = publish(directory, protocol, folds, 'completed', len(folds))
        if getattr(args, 'excel_top', 5000):
            from reporting_job import ReportJob
            print(f'Excel report: {ReportJob(directory).publish_monthly_evaluation(document)}', flush=True)
        print(f'Monthly evaluation complete: {directory / "monthly_evaluation.html"}', flush=True)
