"""Strategy-neutral, lossless result payloads and atomic CSV publication.

Workers return results; only the optimizer's parent process writes them.
Selection never controls whether an evaluation is recorded.
"""
import csv
import gzip
import io
import json
import math
import os
import tempfile
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path

import numpy as np

# Daily/monthly series and strategy diagnostics can exceed csv's 128 KiB default.
csv.field_size_limit(max(csv.field_size_limit(), 64 * 1024 * 1024))


def portable(value):
    if isinstance(value, np.ndarray):
        return portable(value.tolist())
    if isinstance(value, np.generic):
        return portable(value.item())
    if isinstance(value, Mapping):
        return {str(key): portable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [portable(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return 'nan' if math.isnan(value) else 'inf' if value > 0 else '-inf'
    if isinstance(value, (datetime, date, Path)):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f'Unsupported result value: {type(value).__name__}')


def dumps(value):
    return json.dumps(portable(value), ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def result_from_row(row, columns):
    """Read new complete payloads and older fixed-schema checkpoints."""
    if row.get('result_json'):
        result = json.loads(row['result_json'])
        if result is not None and not isinstance(result, dict):
            raise ValueError('result_json must contain an object or null')
        return result or {}
    result = {}
    for key in columns:
        value = row.get(key)
        if value in (None, ''):
            result[key] = None
            continue
        try:
            numeric = float(value)
            value = int(numeric) if numeric.is_integer() else numeric
        except (TypeError, ValueError):
            pass
        result[key] = value
    if row.get('extra_metrics_json'):
        result.update(json.loads(row['extra_metrics_json']))
    if row.get('monthly_returns_json'):
        result['monthly_returns'] = json.loads(row['monthly_returns_json'])
    return result


def flatten(mapping, prefix=''):
    """Dictionaries become columns; ordered arrays remain JSON cells."""
    result = {}
    for key, value in portable(mapping).items():
        # Escape separators so a literal dotted key cannot overwrite a nested key.
        key = key.replace('~', '~0').replace('.', '~1')
        name = prefix + key
        if isinstance(value, dict) and value:
            result.update(flatten(value, name + '.'))
        else:
            result[name] = dumps(value) if isinstance(value, (dict, list)) else value
    return result


def atomic_csv(path, fieldnames, rows):
    """Publish plain or gzip CSV, including the gzip trailer, before replacement."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as raw:
            # Suppress temporary filenames/timestamps in gzip headers. Closing
            # the text/zip streams writes the trailer before the durable flush.
            compressed = path.suffix == '.gz'
            stream = gzip.GzipFile(filename='', mode='wb', fileobj=raw,
                                   compresslevel=3, mtime=0) if compressed else raw
            handle = io.TextIOWrapper(stream, newline='', encoding='utf-8')
            try:
                writer = csv.DictWriter(handle, fieldnames=list(dict.fromkeys(fieldnames)))
                writer.writeheader()
                for row in rows:
                    writer.writerow({key: '' if isinstance(value, (float, np.floating)) and math.isnan(value)
                                     else value for key, value in row.items()})
                handle.flush()
            finally:
                handle.detach()
                if compressed:
                    stream.close()
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def upgrade_csv(path, fields):
    """Preserve old/unknown columns and avoid appending rows under a stale header."""
    path = Path(path)
    if not path.is_file() or not path.stat().st_size:
        return list(fields)
    with path.open(newline='', encoding='utf-8') as handle:
        reader = csv.DictReader(handle)
        old = reader.fieldnames or []
        target = list(dict.fromkeys([*fields, *old]))
        if target == old:
            return target
        # Atomic publication happens after the source handle closes (Windows).
        rows = list(reader)
    atomic_csv(path, target, rows)
    return target


def export_evaluations(directory, *, cycle=None, combined=False):
    """Publish unfiltered readable CSVs, incrementally per changed source file.

    The index is small; the optional combined export is for explicit rebuilds,
    avoiding a full-history rewrite at every optimization checkpoint.
    """
    from optimization_persistence import source_files
    directory = Path(directory)
    index_path = directory / 'evaluation_index.csv'
    prior = {}
    if index_path.exists():
        with index_path.open(newline='', encoding='utf-8') as handle:
            prior = {row['source']: row for row in csv.DictReader(handle)}
        for entry in prior.values():
            for key in ('rows', 'errors', 'eligible'):
                entry[key] = int(entry[key])
    sources = source_files(directory)
    standard = directory / 'optimization_results.csv'
    if standard.exists() and standard not in sources:
        sources.append(standard)
    entries = []
    obsolete_exports = []
    for source in sources:
        relative = source.relative_to(directory).as_posix()
        identity = relative.removesuffix('.gz')
        output = Path('evaluations') / identity
        # Auto exports are analytical copies, never resume/learning inputs.
        # Keep the normal single-run CSV and explicit combined export plain.
        if identity.startswith('cycles/'):
            obsolete_exports.append(directory / output)
            output = output.with_suffix(output.suffix + '.gz')
        stat = source.stat()
        signature = f'report-v2:{stat.st_size}:{stat.st_mtime_ns}'
        previous = prior.get(identity)
        if (previous and previous['signature'] == signature
                and previous['csv'] == output.as_posix() and (directory / output).exists()):
            entries.append(previous)
            continue
        opener = gzip.open if source.suffix == '.gz' else open
        rows = []
        with opener(source, 'rt', newline='', encoding='utf-8') as handle:
            for raw in csv.DictReader(handle):
                row = {key: value for key, value in raw.items()
                       if key not in ('result_json', 'parameters_json', 'extra_metrics_json', 'monthly_returns_json')}
                # The full payload remains in the source; human-readable exports
                # expose arbitrary strategy metrics without a fixed allowlist.
                result = result_from_row(raw, ())
                row.update(flatten(result, 'result.'))
                if raw.get('parameters_json'):
                    row.update(flatten(json.loads(raw['parameters_json']), 'parameter.'))
                score = raw.get('objective_score')
                try:
                    eligible = math.isfinite(float(score)) and not raw.get('error')
                except (ValueError, TypeError):
                    eligible = False
                row['evaluation_status'] = 'ERROR' if raw.get('error') else 'ELIGIBLE' if eligible else 'REJECTED'
                row['source_file'] = relative
                rows.append(row)
        fields = evaluation_columns(key for row in rows for key in row) or ['evaluation_status', 'source_file']
        atomic_csv(directory / output, fields, rows)
        entries.append(dict(source=identity, csv=output.as_posix(), rows=len(rows),
                            errors=sum(row['evaluation_status'] == 'ERROR' for row in rows),
                            eligible=sum(row['evaluation_status'] == 'ELIGIBLE' for row in rows),
                            signature=signature))
    atomic_csv(index_path, ['source', 'csv', 'rows', 'errors', 'eligible', 'signature'], entries)
    # Publish the new index before removing superseded generated exports. If
    # interrupted, the next publication retries; authoritative results survive.
    for path in obsolete_exports:
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            print(f'Storage warning: superseded export retained at {path}: {error}')
    if combined:
        fields = []
        for entry in entries:
            with open_csv(directory / entry['csv']) as handle:
                fields.extend(csv.DictReader(handle).fieldnames or [])
        def all_rows():
            for entry in entries:
                with open_csv(directory / entry['csv']) as handle:
                    yield from csv.DictReader(handle)
        atomic_csv(directory / 'all_evaluations.csv', evaluation_columns(fields) or ['evaluation_status'], all_rows())
    return entries


def open_csv(path):
    """Read an indexed analytical CSV, including legacy uncompressed exports."""
    path = Path(path)
    return (gzip.open(path, 'rt', newline='', encoding='utf-8') if path.suffix == '.gz'
            else path.open(newline='', encoding='utf-8'))


def evaluation_columns(fields):
    """Order presentation exports only; keep checkpoint schemas and every alias."""
    fields = list(dict.fromkeys(fields))
    priority = ('candidate_id', 'test_index', 'cycle', 'stage', 'evaluation_status',
                'robust_score', 'objective_score', 'score', 'total_profit_percent',
                'total_profit', 'maximum_drawdown', 'closed_trades', 'win_rate',
                'temporal_status', 'source', 'source_file')
    first = [key for key in priority if key in fields]
    return first + [key for key in fields if key not in first and not key.startswith('parameter.')] + [
        key for key in fields if key.startswith('parameter.')]
