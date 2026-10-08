"""Compatibility import for strategies.pulse.diagnostics; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.diagnostics")
sys.modules[__name__] = module
