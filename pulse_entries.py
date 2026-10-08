"""Compatibility import for strategies.pulse.entries; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.entries")
sys.modules[__name__] = module
