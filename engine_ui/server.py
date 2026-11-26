"""Loopback-only HTTP bridge; no web framework or npm install required."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
from urllib.parse import unquote, urlsplit

from .catalog import Catalog, ROOT
from .jobs import JobManager

ASSETS = ROOT / 'engine_ui/assets'


def create_server(port=8765, *, root=ROOT, data_dirs=()):
    catalog = Catalog(root, data_dirs)
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def safe_request(self, mutation=False):
            if self.headers.get('Host') not in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'):
                self.respond(dict(error='Invalid local host'), 403)
                return False
            if mutation and not secrets.compare_digest(self.headers.get('X-Desk-Token', ''), token):
                self.respond(dict(error='صفحه را تازه‌سازی کنید و دوباره تلاش کنید.'), 403)
                return False
            return True

        def do_GET(self):
            if not self.safe_request():
                return
            path = unquote(urlsplit(self.path).path)
            try:
                if path == '/api/catalog':
                    return self.respond(dict(**catalog.snapshot(), token=token))
                if path.startswith('/api/data/'):
                    return self.respond(catalog.coverage(path.rsplit('/', 1)[-1]))
                if path == '/api/runs':
                    return self.respond(dict(runs=manager.records(), active=manager.active_id))
                if path == '/api/reports':
                    reports = []
                    output = catalog.root / 'outputs'
                    for parent, dirs, files in os.walk(output, followlinks=False):
                        dirs[:] = sorted(d for d in dirs if d not in ('_tmp', 'verification', 'benchmarks', 'audits') and not d.startswith('.'))
                        for name in files:
                            if name in ('report_index.html', 'optimization_report.html', 'auto_report.html', 'candle_report.html', 'monthly_evaluation.html'):
                                file = Path(parent) / name
                                if file.resolve().is_relative_to(output.resolve()):
                                    reports.append(dict(path=file.relative_to(output).as_posix(), modified=file.stat().st_mtime))
                    return self.respond(dict(reports=sorted(reports, key=lambda r: -r['modified'])[:200]))
                if path.startswith('/api/runs/'):
                    return self.respond(manager.detail(path.rsplit('/', 1)[-1]))
                if path == '/favicon.ico':
                    return self.send_file(ASSETS / 'mark.svg')
                if path == '/font.woff2':
                    return self.send_file(ROOT / 'chart_ui/fonts/Vazirmatn-VF.woff2')
                if path.startswith('/outputs/'):
                    return self.send_file(catalog.root / path.lstrip('/'), catalog.root / 'outputs')
                return self.send_file(ASSETS / ('index.html' if path == '/' else path.lstrip('/')), ASSETS)
            except (ValueError, TypeError, OSError, KeyError) as exc:
                return self.respond(dict(error=str(exc)), 400)

        def do_POST(self):
            if not self.safe_request(mutation=True):
                return
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 <= length <= 65536:
                    raise ValueError('درخواست بیش از حد بزرگ است.')
                request = json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(request, dict):
                    raise ValueError('درخواست باید یک شیء JSON باشد.')
                path = urlsplit(self.path).path
                if path == '/api/refresh':
                    return self.respond(catalog.refresh())
                if path == '/api/directories':
                    return self.respond(catalog.add_directory(request.get('path', '')))
                if path == '/api/plan':
                    return self.respond(manager.plan(request))
                if path == '/api/compare':
                    return self.respond(manager.compare(request.get('ids')))
                if path == '/api/runs':
                    return self.respond(manager.start(request), 201)
                if path == '/api/downloader':
                    return self.respond(manager.open_downloader())
                if path.startswith('/api/cancel/'):
                    return self.respond(manager.cancel(path.rsplit('/', 1)[-1]))
                return self.respond(dict(error='مسیر پیدا نشد.'), 404)
            except (ValueError, TypeError, OSError, KeyError) as exc:
                return self.respond(dict(error=str(exc)), 400)

        def send_file(self, file, boundary=None):
            file = file.resolve()
            if boundary and not file.is_relative_to(boundary.resolve()):
                return self.respond(dict(error='مسیر مجاز نیست.'), 403)
            if not file.is_file():
                return self.respond(dict(error='فایل پیدا نشد.'), 404)
            self.send_response(200)
            self.send_header('Content-Type', mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
            self.send_header('Content-Length', str(file.stat().st_size))
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            with file.open('rb') as handle:
                while chunk := handle.read(262144):
                    self.wfile.write(chunk)

    class Server(ThreadingHTTPServer):
        def server_close(self):
            try:
                if hasattr(self, 'manager'):
                    self.manager.close()
            finally:
                super().server_close()
                if getattr(self, 'desk_lock', None):
                    self.desk_lock.__exit__(None, None, None)
                    self.desk_lock = None

    server = Server(('127.0.0.1', port), Handler)
    # Acquire a repository-wide OS lock BEFORE recovering unfinished records.
    # A second launch (even on another port) cannot alter a live run's state.
    from strategy_workspace import _run_lock
    lock_directory = catalog.root / 'outputs/ui'
    lock_directory.mkdir(parents=True, exist_ok=True)
    server.desk_lock = None
    try:
        lock = _run_lock(lock_directory)
        lock.__enter__()
        server.desk_lock = lock
        manager = JobManager(catalog, recover=True)
    except Exception:
        server.server_close()
        raise
    server.manager = manager
    server.catalog = catalog
    server.daemon_threads = True
    return server
