"""Compatibility import for strategies.squeeze_breakout.strategy; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.squeeze_breakout.strategy")
if __name__ == '__main__':
    from strategies._shared.cli import main
    main('strategies.squeeze_breakout.strategy')
else:
    sys.modules[__name__] = module
