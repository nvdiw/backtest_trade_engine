"""Public opt-in entry point: refuse outputs inside any production campaign."""
from pathlib import Path
import importlib.machinery
import importlib.util
import sys

ROOT=Path(__file__).resolve().parents[2]


def ensure_output_isolation(output,sources):
    target=Path(output).resolve()
    for source in sources:
        source=Path(source).resolve()
        if target==source or source in target.parents:
            raise ValueError('Research output must be outside production campaigns')
    return target


def main():
    output=ROOT/'outputs/phase9b1'
    if '--output-dir' in sys.argv:
        output=Path(sys.argv[sys.argv.index('--output-dir')+1])
    ensure_output_isolation(output,[p.parent for p in ROOT.joinpath('outputs').rglob('auto_state.json')])
    loader=importlib.machinery.SourceFileLoader('phase9b1_entry',str(ROOT/'tools/history/research_phase9b1.pyw'))
    spec=importlib.util.spec_from_loader('phase9b1_entry',loader)
    module=importlib.util.module_from_spec(spec);sys.modules['phase9b1_entry']=module;loader.exec_module(module)
    module.main()


if __name__=='__main__':main()
