import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import pandas as pd
from openpyxl import load_workbook

from optimization_analytics import build_report, parameter_analysis, pareto_frontier, rejection_funnel
from optimization_dates import apply_timeframe_defaults
from optimization_persistence import canonical_metrics, export_candidates, load_candidates
from optimization_ranking import AnalysisConfig, directional_safety, rejection_reasons, research_metrics


class AnalyticsTests(unittest.TestCase):
    def row(self, **overrides):
        row = dict(candidate_id='a', cycle=1, stage='discovery', range_start='2025-08-01',
                   range_end='2026-08-01', total_profit_percent=20, maximum_drawdown=-5,
                   closed_trades=300, profit_factor=2, objective_score=4, score=4,
                   required_trades=30, long_trades=150, short_trades=150,
                   long_profit=150, short_profit=50, error='', x=1)
        row.update(overrides)
        return row

    def campaign(self, root, rows):
        stage = root / 'cycles/cycle_000001'
        stage.mkdir(parents=True)
        config = dict(strategy='example', timeframe='1m', seed=42, minimum_trades=30,
                      maximum_allowed_drawdown=35, parameter_grid={'x': [1, 2]},
                      base_tune={'future_nested': {'a': [1, True]}, 'enable_short': False})
        (root / 'auto_state.json').write_text(json.dumps(dict(config=config, created_at='2026-09-13')))
        pd.DataFrame(rows).to_csv(stage / 'discovery_results.csv', index=False)
        return stage

    def test_sample_size_and_negative_evidence(self):
        lucky = research_metrics(self.row(closed_trades=1, total_profit_percent=1000))
        strong = research_metrics(self.row())
        self.assertLess(lucky['research_robust_score'], strong['research_robust_score'])
        self.assertFalse(lucky['research_safe'])
        self.assertTrue(strong['research_safe'])
        small_loss = research_metrics(self.row(closed_trades=1, total_profit_percent=-20, profit_factor=.5))
        large_loss = research_metrics(self.row(total_profit_percent=-20, profit_factor=.5))
        self.assertEqual(small_loss['research_robust_score'], large_loss['research_robust_score'])

    def test_hard_rejection_overrides_stale_numeric_scores_in_both_report_modes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.campaign(root, [self.row(evaluation_status='HARD_REJECTED')])
            for compact in (True, False):
                frame, _, _ = load_candidates(root, AnalysisConfig(), compact=compact)
                row = frame.iloc[0]
                self.assertFalse(row.eligible)
                self.assertFalse(row.research_safe)
                self.assertTrue(pd.isna(row.research_robust_score))
                self.assertEqual(row.primary_rejection_reason, 'EVALUATION_HARD_RISK_TERMINATION')

    def test_catastrophic_opposite_side(self):
        row = self.row(total_profit_percent=-60, long_profit=100, short_profit=-1000)
        row.update(research_metrics(row))
        reasons = directional_safety(row, 'long')
        self.assertIn('UNSAFE_OVERALL_RESULT', reasons)
        self.assertIn('EXCESSIVE_OPPOSITE_LOSS', reasons)

    def test_rejection_overlap_and_original_eligibility(self):
        row = self.row(closed_trades=2, long_trades=1, required_directional_trades=30,
                       maximum_drawdown=-80, objective_score=None)
        reasons = rejection_reasons(row, {'maximum_allowed_drawdown': 35})
        self.assertEqual(reasons, ['INSUFFICIENT_TRADES', 'INSUFFICIENT_DIRECTIONAL_TRADES', 'EXCESSIVE_DRAWDOWN'])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.campaign(root, [row, self.row()])
            frame, _, _ = load_candidates(root, AnalysisConfig())
            self.assertEqual(frame.eligible.tolist(), [False, True])
            funnel = rejection_funnel(frame)
            primary = funnel[funnel.reason_kind.eq('primary')]
            self.assertEqual(primary['count'].sum(), 1)
            self.assertEqual(primary.percentage_of_all.iloc[0], 50)
            self.assertEqual(primary.percentage_of_rejected.iloc[0], 100)

    def test_serialization_gzip_identity_and_unknown_parameters(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stage = self.campaign(root, [self.row(profit_factor='inf', parameters_json='{"new_parameter": [1, 2]}')])
            original = stage / 'discovery_results.csv'
            archive = original.with_suffix('.csv.gz')
            with gzip.open(archive, 'wt') as handle:
                handle.write(original.read_text())
            frame, _, _ = load_candidates(root, AnalysisConfig())
            self.assertEqual(len(frame), 1)
            params = json.loads(frame.parameters_json.iloc[0])
            self.assertEqual(params['new_parameter'], [1, 2])
            self.assertEqual(params['future_nested'], {'a': [1, True]})
            self.assertFalse(frame.enable_short.iloc[0])
            self.assertEqual(json.loads(frame.raw_result_json.iloc[0])['profit_factor'], 'inf')
            identity = frame.evaluation_id.iloc[0]
            original.unlink()
            archived, _, _ = load_candidates(root, AnalysisConfig())
            self.assertEqual(archived.evaluation_id.iloc[0], identity)

    def test_evaluation_vs_configuration_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.campaign(root, [self.row(), self.row(stage='validation', range_end='2025-09-01')])
            frame, _, _ = load_candidates(root, AnalysisConfig())
            self.assertEqual(frame.evaluation_id.nunique(), 2)
            self.assertEqual(frame.configuration_id.nunique(), 1)
            self.assertEqual(frame.cohort_id.nunique(), 2)

    def test_pareto_keeps_tradeoffs_and_separates_cohorts(self):
        rows = [dict(cohort_id='a', research_safe=True, eligible=True, total_profit_percent=ret,
                     maximum_drawdown=dd, research_robust_score=score, profit_factor=pf)
                for ret, dd, score, pf in [(20, 5, 50, 2), (10, 10, 40, 1), (10, 2, 60, 3), (20, 5, 50, 2)]]
        rows.append(dict(rows[1], cohort_id='b'))
        frontier = pareto_frontier(pd.DataFrame(rows))
        self.assertEqual(set(frontier.index), {0, 2, 3, 4})

    def test_stability_requires_unique_support(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.campaign(root, [self.row(x=i, candidate_id=str(i)) for i in range(40)])
            frame, _, keys = load_candidates(root, AnalysisConfig())
            config = AnalysisConfig(minimum_region_samples=10, bins=2)
            importance, regions = parameter_analysis(frame, keys, config)
            self.assertTrue(regions.stable.all())
            duplicated = pd.concat([frame.iloc[:2]] * 50, ignore_index=True)
            _, sparse = parameter_analysis(duplicated, keys, config)
            self.assertFalse(sparse.stable.any())

    def test_csv_fallback_is_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(pd.DataFrame, 'to_parquet', side_effect=ImportError('no parquet engine')):
                result = export_candidates(pd.DataFrame([{'parameters_json': '{"x":true}'}]), temp)
            self.assertEqual(result['primary'], 'candidates.csv.gz')
            self.assertIn('no parquet engine', result['fallback'])
            self.assertEqual(pd.read_csv(Path(temp) / 'candidates.csv.gz').parameters_json.iloc[0], '{"x":true}')

    def test_report_is_versioned_and_does_not_approve_rejected_candidates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.campaign(root, [self.row(objective_score=None, closed_trades=2)])
            before = (root / 'auto_state.json').read_bytes()
            first = build_report(root)
            second = build_report(root, excel=False)
            self.assertNotEqual(first, second)
            self.assertEqual((root / 'auto_state.json').read_bytes(), before)
            choices = json.loads((first / 'best_candidates.json').read_text())['cohorts'][0]['roles']
            self.assertIsNone(choices['best_robust'])
            self.assertEqual(choices['best_raw_return']['status'], 'research_candidate')
            book = load_workbook(first / 'report/optimization_report.xlsx')
            self.assertIn('Executive Summary', book.sheetnames)
            self.assertIn('Rejection Funnel', book.sheetnames)
            book.close()

    def test_missing_metrics_cannot_gain_safe_rank(self):
        self.assertFalse(research_metrics(self.row(maximum_drawdown=None))['research_safe'])
        self.assertIsNone(research_metrics(self.row(total_profit_percent=None))['research_robust_score'])

    def test_average_loss_excludes_breakeven_and_keeps_negative_sign(self):
        row = canonical_metrics(dict(losses=5, wins=2, closed_trades=7, realized_profit=30,
            long_gross_profit=60, short_gross_profit=30, long_gross_loss=40, short_gross_loss=20,
            long_breakeven_trades=1, short_breakeven_trades=1))
        self.assertEqual(row['average_win'], 45)
        self.assertEqual(row['average_loss'], -20)
        self.assertIsNone(row['time_in_market'])

    def test_new_stage_row_preserves_scalar_metrics_and_disabled_direction(self):
        import optimize
        row = optimize._auto_result_row(['x'], 'a', 1, 'discovery', '2025-01-01', '2026-01-01',
            {'x': 2, 'enable_long': False, 'enable_short': True, 'future': [1, 2]},
            self.row(long_trades=0, new_metric=123), .01, 4, None,
            required_trades=30, required_directional_trades=30, maximum_allowed_drawdown=35)
        self.assertEqual(json.loads(row['all_rejection_reasons']), [])
        self.assertEqual(json.loads(row['parameters_json'])['future'], [1, 2])
        self.assertEqual(json.loads(row['extra_metrics_json'])['new_metric'], 123)
        self.assertTrue(row['evaluation_timestamp'])

    def test_activity_warning_uses_stage_gate_not_research_minimum(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.campaign(root, [self.row(closed_trades=100, required_trades=1000, objective_score=None)])
            output = build_report(root, excel=False)
            summary = pd.read_csv(output / 'analysis/cohort_summary.csv')
            self.assertTrue(summary.activity_warning.iloc[0])
            self.assertEqual(summary.insufficient_activity_rate.iloc[0], 1)

    def test_empty_and_failed_campaign(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.campaign(root, [self.row(error='worker failed', objective_score=None)])
            output = build_report(root, excel=False)
            self.assertEqual(json.loads((output / 'best_candidates.json').read_text())['cohorts'], [])
            self.assertEqual(pd.read_csv(output / 'analysis/cohort_summary.csv').error_count.iloc[0], 1)


class TimeframeDateTests(unittest.TestCase):
    def args(self, timeframe):
        return SimpleNamespace(date_policy='auto', _detected_timeframe=timeframe,
                               rolling_development_months=24, rolling_validation_months=6,
                               rolling_stress_months=3)

    def test_defaults_explicit_overrides_and_resume(self):
        args = self.args('1m')
        apply_timeframe_defaults(args, [])
        # The parser owns date defaults; timeframe detection preserves the
        # already configured history length rather than replacing it.
        self.assertEqual(args.rolling_development_months, 24)
        args = self.args('15m')
        apply_timeframe_defaults(args, [])
        self.assertEqual(args.rolling_development_months, 24)
        args.rolling_development_months = 42
        apply_timeframe_defaults(args, ['--rolling-development-months=42'])
        self.assertEqual(args.rolling_development_months, 42)
        args._resume_state = {'config': {}}
        apply_timeframe_defaults(args, [])
        self.assertEqual(args.rolling_development_months, 42)

    def test_total_history_cap_and_fixed_policy(self):
        args = self.args('15m')
        args.rolling_development_months = 48
        with self.assertRaisesRegex(ValueError, '48 months'):
            apply_timeframe_defaults(args, ['--rolling-development-months', '48'])
        args.date_policy = 'fixed'
        apply_timeframe_defaults(args, [])
        self.assertEqual(args.rolling_development_months, 48)


if __name__ == '__main__':
    unittest.main()
