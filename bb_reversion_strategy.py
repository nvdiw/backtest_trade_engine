"""Compatibility import for strategies.bb_reversion.strategy; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.bb_reversion.strategy")
if __name__ == '__main__':
    from strategies._shared.cli import main
    main('strategies.bb_reversion.strategy')
else:
    sys.modules[__name__] = module
