"""Importable native plugin with deterministic stub execution, not trading advice."""
from types import SimpleNamespace

from .author_config import (
    build_strategy_config, is_valid_candidate, canonicalize_candidate,
    CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES,
)


def create_strategy(config):
    return SimpleNamespace(config=config)


def prepare_backtest(config, start=0, end='latest', **options):
    # Real strategies return a BacktestJob backed by BacktestExecution here.
    def run(strategy):
        score = float(strategy.config['span']) + 10
        return dict(score=score, total_profit_percent=score, maximum_drawdown=-1,
                    closed_trades=120, liquidations=0, backtest_days=90,
                    author_metric='portable', prepared_start=str(start))
    return SimpleNamespace(run=run)


def run(tune=None, start=0, end='latest', **options):
    config = build_strategy_config(tune)
    return prepare_backtest(config, start=start, end=end, **options).run(create_strategy(config))
