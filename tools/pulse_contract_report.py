"""Reproduce the migration comparison using the pre-edit local archives.

Run from the repository root. This never selects parameters from later windows.
The archived sources and baseline were captured before implementation.
"""
import importlib.util
import json
import math
from pathlib import Path
import statistics
import sys
import time
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / 'outputs/pulse/contract_migration'


def legacy_plugin():
    # Only profile import validation is skipped: the archived profile domains
    # predate today's JSON files. Frozen config and signal validation are intact.
    source = (OUT / 'legacy_config.py').read_text()
    source = source.replace(
        '    validate_profile_domains(grid, CANONICAL_PARAMETER_DOMAINS, profile_name=path.stem)',
        '    pass  # frozen execution does not consume optimizer profiles')
    cfg = types.ModuleType('_frozen_pulse_config')
    cfg.__file__ = str(ROOT / 'pulse_strategy_config.py')
    sys.modules[cfg.__name__] = cfg
    exec(compile(source, str(OUT / 'legacy_config.py'), 'exec'), cfg.__dict__)
    spec = importlib.util.spec_from_file_location('_frozen_pulse', OUT / 'legacy_pulse.py')
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    plugin.PulseConfig = cfg.PulseConfig
    plugin.build_strategy_config = cfg.build_strategy_config
    plugin.side_value = cfg.side_value
    plugin.DATA_FILE = ROOT / 'data_candle/btc_1m_data_2025_to_2026.csv'
    return plugin


def legal_tune(tune):
    tune = dict(tune)
    shared = tune.get('leverage', 1)
    if shared >= 5:
        tune['trade_amount_percent'] = .2
    for side in ('long', 'short'):
        if (tune.get(side + '_leverage') or shared) >= 5 and tune.get(side + '_trade_amount_percent') is not None:
            tune[side + '_trade_amount_percent'] = .2
    return tune


def main():
    import pulse_strategy as new
    from pulse_strategy_config import PARAMETER_PROFILES
    from strategy_adapter import resolve_strategy
    from strategy_output import portable
    from research_quality import frequency_quality
    old = legacy_plugin()
    rows = json.loads((OUT / 'baseline.json').read_text())
    comparisons = []
    for row in rows:
        tune = legal_tune(row['tune'])
        args = dict(tune={**tune, 'optimize': True}, start=row['start'], end=row['end'])
        updated = new.pulse_strategy(**args)
        identical_config_old = old.pulse_strategy(**args)
        differences = [k for k, v in identical_config_old.items() if updated.get(k) != v]
        comparisons.append({**row, 'updated': portable(updated), 'updated_tune': tune,
            'architecture_differences': differences,
            'quality': frequency_quality(updated, updated['research_quality_policy'])})
    stress = []
    historical = [row for row in rows if row['name'] == 'historical']
    for row in historical:
        for scenario, costs in [('adverse', dict(fee_rate=.0007, slippage_rate=.0002)),
                                ('severe', dict(fee_rate=.001, slippage_rate=.0005))]:
            previous = old.pulse_strategy({**row['tune'], **costs, 'optimize': True}, row['start'], row['end'])
            updated = new.pulse_strategy({**legal_tune(row['tune']), **costs, 'optimize': True}, row['start'], row['end'])
            stress.append(dict(start=row['start'], end=row['end'], scenario=scenario,
                               before=portable(previous), after=portable(updated)))
    benchmarks = []
    for name, tune, start, end in [
        ('default_7d', {}, '2025-01-08', '2025-01-15'),
        ('historical_7d', legal_tune(historical[0]['tune']), '2025-01-08', '2025-01-15'),
        ('historical_90d', legal_tune(historical[0]['tune']), '2025-01-01', '2025-04-01')]:
        tune = {**tune, 'optimize': True}
        args = dict(tune=tune, start=start, end=end)
        methods = {'legacy': lambda: old.pulse_strategy(**args),
                   'generic': lambda: new.pulse_strategy(**args),
                   'evaluation': lambda: resolve_strategy('pulse').evaluate(**args)}
        for fn in methods.values():
            fn()
        samples = {key: [] for key in methods}
        for iteration in range(9):
            keys = list(methods) if iteration % 2 else list(reversed(methods))
            for key in keys:
                started = time.perf_counter()
                methods[key]()
                samples[key].append(time.perf_counter() - started)
        medians = {key: statistics.median(values) for key, values in samples.items()}
        benchmarks.append(dict(case=name, seconds=medians,
            regression_percent=100 * (medians['generic'] / medians['legacy'] - 1),
            evaluations_per_minute=60 / medians['evaluation'], repeats=9,
            samples=samples, cache='warm data/features; serial interleaved medians'))
    search = {k: dict(dimensions=len(v), varying=sum(len(x)>1 for x in v.values()),
                       size=str(math.prod(map(len, v.values())))) for k, v in PARAMETER_PROFILES.items()}
    report = dict(comparisons=comparisons, cost_stress=stress, benchmarks=benchmarks,
                  search_after=search)
    (OUT / 'comparison.json').write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps(dict(benchmarks=benchmarks,
        architecture_differences=[r['architecture_differences'] for r in comparisons]), indent=2))


if __name__ == '__main__':
    main()
