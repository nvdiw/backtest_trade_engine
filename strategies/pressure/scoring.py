"""Weighted entry quality and exit pressure on completed candles."""

from chart_contract import scored_decision


ENTRY_COMPONENTS = {
    'compression': 'کیفیت فشردگی',
    'breakout': 'قدرت و محل بسته‌شدن شکست',
    'retest': 'ماندگاری شکست در ریتست',
    'taker_flow': 'سهم تیکر در جهت معامله',
    'relative_volume': 'حجم نسبی شکست',
}
EXIT_COMPONENTS = {
    'inside_box': 'بازگشت به داخل محدوده',
    'stall': 'کمبود پیشروی پس از ورود',
    'giveback': 'پس‌دادن سود از بهترین کلوز',
}


def normalized_weights(rules, phase, components):
    weights = {name: getattr(rules, f'{phase}_weight_{name}') for name in components}
    total = sum(weights.values())
    return {name: 100. * value / total for name, value in weights.items() if value}


def unit(value):
    return max(0., min(1., value))


def entry_quality(signal, rules, refinements, retention):
    quality = {
        'compression': unit(1 - .5 * (signal['box_width_atr'] / rules.max_box_width_atr
                                     + signal['box_efficiency'] / rules.max_box_efficiency)),
        'breakout': .5 * (unit(signal['breakout_atr'] / (2 * rules.min_breakout_atr))
                         + signal['breakout_close_location']),
        'retest': unit(retention),
    }
    share = signal['taker_buy_share']
    if share is not None:
        quality['taker_flow'] = share if signal['side'] == 'long' else 1 - share
    relative = signal.get('breakout_relative_volume')
    if relative is not None:
        quality['relative_volume'] = unit(relative / refinements.entry_relative_volume_full)
    return quality


def exit_pressure(edge_distance, invalidation_distance, gain_r, peak_r):
    return {
        'inside_box': unit(-edge_distance / invalidation_distance),
        'stall': unit(1 - peak_r),
        'giveback': unit(peak_r - gain_r) if peak_r >= .5 else 0.,
    }


def weighted_points(weights, qualities):
    return {name: float(weight * qualities.get(name, 0.)) for name, weight in weights.items()}


def weighted_decision(kind, label, points, weights, threshold, components):
    return scored_decision(kind, label, sum(points.values()), threshold, (
        (name, f'{components[name]}، حداکثر {weights[name]:.1f} امتیاز', point)
        for name, point in points.items()))
