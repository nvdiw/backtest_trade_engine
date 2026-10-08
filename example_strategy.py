"""Compatibility import for strategies.example.strategy; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.example.strategy")
if __name__ == '__main__':
    from strategies._shared.cli import main
    main('strategies.example.strategy')
else:
    sys.modules[__name__] = module
