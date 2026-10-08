"""Compatibility import for strategies.squeeze_breakout.config; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.squeeze_breakout.config")
sys.modules[__name__] = module
