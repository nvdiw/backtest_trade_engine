"""Read-only comparisons of completed native backtests; never run or select a winner."""
import csv
import math
from pathlib import Path

from .catalog import read_json

MAX_COMPARISON_RUNS = 6
METRICS = ('total_profit_percent', 'final_balance', 'maximum_drawdown', 'closed_trades',
           'win_rate', 'wins', 'losses', 'long_trades', 'short_trades', 'total_fees',
           'monthly_positive_months', 'monthly_loss_months', 'liquidations')


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def compare_runs(manager, identities):
    if (not isinstance(identities, list) or not 2 <= len(identities) <= MAX_COMPARISON_RUNS or
            any(not isinstance(value, str) for value in identities) or len(set(identities)) != len(identities)):
        raise ValueError('برای مقایسه، ۲ تا ۶ اجرای متفاوت را انتخاب کنید.')
    rows, signatures, settings, versions, fingerprints, markets = [], set(), [], set(), set(), set()
    for identity in identities:
        record = manager.record(identity)
        if record['status'] != 'completed' or record['mode'] != 'backtest':
            raise ValueError('فقط تست‌های استراتژی پایان‌یافته قابل مقایسه‌اند.')
        directory = Path(record['directory']).resolve()
        if not directory.is_relative_to((manager.root / 'outputs').resolve()):
            raise ValueError('مسیر خروجی معتبر نیست.')
        result = read_json(directory / 'result.json')
        params = read_json(directory / 'params.json')
        if not isinstance(result, dict) or not isinstance(params, dict):
            raise ValueError('نتیجه یا تنظیمات کامل این اجرا در دسترس نیست.')
        if number(result.get('total_profit_percent')) is None or number(result.get('initial_balance')) in (None, 0):
            raise ValueError('این اجرا نتیجهٔ مالی قابل مقایسه ندارد.')
        start, end = result.get('backtest_start'), result.get('backtest_end_exclusive')
        if not start or not end:
            raise ValueError('بازهٔ نتیجه ثبت نشده است.')
        signatures.add((record['strategy'], start, end, result.get('timeframe')))
        versions.add(result.get('indicator_model_version', 'unversioned'))
        fingerprints.add(record.get('provenance', {}).get('data_sha256'))
        market = record.get('provenance', {}).get('data_market', 'unknown')
        identity_record = record.get('provenance', {}).get('market_identity', {})
        # Classify historical evidence only when current bytes equal its frozen hash.
        data_path = record.get('provenance', {}).get('data_path')
        if market == 'unknown' and data_path and Path(data_path).is_file():
            from market_identity import market_identity
            current_identity = market_identity(data_path)
            if (current_identity.get('csv_sha256') and current_identity['csv_sha256'] ==
                    record.get('provenance', {}).get('data_sha256')):
                market = current_identity['market']
                identity_record = current_identity
        if market == 'mixed':
            raise ValueError('نتیجهٔ فایل ترکیبی Spot و Futures قابل مقایسهٔ معتبر نیست.')
        markets.add(market)
        settings.append(params)
        monthly = []
        monthly_path = directory / 'monthly/monthly_equity.csv'
        if monthly_path.is_file():
            with monthly_path.open(encoding='utf-8-sig', newline='') as handle:
                for row in csv.DictReader(handle):
                    closing = float(row['closing_equity'])
                    value = float(row['net_return_percent'])
                    if not math.isfinite(closing) or not math.isfinite(value):
                        raise ValueError('موجودی یا بازده ماهانهٔ نامعتبر در نتیجه وجود دارد.')
                    monthly.append(dict(month=row['month'], return_percent=value,
                                        cumulative_return_percent=(closing / result['initial_balance'] - 1) * 100))
        path = directory.relative_to(manager.root / 'outputs').as_posix()
        rows.append(dict(id=identity, label=record['request'].get('label') or
                         f"{result.get('symbol', record['strategy'])} · {identity}",
                         symbol=result.get('symbol'), market=market, market_label=identity_record.get('market_label', 'بازار ثبت‌نشده'), metrics={key: number(result.get(key)) for key in METRICS},
                         monthly=monthly, report=f'{path}/report_index.html',
                         input_params=f'{path}/input_params.json', indicator_model_version=result.get('indicator_model_version'),
                         initial_balance=result['initial_balance'], economic_qualified=result.get('economic_qualified')))
    if len(signatures) != 1:
        raise ValueError('استراتژی، تایم‌فریم و شروع و پایان اجراهای مقایسه باید یکسان باشند.')
    if len(versions) != 1:
        raise ValueError('روش محاسبهٔ اندیکاتورها متفاوت است؛ نتایج قدیمی و اصلاح‌شده را مخلوط نکنید.')
    warnings = []
    if 'unknown' in markets or None in markets:
        warnings.append('بازار بعضی نتایج قدیمی ثبت نشده است؛ هویت بازار از نام فایل استنتاج نمی‌شود.')
    if len(markets - {'unknown', None}) > 1:
        warnings.append('بازار اجراها متفاوت است: Spot و Futures. این مقایسه اثر تغییر بازار را نشان می‌دهد؛ بازتولید یک تست یکسان نیست.')
    if None in fingerprints or len(fingerprints) != 1:
        warnings.append('دادهٔ یکسان با SHA-256 برای همهٔ اجراها تأیید نشده است؛ نماد و منبع هر نتیجه را بررسی کنید.')
    fixed = ('balance', 'leverage', 'long_leverage', 'short_leverage', 'fee_rate', 'slippage_rate', 'funding_rate_per_8h')
    different_controls = [key for key in fixed if len({str(config.get(key)) for config in settings}) > 1]
    if different_controls:
        warnings.append('سرمایه، اهرم یا هزینه‌های بعضی اجراها متفاوت است؛ فهرست اختلاف تنظیمات را بررسی کنید.')
    keys = sorted(set().union(*(set(config) for config in settings)))
    differences = [dict(parameter=key, values=[config.get(key) for config in settings]) for key in keys
                   if not key.startswith('plot_') and len({str(config.get(key)) for config in settings}) > 1]
    _, start, end, timeframe = next(iter(signatures))
    return dict(runs=rows, start=start, end=end, timeframe=timeframe, warnings=warnings,
                differences=differences, same_data_verified=None not in fingerprints and len(fingerprints) == 1,
                curve_basis='monthly_closing_equity_normalized_to_initial_balance',
                note='منحنی، موجودی خالص پایان هر ماه است؛ افت سرمایهٔ جدول از نمونه‌های کندلی موتور محاسبه شده است.')
