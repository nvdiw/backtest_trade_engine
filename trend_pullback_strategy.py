"""Compatibility import for strategies.trend_pullback.strategy; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.trend_pullback.strategy")
if __name__ == '__main__':
    from strategies._shared.cli import main
    main('strategies.trend_pullback.strategy')
else:
    sys.modules[__name__] = module
