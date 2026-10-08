"""Compatibility import for strategies._shared.cli; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies._shared.cli")
sys.modules[__name__] = module
