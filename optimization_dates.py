"""Timeframe-owned defaults for new automatic campaigns only."""


def apply_timeframe_defaults(args, arguments):
    if args.date_policy != 'auto' or getattr(args, '_resume_state', None):
        return
    timeframe = getattr(args, '_detected_timeframe', None)
    defaults = {'1m': {'rolling_development_months': 12, 'rolling_validation_months': 3},
                '15m': {'rolling_development_months': 36, 'rolling_validation_months': 6}}
    for key, value in defaults.get(timeframe, {}).items():
        flag = '--' + key.replace('_', '-')
        if not any(item == flag or item.startswith(flag + '=') for item in arguments):
            setattr(args, key, value)
    if timeframe == '15m' and args.rolling_development_months + args.rolling_stress_months > 48:
        raise ValueError('15m automatic history (development + Stress) must not exceed 48 months')
