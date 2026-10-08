"""Compatibility import for strategies.pulse.logic; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.logic")
sys.modules[__name__] = module
