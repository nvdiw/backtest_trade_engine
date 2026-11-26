"""Deterministic MA inputs and execution recording, independent of MA internals."""
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from ma_strategy import ma_strategy
from trade_engine import TradeEngine


def write_candles(path):
    index = np.arange(7000)
    price = 100 + 8 * np.sin(index / 18) + 3 * np.sin(index / 137)
    times = pd.date_range('2025-01-01', periods=len(index), freq='15min')
    high, low = price + 1, price - 1
    high[::211] += 20
    low[::227] -= 20
    pd.DataFrame({'Open time': times,
                  'Close time': times + pd.Timedelta(minutes=15) - pd.Timedelta(milliseconds=1),
                  'Open': price, 'Close': price, 'High': high, 'Low': low,
                  'Volume': np.full(len(times), 100)}).to_csv(path, index=False, lineterminator='\r\n')


BASE = dict(optimize=True, atr_filter=False, volume_filter=False,
            # Archive fixtures intentionally replay the original rounded math.
            indicator_precision='legacy_rounded',
            # Freeze the capture-time switches independently of local defaults.
            scale_enabled=False, rsi_enabled=False,
            monthly_profit_close_filter=False, monthly_loss_close_filter=False,
            # The archived oracle was captured with growth enabled. Keep its
            # input fixed even when the user's current defaults are disabled.
            tactical_balance_auto_growth_filter=True,
            rsi_trade_monthly_filter_on=False, entry_score_threshold=4,
            exit_score_threshold=3, leverage=1, safe_leverage_low=1,
            safe_leverage_med=1, safe_leverage_high=1,
            fee_rate=.0006, slippage_rate=.0002, funding_rate_per_8h=.0001)
CASES = {
    'ordinary': BASE,
    'scale': {**BASE, 'scale_enabled': True, 'scale_in_enabled': True,
              'max_open_trades': 3, 'scale_entry_profit_trigger_pct': .002,
              'scale_entry_loss_trigger_pct': .002, 'profit_scale_entry_filter_enabled': False},
    'monthly': {**BASE, 'monthly_profit_close_filter': True,
                'monthly_loss_close_filter': True, 'monthly_profit_percent_stop_trade': 1,
                'monthly_loss_percent_stop_trade': 1, 'rsi_enabled': True,
                'rsi_trade_monthly_filter_on': True},
    'liquidation': {**BASE, 'leverage': 10, 'safe_leverage_low': 10,
                    'safe_leverage_med': 10, 'safe_leverage_high': 10},
    'directional': {**BASE, 'short_ema_16_period': 20, 'short_ma_50_period': 60},
}


def run_case(path, tune):
    events = []
    with ExitStack() as stack:
        for name in ('open_long', 'open_short', 'close_long', 'close_short',
                     'check_liquidation_long', 'check_liquidation_short'):
            original = getattr(TradeEngine, name)
            def record(engine, *args, _name=name, _original=original, **kwargs):
                position = asdict(args[3]) if 'close_' in _name or 'liquidation_' in _name else None
                result = _original(engine, *args, **kwargs)
                if result is not None and ('liquidation_' not in _name or result['liquidated']):
                    # Copy result lists now: the engine extends them on later settlements.
                    import copy
                    events.append(dict(action=_name, index=args[0], timestamp=str(args[2][args[0]]),
                                       position=position, result=copy.deepcopy(result)))
                return result
            stack.enter_context(patch.object(TradeEngine, name, record))
        result = ma_strategy(tune, start=300, end=7000, research=True, data_file=path)
    return dict(events=events, result=result)


def run_annotations(strategy_function, path, tune, output):
    """Capture detailed entry/exit/scale/liquidation reasons without rendering."""
    captured = {}
    def render(engine, result, parameters, payload):
        captured.update({key: value for key, value in payload.items()
                         if key.endswith(('_points', '_reasons')) or key == 'chart_data'})
    with patch.object(TradeEngine, 'render_result_chart', render):
        strategy_function({**tune, 'optimize': False}, start=300, end=7000,
                          data_file=path, verbose=False, write_trades=False,
                          write_excel=False, chart_file=str(output / 'chart.png'),
                          show_chart=False, output_dir=output)
    return captured
