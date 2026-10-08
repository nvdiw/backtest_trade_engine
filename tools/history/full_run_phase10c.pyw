"""Same real Auto workload, frozen old report versus current reporting only."""
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import types

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
variant, run_id = sys.argv[1:3]
resume = '--resume' in sys.argv[3:]
if variant == 'before':
    loader=importlib.machinery.SourceFileLoader('old_analytics',str(ROOT/'outputs/phase10c/baseline_analytics.pyw'))
    spec=importlib.util.spec_from_loader(loader.name,loader)
    old=importlib.util.module_from_spec(spec); loader.exec_module(old)
    loader=importlib.machinery.SourceFileLoader('old_persistence',str(ROOT/'outputs/phase10c/baseline_persistence.pyw'))
    spec=importlib.util.spec_from_loader(loader.name,loader)
    persistence=importlib.util.module_from_spec(spec);loader.exec_module(persistence)
    old.load_candidates=persistence.load_candidates
    old.export_candidates=persistence.export_candidates
    import optimization_analytics
    optimization_analytics.build_report=old.build_report
source=(ROOT/'tools/history/benchmark_phase10b.pyw').read_text().replace(
    "ROOT/'outputs/phase10b'/a.run_id", "ROOT/'outputs/phase10c/full_runs'/a.run_id")
source=source.replace('        def timed(*args, **kwargs):',
    "        @__import__('functools').wraps(function)\n        def timed(*args, **kwargs):")
module=types.ModuleType('phase10c_full_benchmark')
module.__file__=str(ROOT/'tools/history/benchmark_phase10b.pyw')
sys.modules[module.__name__]=module
exec(compile(source,module.__file__,'exec'),module.__dict__)
sys.argv=[sys.argv[0],'--strategy','ma','--count','128','--workers','1','--variant','optimized','--run-id',run_id,'--diagnostics']
if resume: sys.argv.append('--resume')
module.main()
