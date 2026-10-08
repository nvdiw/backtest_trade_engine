"""Compatibility import for strategies.ma.config; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.ma.config")
sys.modules[__name__] = module
