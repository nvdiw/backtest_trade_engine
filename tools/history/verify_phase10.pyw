"""Run regression including explicit fingerprint-isolated research tests."""
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))


def main():
    loader=unittest.TestLoader();suite=loader.discover(str(ROOT/'tests'),top_level_dir=str(ROOT))
    for name in ('test_phase9_research','test_phase9b1_research','test_phase9b2_research','test_phase10_research','test_phase10b_runtime','test_phase10c_analytics','test_phase10d_live_ux','test_phase10e_export','test_phase11_contract'):
        source=importlib.machinery.SourceFileLoader(name,str(ROOT/'tests'/f'{name}.pyw'))
        spec=importlib.util.spec_from_loader(name,source);module=importlib.util.module_from_spec(spec)
        sys.modules[name]=module;source.exec_module(module);suite.addTests(loader.loadTestsFromModule(module))
    result=unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(not result.wasSuccessful())


if __name__=='__main__':main()
