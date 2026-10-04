"""Reporting-only parity, workbook structure and missing-evidence contracts."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from openpyxl import Workbook, load_workbook
from analytics_dashboard import build_snapshot, write_dashboard, write_table
from optimization_analytics import parameter_analysis, summary
from optimization_ranking import AnalysisConfig
from optimization_analytics import build_report
from optimization_persistence import load_candidates


class DashboardTests(unittest.TestCase):
    def frame(self):
        return pd.DataFrame([dict(candidate_id=f'c{i}', configuration_id=f'p{i}', cohort_id='cohort',
            cycle=i//4+1, stage='final', error='', eligible=i%2==0, objective_score=float(i),
            total_profit_percent=float(i), maximum_drawdown=-float(i), profit_factor=1.5,
            closed_trades=40+i, research_robust_score=float(i),
            parameters_json=json.dumps(dict(x=i%3, alias=i%3, category=bool(i%2)))) for i in range(12)])

    def snapshot(self):
        frame = self.frame()
        importance, stability = parameter_analysis(frame, ['x'], AnalysisConfig())
        return build_snapshot(frame, dict(optimizer_config={'strategy':'example'}, configuration_count=12,
            run_id='test', generated_at='frozen'),
            dict(parameter_stability=stability, parameter_importance=importance), [], Path('missing'))

    def test_snapshot_stage_summary(self):
        snap = self.snapshot()
        self.assertEqual(snap.stages.entered.tolist(), [12])
        self.assertEqual(snap.stages.eligible.tolist(), [6])
        self.assertEqual(snap.stages.eligible_rate.tolist(), [.5])

    def test_progress_is_per_cycle(self):
        self.assertEqual(self.snapshot().progress.evaluated.tolist(), [4,4,4])

    def test_missing_runtime_is_not_zero(self):
        self.assertEqual(self.snapshot().runtime, {})

    def test_no_invented_optimizer_winner(self):
        self.assertNotIn('candidate_id', self.snapshot().top_candidates)

    def test_top_candidates_follow_production_comparator(self):
        from optimizer_selection import _auto_candidate_rank_key
        frame = self.frame()
        records = [dict(candidate_id='profit-winner', robust_score=1, params={}, cycle=1,
                        stage_metrics={'final':{'total_profit_percent':90}}),
                   dict(candidate_id='canonical-winner', robust_score=2, params={}, cycle=1,
                        stage_metrics={'final':{'total_profit_percent':10}})]
        snap = build_snapshot(frame, {'optimizer_config':{}, 'configuration_count':12},
            {'parameter_importance':pd.DataFrame(), 'parameter_stability':pd.DataFrame()}, records, Path('missing'))
        self.assertEqual(snap.top_candidates.candidate_id.tolist(),
            [row['candidate_id'] for row in sorted(records,key=_auto_candidate_rank_key,reverse=True)])
        self.assertEqual(snap.top_candidates.iloc[0].candidate_id, 'canonical-winner')

    def test_monthly_return_fraction_is_not_reaggregated(self):
        snap = build_snapshot(self.frame(), {'optimizer_config':{}, 'configuration_count':12},
            {'parameter_importance':pd.DataFrame(), 'parameter_stability':pd.DataFrame()},
            [dict(candidate_id='center', params={}, stage_metrics={'final':dict(
                backtest_start='2025-01-15', monthly_returns=[.1,-.05])})], Path('missing'))
        self.assertEqual(snap.monthly.month.tolist(), ['2025-01','2025-02'])
        self.assertEqual(snap.monthly.return_fraction.tolist(), [.1,-.05])

    def test_runtime_stage_budget_is_distinct_from_total_wall(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'compute_budget.json').write_text(json.dumps({'stages':{'1:final':dict(
                cycle=1,stage='final',evaluations=10,wall_seconds=2)}}))
            snap = build_snapshot(self.frame(), {'optimizer_config':{}, 'configuration_count':12, 'source_state':{}},
                {'parameter_importance':pd.DataFrame(), 'parameter_stability':pd.DataFrame()}, [], root)
            self.assertEqual(snap.runtime['stages'][0]['evaluations_per_second'],5)
            self.assertNotIn('total_wall_seconds',snap.runtime)

    def test_reporting_isolation_and_completion_timings(self):
        import tests.test_optimization_analytics as fixtures
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); factory = fixtures.AnalyticsTests()
            factory.campaign(root,[factory.row()])
            (root/'hall_of_fame.json').write_text('[]')
            (root/'best_params.json').write_text('{"x":1}')
            sources = {path:path.read_bytes() for path in root.rglob('*') if path.is_file()}
            result = build_report(root,excel=True)
            self.assertTrue(all(path.read_bytes()==value for path,value in sources.items()))
            times = json.loads((result/'report_performance.json').read_text())
            self.assertGreater(times['xlsx_save_seconds'],0)
            self.assertTrue((result/'analytics_summary.json').is_file())

    def test_scalar_reuse_does_not_share_mutable_payloads(self):
        import tests.test_optimization_analytics as fixtures
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); factory=fixtures.AnalyticsTests()
            factory.campaign(root,[factory.row(candidate_id='a',payload='{"a":[1,2]}'),
                                   factory.row(candidate_id='b',payload='{"a":[1,2]}')])
            frame,_,_=load_candidates(root,AnalysisConfig())
            frame.payload.iloc[0]['a'].append(3)
            self.assertEqual(frame.payload.iloc[1]['a'],[1,2])

    def test_repeated_scalar_strings_are_parsed_once_per_report(self):
        import tests.test_optimization_analytics as fixtures
        import optimization_persistence
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); factory=fixtures.AnalyticsTests()
            factory.campaign(root,[factory.row(candidate_id=f'c{i}') for i in range(20)])
            original=optimization_persistence.scalar
            with patch.object(optimization_persistence,'scalar',wraps=original) as calls:
                frame,_,_=load_candidates(root,AnalysisConfig())
            self.assertEqual(frame.total_profit_percent.tolist(),[20]*20)
            self.assertLess(calls.call_count,100)

    def test_snapshot_does_not_mutate_input(self):
        frame = self.frame(); frozen = frame.copy(deep=True)
        build_snapshot(frame, {'optimizer_config':{}, 'configuration_count':12},
                       {'parameter_importance':pd.DataFrame(), 'parameter_stability':pd.DataFrame()}, [], Path('missing'))
        pd.testing.assert_frame_equal(frame, frozen, check_exact=True)

    def test_large_results_pack_secondary_fields_without_losing_rows(self):
        frame = pd.concat([self.frame()]*85,ignore_index=True)
        extra = pd.DataFrame({f'extra_{key}':[key+.125]*len(frame) for key in range(250)})
        frame = pd.concat([frame,extra],axis=1)
        snap = build_snapshot(frame, {'optimizer_config':{},'configuration_count':12},
            {'parameter_importance':pd.DataFrame(),'parameter_stability':pd.DataFrame()},[],Path('missing'))
        self.assertEqual(len(snap.all_results),len(frame))
        packed = json.loads(snap.all_results.additional_scalar_metrics_json.iloc[0])
        self.assertEqual(packed['extra_249'],249.125)
        self.assertEqual(snap.all_results.parameters_json.iloc[0],frame.parameters_json.iloc[0])

    def test_workbook_reopen_charts_tables_and_order(self):
        book = Workbook(); book.remove(book.active)
        write_dashboard(book, self.snapshot())
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'report.xlsx'; book.save(path)
            reopened = load_workbook(path)
            self.assertEqual(reopened.sheetnames[0], 'Dashboard')
            self.assertGreaterEqual(len(reopened['Dashboard']._charts), 3)
            for name in ('All Results','Stage Funnel','Optimization Progress','Diagnostics'):
                sheet = reopened[name]
                self.assertTrue(sheet.tables); self.assertTrue(sheet.auto_filter.ref)
                self.assertEqual(sheet.freeze_panes, 'A2')
            self.assertTrue(reopened['All Results'].conditional_formatting)
            reopened.close()

    def test_percentage_points_and_fraction_formats(self):
        book = Workbook()
        sheet = write_table(book, 'Test', pd.DataFrame({'total_profit_percent':[12.5], 'eligible_rate':[.5]}))
        self.assertEqual(sheet['A2'].value, 12.5)
        self.assertEqual(sheet['A2'].number_format, '0.00"%"')
        self.assertEqual(sheet['B2'].number_format, '0.00%')

    def test_identical_parameter_attribution(self):
        importance, regions = parameter_analysis(self.frame(), ['x','alias'], AnalysisConfig())
        for table in (importance, regions):
            a = table[table.parameter.eq('x')].drop(columns='parameter').reset_index(drop=True)
            b = table[table.parameter.eq('alias')].drop(columns='parameter').reset_index(drop=True)
            pd.testing.assert_frame_equal(a,b,check_exact=True)

    def test_bin_metrics_match_original_summary(self):
        frame = self.frame()
        frame.loc[0,'error'] = 'execution failed'
        frame['profit_factor'] = frame.profit_factor.astype(object)
        frame.loc[2,'profit_factor'] = 'inf'
        _, regions = parameter_analysis(frame, ['x'], AnalysisConfig())
        values = frame.parameters_json.map(json.loads).map(lambda p:p['x'])
        for _, region in regions.iterrows():
            selected = frame[values.between(region.stable_min, region.stable_max)]
            expected = summary(selected)
            for key, value in expected.items():
                actual = region[key]
                if pd.isna(value): self.assertTrue(pd.isna(actual))
                else: self.assertEqual(actual, value, key)

if __name__ == '__main__': unittest.main()
