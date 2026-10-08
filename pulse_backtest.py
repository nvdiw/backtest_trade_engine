"""Compatibility import for strategies.pulse.backtest; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.backtest")
sys.modules[__name__] = module
