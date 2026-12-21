"""Read-only discovery of strategies, parameter exports and local OHLCV files."""
from __future__ import annotations

import csv
from collections import Counter
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {'Open time', 'Close time', 'Open', 'High', 'Low', 'Close', 'Volume'}
SKIP = {'raw', 'archives', '__pycache__', '.git', '.venv', 'node_modules', 'outputs'}


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path = Path(path)
    payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=path.parent, prefix=f'{path.name}.', suffix='.tmp')
    temporary = Path(filename)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(payload)
        for delay in (.025, .05, .1, .2, .4, None):
            try:
                temporary.replace(path)
                return
            except PermissionError as exc:
                # Windows can refuse an atomic replacement while another handle
                # has the destination open without delete sharing.
                if delay is None or getattr(exc, 'winerror', None) not in (5, 32, 33):
                    raise
                time.sleep(delay)
    finally:
        with suppress(OSError):
            temporary.unlink(missing_ok=True)


def utc(value):
    parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def file_id(path):
    return hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()[:20]


def csv_files(directory):
    """Do not follow directory links or index the downloader's raw archives."""
    for parent, dirs, files in os.walk(directory, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith('.'))
        for name in sorted(files):
            if name.lower().endswith('.csv') and not name.endswith('.report_gaps.csv'):
                yield Path(parent) / name


def peek_csv(path, source):
    """Bounded preview only. The engine validates the full selected file later."""
    try:
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            if not REQUIRED.issubset(reader.fieldnames or []):
                return None
            columns = reader.fieldnames
            sample = []
            for _, row in zip(range(128), reader):
                sample.append(utc(row['Open time']))
        if not sample:
            return None
        with path.open('rb') as handle:
            handle.seek(max(0, path.stat().st_size - 65536))
            lines = handle.read().decode('utf-8', errors='replace').strip().splitlines()
        last = next(csv.reader([lines[-1]]))
        end = utc(last[columns.index('Open time')])
        deltas = [(b-a).total_seconds() for a, b in zip(sample, sample[1:]) if b > a]
        seconds = Counter(deltas).most_common(1)[0][0] if deltas else None
        timeframe = None
        if seconds:
            for suffix, unit in (('d', 86400), ('h', 3600), ('m', 60), ('s', 1)):
                if seconds >= unit and seconds % unit == 0:
                    timeframe = f'{int(seconds // unit)}{suffix}'
                    break
        report_path = path.with_suffix('.report.json')
        report = read_json(report_path, {})
        if not isinstance(report, dict):
            report = {}
        checked = [report.get('checked_start'), report.get('checked_end_exclusive')]
        download_bounds = checked if all(isinstance(bound, str) for bound in checked) else None
        match = re.search(r'([A-Za-z0-9]+USDT|BTC|ETH)(?:[-_])', path.name, re.I)
        symbol = str(report.get('symbol') or (match[1].upper() if match else ''))
        if symbol in ('BTC', 'ETH'):
            symbol += 'USDT'
        # Monthly bars cannot be represented by the engine's fixed duration contract.
        supported = report.get('timeframe') not in ('1mo', '1M') and timeframe is not None
        from market_identity import market_identity
        identity = market_identity(path)
        supported = supported and identity['market'] != 'mixed' and identity['market_status'] != 'invalid'
        return dict(id=file_id(path), path=str(path.resolve()), name=path.name, source=source, **identity,
                    symbol=symbol, timeframe=timeframe, start=sample[0].isoformat(),
                    end=(end + timedelta(seconds=seconds or 0)).isoformat(),
                    size=path.stat().st_size, modified=path.stat().st_mtime,
                    supported=supported, quality=report.get('status', 'unchecked'),
                    coverage_percent=report.get('coverage_percent'),
                    missing_candles=report.get('missing_candles'),
                    actual_candles=report.get('actual_candles'),
                    download_bounds=download_bounds,
                    quality_report=str(report_path) if report else None)
    except (OSError, ValueError, IndexError, KeyError, csv.Error):
        return None


def candle_timeline(times, interval, download_bounds):
    first, end = times.iloc[0], times.iloc[-1] + interval
    steps = times.diff()
    gaps = [dict(start=(times.iloc[index] - delta + interval).isoformat(),
                 end_exclusive=times.iloc[index].isoformat(), candles=int(delta // interval) - 1)
            for index, delta in steps[steps > interval].items()]

    window_start, window_end = first, end
    if download_bounds:
        # A report can be older than the CSV. Use its compatible requested grid,
        # but redetect missing candles and never discard newer CSV rows.
        try:
            left, right = (utc(bound).replace(tzinfo=None) for bound in download_bounds)
            overlaps_data = left < right and left < end and right > first
            same_grid = (first - left) % interval == (first - right) % interval == timedelta(0)
            if overlaps_data and same_grid:
                window_start, window_end = min(left, first), max(right, end)
        except (ValueError, OverflowError):
            pass
    if window_start < first:
        gaps.insert(0, dict(start=window_start.isoformat(), end_exclusive=first.isoformat(),
                            candles=int((first - window_start) // interval)))
    if window_end > end:
        gaps.append(dict(start=end.isoformat(), end_exclusive=window_end.isoformat(),
                         candles=int((window_end - end) // interval)))
    missing = sum(gap['candles'] for gap in gaps)
    return dict(start=window_start.isoformat(), end_exclusive=window_end.isoformat(),
                gaps=gaps, missing_candles=missing, coverage_percent=100 * len(times) / (len(times) + missing))


class Catalog:
    def __init__(self, root=ROOT, data_dirs=()):
        self.root = Path(root).resolve()
        self.settings_path = self.root / 'outputs/ui/settings.json'
        self.lock = threading.RLock()
        self._peeks = {}
        self._coverage = {}
        self.extra_dirs = [str(Path(p).resolve()) for p in data_dirs]
        self.data = []
        self.params = []
        self.strategies = []
        self.downloader = self.root.parent / 'add_data_candles'
        self.refresh()

    def directories(self):
        directories = [(self.root / 'data_candle', 'project')]
        if self.downloader.is_dir():
            directories.append((self.downloader, 'downloader'))
            saved = read_json(self.downloader / '.candle_desk.json', {})
            if isinstance(saved, dict) and saved.get('directory'):
                directories.append((Path(saved['directory']), 'downloader'))
        settings = read_json(self.settings_path, {})
        for raw in [*self.extra_dirs, *settings.get('data_dirs', [])]:
            directories.append((Path(raw).expanduser().resolve(), 'custom'))
        return list({str(p.resolve()): (p.resolve(), source) for p, source in directories if p.is_dir()}.values())

    def add_directory(self, raw):
        path = Path(str(raw)).expanduser().resolve()
        if not path.is_dir():
            raise ValueError('پوشه پیدا نشد؛ مسیر کامل یک پوشهٔ موجود را وارد کنید.')
        with self.lock:
            settings = read_json(self.settings_path, {})
            settings['data_dirs'] = sorted(set([*settings.get('data_dirs', []), str(path)]))
            write_json(self.settings_path, settings)
            return self.refresh()

    def refresh(self):
        from strategies.registry import discover_strategies
        from strategy_adapter import resolve_strategy
        with self.lock:
            strategies = []
            declared_data = []
            for name in discover_strategies():
                try:
                    adapter = resolve_strategy(name)
                    strategies.append(dict(id=name, title=getattr(adapter.module, 'DISPLAY_NAME', name),
                                           identifier=adapter.identifier, timeframe=adapter.timeframe,
                                           profiles=list(adapter.profile_sources() or {}),
                                           parameter_count=len(adapter.default_values())))
                    if adapter.data_file:
                        path = adapter.data_file.resolve()
                        if path.is_relative_to(self.root) and path.is_file():
                            declared_data.append((path, 'project'))
                except (ValueError, TypeError, ImportError) as exc:
                    strategies.append(dict(id=name, title=name, error=str(exc), profiles=[]))
            self.strategies = strategies
            seen, datasets = set(), []
            discovered_data = ((path, source) for directory, source in self.directories()
                               for path in csv_files(directory))
            for path, source in chain(discovered_data, declared_data):
                path = path.resolve()
                if path in seen:
                    continue
                seen.add(path)
                try:
                    revision = (path.stat().st_mtime_ns, path.stat().st_size)
                    report = path.with_suffix('.report.json')
                    metadata = path.with_suffix('.source.json')
                    key = (str(path), revision, report.stat().st_mtime_ns if report.is_file() else None,
                           (metadata.stat().st_mtime_ns, metadata.stat().st_size) if metadata.is_file() else None)
                    if key not in self._peeks:
                        self._peeks[key] = peek_csv(path, source)
                    if self._peeks[key]:
                        datasets.append(self._peeks[key])
                except OSError:
                    continue
            self.data = sorted(datasets, key=lambda d: (not d['supported'], d['market_status'] != 'verified',
                                                       d['source'] != 'project', -d['size'], d['name']))
            self.params = self._parameters()
            return self.snapshot()

    def _parameters(self):
        paths = set((self.root / 'best').rglob('*params*.json'))
        for strategy in self.strategies:
            base = self.root / 'outputs' / strategy['id']
            paths.update(base.glob('*/best_params.json'))
            paths.update(base.glob('ui/*/best_params.json'))
            paths.update(base.glob('ui/*/*/best_params.json'))
        result = []
        for path in paths:
            value = read_json(path)
            if not isinstance(value, dict) or not value:
                continue
            slug = None
            for directory in path.parents:
                marker = read_json(directory / 'strategy_workspace.json', {})
                if marker:
                    slug = next((s['id'] for s in self.strategies if s.get('identifier') == marker.get('strategy')), None)
                    break
                slug = next((s['id'] for s in sorted(self.strategies, key=lambda s: -len(s['id']))
                             if directory.name == s['id'] or directory.name.startswith(s['id'] + '_')), None)
                if slug or directory == self.root:
                    break
            if not slug:
                continue
            result.append(dict(id=file_id(path), path=str(path.resolve()), strategy=slug,
                               label=str(path.relative_to(self.root)), modified=path.stat().st_mtime))
        return sorted(result, key=lambda p: -p['modified'])

    def snapshot(self):
        return dict(strategies=self.strategies, datasets=self.data, params=self.params,
                    directories=[dict(path=str(p), source=s) for p, s in self.directories()],
                    cpu_count=os.cpu_count() or 1,
                    downloader_available=(self.downloader / 'app.py').is_file())

    def dataset(self, identity):
        with self.lock:
            found = next((d for d in self.data if d['id'] == identity), None)
        if not found:
            raise ValueError('فایل داده را انتخاب یا فهرست را تازه‌سازی کنید.')
        from market_identity import validate_market_identity
        identity = validate_market_identity(found['path'], found['timeframe'])
        if not found['supported']:
            raise ValueError('این فایل تایم‌فریم ثابت قابل پشتیبانی ندارد.')
        return {**found, **identity}

    def coverage(self, identity):
        from market_data import MarketDataSource
        data = self.dataset(identity)
        path = Path(data['path'])
        stat = path.stat()
        revision = (stat.st_mtime_ns, stat.st_size)
        key = (revision, data['download_bounds'])
        with self.lock:
            cached_key, cached = self._coverage.get(path, (None, None))
        if cached_key != key:
            source = MarketDataSource(path)
            value = source.coverage()
            times = source.open_times()
            value['candles'] = len(times)
            value['timeline'] = candle_timeline(times, source.interval(), data['download_bounds'])
            after = path.stat()
            if revision != (after.st_mtime_ns, after.st_size):
                raise ValueError('فایل کندل هنگام بررسی تغییر کرد. فهرست را تازه‌سازی کنید.')
            with self.lock:
                self._coverage[path] = (key, value)
            cached = value
        return {**data, **cached}
