"""Regenerate the checked-in, bounded search profiles for 15m plugins."""
import importlib
import json
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    focused = {
        'trend_pullback': dict(fast_ema_period=[20, 30], slow_ema_period=[100],
            rsi_confirmation=[50., 55.], pullback_tolerance_atr=[.25, .5],
            stop_atr_mult=[2., 2.5], take_profit_r=[2., 3.]),
        'bb_reversion': dict(bb_period=[20, 30], bb_std_mult=[1.5, 2.],
            rsi_extreme=[35., 40.], max_adx=[25., 30.], stop_atr_mult=[2., 2.5], take_profit_r=[0.]),
        'squeeze_breakout': dict(bb_period=[20], kc_period=[20], kc_atr_mult=[1.5, 2.],
            squeeze_min_bars=[2, 4], breakout_buffer_atr=[0., .1],
            min_volume_ratio=[0., 1.], stop_atr_mult=[2., 2.5]),
    }
    for name, grid in focused.items():
        module = importlib.import_module(name + '_strategy_config')
        # Hold account risk constant in both profiles. Full expands signal and
        # exit hypotheses; account size / leverage do not manufacture a winner.
        full = {k: v for k, v in module.CANONICAL_PARAMETER_DOMAINS.items() if k not in (
            'risk_per_trade', 'max_gross_exposure', 'leverage', 'enable_long', 'enable_short')}
        for profile, values in (('focused', grid), ('full', full)):
            path = root / 'strategies' / name / 'profiles' / f'{name}_{profile}.json'
            path.write_text(json.dumps(values, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
