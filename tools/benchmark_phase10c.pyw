"""Frozen reporting replay; never executes or rewrites original campaigns."""
import cProfile
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import time
import pstats
import hashlib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

def main():
    variant, strategy = sys.argv[1:3]
    target = ROOT / 'outputs/phase10c' / strategy
    if not target.exists():
        source = ROOT / 'outputs/phase10b' / ('optimized_ma_representative_plain_1' if strategy == 'ma' else 'optimized_pulse_representative_1')
        if strategy == 'archive': source = ROOT / 'outputs/ma/optimize/2026_10_01_no_monthly_v2'
        target.mkdir(parents=True)
        for name in ('auto_state.json', 'campaign_config.json', 'research_manifest.json', 'hall_of_fame.json', 'best_params.json', 'metrics.json', 'compute_budget.json'):
            if (source / name).exists(): shutil.copy2(source / name, target / name)
        if strategy == 'archive':
            # A declared, bounded partition of a completed archive, not a full-run claim.
            for cycle in sorted((source/'cycles').glob('cycle_*'))[:3]:
                shutil.copytree(cycle, target / 'cycles' / cycle.name)
            (target/'hall_of_fame.json').write_text('[]')
        else: shutil.copytree(source / 'cycles', target / 'cycles')
    if variant == 'before':
        loader = importlib.machinery.SourceFileLoader('baseline_analytics', str(ROOT / 'outputs/phase10c/baseline_analytics.pyw'))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        loader = importlib.machinery.SourceFileLoader('baseline_persistence', str(ROOT / 'outputs/phase10c/baseline_persistence.pyw'))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        persistence = importlib.util.module_from_spec(spec)
        loader.exec_module(persistence)
        module.load_candidates = persistence.load_candidates
        module.export_candidates = persistence.export_candidates
    else:
        import optimization_analytics as module
    times = {}
    def protected():
        paths = [*target.glob('cycles/cycle_*/*'), *[target/name for name in ('auto_state.json', 'hall_of_fame.json','best_params.json','campaign_config.json')]]
        return {str(path.relative_to(target)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths if path.is_file()}
    original_hashes = protected()
    for name in ('load_candidates', 'export_candidates', 'parameter_analysis', 'direction_leaders', 'pareto_frontier', 'rejection_funnel'):
        original = getattr(module, name)
        def measured(*args, _name=name, _fn=original, **kwargs):
            began = time.perf_counter()
            value = _fn(*args, **kwargs)
            times[_name] = time.perf_counter() - began
            if _name == 'load_candidates': times['evaluation_rows'] = len(value[0])
            return value
        setattr(module, name, measured)
    from openpyxl.workbook.workbook import Workbook
    original_save = Workbook.save
    def save(self, *args, **kwargs):
        began = time.perf_counter()
        result = original_save(self, *args, **kwargs)
        times['xlsx_save'] = time.perf_counter() - began
        return result
    Workbook.save = save
    import pandas as pd
    original_enter, original_exit = pd.ExcelWriter.__enter__, pd.ExcelWriter.__exit__
    def enter(self):
        self._benchmark_started = time.perf_counter()
        return original_enter(self)
    def exit(self, *args):
        times['xlsx_build'] = time.perf_counter()-self._benchmark_started
        return original_exit(self, *args)
    pd.ExcelWriter.__enter__, pd.ExcelWriter.__exit__ = enter, exit
    profile = cProfile.Profile()
    began = time.perf_counter()
    if '--profile' in sys.argv: profile.enable()
    output = module.build_report(target)
    profile.disable()
    times['total'] = time.perf_counter() - began
    times['output'] = str(output)
    times['xlsx_bytes'] = (output / 'report/optimization_report.xlsx').stat().st_size
    with zipfile.ZipFile(output / 'report/optimization_report.xlsx') as book:
        names = book.namelist()
        times['sheets'] = sum(name.startswith('xl/worksheets/sheet') and name.endswith('.xml') for name in names)
        times['charts'] = sum(name.startswith('xl/charts/chart') and name.endswith('.xml') for name in names)
        times['tables'] = sum(name.startswith('xl/tables/table') and name.endswith('.xml') for name in names)
    times['production_hashes_unchanged'] = original_hashes == protected()
    times['profiled'] = '--profile' in sys.argv
    times['code_sha256'] = hashlib.sha256((ROOT/'optimization_analytics.py').read_bytes()+(ROOT/'analytics_dashboard.py').read_bytes()).hexdigest() if (ROOT/'analytics_dashboard.py').exists() else None
    destination = ROOT / 'outputs/phase10c' / f'{strategy}_{variant}_{time.time_ns()}.json'
    destination.write_text(json.dumps(times, indent=2))
    if '--profile' in sys.argv:
        with (ROOT / 'outputs/phase10c' / f'{strategy}_{variant}_profile.txt').open('w') as handle:
            pstats.Stats(profile, stream=handle).sort_stats('cumulative').print_stats(30)
    print(json.dumps(times), flush=True)

if __name__ == '__main__': main()
