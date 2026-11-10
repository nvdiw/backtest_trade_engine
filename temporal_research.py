"""Extended descriptive evidence for the calendar atlas; never used by execution."""
import math

import numpy as np
import pandas as pd


def number(value):
    return float(value) if pd.notna(value) and math.isfinite(float(value)) else None


def enrich_candles(bars, minutes):
    spread = (bars.high - bars.low).replace(0, np.nan)
    bars['upper_wick_pct'] = (bars.high - bars[['open', 'close']].max(axis=1)) / bars.open * 100
    bars['lower_wick_pct'] = (bars[['open', 'close']].min(axis=1) - bars.low) / bars.open * 100
    bars['close_location_pct'] = (bars.close - bars.low) / spread * 100
    bars['up_sharp'] = bars.sharp & (bars.return_pct > 0)
    bars['down_sharp'] = bars.sharp & (bars.return_pct < 0)
    bars['directional_sharp'] = bars.sharp & (bars.efficiency_pct >= 60)
    ns = bars.index.as_unit('ns').asi8
    for horizon in (15, 30, 60, 240):
        key = f'forward_{horizon}m_pct'
        bars[key] = np.nan
        if horizon < minutes or horizon % minutes:
            continue
        steps = horizon // minutes
        if steps >= len(bars):
            continue
        values = (bars.close.shift(-steps) / bars.close - 1) * 100
        contiguous = np.zeros(len(bars), dtype=bool)
        contiguous[:-steps] = ns[steps:] - ns[:-steps] == horizon * 60_000_000_000
        bars[key] = values.where(contiguous)
    return bars


def extended_market_metrics(frame):
    ranges = frame.range_pct.to_numpy(dtype=float)
    quantiles = np.quantile(ranges, [.1, .25, .75, .99])
    sharp = frame.loc[frame.sharp]
    out = dict(p10_range_pct=float(quantiles[0]), p25_range_pct=float(quantiles[1]),
        p75_range_pct=float(quantiles[2]), p99_range_pct=float(quantiles[3]),
        std_range_pct=float(np.std(ranges)), std_return_pct=float(np.std(frame.return_pct)),
        mean_abs_return_pct=float(frame.return_pct.abs().mean()),
        mean_upper_wick_pct=float(frame.upper_wick_pct.mean()),
        mean_lower_wick_pct=float(frame.lower_wick_pct.mean()),
        mean_close_location_pct=number(frame.close_location_pct.mean()),
        sharp_up_count=int(frame.up_sharp.sum()), sharp_down_count=int(frame.down_sharp.sum()),
        sharp_up_rate_pct=float(frame.up_sharp.mean() * 100),
        sharp_down_rate_pct=float(frame.down_sharp.mean() * 100),
        directional_sharp_rate_pct=float(frame.directional_sharp.mean() * 100),
        mean_sharp_range_pct=number(sharp.range_pct.mean()),
        mean_sharp_efficiency_pct=number(sharp.efficiency_pct.mean()),
        flat_rate_pct=float((frame.return_pct == 0).mean() * 100))
    for horizon in (15, 30, 60, 240):
        values = sharp[f'forward_{horizon}m_pct'].dropna()
        signed = values * np.sign(sharp.loc[values.index, 'return_pct'])
        directional = signed.loc[sharp.loc[signed.index, 'return_pct'] != 0]
        out.update({f'sharp_forward_{horizon}m_samples': len(directional),
                    f'sharp_forward_{horizon}m_aligned_pct': number(directional.mean()),
                    f'sharp_forward_{horizon}m_continuation_pct': number((directional > 0).mean() * 100)
                    if len(directional) else None})
    return out


def extended_trade_metrics(frame):
    ordered = frame.sort_values('close_time', kind='stable')
    profits = ordered.profit.to_numpy(dtype=float)
    wins, losses = profits[profits > 0], profits[profits < 0]
    fees = frame.fee_paid
    known_fees = np.isfinite(fees).all()
    cumulative = np.r_[0., np.cumsum(profits)]
    drawdown = cumulative - np.maximum.accumulate(cumulative)
    longest_win = longest_loss = win_run = loss_run = 0
    for value in profits:
        win_run = win_run + 1 if value > 0 else 0
        loss_run = loss_run + 1 if value < 0 else 0
        longest_win, longest_loss = max(longest_win, win_run), max(longest_loss, loss_run)
    duration = (frame.close_time - frame.open_time).dt.total_seconds() / 3600
    margin_returns = frame.profit / frame.amount.where(frame.amount > 0) * 100
    avg_win, avg_loss = number(np.mean(wins)) if len(wins) else None, number(-np.mean(losses)) if len(losses) else None
    return dict(gross_winning_profit=float(wins.sum()), gross_losing_loss=float(-losses.sum()),
        profit_before_recorded_fees=float(frame.profit.sum() + fees.sum()) if known_fees else None,
        mean_win=avg_win, mean_loss=avg_loss, payoff_ratio=avg_win / avg_loss if avg_win is not None and avg_loss else None,
        best_trade=float(profits.max()), worst_trade=float(profits.min()), std_profit=float(np.std(profits)),
        median_margin_return_pct=number(margin_returns.median()) if margin_returns.notna().any() else None,
        mean_duration_hours=float(duration.mean()), median_duration_hours=float(duration.median()),
        max_duration_hours=float(duration.max()), mean_fee=float(fees.mean()) if known_fees else None,
        max_win_streak=longest_win, max_loss_streak=longest_loss,
        cohort_drawdown_cash=float(drawdown.min()),
        top3_wins_share_pct=float(np.sort(wins)[-3:].sum() / wins.sum() * 100) if len(wins) else None)


def threshold_evidence(bars, config):
    tests = []
    for percentile in (75, 90, 95, 99):
        threshold = float(bars.range_pct.quantile(percentile / 100))
        tests.append((f'p{percentile}', f'دامنه بالاتر از صدک {percentile}', threshold,
                      (bars.range_pct >= threshold) & (bars.range_pct > 0), len(bars)))
    for threshold in (.25, .5, 1., 2.):
        tests.append((f'range_{threshold:g}', f'دامنه حداقل {threshold:g}٪', threshold,
                      bars.range_pct >= threshold, len(bars)))
    for multiple in (1.25, 1.5, 2., 3.):
        tests.append((f'atr_{multiple:g}', f'TR / ATR قبلی ≥ {multiple:g}', multiple,
                      bars.relative_range >= multiple, int(bars.relative_range.notna().sum())))
    tests.append(('directional', 'شارپ و بدنه حداقل ۶۰٪ دامنه', 60., bars.directional_sharp, len(bars)))
    rows = []
    for key, label, threshold, mask, samples in tests:
        subset = bars.loc[mask]
        row = dict(key=key, label=label, threshold=threshold, eligible_candles=samples,
            events=len(subset), rate_pct=len(subset) / samples * 100 if samples else None,
            up=int((subset.return_pct > 0).sum()), down=int((subset.return_pct < 0).sum()),
            mean_range_pct=number(subset.range_pct.mean()), mean_body_pct=number(subset.body_pct.mean()),
            mean_efficiency_pct=number(subset.efficiency_pct.mean()))
        for horizon in (15, 30, 60, 240):
            future = subset[f'forward_{horizon}m_pct'].dropna()
            aligned = future * np.sign(subset.loc[future.index, 'return_pct'])
            aligned = aligned.loc[subset.loc[aligned.index, 'return_pct'] != 0]
            row[f'forward_{horizon}m'] = dict(samples=len(aligned), aligned_mean_pct=number(aligned.mean()),
                continuation_pct=float((aligned > 0).mean() * 100) if len(aligned) else None)
        rows.append(row)
    return rows


def distributions(bars):
    edges = [0., .05, .1, .15, .2, .3, .4, .5, .75, 1., 1.5, 2., 3., 5., 10., float('inf')]
    rows = []
    for left, right in zip(edges, edges[1:]):
        subset = bars.loc[(bars.range_pct >= left) & (bars.range_pct < right)]
        rows.append(dict(lower=left, upper=right if math.isfinite(right) else None,
            label=f'{left:g}–{right:g}%' if math.isfinite(right) else f'≥ {left:g}%',
            candles=len(subset), share_pct=len(subset) / len(bars) * 100,
            up=int((subset.return_pct > 0).sum()), down=int((subset.return_pct < 0).sum()),
            mean_body_pct=number(subset.body_pct.mean())))
    return rows


PROFILE_MARKET_COLUMNS = ('candles', 'days', 'mean_range_pct', 'mean_body_pct', 'sharp_rate_pct',
                          'relative_sharp_rate_pct', 'up_rate_pct', 'mean_return_pct')
PROFILE_TRADE_COLUMNS = tuple(f'{basis}_{side}_{metric}' for basis in ('entry', 'exit')
    for side in ('all', 'long', 'short') for metric in ('trades', 'net_profit', 'wins', 'total_fees'))
PROFILE_COLUMNS = ('month', *PROFILE_MARKET_COLUMNS, *PROFILE_TRADE_COLUMNS)


def period_profiles(bars, cohorts, dimensions):
    """Compact, vectorized monthly evidence for recurring calendar groups."""
    profiles = {}
    source = bars.assign(up=(bars.return_pct > 0).astype(float),
                         relative_sharp_numeric=pd.to_numeric(bars.relative_sharp))
    for dimension in dimensions:
        if dimension.key not in ('half', 'weekday', 'hour', 'slot', 'half_weekday', 'half_slot', 'weekday_slot'):
            continue
        keys = ['month', *dimension.columns]
        group = source.groupby(keys, observed=True, sort=True)
        table = group.agg(candles=('range_pct', 'size'), days=('date', 'nunique'),
            mean_range_pct=('range_pct', 'mean'), mean_body_pct=('body_pct', 'mean'),
            sharp_rate_pct=('sharp', 'mean'), relative_sharp_rate_pct=('relative_sharp_numeric', 'mean'),
            up_rate_pct=('up', 'mean'), mean_return_pct=('return_pct', 'mean'))
        for name in ('sharp_rate_pct', 'relative_sharp_rate_pct', 'up_rate_pct'):
            table[name] *= 100
        for basis, frame in cohorts.items():
            for side in ('all', 'long', 'short'):
                selected = frame if side == 'all' else frame.loc[frame.side == side]
                if selected.empty:
                    continue
                selected = selected.assign(won=(selected.profit > 0).astype(int))
                totals = selected.groupby(keys, observed=True, sort=True).agg(
                    trades=('profit', 'size'), net_profit=('profit', 'sum'), wins=('won', 'sum'),
                    total_fees=('fee_paid', lambda values: values.sum() if np.isfinite(values).all() else np.nan))
                table = table.join(totals.rename(columns=lambda key: f'{basis}_{side}_{key}'), how='outer')
        for column in PROFILE_TRADE_COLUMNS:
            if column not in table:
                table[column] = 0.
            elif column.endswith(('trades', 'net_profit', 'wins')):
                table[column] = table[column].fillna(0.)
            # A known empty group has zero fees; unavailable fees of real trades stay missing.
            elif column.endswith('total_fees'):
                prefix = column.removesuffix('total_fees')
                table.loc[table[prefix + 'trades'].eq(0), column] = 0.
        table['candles'] = table.candles.fillna(0)
        table['days'] = table.days.fillna(0)
        records = {}
        for item in table.reset_index()[[*keys, *PROFILE_MARKET_COLUMNS, *PROFILE_TRADE_COLUMNS]].itertuples(index=False, name=None):
            month, group_values = str(item[0]), item[1:len(keys)]
            group_key = '|'.join(map(str, group_values))
            records.setdefault(group_key, []).append([month, *[number(value) for value in item[len(keys):]]])
        profiles[dimension.key] = records
    return dict(columns=list(PROFILE_COLUMNS), dimensions=profiles)


def trade_events_and_conditions(bars, entry_cohort, config, trade_summary, exit_cohort=None):
    """Entry conditions refer only to a complete, immediately preceding window."""
    frame = entry_cohort.copy()
    if frame.empty:
        return [], []
    starts = bars.index.as_unit('ns').asi8
    ends = starts + bars.attrs['minutes'] * 60_000_000_000
    entries = pd.DatetimeIndex(frame.open_time).as_unit('ns').asi8
    indices = np.searchsorted(ends, entries, side='right') - 1
    valid = (indices >= 0)
    clipped = np.maximum(indices, 0)
    valid &= entries - ends[clipped] < bars.attrs['minutes'] * 60_000_000_000
    previous = bars.iloc[clipped]
    shape = np.where(previous.efficiency_pct.to_numpy() >= 60, 'directional', 'wicky')
    frame['prior_sharp'] = np.where(valid, np.where(previous.sharp.to_numpy(), 'sharp', 'ordinary'), 'unknown')
    relative_known = valid & previous.relative_range.notna().to_numpy()
    frame['prior_relative'] = np.where(relative_known,
        np.where(previous.relative_range.to_numpy() >= config.relative_multiple, 'large', 'ordinary'), 'unknown')
    frame['prior_shape'] = np.where(valid & previous.efficiency_pct.notna().to_numpy(), shape, 'unknown')
    frame['duration_hours'] = (frame.close_time - frame.open_time).dt.total_seconds() / 3600
    frame['duration_group'] = pd.cut(frame.duration_hours, [-1, 1, 4, 24, 72, float('inf')],
                                     labels=['0–1h', '1–4h', '4–24h', '1–3d', '>3d']).astype(str)
    labels = {
        'prior_sharp': ('دامنهٔ کندل کامل قبل از ورود', {'sharp': 'شارپ', 'ordinary': 'عادی', 'unknown': 'ناموجود یا فاصلهٔ داده'}),
        'prior_relative': ('TR / ATR کندل کامل قبل از ورود', {'large': 'بالاتر از حد نسبی', 'ordinary': 'پایین‌تر از حد نسبی', 'unknown': 'مرجع ناموجود'}),
        'prior_shape': ('شکل کندل کامل قبل از ورود', {'directional': 'بدنه ≥ ۶۰٪ دامنه', 'wicky': 'بدنه < ۶۰٪ دامنه', 'unknown': 'ناموجود یا تخت'}),
        'duration_group': ('مدت واقعی نگهداری معامله', {})}
    conditions = []
    for field, (title, names) in labels.items():
        rows = []
        for value, selected in frame.groupby(field, observed=True, sort=True):
            rows.append(dict(key=str(value), label=names.get(str(value), str(value)),
                trades={side: trade_summary(selected if side == 'all' else selected.loc[selected.side == side])
                        for side in ('all', 'long', 'short')}))
        conditions.append(dict(key=field, title=title, rows=rows))
    events = []
    keep = ('trade_id', 'side', 'entry_price', 'close_price', 'amount', 'leverage', 'profit', 'fee_paid',
            'reason', 'balance_before', 'balance_after', 'duration_hours', 'prior_sharp', 'prior_relative', 'prior_shape')
    for index, row in frame.iterrows():
        event = {name: row.get(name) for name in keep}
        event.update(open_time=row.open_time.isoformat(), close_time=row.close_time.isoformat(),
            open_local=row.open_time.tz_convert(config.timezone).isoformat(),
            close_local=row.close_time.tz_convert(config.timezone).isoformat(),
            source_row=str(index), margin_return_pct=number(row.profit / row.amount * 100) if row.amount > 0 else None,
            prior_window_time=previous.index[frame.index.get_loc(index)].isoformat() if valid[frame.index.get_loc(index)] else None)
        calendar_fields = ('date', 'month', 'year', 'month_of_year', 'day', 'half', 'weekday', 'hour',
                           'slot', 'week', 'week_of_month', 'session')
        event['entry_calendar'] = {key: row[key] for key in calendar_fields}
        if exit_cohort is not None:
            event['exit_calendar'] = {key: exit_cohort.loc[index, key] for key in calendar_fields}
        events.append(event)
    return events, conditions


def extremes(bars, limit=100):
    rows = []
    for stamp, row in bars.nlargest(limit, 'range_pct').iterrows():
        rows.append(dict(time=stamp.isoformat(), date=row['date'], weekday=int(row.weekday), half=int(row.half),
            open=float(row.open), high=float(row.high), low=float(row.low), close=float(row.close),
            range_pct=float(row.range_pct), body_pct=float(row.body_pct), return_pct=float(row.return_pct),
            efficiency_pct=number(row.efficiency_pct), relative_range=number(row.relative_range),
            volume=number(row.volume), forward_60m_pct=number(row.forward_60m_pct),
            forward_240m_pct=number(row.forward_240m_pct)))
    return rows
