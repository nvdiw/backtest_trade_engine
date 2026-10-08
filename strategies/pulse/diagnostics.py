"""Reporting-only measurements of executed sizing constraints."""
import statistics


def activity_metrics(account, timestamps, elapsed_days, diagnostics):
    """Rates use elapsed market time, including gaps and idle days.

    Gross profitable PnL is winning closed-trade PnL before modeled costs,
    reconstructed on the actual quantities, not the fee-free shadow ledger.
    """
    count = account.count_closed_orders
    durations = account.long_durations_minutes + account.short_durations_minutes
    gross_wins = sum(max(0., profit + fee) for side in ('long', 'short')
                     for profit, fee in zip(getattr(account, side + '_profits'),
                                            getattr(account, side + '_fees')))
    result = dict(trades_per_day=count / elapsed_days,
        trades_per_30_days=30 * count / elapsed_days,
        long_trades_per_day=len(account.long_profits) / elapsed_days,
        short_trades_per_day=len(account.short_profits) / elapsed_days,
        average_hours_between_trades=((timestamps[-1] - timestamps[0]) / (len(timestamps)-1) / 3.6e12
                                     if len(timestamps) > 1 else None),
        average_holding_minutes=statistics.fmean(durations) if durations else None,
        median_holding_minutes=statistics.median(durations) if durations else None,
        liquidation_count=account.total_liquids,
        liquidation_rate=account.total_liquids / count if count else 0.,
        stop_count=sum(diagnostics.get(reason, 0) for reason in
                       ('stop_exit', 'breakeven_stop_exit', 'trailing_stop_exit')),
        fees_percent_of_gross_profit=100 * account.deducting_fee_total / gross_wins if gross_wins > 0 else None,
        frequency_time_basis='elapsed UTC market time, including idle periods and gaps')
    return result


def research_policy(cfg):
    from strategies.pulse.config import side_value
    high = any(getattr(cfg, 'enable_' + side) and side_value(cfg, side, 'leverage') >= 5
               for side in ('long', 'short'))
    return dict(minimum_per_day=cfg.frequency_min_trades_per_day,
        preferred_min=cfg.frequency_preferred_min, preferred_max=cfg.frequency_preferred_max,
        extreme_max=cfg.frequency_extreme_max,
        max_drawdown=cfg.quality_high_leverage_max_drawdown if high else cfg.quality_max_drawdown,
        high_leverage=high, version='pulse_1m_quality_v1')


def sizing_metrics(diagnostics):
    result = {}
    for side in ('long', 'short'):
        count = diagnostics[side + '_filled_entries']
        result[side + '_filled_entries'] = count
        for metric, source in (('average_gross_exposure', 'gross_exposure_sum'),
                               ('average_entry_leverage', 'leverage_sum'),
                               ('average_margin_fraction', 'margin_fraction_sum')):
            result[side + '_' + metric] = diagnostics[side + '_' + source] / count if count else None
        result[side + '_maximum_entry_leverage'] = diagnostics[side + '_maximum_entry_leverage'] if count else None
        for limit in ('risk', 'exposure', 'margin', 'cash'):
            result[side + '_sizing_' + limit + '_entries'] = diagnostics[side + '_sizing_' + limit]
    return result
