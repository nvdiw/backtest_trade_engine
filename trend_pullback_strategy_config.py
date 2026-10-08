"""Compatibility import for strategies.trend_pullback.config; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.trend_pullback.config")
sys.modules[__name__] = module
