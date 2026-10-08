"""Compatibility import for strategies._shared.lifecycle; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies._shared.lifecycle")
sys.modules[__name__] = module
