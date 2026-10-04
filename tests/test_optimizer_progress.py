import contextlib
import copy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from optimizer_progress import StageProgress, log_date, log_time, log_backtest_bound


class StageProgressTests(unittest.TestCase):
    def test_backtest_bounds_show_actual_data_range_and_preserve_intraday_times(self):
        self.assertEqual(log_backtest_bound('2025-01-01T00:00:00+00:00'), '2025-01-01')
        self.assertEqual(log_backtest_bound('2025-01-01T12:30:00+00:00'), '2025-01-01 12:30')
        progress = StageProgress(30, 35, start='2020-01-01', end='2020-02-01')
        row = self.record()
        row['result'].update(backtest_start='2025-01-01T12:30:00+00:00',
                             backtest_end_exclusive='2025-01-02T16:45:00+00:00')
        progress.observe(row)
        text = progress.render(1, 1, 1, 1, 0)
        self.assertIn('Backtest Start: 2025-01-01 12:30', text)
        self.assertIn('Backtest End: 2025-01-02 16:45 (exclusive)', text)
        self.assertNotIn('2020-01-01', text)
        self.assertEqual(text.count('Current Score'), 1)

    def test_verbose_log_every_controls_test_blocks_and_includes_last_test(self):
        for frequency, shown in ((0, []), (1, ['a', 'b', 'c']), (2, ['b', 'c'])):
            args = optimize.build_parser().parse_args(['--workers', '1', '--log-every', str(frequency), '--verbose-optimize'])
            state = dict(config={'strategy': 'ma', 'parameter_grid': {}}, cycle=1, total_evaluations=0)
            candidates = [dict(candidate_id=name, params={}) for name in ('a', 'b', 'c')]
            metrics = self.record()['result']
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                output = io.StringIO()
                with patch('optimize._init_worker'), patch('optimize._maximum_candidate_warmup', return_value=0), \
                     patch('optimize._range_candle_count', return_value=100), \
                     patch('optimize._format_range_bound', side_effect=str), \
                     patch('optimize._write_auto_stage_checkpoint'), \
                     patch('optimize._evaluate_candidate', side_effect=lambda cid, params, *a: (cid, params, metrics, .01, None)), \
                     contextlib.redirect_stdout(output):
                    optimize._run_auto_stage(args, 1, 'discovery', candidates, '2025-01-01', '2025-02-01',
                                             {}, root, state, root / 'state.json')
                for name in ('a', 'b', 'c'):
                    self.assertEqual(f'Test {name} |' in output.getvalue(), name in shown)
                self.assertEqual(state['total_evaluations'], 3)

    def test_worker_timing_and_readable_test_result(self):
        evaluation = ('a', {}, {'total_profit_percent': -2, 'total_profit': -20,
                               'maximum_drawdown': -3, 'closed_trades': 100}, .25, None)
        timed = optimize._timed_auto_evaluation(lambda: evaluation)
        self.assertEqual(timed[:5], evaluation)
        self.assertLessEqual(timed[5], timed[6])
        self.assertTrue(timed[5].endswith('+00:00'))
        row = self.record(objective=1, closed_trades=100)
        row.update(result=evaluation[2], duration=.25,
                   evaluation_started_at=timed[5], evaluation_finished_at=timed[6])
        progress = StageProgress(30, 35)
        progress.observe(row)
        text = progress.render_test(1, 10)
        for part in ('LOSS', '-2.00%', 'Net -20.00 $', log_time(timed[5]),
                     log_time(timed[6]), 'Duration 0.250s', 'ELIGIBLE'):
            self.assertIn(part, text)
        self.assertEqual(progress.losing, 1)

    def test_failed_worker_evaluation_keeps_timestamps(self):
        with patch('optimize._adapter_from_spec', side_effect=ValueError('bad input')):
            timed = optimize._timed_auto_evaluation(optimize._evaluate_candidate,
                                                     'broken', {}, {}, 0, 100)
        self.assertIsNone(timed[2])
        self.assertIn('bad input', timed[4])
        self.assertLessEqual(timed[5], timed[6])

    def test_four_metrics_track_independent_winners_and_ignore_errors(self):
        progress = StageProgress(30, 35, start='2025-01-01T00:00:00+00:00',
                                 end='2026-02-23 12:30:00')
        first = self.record('score-winner')
        first['result'].update(score=90, total_profit_percent=-5)
        second = self.record('profit-winner', objective=1, closed_trades=100)
        second['result'].update(score=20, total_profit_percent=12)
        progress.observe(first)
        progress.observe(second)
        self.assertEqual(progress.best_score['record']['candidate_id'], 'score-winner')
        self.assertEqual(progress.best_observed['record']['candidate_id'], 'profit-winner')
        text = progress.render_test(2, 3)
        for label in ('Current Score', 'Current Profit', 'Best Score', 'Best Profit'):
            self.assertIn(label, text)
        for value in ('90.0000', '20.0000', '+12.00%', 'Start: 2025-01-01', 'End: 2026-02-23'):
            self.assertIn(value, text)
        self.assertNotIn('T00:00:00', text)
        failed = self.record('failed')
        failed.update(error='bad', result={'score': 999, 'total_profit_percent': 999})
        progress.observe(failed)
        self.assertEqual(progress.best_score['record']['candidate_id'], 'score-winner')
        self.assertEqual(progress.best_observed['record']['candidate_id'], 'profit-winner')

    def test_date_display_preserves_indices_and_missing_values(self):
        self.assertEqual(log_date('2025-01-01T23:59:59+00:00'), '2025-01-01')
        self.assertEqual(log_date(300), '300')
        self.assertEqual(log_date(None), '-')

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
        self.assertIn('+5.00%', text)
        self.assertIn('42.0000', text)
        self.assertIn('Trades: 4 / 2730', progress.render_test(1, 256))
        self.assertIn('INSUFFICIENT_TRADES', text)
        self.assertIn('Best Eligible: -', text)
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
        self.assertIn('Best Profit test: -', text)
        self.assertIn('Current Score :            -', text)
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
        args = optimize.build_parser().parse_args(['--workers', '1', '--log-every', '1', '--min-trades', '30', '--verbose-optimize'])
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
            self.assertTrue(all(row['evaluation_started_at'] for row in records))
            self.assertTrue(all(row['evaluation_finished_at'] for row in records))
            self.assertTrue(all(row['objective_score'] is None for row in records))
            self.assertIn('eligible=0 rejected=2 errors=0', output.getvalue())
            self.assertIn('Best Profit test: first', output.getvalue())
            self.assertIn('INSUFFICIENT_TRADES=2', output.getvalue())


if __name__ == '__main__':
    unittest.main()
