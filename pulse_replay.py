"""Compatibility import for strategies.pulse.replay; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.replay")
sys.modules[__name__] = module
