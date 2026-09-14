import contextlib
import copy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from optimizer_progress import StageProgress


class StageProgressTests(unittest.TestCase):
    def record(self, candidate='a', objective=None, **metrics):
        return dict(candidate_id=candidate, params={}, objective_score=objective,
                    time_normalized_score=objective, error=None,
                    result=dict(score=42, total_profit_percent=5, closed_trades=metrics.pop('closed_trades', 4),
                                maximum_drawdown=-3, **metrics))

    def test_rejected_results_show_real_metrics_without_promoting(self):
        row = self.record()
        original = copy.deepcopy(row)
        progress = StageProgress(2730, 35)
        progress.observe(row)
        text = progress.render(1, 256, 1.5, 1, 170)
        self.assertIn('return=5.00%', text)
        self.assertIn('raw_score=42.0000', text)
        self.assertIn('trades=4/2730', text)
        self.assertIn('INSUFFICIENT_TRADES', text)
        self.assertIn('best_eligible: none', text)
        self.assertNotIn('n/a', text)
        self.assertEqual(row, original)

    def test_observed_and_eligible_rankings_are_independent(self):
        progress = StageProgress(30, 35)
        progress.observe(self.record('lucky'))
        strong = self.record('strong', objective=10, closed_trades=100)
        strong['result']['total_profit_percent'] = 3
        progress.observe(strong)
        stronger = self.record('stronger', objective=5, closed_trades=100)
        stronger['result']['total_profit_percent'] = 2
        stronger['time_normalized_score'] = 20
        progress.observe(stronger)
        self.assertEqual(progress.best_observed['record']['candidate_id'], 'lucky')
        self.assertEqual(progress.best_eligible['record']['candidate_id'], 'stronger')
        self.assertEqual((progress.eligible, progress.rejected), (2, 1))

    def test_errors_are_not_observed_winners(self):
        progress = StageProgress(30, 35)
        row = self.record()
        row.update(error='ValueError: failed\ninput', result={})
        progress.observe(row)
        text = progress.render(1, 1, 1, 1, 0)
        self.assertIn('errors=1', text)
        self.assertIn('ERROR: ValueError: failed input', text)
        self.assertIn('best_observed_by_return: none', text)
        self.assertIn('raw_score=unavailable', text)
        self.assertEqual(progress.rejected, 0)

    def test_directional_rejections_and_disabled_side(self):
        row = self.record(closed_trades=100, long_trades=1, short_trades=99)
        row['required_directional_trades'] = 30
        progress = StageProgress(30, 35)
        progress.observe(row)
        self.assertEqual(progress.reasons['INSUFFICIENT_DIRECTIONAL_TRADES'], 1)
        disabled = StageProgress(30, 35, {'enable_long': False})
        row['objective_score'] = 42
        disabled.observe(row)
        self.assertEqual(disabled.eligible, 1)
        self.assertFalse(disabled.reasons)

    def test_zero_and_nonfinite_returns_do_not_create_false_winners(self):
        progress = StageProgress(30, 35)
        missing = self.record()
        missing['result']['total_profit_percent'] = float('nan')
        progress.observe(missing)
        self.assertIsNone(progress.best_observed)
        zero = self.record('zero', closed_trades=0)
        zero['result']['total_profit_percent'] = 0
        progress.observe(zero)
        self.assertEqual(progress.best_observed['record']['candidate_id'], 'zero')
        self.assertIn('NO_TRADES', progress.render(2, 2, 1, 2, 0))

    def test_real_stage_resume_displays_saved_and_new_rejections(self):
        args = optimize.build_parser().parse_args(['--workers', '1', '--log-every', '1', '--min-trades', '30'])
        state = dict(config={'strategy': 'ma', 'parameter_grid': {}}, cycle=1, total_evaluations=0)
        candidates = [dict(candidate_id='first', params={}), dict(candidate_id='second', params={})]
        metrics = self.record()['result']
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch('optimize._init_worker'), patch('optimize._maximum_candidate_warmup', return_value=0), \
                 patch('optimize._range_candle_count', return_value=100), \
                 patch('optimize._format_range_bound', side_effect=str), \
                 patch('optimize._write_auto_stage_checkpoint'), contextlib.redirect_stdout(io.StringIO()):
                with patch('optimize._evaluate_candidate', return_value=('first', {}, metrics, .01, None)):
                    optimize._run_auto_stage(args, 1, 'discovery', candidates[:1], 0, 100, {}, root, state, root / 'state.json')
                output = io.StringIO()
                with contextlib.redirect_stdout(output), patch('optimize._evaluate_candidate', return_value=('second', {}, metrics, .01, None)) as evaluate:
                    records, interrupted = optimize._run_auto_stage(args, 1, 'discovery', candidates, 0, 100,
                                                                    {}, root, state, root / 'state.json')
            self.assertEqual(evaluate.call_count, 1)
            self.assertFalse(interrupted)
            self.assertEqual(len(records), 2)
            self.assertTrue(all(row['objective_score'] is None for row in records))
            self.assertIn('eligible=0 rejected=2 errors=0', output.getvalue())
            self.assertIn('best_observed_by_return: first', output.getvalue())
            self.assertIn('INSUFFICIENT_TRADES=2', output.getvalue())


if __name__ == '__main__':
    unittest.main()
