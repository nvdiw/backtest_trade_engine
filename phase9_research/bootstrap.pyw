"""Explicit loader: production recursively fingerprints only .py sources.

Keeping these research-only scripts in .pyw avoids changing that existing
campaign contract. The research CLI fingerprints all scripts here separately.
"""
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import types


def load():
    if 'phase9_research.evidence' in sys.modules:
        return
    root=Path(__file__).resolve().parent
    package=types.ModuleType('phase9_research')
    package.__path__=[str(root)]
    package.__file__=str(root/'__init__.pyw')
    sys.modules['phase9_research']=package
    for name in ('evidence','regions'):
        identifier='phase9_research.'+name
        loader=importlib.machinery.SourceFileLoader(identifier,str(root/(name+'.pyw')))
        spec=importlib.util.spec_from_loader(identifier,loader)
        module=importlib.util.module_from_spec(spec)
        sys.modules[identifier]=module
        loader.exec_module(module)


load()
