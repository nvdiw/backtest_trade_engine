"""Validated CLI plans and one managed engine subprocess at a time."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import uuid

from .catalog import read_json, utc, write_json

ACTIVE = {'starting', 'running', 'stopping'}
LOGGER = logging.getLogger(__name__)
STATUS_SAVE_WARNING = 'ذخیرهٔ وضعیت اجرا ممکن نشد. وضعیت فعلی تا وقتی Trade Desk باز است در دسترس است.'
RUN_ID_PATTERN = re.compile(r'[0-9]{8}_[0-9]{6}_[a-f0-9]{8}')
WINDOWS_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])', re.IGNORECASE)


def now():
    return datetime.now(timezone.utc).isoformat()


def integer(value, label, low, high):
    if isinstance(value, bool) or str(value).strip() != str(int(value)):
        raise ValueError(f'{label} باید عدد صحیح باشد.')
    result = int(value)
    if not low <= result <= high:
        raise ValueError(f'{label} باید بین {low} و {high} باشد.')
    return result


def planned_test_counts(mode, tests, combinations, folds, train_months, adapter):
    rounds = len(folds) or 1
    replay_limit = 0
    if mode == 'walk-forward':
        from optimizer_monthly_selection import POLICY, selection_budget
        policy = adapter.optimizer_capability('walk_forward_selection_policy', POLICY)
        allocation = selection_budget(tests, train_months, policy=policy)
        per_round = min(allocation['search_tests'], combinations)
        replay_limit = allocation['finalist_limit'] * allocation['replay_months']
    elif mode == 'smart':
        per_round = min(tests, combinations)
    elif mode == 'grid':
        per_round = combinations
    else:
        per_round = tests if mode == 'auto' else 1
    return dict(search_per_round=str(per_round), search_total=str(per_round * rounds),
                monthly_rounds=len(folds), replay_per_round=replay_limit, evaluation_limit=len(folds))


class JobManager:
    def __init__(self, catalog, *, recover=False):
        self.catalog = catalog
        self.root = catalog.root
        self.lock = threading.RLock()
        self.process = None
        self.active_id = None
        self.cancel_before_start = False
        self.worker = None
        self.downloader_process = None
        self._data_hashes = {}
        self._unsaved_records = {}
        # Service-owned runs never overwrite historical study folders.
        for file in self._record_paths() if recover else ():
            record = read_json(file, {})
            if record.get('status') in ACTIVE:
                record.update(status='interrupted', finished=now(), error='رابط پیش از پایان این اجرا بسته شده است؛ لاگ را بررسی کنید.')
                write_json(file, record)

    def _record_paths(self):
        output = self.root / 'outputs'
        for pattern in ('*/ui/*/desk_run.json', '*/ui/*/*/desk_run.json'):
            for path in output.glob(pattern):
                if path.resolve().is_relative_to(output):
                    yield path

    def _output_directory(self, strategy, label, campaign, run_id):
        parent = self.root / 'outputs' / strategy / 'ui'
        if campaign:
            parent /= campaign
        stem = re.sub(r'[^\w-]+', '-', label, flags=re.UNICODE).strip('-_')[:36].rstrip('-_')
        directory = parent / (f'{stem}_{run_id}' if stem else run_id)
        if (not directory.is_relative_to(self.root / 'outputs') or directory.resolve() != directory
                or (parent.exists() and not parent.is_dir())
                or (campaign and (parent / 'desk_run.json').exists())):
            raise ValueError('زیرپوشهٔ خروجی باید یک پوشهٔ عادی زیر مسیر Trade Desk باشد.')
        return directory

    def plan(self, request, *, run_id=None):
        from strategy_adapter import resolve_strategy
        from market_data import MarketDataSource
        from parameter_profiles import read_profile
        if not isinstance(request, dict):
            raise ValueError('تنظیمات اجرا باید یک شیء JSON باشد.')
        for flag in ('excel', 'chart', 'trace', 'monthly_evaluation'):
            if flag in request and not isinstance(request[flag], bool):
                raise ValueError(f'{flag} باید true یا false باشد.')
        label = str(request.get('label') or '').strip()
        if len(label) > 80:
            raise ValueError('نام اجرا باید حداکثر ۸۰ نویسه باشد.')
        campaign = request.get('output_campaign', '')
        if not isinstance(campaign, str):
            raise ValueError('نام زیرپوشهٔ خروجی معتبر نیست.')
        campaign = campaign.strip()
        if len(campaign) > 40 or WINDOWS_DEVICE.fullmatch(campaign) or any(
                not (char.isalnum() or char in ' -_') for char in campaign):
            raise ValueError('نام زیرپوشه حداکثر ۴۰ نویسه و شامل حرف، عدد، فاصله، خط تیره یا زیرخط باشد.')
        strategy = request.get('strategy')
        if strategy not in [s['id'] for s in self.catalog.strategies if not s.get('error')]:
            raise ValueError('استراتژی معتبر انتخاب کنید.')
        if run_id is None:
            run_id = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex[:8]
        elif not isinstance(run_id, str) or not RUN_ID_PATTERN.fullmatch(run_id):
            raise ValueError('شناسهٔ پیش‌نمایش اجرا معتبر نیست. تنظیمات را دوباره بررسی کنید.')
        directory = self._output_directory(strategy, label, campaign, run_id)
        mode = request.get('mode', 'backtest')
        if mode not in ('backtest', 'smart', 'grid', 'auto', 'walk-forward'):
            raise ValueError('نوع اجرا معتبر نیست.')
        monthly_enabled = mode == 'walk-forward' or request.get('monthly_evaluation', False)
        if monthly_enabled and mode not in ('smart', 'auto', 'walk-forward'):
            raise ValueError('ارزیابی ماه بعد برای Smart و Auto در دسترس است.')
        if mode == 'auto' and not monthly_enabled:
            raise ValueError('برای Auto در این صفحه، ارزیابی ماه بعد را روشن کنید.')
        dataset = self.catalog.coverage(request.get('dataset'))
        start, end = utc(request.get('start', '')), utc(request.get('end', ''))
        first, last = utc(dataset['first_candle']), utc(dataset['end_exclusive'])
        if start >= end:
            raise ValueError('پایان بازه باید بعد از شروع آن باشد.')
        if start < first or end > last:
            raise ValueError('بازهٔ انتخابی بیرون از پوشش فایل است؛ بازه را اصلاح کنید.')
        times = MarketDataSource(dataset['path']).open_times()
        selected = int(((times >= start.replace(tzinfo=None)) & (times < end.replace(tzinfo=None))).sum())
        if selected < 2:
            raise ValueError('بازهٔ انتخابی باید دست‌کم دو کندل داشته باشد.')
        adapter = resolve_strategy(strategy)
        tune, params_path, params_hash = {}, None, None
        identity = request.get('params', '')
        custom = str(request.get('params_path') or '').strip()
        if identity:
            item = next((p for p in self.catalog.params if p['id'] == identity and p['strategy'] == strategy), None)
            if not item:
                raise ValueError('فایل پارامتر با استراتژی انتخابی همخوانی ندارد.')
            params_path = Path(item['path'])
        elif custom:
            params_path = Path(custom).expanduser().resolve()
        if params_path:
            if params_path.suffix.lower() != '.json' or not params_path.is_file():
                raise ValueError('مسیر فایل پارامتر JSON معتبر نیست.')
            tune = adapter.load_tune(params_path)
            params_hash = hashlib.sha256(params_path.read_bytes()).hexdigest()
        overrides = request.get('overrides') or {}
        if not isinstance(overrides, dict):
            raise ValueError('تغییر پارامترها باید به شکل یک شیء JSON باشد.')
        defaults = adapter.default_values()
        accepted = set(defaults).union(getattr(adapter.module, 'LEGACY_PARAMETER_KEYS', ()))
        unknown = set(overrides) - accepted
        if unknown:
            raise ValueError('پارامتر ناشناخته: ' + ', '.join(sorted(unknown)))
        # Even permissive legacy config builders must not silently ignore a typo.
        unknown_tune = set(tune) - accepted
        if unknown_tune:
            raise ValueError('فایل پارامتر شامل کلید ناشناخته است: ' + ', '.join(sorted(unknown_tune)))
        tune = {**tune, **overrides}
        adapter.build_config(tune)
        effective = adapter.default_values(tune)
        performance = request.get('performance', 'normal')
        if performance not in ('normal', 'power_saving', 'boost'):
            raise ValueError('حالت مصرف منابع معتبر نیست.')
        workers = integer(request.get('workers', min(4, os.cpu_count() or 1)), 'تعداد پردازش', 1, os.cpu_count() or 1)
        tests = integer(request.get('tests', 100), 'تعداد تست', 1, 10000000)
        seed = integer(request.get('seed', 42), 'بذر تصادفی', 0, 2147483647)
        monthly_train = integer(request.get('monthly_train_months', 12), 'ماه جست‌وجو', 1, 120)
        monthly_validation = integer(request.get('monthly_validation_months', 0 if mode == 'walk-forward' else 3), 'ماه اعتبارسنجی', 0, 120)
        if mode == 'walk-forward' and monthly_validation != 0:
            raise ValueError('در Walk-forward انتخاب از دورهٔ گذشته انجام می‌شود؛ اعتبارسنجی جداگانه باید ۰ باشد.')
        if monthly_enabled and mode == 'auto' and monthly_validation == 0:
            raise ValueError('برای انتخاب مستقیم از ۱۲ ماه گذشته بدون اعتبارسنجی جداگانه، Smart را انتخاب کنید.')
        monthly_folds = []
        if monthly_enabled:
            from optimizer_monthly import calendar_plan
            monthly_folds = calendar_plan(start.isoformat(), end.isoformat(), monthly_train, monthly_validation)
            if mode == 'walk-forward' and len(monthly_folds) > 12:
                raise ValueError('برای هر چرخهٔ Walk-forward حداکثر ۱۲ ماه ارزیابی انتخاب کنید.')
            if utc(monthly_folds[0]['train'][0]) < first:
                raise ValueError('دادهٔ قبل از شروع ارزیابی برای جست‌وجو و اعتبارسنجی کافی نیست؛ شروع را جلوتر ببرید.')
        profile = request.get('profile') or ('focused' if 'focused' in (adapter.profile_sources() or {}) else next(iter(adapter.profile_sources() or {}), ''))
        grid_size = None
        raw_grid_size = None
        if mode != 'backtest':
            from optimizer_candidates import grid_size as count_combinations
            grid = adapter.validate_profile(read_profile(adapter.profile_sources(), profile, dataset['timeframe']), profile_name=profile)
            raw_grid_size = str(count_combinations(grid))
            expanded, _ = adapter.materialize_search_space(grid, tune)
            grid_size = str(count_combinations(expanded))
        common = ['--data-file', dataset['path'], '--timeframe', dataset['timeframe'],
                  '--start', start.isoformat(), '--end', end.isoformat(), '--performance', performance]
        symbol = str(request.get('symbol') or dataset['symbol']).strip()
        if symbol:
            if len(symbol) > 40 or not all(c.isalnum() or c in '-_/' for c in symbol):
                raise ValueError('نام نماد معتبر نیست.')
            common += ['--symbol', symbol]
        if mode == 'backtest':
            command = [sys.executable, '-u', '-m', 'strategies._shared.cli', adapter.identifier,
                       *common, '--no-show-chart', '--color', 'never']
            if request.get('trace', False):
                command += ['--trace']
            if not request.get('excel', True):
                command += ['--no-excel']
            if not request.get('chart', True):
                command += ['--no-chart']
        else:
            command = [sys.executable, '-u', str(self.root / 'optimize.py'), '--strategy', strategy,
                       '--mode', mode, '--profile', profile, '--date-policy', 'fixed', *common,
                       '--workers', str(workers), '--tests', str(tests), '--seed', str(seed)]
            if not request.get('excel', True):
                command += ['--excel-top', '0']
            if mode == 'auto':
                command[command.index('--mode') + 1] = 'smart'
                command += ['--auto', '--auto-tests', str(tests),
                            '--auto-validation-top', str(min(500, tests)),
                            '--auto-stress-top', str(min(250, tests)),
                            '--auto-walk-forward-top', str(min(150, tests)),
                            '--auto-final-top', str(min(100, tests))]
            if monthly_enabled:
                command += ['--monthly-evaluation', '--monthly-train-months', str(monthly_train),
                            '--monthly-validation-months', str(monthly_validation)]
        normalized = dict(strategy=strategy, mode=mode, dataset=dataset['id'], start=start.isoformat(), end=end.isoformat(),
                          params=identity, params_path=custom, overrides=overrides, profile=profile,
                          workers=workers, tests=tests, seed=seed, performance=performance,
                          excel=request.get('excel', True), chart=request.get('chart', True), symbol=symbol,
                          label=label, output_campaign=campaign, trace=request.get('trace', False))
        normalized.update(monthly_evaluation=monthly_enabled, monthly_train_months=monthly_train,
                          monthly_validation_months=monthly_validation)
        warnings = []
        if dataset.get('market_status') != 'verified':
            warnings.append('بازار این فایل تأیید نشده است؛ نام نماد و فایل، Spot یا Futures بودن داده را ثابت نمی‌کند.')
        if dataset.get('market') == 'spot':
            warnings.append('این اجرا از کندل Spot استفاده می‌کند؛ اهرم، شورت و Funding تنظیم‌شده، شبیه‌سازی هستند و نتیجهٔ معامله روی Futures محسوب نمی‌شوند.')
        gap_start = utc(monthly_folds[0]['train'][0]) if monthly_folds else start
        affected = sum(utc(gap['start']) < end and utc(gap['end_exclusive']) > gap_start
                       for gap in dataset['timeline']['gaps'])
        if affected:
            window = 'بازهٔ اجرا و تاریخچهٔ آموزش' if monthly_folds else 'بازهٔ تست'
            warnings.append(f'{window} با {affected:,} شکاف داده هم‌پوشانی دارد. تاریخ دقیق شکاف‌ها در خط زمانی فایل مشخص است.')
        if adapter.timeframe not in (None, 'auto', dataset['timeframe']):
            warnings.append(f"تایم‌فریم پیش‌فرض استراتژی {adapter.timeframe} است؛ این اجرا با {dataset['timeframe']} انجام می‌شود.")
        if mode == 'grid':
            warnings.append('سقف Grid از تعداد ترکیب‌های پروفایل به دست می‌آید. موتور هنگام اجرا ترکیب‌های نامعتبر یا تکراری را کنار می‌گذارد.')
        if monthly_enabled:
            warnings.append('بازهٔ انتخابی، ماه‌های ارزیابی است؛ تاریخچهٔ جست‌وجو و اعتبارسنجی پیش از هر ماه قرار دارد. هر ماه حساب مستقلی دارد.')
            if params_path or overrides:
                warnings.append('پارامتر ورودی یا تغییرات دستی ممکن است از مطالعات قبلی این تاریخ‌ها آمده باشند؛ جداسازی این اجرا، سابقهٔ طراحی را مستقل نمی‌کند.')
        if effective.get('indicator_precision') == 'legacy_rounded':
            warnings.append('محاسبات گرد‌شدهٔ قدیمی فقط برای بررسی آرشیو است؛ برای قیمت‌های کوچک قابل اتکا نیست.')
        data_path = Path(dataset['path'])
        stat = data_path.stat()
        revision = dict(size=stat.st_size, mtime_ns=stat.st_mtime_ns)
        fingerprint_key = (str(data_path), stat.st_size, stat.st_mtime_ns)
        with self.lock:
            data_hash = self._data_hashes.get(fingerprint_key)
        if data_hash is None:
            checksum = hashlib.sha256()
            with data_path.open('rb') as handle:
                for block in iter(lambda: handle.read(1048576), b''):
                    checksum.update(block)
            after = data_path.stat()
            if (after.st_size, after.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
                raise ValueError('فایل داده هنگام بررسی تغییر کرد؛ دوباره بررسی کنید.')
            data_hash = checksum.hexdigest()
            with self.lock:
                self._data_hashes[fingerprint_key] = data_hash
        settings = {key: effective[key] for key in (
            'balance', 'leverage', 'long_leverage', 'short_leverage', 'indicator_precision',
            'enable_long', 'enable_short',
            'trade_amount_percent', 'position_notional',
            'monthly_profit_close_filter', 'monthly_loss_close_filter', 'fee_rate',
            'slippage_rate', 'funding_rate_per_8h') if key in effective}
        counts = planned_test_counts(mode, tests, int(grid_size or 1), monthly_folds, monthly_train, adapter)
        # The subprocess loads this snapshot as a file. Explicit model defaults
        # keep plugin file loaders from selecting an older compatibility mode.
        input_parameters = effective if adapter.tune_loader is not None else tune
        return dict(request=normalized, command=command, tune=tune, input_parameters=input_parameters,
                    params_origin=str(params_path) if params_path else None, params_sha256=params_hash,
                    data_revision=revision, data_sha256=data_hash, data_market=dataset.get('market'),
                    market_identity={k: dataset[k] for k in ('market', 'market_label', 'market_status', 'market_metadata') if k in dataset}, effective_settings=settings,
                    data_path=dataset['path'], candles=selected, timeframe=dataset['timeframe'],
                    grid_size=grid_size, raw_grid_size=raw_grid_size, test_counts=counts, warnings=warnings,
                    monthly_folds=monthly_folds, run_id=run_id, output_directory=str(directory),
                    output_template=(directory.parent.relative_to(self.root) / '<run-id>').as_posix())

    def start(self, request):
        run_id = request.get('run_id') if isinstance(request, dict) else None
        plan = self.plan(request, run_id=run_id)
        with self.lock:
            if self.active_id:
                raise ValueError('یک اجرا در حال انجام است؛ تا پایان آن صبر کنید یا متوقفش کنید.')
            identity = plan['run_id']
            directory = Path(plan['output_directory'])
            if run_id is not None and any(record['id'] == identity for record in self.records()):
                raise ValueError('این پیش‌نمایش یک بار اجرا شده است. تنظیمات را دوباره بررسی کنید.')
            try:
                directory.mkdir(parents=True)
            except FileExistsError as exc:
                raise ValueError('این پوشهٔ اجرا از قبل وجود دارد. تنظیمات را دوباره بررسی کنید تا پوشهٔ تازه ساخته شود.') from exc
            command = [*plan['command'], '--output-dir', str(directory), '--runtime-events', str(directory / 'runtime_events.jsonl')]
            # Freeze the chosen base and overrides; original best exports are read-only.
            write_json(directory / 'input_params.json', plan['input_parameters'])
            command += ['--params-file', str(directory / 'input_params.json')]
            record = dict(id=identity, status='starting', created=now(), finished=None,
                          strategy=plan['request']['strategy'], mode=plan['request']['mode'],
                          request=plan['request'], directory=str(directory), command=command,
                          provenance={k: plan[k] for k in ('params_origin', 'params_sha256', 'data_revision', 'data_path', 'data_sha256', 'data_market', 'market_identity') if k in plan},
                          effective_settings=plan.get('effective_settings', {}),
                          candles=plan['candles'], test_counts=plan['test_counts'], warnings=plan['warnings'], returncode=None)
            self._save(record, required=True)
            self.active_id = identity
            self.cancel_before_start = False
            self.worker = threading.Thread(target=self._run, args=(dict(record),), daemon=True)
            self.worker.start()
            return record

    def _save(self, record, *, required=False):
        identity = record['id']
        path = Path(record['directory']) / 'desk_run.json'
        with self.lock:
            try:
                write_json(path, record)
            except OSError as exc:
                if required:
                    raise
                self._unsaved_records[identity] = dict(record)
                LOGGER.warning('Could not save Trade Desk run status to %s: %s', path, exc)
            else:
                self._unsaved_records.pop(identity, None)

    def _run(self, record):
        directory = Path(record['directory'])
        try:
            temporary = self.root / 'outputs/_tmp'
            temporary.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, 'TEMP': str(temporary), 'TMP': str(temporary),
                   'PYTHONIOENCODING': 'utf-8', 'PYTHONUNBUFFERED': '1', 'MPLBACKEND': 'Agg'}
            # A parent shell's market override must never replace the selected file.
            for key in ('BTE_DATA_FILE', 'BTE_TIMEFRAME', 'BTE_SYMBOL'):
                env.pop(key, None)
            options = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == 'nt' else dict(start_new_session=True)
            with (directory / 'console.log').open('ab') as log:
                with self.lock:
                    if self.cancel_before_start:
                        record.update(status='cancelled', finished=now())
                        self._save(record)
                        return
                    process = subprocess.Popen(record['command'], cwd=self.root, env=env,
                                               stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **options)
                    self.process = process
                    record.update(status='running', pid=process.pid)
                    self._save(record)
                code = process.wait()
            with self.lock:
                current = self._unsaved_records.get(record['id']) or read_json(directory / 'desk_run.json', record)
                status = 'cancelled' if current['status'] == 'stopping' else 'completed' if code == 0 else 'failed'
                self._save(dict(record, returncode=code, finished=now(), status=status))
        except Exception as exc:
            record.update(status='failed', error=str(exc), finished=now())
            self._save(record)
        finally:
            with self.lock:
                self.process = None
                self.active_id = None

    def records(self):
        with self.lock:
            records = {}
            for path in self._record_paths():
                record = read_json(path, {})
                if record.get('id'):
                    records[record['id']] = record
            for identity, record in self._unsaved_records.items():
                records[identity] = dict(record, warnings=[*record.get('warnings', []), STATUS_SAVE_WARNING])
            return sorted(records.values(), key=lambda r: r['created'], reverse=True)

    def record(self, identity):
        record = next((r for r in self.records() if r['id'] == identity), None)
        if not record:
            raise ValueError('اجرا پیدا نشد.')
        return record

    def detail(self, identity):
        record = self.record(identity)
        directory = Path(record['directory'])
        output_root = (self.root / 'outputs').resolve()
        if not directory.resolve().is_relative_to(output_root):
            raise ValueError('مسیر خروجی معتبر نیست.')
        log_path = directory / 'console.log'
        log = ''
        if log_path.is_file():
            with log_path.open('rb') as handle:
                handle.seek(max(0, log_path.stat().st_size - 48000))
                log = handle.read().decode('utf-8', errors='replace')
        files = [dict(name=p.relative_to(directory).as_posix(), path=p.relative_to(output_root).as_posix())
                 for p in sorted(directory.rglob('*')) if p.suffix in ('.html', '.xlsx', '.csv', '.json', '.png', '.log')
                 and not p.name.startswith(('.', '~$')) and p.is_file()]
        metrics = {}
        result = read_json(directory / 'result.json', {})
        # Optimizer selections have different eligibility contracts. Link their
        # native report rather than presenting a training winner as OOS evidence.
        if isinstance(result, dict):
            from reporting_contract import metric_rows
            metrics = {r['metric']: r['value'] for r in metric_rows(result)
                       if r['metric'] in ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'win_rate') and r['status'] == 'AVAILABLE'}
        monthly = []
        monthly_file = directory / 'monthly/monthly_equity.csv'
        if monthly_file.is_file() and record['status'] == 'completed':
            import csv
            with monthly_file.open(encoding='utf-8-sig', newline='') as handle:
                for row in csv.DictReader(handle):
                    value = float(row['net_return_percent'])
                    monthly.append(dict(month=row['month'], return_percent=value if math.isfinite(value) else None))
        evaluation = read_json(directory / 'monthly_evaluation.json')
        completed_search_tests = None
        if record['mode'] in ('grid', 'smart', 'walk-forward'):
            name = 'optimization_summary.json'
            summaries = [directory / name, *directory.glob(f'months/*/search/{name}')]
            counts = [summary['completed_tests'] for path in summaries if isinstance(summary := read_json(path), dict)
                      and isinstance(summary.get('completed_tests'), int)]
            completed_search_tests = sum(counts) if counts else None
        return dict(**record, log=log, files=files, metrics=metrics, monthly=monthly, monthly_evaluation=evaluation,
                    completed_search_tests=completed_search_tests)

    def compare(self, identities):
        from .comparison import compare_runs
        return compare_runs(self, identities)

    def cancel(self, identity):
        with self.lock:
            if self.active_id != identity:
                raise ValueError('این اجرا در حال انجام نیست.')
            record = dict(self._unsaved_records.get(identity) or self.record(identity))
            if record['status'] not in ACTIVE:
                raise ValueError('این اجرا در حال انجام نیست.')
            record['status'] = 'stopping'
            self._save(record)
            process = self.process
            if process is None:
                self.cancel_before_start = True
                return record
        if os.name == 'nt':
            stopped = subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True,
                                     creationflags=subprocess.CREATE_NO_WINDOW, timeout=20, check=False)
            if stopped.returncode and process.poll() is None:
                with self.lock:
                    record['status'] = 'running'
                    self._save(record)
                raise ValueError('سیستم‌عامل اجازهٔ توقف پردازش را نداد؛ اجرا همچنان فعال است.')
        else:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return self.record(identity)

    def close(self):
        if self.active_id and (self.process is None or self.process.poll() is None):
            self.cancel(self.active_id)
        if self.worker:
            self.worker.join(timeout=25)

    def open_downloader(self):
        path = self.catalog.downloader / 'app.py'
        if not path.is_file():
            raise ValueError('برنامهٔ add_data_candles کنار پروژه پیدا نشد.')
        with self.lock:
            if self.downloader_process and self.downloader_process.poll() is None:
                return dict(opened=True, already_running=True)
            log = self.root / 'outputs/ui/downloader.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            options = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == 'nt' else {}
            with log.open('ab') as handle:
                self.downloader_process = subprocess.Popen([sys.executable, str(path)], cwd=path.parent,
                                                          stdout=handle, stderr=subprocess.STDOUT, **options)
            return dict(opened=True)
