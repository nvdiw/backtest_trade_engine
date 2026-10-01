"""Small deterministic MA/Pulse boundary parity fixture (strategy outputs stubbed)."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import optimize
from tools.benchmark_optimizer_storage import semantic


def capture(strategy, root):
    grid = ({'entry_score_threshold': [6, 7, 8, 9]} if strategy == 'ma'
            else {'stop_atr_mult': [1., 2., 3., 4.]})
    args = optimize.build_parser().parse_args([
        '--strategy', strategy, '--auto', '--auto-tests', '4', '--auto-validation-top', '2',
        '--auto-stress-top', '2', '--auto-final-top', '1', '--auto-cycles', '2',
        '--auto-stress-start', '2025-01-01', '--auto-validation-start', '2025-02-01',
        '--auto-discovery-start', '2025-03-01', '--auto-end', '2025-04-01',
        '--workers', '1', '--log-every', '0', '--excel-top', '0'])
    args.output_dir = str(root)
    trace = []

    def evaluate(index, params, *unused, **kwargs):
        trace.append([index, params])
        score = 10 + float(next(iter(params.values())))
        return index, params, dict(score=score, total_profit_percent=score,
            maximum_drawdown=-2, liquidations=0, closed_trades=18, long_trades=9,
            short_trades=9, long_profit=5, short_profit=5, backtest_days=90,
            strategy_contract_version='pulse_generic_v1'), .01, None

    with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
            patch('optimize._maximum_candidate_warmup', return_value=0), \
            patch('optimize._evaluate_candidate', side_effect=evaluate):
        optimize.run_auto_optimization(args, grid=grid)
        before_resume = semantic(root)
        args.resume = True
        optimize.run_auto_optimization(args, grid=grid)
        after_resume = semantic(root)
    assert before_resume == after_resume
    adapter = optimize._adapter_from_args(args)
    before_resume.update(trace=trace, grid=json.loads((root/'auto_state.json').read_text())['config']['parameter_grid'],
        profiles=adapter.discovered_profiles(), defaults=adapter.default_values(),
        canonical=[adapter.canonicalize_candidate(p, adapter.default_values()) for _, p in trace])
    return before_resume


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        result = {name: capture(name, Path(temp)/name) for name in ('ma', 'pulse')}
    Path(sys.argv[1]).write_text(json.dumps(result, sort_keys=True), encoding='utf-8')
