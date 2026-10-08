"""Real BTC 15m smoke optimization, exact replay and separate-period reports."""
import contextlib
import importlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import optimize
    from strategy_adapter import resolve_strategy
    target = ROOT / 'outputs/verification/research_strategies'
    target.mkdir(parents=True, exist_ok=True)
    report = {}
    for name in ('trend_pullback', 'bb_reversion', 'squeeze_breakout'):
        root = target / name
        root.mkdir(parents=True, exist_ok=True)
        adapter = resolve_strategy(name)
        plugin = importlib.import_module(name + '_strategy')
        baseline = plugin.run(start='2025-01-01', end='2025-04-01',
            output_dir=root / 'baseline', write_excel=True, show_chart=False)
        args = ['--strategy', name, '--mode', 'grid', '--profile', 'focused', '--timeframe', '15m',
                '--data-file', str(plugin.DATA_FILE), '--date-policy', 'fixed',
                '--start', '2025-01-01', '--end', '2025-02-01', '--workers', '2',
                '--excel-top', '0', '--output-dir', str(root / 'optimize')]
        with (root / 'optimize.log').open('w', encoding='utf-8') as log, contextlib.redirect_stdout(log):
            optimize.main(args)
        params = adapter.load_tune(root / 'optimize/best_params.json')
        generic = adapter.evaluate(tune=params, start='2025-01-01', end='2025-02-01')
        replay = plugin.run(params, '2025-01-01', '2025-02-01', optimize=False,
            output_dir=root / 'training_replay', write_excel=False, show_chart=False)
        keys = ('closed_trades', 'total_profit_percent', 'maximum_drawdown', 'final_balance')
        for key in keys:
            if generic[key] != replay[key]:
                raise AssertionError(f'{name} exported replay mismatch: {key}')
        oos = plugin.run(params, '2025-02-01', '2025-04-01', optimize=False,
            output_dir=root / 'validation', write_excel=True, show_chart=False)
        report[name] = {'baseline_2025_q1': {k: baseline[k] for k in keys},
            'training_2025_january': {k: generic[k] for k in keys},
            'validation_2025_february_march': {k: oos[k] for k in keys},
            'exported_replay_matches_optimizer': True, 'workers': 2,
            'parameters': params, 'chart_html_file': oos['chart_html_file'],
            'chart_file': oos['chart_file'], 'chart_data_file': oos['chart_data_file']}
        (target / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(name, json.dumps(report[name]['validation_2025_february_march']), flush=True)
    print('Verified all three plugins; reports: ' + str(target), flush=True)


if __name__ == '__main__':
    main()
