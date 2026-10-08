"""Compatibility import for strategies._shared.features; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies._shared.features")
sys.modules[__name__] = module
