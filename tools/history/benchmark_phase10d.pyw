"""Fixed real workload: current code, minimal/normal/verbose/debug display only."""
from pathlib import Path
import sys
import types

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))


def main():
    mode,run_id=sys.argv[1:3]
    workers=sys.argv[3] if len(sys.argv)>3 else '1'
    resume='--resume' in sys.argv[4:]
    import optimization_analytics
    original=optimization_analytics.build_report
    if mode=='minimal':
        def quiet(*args,**kwargs):
            kwargs['progress']=None
            return original(*args,**kwargs)
        optimization_analytics.build_report=quiet
    source=(ROOT/'tools/history/benchmark_phase10b.pyw').read_text().replace(
        "ROOT/'outputs/phase10b'/a.run_id", "ROOT/'outputs/phase10d'/a.run_id")
    source=source.replace('    if a.workers > 1:\n        optimize._init_worker = worker_init\n','')
    source=source.replace("'--log-every','0'", "'--log-every','0'" if mode=='minimal' else "'--log-every','10'")
    source=source.replace('    if a.resume:',
        ("    argv += ['--verbose-optimize']\n" if mode=='verbose' else
         "    argv += ['--debug-optimize']\n" if mode=='debug' else '')+'    if a.resume:',1)
    module=types.ModuleType('phase10d_runtime_benchmark')
    module.__file__=str(ROOT/'tools/history/benchmark_phase10b.pyw')
    sys.modules[module.__name__]=module
    exec(compile(source,module.__file__,'exec'),module.__dict__)
    sys.argv=[sys.argv[0],'--strategy','ma','--count','32','--workers',workers,
              '--variant','optimized','--run-id',run_id]
    if resume:sys.argv.append('--resume')
    module.main()


if __name__=='__main__':main()
