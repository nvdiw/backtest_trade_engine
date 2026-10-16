"""One output contract for every strategy, market and candle interval."""
import json
import math
from pathlib import Path
from contextlib import contextmanager
from contextvars import ContextVar

import numpy as np
import pandas as pd

from check_monthly_data import write_monthly_summary
from market_data import MarketDataSource

_defer_reports = ContextVar('backtest_defer_reports', default=False)


@contextmanager
def metadata_session():
    """Native jobs publish full reports once, after all finalizers and charts."""
    token = _defer_reports.set(True)
    try:
        yield
    finally:
        _defer_reports.reset(token)


def market_metadata(market, strategy, symbol=None):
    source = MarketDataSource(market['data_file'], 'auto')
    coverage = source.coverage()
    return {'strategy_name': strategy, 'symbol': symbol or source.data_file.stem.split('_')[0].upper(),
            'timeframe': coverage['timeframe'], 'data_file': str(source.data_file)}


def write_metadata(directory, result, parameters, *, excel=True):
    from reporting_job import ReportJob, write_json
    if _defer_reports.get():
        # Charts can read the sidecars before opening; completion artifacts wait
        # for BacktestJob to receive the final result with all chart paths.
        for name in ('artifact_manifest.json', 'report_index.html'):
            (Path(directory) / name).unlink(missing_ok=True)
        write_json(Path(directory) / 'result.json', _portable_numbers(result))
        write_json(Path(directory) / 'params.json', _portable_numbers(parameters))
        return
    # The engine supplies accounting; one job presents it for every plugin.
    ReportJob(directory).publish_result(_portable_numbers(result), _portable_numbers(parameters), excel=excel)


def serialize_result(result):
    """Use the same portable JSON contract for files and CLI result output."""
    return json.dumps(_portable_numbers(result), indent=2, sort_keys=True, allow_nan=False,
                      default=lambda value: str(value))


def _portable_numbers(value):
    """Keep unbounded ratios explicit without emitting non-standard JSON tokens."""
    if isinstance(value, np.ndarray):
        return _portable_numbers(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, dict):
        return {key: _portable_numbers(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_portable_numbers(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None if math.isnan(value) else 'inf' if value > 0 else '-inf'
    return value


def format_backtest_log(result, start, end):
    """Compact legacy console/file summary, shared by all strategies."""
    def value(key):
        number = result.get(key)
        return str(round(float(number), 2)) if number is not None else 'N/A'

    elapsed = int((pd.Timestamp(end) - pd.Timestamp(start)).total_seconds() / 60)
    days, remainder = divmod(elapsed, 1440)
    hours, minutes = divmod(remainder, 60)
    profit = f"{value('total_profit_percent')} %"
    net_profit = float(result.get('total_profit') or 0)
    outcome = 'PROFIT' if net_profit > 0 else 'LOSS' if net_profit < 0 else 'FLAT'
    lines = [
        '=' * 72,
        f"BACKTEST FINISHED | {result.get('strategy_name', 'Strategy')} | {result.get('symbol', '')} | {result.get('timeframe', '')}",
        f"Data start: {start}",
        f"Data end (exclusive): {end}",
        f"{outcome} | Net profit: {value('total_profit')} $ | Return: {profit} | Drawdown: {value('maximum_drawdown')} %",
        '-' * 72,
        f"Closed Trades: {result['closed_trades']} ( Longs: {result['long_trades']} | Shorts: {result['short_trades']} )",
        f"Count open Trades: {result['open_positions']}",
        f"Total Wins: {result['wins']} | Total Wins Long: {result['long_wins']} | Total Wins Short: {result['short_wins']}",
        f"Total Losses: {result['losses']}",
        f"Final Balance: {value('final_balance')} $",
        f"Final Balance (No Fee): {value('final_balance_without_fee')} $",
        f"Final balance if close, open orders: {value('final_balance_dynamic')} $",
        f"Total Fees Paid: {value('total_fees')} $",
        f"Fee Compounding Impact: {value('fee_compounding_impact')} $",
        f"Maximum Drawdown: {value('maximum_drawdown')} %",
        f'Total Duration : {days} days, {hours} hours, {minutes} minutes',
        f"Win Rate: {value('win_rate')} %",
        f"Profit factor: {value('profit_factor')} | Expectancy: {value('expectancy_percent')} %",
        f"Realized profit: {value('realized_profit')} $ | Unrealized profit: {value('unrealized_profit')} $",
        f"Total Profit: {value('total_profit')} $",
        f'Total Profit Percent: {profit}',
        f"Sum of individual trade returns (not account return): {value('sum_trade_profit_percent')} %",
        f"saved Money: {value('saved_money')} $",
        f"Count Liquids: {result['liquidations']}",
        f"count_profit_months: {result['profit_months']}",
        f"count_loss_months: {result['loss_months']}",
        f"Total calendar months: {result['calendar_months']}",
        f"Months with profit >= 8%: {result['monthly_8pct_met_months']}",
        f"Losing months (net return < 0%): {result['monthly_loss_months']}",
        f"Months below 8%: {result['monthly_8pct_missed_months']}",
        f"Monthly loss stop enabled: {str(result['monthly_loss_stop_enabled']).lower()}",
        f"Raw performance score: {result['score']}",
        f"Total score: {value('objective_score')} | Policy: {result.get('objective_policy', 'unavailable')}",
        f"Profitable months: {result['monthly_positive_months']} / {result['calendar_months']} | "
        f"Monthly reliability index: {value('monthly_reliability_score')} / 100",
        f"Economic targets qualified: {result.get('economic_qualified', False)} | "
        f"Reasons: {', '.join(result.get('economic_reasons', [])) or 'none'}",
    ]
    if result.get('monthly_partial_months'):
        lines.insert(-1, f"Partial months included: {result['monthly_partial_months']}")
    if result.get('monthly_target_unknown_months'):
        lines.insert(-1, f"Months with unavailable return: {result['monthly_target_unknown_months']}")
    for side, evidence in result.get('directional_evidence', {}).items():
        lines.insert(-1, f"{side.upper()} sample evidence: {evidence['status']} | "
                     f"closed trades {evidence['trades']} / minimum {evidence['minimum_trades']}")
    return '\n'.join(lines) + '\n'


def publish_backtest(engine, result, parameters, start, end, first_balance, monthly, output_file=None):
    """Both account adapters call this; strategy code does not serialize reports."""
    result.update(engine.market_metadata)
    from optimizer_evidence import directional_evidence, directional_evidence_columns
    result['directional_evidence'] = directional_evidence(result, parameters)
    result.update(directional_evidence_columns(result['directional_evidence']))
    result['report_schema_version'] = 1
    result['backtest_start'] = str(start)
    result['backtest_end_exclusive'] = str(end)
    result['fee_compounding_impact'] = round(
        result['final_balance_without_fee'] - result['final_balance'] - result['total_fees'], 6)
    summary, months = monthly
    # The requested 8% comparison is a reporting benchmark, independent of
    # a strategy's configured monthly target or trading-stop controls.
    returns = [row['net_return_percent'] for row in months if row['net_return_percent'] is not None]
    result['monthly_8pct_met_months'] = sum(value >= 8.0 for value in returns)
    result['monthly_8pct_missed_months'] = sum(value < 8.0 for value in returns)
    result['monthly_loss_stop_enabled'] = bool(parameters.get('monthly_loss_close_filter', False))
    sections = {
        'Run': {'Strategy': result.get('strategy_name', 'Strategy'),
                'Symbol': result.get('symbol', 'unspecified'), 'Timeframe': result.get('timeframe', 'unspecified'),
                'Start time': str(start), 'End time': str(end), **summary},
        'Capital': {'Starting balance': first_balance, 'Final balance': result['final_balance'],
                    'Final balance without fees': result.get('final_balance_without_fee'),
                    'Static balance': result.get('final_balance_static'),
                    'Dynamic marked balance': result.get('final_balance_dynamic'),
                    'Total profit': result['total_profit'], 'Total profit %': result['total_profit_percent'],
                    'Realized profit': result.get('realized_profit'), 'Unrealized profit': result.get('unrealized_profit'),
                    'Total fees': result['total_fees'], 'Saved money': result.get('saved_money')},
        'Performance': {'Raw performance score': result['score'], 'Monthly objective score': result.get('objective_score'),
                        'Monthly reliability index / 100': result.get('monthly_reliability_score'),
                        'Economic targets qualified': result.get('economic_qualified'),
                        'Maximum drawdown %': result['maximum_drawdown'],
                        'Win rate %': result['win_rate'], 'Profit factor': result.get('profit_factor'),
                        'Expectancy %': result.get('expectancy_percent'), 'Calmar ratio': result.get('calmar_ratio'),
                        'Profitable months': result.get('profit_months'), 'Losing months': result.get('loss_months'),
                        'Stronger side': result.get('stronger_side'), 'Net-profit gap': result.get('directional_profit_gap')},
        'Trades': {key: result.get(key) for key in ('closed_trades', 'wins', 'losses', 'open_positions', 'liquidations',
                   'long_trades', 'long_wins', 'long_losses', 'short_trades', 'short_wins', 'short_losses')},
        'Long': engine._overview_side_metrics('Long', result),
        'Short': engine._overview_side_metrics('Short', result),
        'Strategy': {'Name': result.get('strategy_name', 'Strategy'), **parameters},
    }
    sections['Monthly scoring'] = result.get('score_breakdown', {})
    for prefix in ('rsi', 'scale'):
        values = {key: value for key, value in result.items() if key.startswith(prefix + '_') or '_' + prefix + '_' in key}
        if values:
            sections[prefix.upper()] = values
    for side in ('long', 'short'):
        sections[side.title()].update(result['directional_evidence'][side])
    if result.get('diagnostics'):
        sections['Signal diagnostics'] = result['diagnostics']
    sections['Trades']['Realized profit / trade'] = (result.get('realized_profit', 0) / result['closed_trades']
                                                    if result['closed_trades'] else 0)
    log = format_backtest_log(result, start, end)
    if engine.verbose:
        print(log, end='')
    if not engine.write_trades:
        return
    directory = Path(engine.output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = str(output_file or directory / 'trades/data_orders.csv')
    elapsed_minutes = int((pd.Timestamp(end) - pd.Timestamp(start)).total_seconds() / 60)
    days, remainder = divmod(elapsed_minutes, 1440)
    hours, minutes = divmod(remainder, 60)
    if engine.verbose:
        print('Writing trade reports (CSV / Excel)...', flush=True)
    engine.csv_logger.save_csv(first_balance=first_balance, final_balance=result['final_balance'],
        total_profit=result['total_profit'], total_profit_percent=result['total_profit_percent'],
        total_fee=result['total_fees'], start_time=start, end_time=end,
        days=days, hours=hours, minutes=minutes, overview_metrics=sections,
        file_name=path, monthly_report=monthly, run_metadata=engine.market_metadata)
    write_monthly_summary(in_file=path, out_file=str(directory / 'monthly/monthly_data_orders.csv'), quiet=True)
    (directory / 'run.log').write_text(log, encoding='utf-8')
    write_metadata(directory, result, parameters, excel=engine.write_excel)
    if engine.verbose:
        print('Trade reports saved.', flush=True)
