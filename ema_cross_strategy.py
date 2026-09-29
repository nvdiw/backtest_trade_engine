"""Minimal long-only EMA/SMA crossover; all settlement belongs to the engine."""
from pathlib import Path
import argparse
import json
import numpy as np

from ema_cross_strategy_config import (
    build_strategy_config, load_strategy_tune, is_valid_candidate,
    CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES, STAGED_PHASES,
)
from strategy_contract import HOLD, StrategyDecision
from strategy_workspace import output_session

DATA_FILE = Path(__file__).parent / 'data_candle/btc_15m_data_2018_to_2026.csv'
TIMEFRAME = '15m'
build_runtime_config = build_strategy_config


class EmaCrossStrategy:
    def __init__(self, config):
        self.config = config

    def on_start(self, features):
        self.fast, self.slow = features['fast'], features['slow']

    def on_candle(self, context):
        i = context.index
        if i < 1 or not np.isfinite(self.slow[i - 1]) or not np.isfinite(self.fast[i - 1]):
            yield HOLD
            return
        crossed_up = self.fast[i - 1] <= self.slow[i - 1] and self.fast[i] > self.slow[i]
        crossed_down = self.fast[i - 1] >= self.slow[i - 1] and self.fast[i] < self.slow[i]
        if not context.positions and crossed_up:
            yield StrategyDecision('open', side='long', reason='ema_cross_up',
                allocation=self.config.allocation, leverage=self.config.leverage)
        elif context.positions and crossed_down:
            yield StrategyDecision('close', side='long',
                position_id=context.positions[0].trade_id, reason='ema_cross_down')
        else:
            yield HOLD

    def on_finish(self):
        return {'strategy_name': 'ema_cross_strategy'}


create_strategy = EmaCrossStrategy


def required_indicator_warmup(config):
    return max(5 * config.fast_period, config.slow_period) + 1


def maximum_optimizer_warmup(parameter_grid, base_tune=None):
    config = build_strategy_config(base_tune)
    return max(5 * max(parameter_grid.get('fast_period', [config.fast_period])),
               max(parameter_grid.get('slow_period', [config.slow_period]))) + 1


def prepare_backtest(config, **options):
    from ema_cross_backtest import prepare_ema_cross_backtest
    return prepare_ema_cross_backtest(config, **options)


@output_session
def ema_cross_strategy(tune=None, start=0, end='latest', **options):
    config = build_strategy_config(tune)
    return prepare_backtest(config, start=start, end=end, **options).run(create_strategy(config))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-file', default=str(DATA_FILE))
    parser.add_argument('--timeframe', default='auto')
    parser.add_argument('--start', default='0')
    parser.add_argument('--end', default='latest')
    parser.add_argument('--params-file')
    parser.add_argument('--set', action='append', default=[], metavar='NAME=JSON')
    parser.add_argument('--output-dir', default='outputs/ema_cross/backtest')
    parser.add_argument('--no-excel', action='store_true')
    args = parser.parse_args()
    tune = load_strategy_tune(args.params_file) if args.params_file else {}
    for item in args.set:
        key, value = item.split('=', 1)
        tune[key] = json.loads(value)
    boundary = lambda value: int(value) if value.isdigit() else value
    result = ema_cross_strategy(tune, start=boundary(args.start), end=boundary(args.end),
        data_file=args.data_file, timeframe=args.timeframe, output_dir=args.output_dir,
        write_excel=not args.no_excel)
    from strategy_output import portable
    payload = json.dumps(portable(result), ensure_ascii=False, indent=2)
    destination = Path(args.output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / 'result.json').write_text(payload, encoding='utf-8')
    print(payload)


if __name__ == '__main__':
    main()
