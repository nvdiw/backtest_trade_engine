"""Export an explicitly synthetic UI preview and a read-only existing result."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from optimizer_monthly import calendar_plan, publish, read


def main():
    output = ROOT / 'outputs/ma/monthly_display_20261118'
    protocol = dict(algorithm='smart', initial_balance=1000., demo=True,
                    evaluation_start='2025-11-01', train_months=12, validation_months=3,
                    feedback='evaluation_outcomes_never_used',
                    history_reuse='past_candles_on_frozen_schedule')
    folds = calendar_plan('2025-11-01', '2026-11-01')
    values = [3.2, -1.4, 4.7, 2.1, -3.6, 5.8, 1.9, 0., 3.3, -2.2, 4.1, 2.7]
    for i, (fold, value) in enumerate(zip(folds, values)):
        fold.update(status='no_candidate' if i == 7 else 'completed',
                    result=dict(total_profit_percent=value, maximum_drawdown=-abs(value)-2.5 if i != 7 else 0., closed_trades=15+i if i != 7 else 0),
                    params_sha256=str(i).zfill(64) if i != 7 else None,
                    sealed_at=fold['test'][0] if i != 7 else None,
                    training_result=dict(total_profit_percent=40.+i),
                    validation_result=dict(total_profit_percent=4.+i/3))
    full = output / 'demo_12_months'
    full.mkdir(parents=True, exist_ok=True)
    publish(full, protocol, folds, 'completed', 12)
    partial = output / 'demo_in_progress'
    partial.mkdir(parents=True, exist_ok=True)
    for i, fold in enumerate(folds):
        if i >= 4:
            for key in ('result', 'params_sha256', 'sealed_at', 'training_result', 'validation_result'):
                fold.pop(key, None)
            fold['status'] = 'searching' if i == 4 else 'planned'
    publish(partial, protocol, folds, 'running', 5)
    # Reformat only the already executed September result. Never run a backtest.
    original = ROOT / 'outputs/ma/btc8x5k_20261117'
    if (original / 'final_month_result.json').exists():
        seal = read(original / 'final_selection_seal.json')
        fold = calendar_plan('2026-09-01', '2026-10-01', 15, 3)[0]
        # The original campaign selected on all 18 months; do not fabricate an
        # independent validation split for this historical report.
        fold['train'] = ['2025-03-01 00:00:00', '2026-09-01 00:00:00']
        fold['validation'] = ['2026-09-01 00:00:00', '2026-09-01 00:00:00']
        fold.update(status='completed', result=read(original / 'final_month_result.json'),
                    params_sha256=seal['parameter_sha256'], sealed_at=seal['created_utc'],
                    training_result=seal['training_result'], validation_result=None)
        actual = output / 'existing_september_result'
        actual.mkdir(parents=True, exist_ok=True)
        publish(actual, dict(algorithm='smart', initial_balance=1000.,
                evaluation_start='2026-09-01', historical_base_warning=True,
                legacy_single_month=True, feedback='evaluation_outcomes_never_used'), [fold], 'completed', 1)
    print(output)


if __name__ == '__main__':
    main()
