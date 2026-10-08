"""Compatibility import for strategies.ma.backtest; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.ma.backtest")
sys.modules[__name__] = module
