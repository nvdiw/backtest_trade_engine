"""Pulse requests panels for its configured filters and signal timeframe."""
import numpy as np
from chart_contract import ChartSpec, ChartPanel
from .config import side_value


def chart_spec(cfg, ready, upper, lower, atr, stop, quality, volume):
    overlays = {'Upper channel': np.where(ready, upper, np.nan),
                'Lower channel': np.where(ready, lower, np.nan), 'Active stop': stop}
    for side in ('long', 'short'):
        if cfg.signal_timeframe_minutes or side_value(cfg, side, 'trend_ma_bars'):
            overlays[side + ' trend'] = quality[side + '_trend']
    panels = [ChartPanel('ATR20 SMA', {'atr_sma': np.where(ready, atr, np.nan)}),
              ChartPanel('Volume', {'volume': volume})]
    for key, title, option in (('efficiency', 'Efficiency ratio', 'min_efficiency_ratio'),
                               ('relative_volume', 'Relative volume', 'min_volume_ratio'),
                               ('atr_expansion', 'ATR expansion', 'max_atr_expansion')):
        if any(side_value(cfg, side, option) or (option != 'max_atr_expansion' and side_value(cfg, side, 'entry_score_min'))
               for side in ('long', 'short')):
            panels.append(ChartPanel(title, {key: quality[key]}))
    return ChartSpec(overlays, tuple(panels), notes='Pulse completed-candle signals; revalidated next-open fills. '
        'ATR uses the historical SMA of true range. Open terminal positions are marked to market. All times are UTC.')
