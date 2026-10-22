"""Controlled regime sanity check. Artificial data is never profit evidence."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, initialize, dump
from strategies.range_reversion import strategy as plugin


def run():
    directory = CAMPAIGN/'controlled_regimes'
    directory.mkdir(parents=True, exist_ok=True)
    count = 96*365
    shocks = np.random.default_rng(20261021).normal(0, .15, count)
    rows = []
    for regime in ('stationary_range', 'upward_trend', 'range_with_breaks'):
        close = np.full(count, 100.)
        for i in range(1, count):
            center = 100. if regime != 'range_with_breaks' else 100.+(i//(96*60))*8.
            close[i] = (close[i-1] + .004 + shocks[i] if regime == 'upward_trend'
                        else close[i-1] + .03*(center-close[i-1]) + shocks[i])
        opening = np.r_[close[0], close[:-1]]
        times = pd.date_range('2023-01-01', periods=count, freq='15min')
        frame = pd.DataFrame({'Open time': times, 'Open': opening,
            'High': np.maximum(opening, close)+.05, 'Low': np.minimum(opening, close)-.05,
            'Close': close, 'Volume': np.full(count, 100.),
            'Close time': times+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1)})
        path = directory/(regime+'.csv')
        frame.to_csv(path, index=False)
        for model, tune in [('simple_bollinger', {}), ('price_box', {'use_box_entry': True, 'use_reward_filter': True}),
                            ('box_daily_bracket', {'use_box_entry': True, 'use_reward_filter': True,
                                                   'use_daily_range_filter': True, 'take_profit_r': 1.})]:
            result = plugin.run({**tune, 'optimize': True}, 0, count, data_file=path)
            rows.append(dict(regime=regime, model=model,
                **{key: result[key] for key in ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'profit_factor')}))
    pd.DataFrame(rows).to_csv(directory/'comparison.csv', index=False)
    dump(directory/'interpretation.json', {'artificial': True, 'seed': 20261021,
        'purpose': 'Behavioral sanity check under a known generative range/trend process, with the same engine costs. Not real-market OOS, not used to choose parameters.',
        'results': rows})
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == '__main__':
    initialize()
    run()
