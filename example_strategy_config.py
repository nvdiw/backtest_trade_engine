"""Compatibility import for strategies.example.config; implementation lives in its package."""
import importlib
import sys

module = importlib.import_module("strategies.example.config")
sys.modules[__name__] = module
