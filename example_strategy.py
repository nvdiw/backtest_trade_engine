"""Reference strategy: intent only; the engine owns fills and all accounting.

Parameters/domains live in example_strategy_config.py; dataset/execution wiring
lives in example_backtest.py. StrategyAdapter discovers the public hooks below.
Indexes are zero-based within the selected backtest window, independent of market.
"""
from pathlib import Path

from strategy_contract import HOLD, StrategyContext, StrategyDecision
from strategy_workspace import output_session
from example_strategy_config import (
    ExampleStrategyConfig, build_strategy_config, load_strategy_tune,
    is_valid_candidate, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES, STAGED_PHASES,
)

DATA_FILE = Path(__file__).resolve().parent / 'data_candle' / 'btc_1m_data_2025_to_2026.csv'
TIMEFRAME = '1m'


class ExampleStrategy:
    def __init__(self, config: ExampleStrategyConfig):
        self.config = config

    def on_start(self, features):
        """Receive prepared read-only features; this example needs none."""
        pass

    def on_candle(self, context: StrategyContext):
        """Receive snapshots; yield intent. The runner fills at the next open."""
        c = self.config
        decision = HOLD
        if not context.positions:
            if context.index == c.open_long_candle:
                decision = StrategyDecision('open', side='long',
                    reason='example_open_long', allocation=c.allocation, leverage=c.leverage)
            elif context.index == c.open_short_candle:
                decision = StrategyDecision('open', side='short',
                    reason='example_open_short', allocation=c.allocation, leverage=c.leverage)
        else:
            # Close the actual snapshot's ID, only on its side's scheduled candle.
            position = context.positions[0]
            if position.side == 'long' and context.index == c.close_long_candle:
                decision = StrategyDecision('close', side='long',
                    position_id=position.trade_id, reason='example_close_long')
            elif position.side == 'short' and context.index == c.close_short_candle:
                decision = StrategyDecision('close', side='short',
                    position_id=position.trade_id, reason='example_close_short')
        yield decision

    def on_finish(self):
        return {'strategy_name': 'example_strategy'}


create_strategy = ExampleStrategy
build_runtime_config = build_strategy_config
build_example_strategy_config = build_strategy_config


def required_indicator_warmup(config):
    return 0


def maximum_optimizer_warmup(parameter_grid, base_tune=None):
    return 0


def prepare_backtest(config, **options):
    from example_backtest import prepare_example_backtest
    return prepare_example_backtest(config, **options)


@output_session
def example_strategy(tune=None, start=0, end='latest', **options):
    """Public entry point uses the same backtest job as StrategyAdapter."""
    config = build_strategy_config(tune)
    return prepare_backtest(config, start=start, end=end, **options).run(create_strategy(config))


if __name__ == '__main__':
    print(example_strategy())


# Legacy imports delegate to lazy, detached config views.
def __getattr__(name):
    if name in {"FULL_PARAM_GRID", "FOCUSED_PARAM_GRID", "LEGACY_FOCUSED_PARAM_GRID", "PARAMETER_PROFILES", "PHASE_A_GRID", "param_grid"}:
        import example_strategy_config as config
        return getattr(config, name)
    raise AttributeError(name)

REQUIRES_PROFILE_SOURCES = True

from example_strategy_config import optimizer_inherited_parameter, optimizer_scope_search
