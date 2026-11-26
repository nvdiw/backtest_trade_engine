"""Shared date defaults and strategy-owned activity gates for new campaigns."""


def auto_cycle_schedule(args, protocol):
    """Only new automatic campaigns adopt the shared expanding search schedule."""
    if (getattr(args, 'auto', False) and not getattr(args, 'research', False)
            and not getattr(args, 'sealed_holdout', False)
            and int(args.rolling_development_months) >= 36):
        return dict(version=1, months=[12, 18, 36], budget_ratios=[1., .6, .4],
                    anchor_end=protocol['development_end'],
                    reference_range=[protocol['development_start'], protocol['development_end']])
    return None


def auto_cycle_plan(protocol, base_ranges, base_tests, cycle):
    """Derive a cycle from its frozen protocol; never drift with the wall clock."""
    from datetime import datetime
    import calendar
    schedule = protocol.get('cycle_schedule')
    if not schedule:
        return dict(tests=int(base_tests), ranges={k: list(v) for k, v in base_ranges.items()})
    if schedule.get('version') != 1:
        raise ValueError('Unsupported Auto cycle schedule version')
    step = (int(cycle) - 1) % len(schedule['months'])
    months = int(schedule['months'][step])
    end = datetime.fromisoformat(schedule['anchor_end'])
    month_index = end.year * 12 + end.month - 1 - months
    year, month = divmod(month_index, 12)
    month += 1
    start = end.replace(year=year, month=month,
                        day=min(end.day, calendar.monthrange(year, month)[1]))
    bound = start.isoformat(sep=' ') if start.time().isoformat() != '00:00:00' else start.date().isoformat()
    ranges = {k: list(v) for k, v in base_ranges.items()}
    ranges['discovery'] = [bound, schedule['anchor_end']]
    ranges['final'] = list(schedule['reference_range'])
    return dict(version=1, step=step, months=months,
                tests=max(1, round(int(base_tests) * schedule['budget_ratios'][step])), ranges=ranges)


def standard_search_protocol(args):
    """Smart/grid own one start/end interval, independently of campaign dates."""
    if any(getattr(args, name, False) for name in ('auto', 'research', 'sealed_holdout')):
        return None
    args.date_policy = 'fixed'
    protocol = {'policy': 'fixed', 'search_start': args.start, 'search_end': args.end}
    args._date_protocol = protocol
    return protocol


def apply_activity_defaults(args, arguments, strategy_identifier):
    """Resolve activity gates after data inference, never from CLI spelling."""
    if not args.auto or args.resume or getattr(args, '_resume_state', None):
        return
    if any(item.split('=', 1)[0] == '--auto-min-trades-per-day' for item in arguments):
        return
    from strategy_adapter import resolve_strategy
    adapter = getattr(args, '_strategy_adapter', None) or resolve_strategy(strategy_identifier)
    defaults = adapter.optimizer_capability('activity_defaults', {})
    value = defaults.get(args._detected_timeframe, defaults.get('*'))
    if value is not None:
        args.auto_min_trades_per_day = value


def apply_timeframe_defaults(args, arguments):
    if args.date_policy != 'auto' or getattr(args, '_resume_state', None):
        return
    timeframe = getattr(args, '_detected_timeframe', None)
    # Date lengths come from the shared parser defaults, irrespective of strategy
    # or timeframe. Explicit CLI month counts remain authoritative.
    resolved = {}
    if getattr(args, 'auto', False):
        resolved.update(temporal_audit_recent_months=args.rolling_walk_forward_months,
                        temporal_audit_min_months=1, temporal_audit_max_months=3)
    for key, value in resolved.items():
        flag = '--' + key.replace('_', '-')
        if not any(item == flag or item.startswith(flag + '=') for item in arguments):
            setattr(args, key, value)
    if getattr(args, 'auto', False) and not any(item.split('=', 1)[0] == '--temporal-audit-recent-months' for item in arguments):
        args.temporal_audit_recent_months = args.rolling_walk_forward_months
    if getattr(args, 'auto', False) and not any(item.split('=', 1)[0] == '--temporal-audit-max-months' for item in arguments):
        args.temporal_audit_max_months = min(3, args.rolling_walk_forward_months)
    if timeframe == '15m' and args.rolling_development_months + args.rolling_stress_months > 48:
        raise ValueError('15m automatic history (development + Stress) must not exceed 48 months')
