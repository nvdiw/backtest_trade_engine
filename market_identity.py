"""Bind a market declaration to the exact CSV bytes, independently of filenames."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

LABELS = {'spot': 'Binance Spot', 'futures_um': 'Binance USD-M Futures',
          'mixed': 'ترکیبی Spot / Futures', 'unknown': 'بازار تأییدنشده'}


def revision(path):
    stat = Path(path).stat()
    return stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=32)
def _checksum(path, stamp):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1048576), b''):
            digest.update(block)
    if revision(path) != stamp:
        raise ValueError('Market data changed while checking its identity; retry.')
    return digest.hexdigest()


def market_identity(path):
    path = Path(path).resolve()
    sidecar = path.with_suffix('.source.json')
    result = dict(market='unknown', market_label=LABELS['unknown'], market_status='unverified',
                  market_metadata=str(sidecar), market_error=None)
    if not sidecar.exists():
        return result
    try:
        value = json.loads(sidecar.read_text(encoding='utf-8-sig'))
        if not isinstance(value, dict) or value.get('market') not in LABELS or value['market'] == 'unknown':
            raise ValueError('Invalid market declaration')
        if value.get('csv_sha256') != _checksum(str(path), revision(path)):
            raise ValueError('CSV SHA-256 differs from its market declaration')
        if not isinstance(value.get('symbol'), str) or not isinstance(value.get('timeframe'), str):
            raise ValueError('Market symbol and timeframe must be strings')
        return {**result, 'market': value['market'], 'market_label': LABELS[value['market']],
                'market_status': 'verified', 'csv_sha256': value['csv_sha256'],
                'market_symbol': value['symbol'], 'market_timeframe': value['timeframe']}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return {**result, 'market_status': 'invalid', 'market_error': str(exc)}


def validate_market_identity(path, timeframe=None):
    result = market_identity(path)
    if result['market_status'] == 'invalid':
        raise ValueError(f"هویت بازار فایل معتبر نیست؛ منبع داده را دوباره بررسی کنید: {path}. {result['market_error']}")
    if result['market'] == 'mixed':
        raise ValueError(f'فایل ترکیبی Spot و Futures قابل اجرا نیست؛ یک فایل یک‌دست انتخاب کنید: {path}')
    if (timeframe and str(timeframe).lower() not in ('auto', 'infer') and
            result.get('market_timeframe') and result['market_timeframe'] != timeframe):
        raise ValueError('Declared timeframe differs from the verified market metadata.')
    return result
