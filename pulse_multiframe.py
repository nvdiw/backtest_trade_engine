"""Compatibility import for strategies.pulse.multiframe; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.multiframe")
sys.modules[__name__] = module
