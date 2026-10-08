"""Compatibility import for strategies.pulse.features; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.pulse.features")
sys.modules[__name__] = module
