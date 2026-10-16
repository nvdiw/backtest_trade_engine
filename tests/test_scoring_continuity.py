import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import optimize
from backtest_execution import BacktestExecution
from equity_path import EquityPath
from optimizer_neighborhood import parameter_neighbors, neighbor_evidence
from strategy_adapter import resolve_strategy
from strategy_scoring import objective_breakdown
from tests.test_optimizer_economic_targets import result


class ContinuousScoringTests(unittest.TestCase):
    def test_qualification_boundary_has_no_search_score_jump(self):
        threshold = math.expm1(math.log(1.9) / 12)
        low, high = [objective_breakdown(result(r), 80.) for r in (threshold - 1e-7, threshold + 1e-7)]
        self.assertFalse(low['economic_qualified'])
        self.assertTrue(high['economic_qualified'])
        self.assertLess(abs(high['objective_score'] - low['objective_score']), .01)
        self.assertGreater(high['qualification_score'], low['qualification_score'])

    def test_five_and_eight_percent_thresholds_are_smooth(self):
        for threshold in (.05, .08):
            a, b = [objective_breakdown(result(r), 80.) for r in (threshold - 1e-7, threshold + 1e-7)]
            self.assertLess(abs(a['objective_score'] - b['objective_score']), .01)

    def test_time_under_water_uses_sampled_elapsed_time_and_unrecovered_end(self):
        path = EquityPath(100)
        for day, equity in ((0,100),(1,90),(2,95),(3,100),(4,90),(10,90)):
            path.observe(day * 86400, equity)
        m = path.summary()
        self.assertTrue(m['equity_path_observed'])
        self.assertEqual(m['drawdown_duration_days'], 7.)
        self.assertEqual(m['unrecovered_drawdown_days'], 7.)
        self.assertAlmostEqual(m['underwater_time_ratio'], .8)
        self.assertAlmostEqual(m['mean_underwater_depth_percent'], 7.5)
        with self.assertRaises(ValueError):
            path.observe(5 * 86400, 100)

    def test_unknown_path_is_not_reported_as_zero_days(self):
        self.assertIsNone(EquityPath(100).summary()['drawdown_duration_days'])

    def test_market_clock_resolution_does_not_change_elapsed_days(self):
        labels = ['2026-01-01', '2026-01-02', '2026-01-03']
        dates = pd.to_datetime(labels, utc=True)
        for unit in ('ns', 'us', 'ms'):
            with self.subTest(unit=unit):
                engine = BacktestExecution(first_balance=100, funding_rate_per_8h=0,
                                           optimize=True, verbose=False)
                engine.start_account(100)
                with patch('backtest_execution.pd.to_datetime', return_value=dates.as_unit(unit)):
                    engine.bind_market_clock(dict(open_times=labels[:1], close_times=labels[1:]))
                engine.observe_equity_time(labels[1], 90)
                engine.observe_equity_time(labels[2], 100)
                self.assertEqual(engine._equity_clock[labels[1]] - engine._equity_clock[labels[0]], 86400)
                metrics = engine.equity_path.summary()
                self.assertEqual(metrics['drawdown_duration_days'], 2.)
                self.assertEqual(metrics['underwater_time_ratio'], .5)

    def test_missing_timestamps_never_create_a_fake_elapsed_duration(self):
        engine = BacktestExecution(first_balance=100, funding_rate_per_8h=0,
                                   optimize=True, verbose=False)
        engine.start_account(100)
        engine.bind_market_clock(dict(open_times=[None], close_times=[pd.NaT]))
        self.assertEqual(engine._equity_clock, {})
        engine.observe_equity_time(None, 90)
        engine.observe_equity_time(pd.NaT, 90)
        self.assertEqual(engine.equity_path.marks, 0)
        self.assertIsNone(engine.equity_path.summary()['drawdown_duration_days'])

    def test_longer_drawdown_penalizes_same_profit_and_maximum_drawdown(self):
        scores = [objective_breakdown(result() | dict(equity_path_observed=True,
            drawdown_duration_days=days, underwater_time_ratio=.8, mean_underwater_depth_percent=3), 80.)
            for days in (1,30,90,180)]
        self.assertEqual([r['objective_score'] for r in scores], sorted([r['objective_score'] for r in scores], reverse=True))

    def test_consecutive_losses_penalized_at_same_return_and_risk(self):
        grouped = result([.08] * 30 + [-.01] * 6)
        spread = result(([.08] * 5 + [-.01]) * 6)
        a,b = [objective_breakdown(r, 80.) for r in (grouped, spread)]
        self.assertEqual(a['economic_qualified'], b['economic_qualified'])
        self.assertEqual(a['monthly_loss_streak'], 6)
        self.assertEqual(b['monthly_loss_streak'], 1)
        self.assertGreater(b['objective_score'], a['objective_score'])

    def test_neighbors_change_only_one_axis_and_are_valid(self):
        adapter = resolve_strategy('ma')
        params = adapter.default_values()
        grid = dict(long_entry_score_threshold=[5,6,7], short_entry_score_threshold=[7,8,9])
        params.update(long_entry_score_threshold=6, short_entry_score_threshold=8)
        neighbors = parameter_neighbors(params, grid, adapter, limit=24)
        self.assertEqual(len(neighbors), 4)
        for row in neighbors:
            self.assertEqual(sum(row[k] != params[k] for k in params), 1)
            self.assertTrue(adapter.validate_candidate(row))
        self.assertEqual(neighbors, parameter_neighbors(params, grid, adapter, limit=24))

    def test_peak_is_penalized_more_than_plateau_and_failed_neighbors_are_not_hidden(self):
        plateau = neighbor_evidence(80., [78.,79.,80.,81.], 4)
        peak = neighbor_evidence(80., [10.,20.,30.,40.], 4)
        missing = neighbor_evidence(80., [None] * 4, 4)
        self.assertGreater(plateau['neighbor_adjusted_score'], peak['neighbor_adjusted_score'])
        self.assertGreater(missing['neighbor_penalty'], 0.)
        self.assertEqual(missing['neighbor_coverage'], 0.)

    def test_neighborhood_reuses_existing_validation_and_never_uses_final_dates(self):
        adapter = resolve_strategy('ma')
        params = adapter.default_values() | dict(long_entry_score_threshold=6)
        args = optimize.build_parser().parse_args(['--neighbor-tests','24','--neighbor-top','2','--workers','1'])
        args._strategy_adapter = adapter
        rows = [dict(params=params | dict(long_entry_score_threshold=x), result=result(), robust_score=50.) for x in (5,6,7)]
        with tempfile.TemporaryDirectory() as temp, patch('optimize._evaluate_candidate') as evaluation:
            audited = optimize._audit_parameter_neighbors(rows, args, {'long_entry_score_threshold':[5,6,7]},
                '2026-05-01','2026-08-01', Path(temp))
            evaluation.assert_not_called()
            self.assertEqual(len(audited), 2)
            self.assertTrue(all('neighbor_audit' in r for r in audited))

    def test_auto_neighborhood_uses_validation_but_preserves_final_financial_result(self):
        validation, final = result(.05), result(.08)
        candidate = dict(params={'x': 1}, result=final,
                         stage_metrics={'validation': validation, 'final': final}, robust_score=40.)
        def audit(rows, args, grid, start, end, directory):
            self.assertIs(rows[0]['result'], validation)
            self.assertEqual((start, end), ('2026-05-01', '2026-08-01'))
            rows[0]['robust_score'] -= 5
            rows[0]['neighbor_audit'] = {'neighbor_penalty': 5}
            return rows
        with patch('optimize._audit_parameter_neighbors', side_effect=audit):
            rows = optimize._audit_auto_validation_neighbors([candidate], None, {'x':[1,2]},
                '2026-05-01', '2026-08-01', Path('.'))
        self.assertIs(rows[0]['result'], final)
        self.assertIs(rows[0]['stage_metrics']['validation'], validation)
        self.assertEqual(rows[0]['robust_score'], 35.)
        self.assertNotIn('_neighbor_original_result', rows[0])
        self.assertEqual(candidate['robust_score'], 40.)


if __name__ == '__main__':
    unittest.main()
