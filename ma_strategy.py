"""Compatibility import for strategies.ma.strategy; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.ma.strategy")
if __name__ == '__main__':
    module.main()
else:
    sys.modules[__name__] = module
