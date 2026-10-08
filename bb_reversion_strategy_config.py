"""Compatibility import for strategies.bb_reversion.config; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.bb_reversion.config")
sys.modules[__name__] = module
