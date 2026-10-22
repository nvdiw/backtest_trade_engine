"""Freeze one candidate before reading the sealed 2026 holdout, then report."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, VERIFY, initialize, dump, sha, audit_engine
from tools.research.range_evaluate import evaluate, regime_labels, WINDOWS
from strategies.range_reversion import strategy as plugin
from strategy_output import portable


def finalize(stage, seed, params_file=None):
    directory = CAMPAIGN/'final'
    directory.mkdir(parents=True, exist_ok=True)
    selection = directory/'selection_before_holdout.json'
    candidate_path = Path(params_file) if params_file else CAMPAIGN/f'stage_{stage:02d}'/f'seed_{seed}'/'best_params.json'
    if not selection.exists():
        tune = asdict(plugin.build_strategy_config(json.loads(candidate_path.read_text(encoding='utf-8'))))
        dump(directory/'selected_params.json', tune)
        dump(selection, {'stage': stage, 'seed': seed, 'candidate_file': str(candidate_path),
            'selection_type': 'adaptive_development_candidate' if params_file else 'optimizer_winner',
            'parameter_sha256': sha(directory/'selected_params.json'),
            'code_sha256': {str(path.relative_to(ROOT)): sha(path) for path in (ROOT/'strategies/range_reversion').glob('*.py')},
            'holdout': WINDOWS['holdout'],
            'scenarios_predeclared_before_holdout': ['selected_base_cost', 'selected_double_cost', 'simple_baseline_comparison'],
            'cost_stress': 'Double fee, slippage and funding proxy; parameters/signals remain frozen.',
            'acceptance': 'Positive selected net return, drawdown <=15%, >=30 closed range entries, range PF>=1.2, positive doubled-cost return. Also inspect seed consistency and development neighborhood.',
            'no_further_tuning_on_this_holdout': True})
    frozen = json.loads(selection.read_text(encoding='utf-8'))
    if (stage, seed) != (frozen['stage'], frozen['seed']):
        raise ValueError('Candidate already frozen; do not re-select using the holdout')
    for path, expected in frozen['code_sha256'].items():
        if sha(ROOT/path) != expected:
            raise ValueError('Strategy code changed after final selection')
    if sha(directory/'selected_params.json') != frozen['parameter_sha256']:
        raise ValueError('Final parameters changed after holdout selection')
    tune = json.loads((directory/'selected_params.json').read_text(encoding='utf-8'))
    labels = regime_labels()
    baseline = json.loads((CAMPAIGN/'stage_01/seed_11/best_params.json').read_text(encoding='utf-8'))
    costs = {key: tune[key]*2 for key in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h')}
    scenarios = {}
    for name, parameters in [('selected_base_cost', tune), ('selected_double_cost', {**tune, **costs}),
                             ('simple_baseline_comparison', baseline)]:
        target = directory/(name+'.json')
        scenarios[name] = (json.loads(target.read_text(encoding='utf-8')) if target.exists()
                           else evaluate(parameters, *WINDOWS['holdout'], labels, target))
    base, stress = scenarios['selected_base_cost'], scenarios['selected_double_cost']
    group = base['regime_groups'].get('range', {})
    checks = {'holdout_net_positive': base['total_profit_percent'] > 0,
        'holdout_drawdown_at_most_15': abs(base['maximum_drawdown']) <= 15,
        'holdout_range_at_least_30_trades': group.get('trades', 0) >= 30,
        'holdout_range_profit_factor_at_least_1_2': (group.get('profit_factor') or 0) >= 1.2,
        'double_cost_net_positive': stress['total_profit_percent'] > 0}
    conclusion = ('آزمون نهایی این نسخه در دورهٔ رزروشده و سناریوی دوبرابر هزینه مثبت بود؛ '
                  'معیارهای عددی نهایی عبور کردند. این نتیجه به همین داده، دوره و مدل هزینه محدود است.'
                  if all(checks.values()) else
                  'نسخهٔ انتخاب‌شده هنوز همهٔ معیارهای سوددهی قوی در رنج را پاس نکرده است. '
                  'بهبود نسبت به نسخهٔ ساده را باید از اثبات یک مزیت پایدار جدا دانست؛ این نسخه برای استفادهٔ واقعی تأیید نشده است.')
    dump(CAMPAIGN/'final_evaluation.json', dict(stage=stage, seed=seed, checks=checks,
        strong_holdout_checks_pass=all(checks.values()), conclusion_fa=conclusion, scenarios=scenarios))
    command = [sys.executable, '-B', '-m', 'strategies.range_reversion',
        '--params-file', str(directory/'selected_params.json'), '--start', WINDOWS['holdout'][0],
        '--end', WINDOWS['holdout'][1], '--no-show-chart', '--output-dir', str(directory/'backtest'),
        '--result-json', str(directory/'normal_run_result.json'),
        '--runtime-events', str(directory/'runtime_events.jsonl')]
    if not (directory/'normal_run_result.json').exists():
        with (VERIFY/'final_normal_reports.log').open('w', encoding='utf-8') as stream:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError('Final common CLI report failed; inspect final_normal_reports.log')
    normal = json.loads((directory/'normal_run_result.json').read_text(encoding='utf-8'))
    keys = ('final_balance', 'total_profit_percent', 'maximum_drawdown', 'closed_trades')
    parity = {key: dict(optimizer=base[key], normal=normal[key], equal=base[key] == normal[key]) for key in keys}
    dump(directory/'normal_optimizer_parity.json', parity)
    if not all(value['equal'] for value in parity.values()):
        raise AssertionError('Financial output changed between report and optimizer mode')
    audit_engine()
    print(json.dumps(portable({'stage': stage, 'seed': seed, 'checks': checks,
                      'base_profit': base['total_profit_percent'], 'stress_profit': stress['total_profit_percent'],
                      'range': group}), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=int, required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--params-file', type=Path)
    args = parser.parse_args()
    initialize()
    finalize(args.stage, args.seed, args.params_file)
