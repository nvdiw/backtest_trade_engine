"""Compatibility import for strategies.pulse.reason_text; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.reason_text")
sys.modules[__name__] = module
