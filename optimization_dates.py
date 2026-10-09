"""Shared date defaults and strategy-owned activity gates for new campaigns."""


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
