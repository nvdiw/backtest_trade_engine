"""Compatibility import for strategies._shared.backtest; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies._shared.backtest")
sys.modules[__name__] = module
