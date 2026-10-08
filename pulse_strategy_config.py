"""Compatibility import for strategies.pulse.config; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.config")
sys.modules[__name__] = module
