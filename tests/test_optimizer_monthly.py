"""Temporal isolation, one-peek recovery and truthful monthly reporting."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
import optimizer_monthly as monthly
from strategy_adapter import resolve_strategy

ROOT = Path(__file__).resolve().parents[1]


class MonthlyCalendarTests(unittest.TestCase):
    def test_direct_twelve_month_search_then_one_future_month_has_no_extra_window(self):
        rows=monthly.calendar_plan('2025-10-01','2026-10-01',12,0)
        self.assertEqual(len(rows),12)
        self.assertEqual(rows[0]['train'],['2024-10-01 00:00:00','2025-10-01 00:00:00'])
        self.assertEqual(rows[0]['validation'],['2025-10-01 00:00:00']*2)
        self.assertEqual(rows[1]['train'],['2024-11-01 00:00:00','2025-11-01 00:00:00'])
        self.assertEqual(rows[-1]['train'],['2025-09-01 00:00:00','2026-09-01 00:00:00'])
        self.assertEqual(rows[-1]['test'],['2026-09-01 00:00:00','2026-10-01 00:00:00'])

    def test_numpy_scalar_parameters_and_results_remain_json_serializable(self):
        import numpy as np
        values = monthly.clean(dict(period=np.int64(4), enabled=np.bool_(True), profit=np.float64(-2.)))
        self.assertEqual(values, dict(period=4, enabled=True, profit=-2.))
        self.assertEqual(type(values['period']), int)
        self.assertEqual(monthly.digest(values), monthly.digest(dict(period=4, enabled=True, profit=-2.)))

    def test_rolling_windows_are_calendar_months_and_only_past_candles_enter_next_fold(self):
        rows = monthly.calendar_plan('2024-02-01', '2025-02-01')
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0]['test'], ['2024-02-01 00:00:00', '2024-03-01 00:00:00'])
        self.assertEqual(rows[1]['test'][0], rows[0]['test'][1])
        for row in rows:
            self.assertLess(row['train'][0], row['train'][1])
            self.assertEqual(row['train'][1], row['validation'][0])
            self.assertEqual(row['validation'][1], row['test'][0])
        self.assertEqual(rows[3]['train'][0], '2023-02-01 00:00:00')

    def test_partial_month_or_reversed_range_cannot_be_presented_as_monthly_evaluation(self):
        for start, end in [('2025-01-02','2025-02-01'), ('2025-01-01','2025-02-02'),
                           ('2025-01-01T01:00:00Z','2025-02-01'), ('2025-02-01','2025-01-01')]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                monthly.calendar_plan(start, end)

    def test_year_uses_all_twelve_actual_signed_returns_without_annual_extrapolation(self):
        rows = monthly.calendar_plan('2025-01-01','2026-01-01')
        for row in rows:
            row.update(status='completed', result=dict(total_profit_percent=10., maximum_drawdown=-7., closed_trades=5))
        rows[1]['result']['total_profit_percent'] = -20.
        summary = monthly.summarize(rows)
        self.assertTrue(summary['year_complete'])
        self.assertAlmostEqual(summary['year_end_equity'], 1000*1.1**11*.8)
        self.assertEqual(summary['worst_month_return'], -20.)
        self.assertEqual(summary['worst_month_drawdown'], 7.)
        self.assertEqual(summary['positive_months'], 11)

    def test_failed_or_pending_month_is_unknown_and_breaks_the_normalized_path(self):
        rows = monthly.calendar_plan('2025-01-01','2026-01-01')
        for row in rows:
            row.update(status='completed', result=dict(total_profit_percent=5., maximum_drawdown=-3., closed_trades=5))
        rows[2].update(status='error', result=None)
        summary = monthly.summarize(rows)
        self.assertFalse(summary['year_complete'])
        self.assertIsNone(summary['year_end_equity'])
        self.assertIsNone(summary['year_return_percent'])
        self.assertIsNone(summary['year'][2]['return_percent'])
        self.assertIsNone(summary['year'][3]['normalized_equity'])
        self.assertEqual(summary['completed_months'], 11)

    def test_known_cash_month_is_zero_while_pending_is_not(self):
        rows = monthly.calendar_plan('2025-01-01','2025-04-01')
        rows[0].update(status='no_candidate', result=dict(total_profit_percent=0., maximum_drawdown=0., closed_trades=0))
        summary = monthly.summarize(rows)
        self.assertEqual(summary['year'][0]['normalized_equity'], 1000.)
        self.assertIsNone(summary['year'][1]['normalized_equity'])
        self.assertEqual(summary['cash_months'], 1)
        self.assertFalse(summary['year_complete'])


class MonthlyExecutionTests(unittest.TestCase):
    def setUp(self):
        temp = ROOT/'outputs/_tmp'
        temp.mkdir(parents=True, exist_ok=True)
        self.folder = tempfile.TemporaryDirectory(prefix='monthly_', dir=temp)
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.args = optimize.build_parser().parse_args(['--strategy','example','--monthly-evaluation',
            '--start','2025-01-01','--end','2025-04-01','--workers','1','--tests','3',
            '--output-dir', str(self.path), '--data-audit','off'])
        self.args._strategy_adapter = resolve_strategy('example')
        self.args._parameter_profiles = {'focused': {'period': [2,3,4]}}
        self.args.profile = 'focused'
        patches = [patch('optimize._market_data_coverage', return_value=dict(first_candle='2020-01-01',end_exclusive='2026-01-01')),
                   patch('optimize.fingerprint_data', return_value='same-data'),
                   patch('market_data_audit.fingerprint_code', return_value='same-code')]
        for item in patches:
            item.start(); self.addCleanup(item.stop)

    def fake_search(self, args, fold, folder, base, grid, warmup):
        return dict(params={**base,'period':fold['fold']+2},
                    training_result=dict(total_profit_percent=50.), validation_result=dict(total_profit_percent=5.))

    def test_changing_reporting_outcomes_cannot_change_any_later_search_inputs(self):
        def experiment(directory, sign):
            args=copy.copy(self.args);args.output_dir=directory
            inputs=[]
            def search(args, fold, folder, base, grid, warmup):
                inputs.append(copy.deepcopy((fold['train'],fold['validation'],base,grid,args.seed)))
                return self.fake_search(args, fold, folder, base, grid, warmup)
            def evaluate(args, fold, params, warmup):
                seal=monthly.read(Path(directory)/'months'/fold['month']/'selection_seal.json')
                self.assertEqual(seal['params_sha256'], monthly.digest(params))
                return dict(total_profit_percent=sign*fold['fold'], maximum_drawdown=-4., closed_trades=8)
            with patch.object(monthly,'search_fold',side_effect=search), patch.object(monthly,'evaluate_month',side_effect=evaluate):
                monthly.run(args)
            return inputs
        positive=experiment(self.path/'positive',1)
        negative=experiment(self.path/'negative',-1)
        self.assertEqual(positive,negative)

    def test_identical_resume_never_reexecutes_search_or_month(self):
        with patch.object(monthly,'search_fold',side_effect=self.fake_search), patch.object(monthly,'evaluate_month',return_value=dict(total_profit_percent=-2.,maximum_drawdown=-7.,closed_trades=6)):
            monthly.run(self.args)
        self.args.resume=True
        with patch.object(monthly,'search_fold') as search, patch.object(monthly,'evaluate_month') as evaluate:
            monthly.run(self.args)
        search.assert_not_called(); evaluate.assert_not_called()

    def test_completed_workbook_uses_future_results_and_sealed_parameters(self):
        from openpyxl import load_workbook

        result = dict(total_profit_percent=-2., maximum_drawdown=-7., closed_trades=6,
                      long_trades=2, long_profit=-30., short_trades=4, short_profit=10.)
        path = self.path / 'monthly_evaluation.xlsx'
        with patch.object(monthly, 'search_fold', side_effect=self.fake_search), patch.object(
                monthly, 'evaluate_month', return_value=result):
            monthly.run(self.args)
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            headers, first, *_ = book['Monthly Results'].values
            row = dict(zip(headers, first))
            self.assertEqual(row['total_profit_percent'], -2.)
            self.assertEqual(row['long_profit'], -30.)
            self.assertEqual(row['short_profit'], 10.)
            headers, first, *_ = book['Selection Windows'].values
            self.assertEqual(dict(zip(headers, first))['training_return_percent'], 50.)
            self.assertIn(('2025-01', 'period', 3), list(book['Selected Parameters'].values))
        finally:
            book.close()
        self.args.output_dir = self.path / 'no-excel'
        self.args.excel_top = 0
        with patch.object(monthly, 'search_fold', side_effect=self.fake_search), patch.object(
                monthly, 'evaluate_month', return_value=result):
            monthly.run(self.args)
        self.assertFalse((self.args.output_dir / path.name).exists())
        self.assertTrue((self.args.output_dir / 'monthly_evaluation.html').is_file())

    def test_cli_folder_resume_restores_monthly_workers_before_runtime_defaults(self):
        from optimize_resume import restore_campaign
        monthly.write(self.path/'monthly_protocol.json',dict(settings=dict(monthly_evaluation=True,
            strategy='example',workers=1,performance='normal',start='2025-01-01',end='2025-04-01')))
        monthly.write(self.path/'monthly_base_params.json',dict(period=3))
        argv=['--resume',str(self.path)]
        parser=optimize.build_parser(); args=parser.parse_args(argv)
        restored=restore_campaign(parser,args,argv)
        self.assertEqual(args.workers,1)
        self.assertTrue('--workers' in restored or '-w' in restored)
        self.assertTrue(args.monthly_evaluation)

    def test_interrupted_attempt_is_not_automatically_retested(self):
        with patch.object(monthly,'search_fold',side_effect=self.fake_search), patch.object(monthly,'evaluate_month',side_effect=RuntimeError('crash')):
            with self.assertRaisesRegex(RuntimeError,'crash'):
                monthly.run(self.args)
        self.args.resume=True
        with patch.object(monthly,'search_fold') as search, patch.object(monthly,'evaluate_month') as evaluate:
            with self.assertRaises(FileExistsError):
                monthly.run(self.args)
        search.assert_not_called(); evaluate.assert_not_called()

    def test_resume_refuses_changed_budget_and_modified_sealed_parameters(self):
        with patch.object(monthly,'search_fold',side_effect=self.fake_search), patch.object(monthly,'evaluate_month',return_value=dict(total_profit_percent=1.,maximum_drawdown=-4.,closed_trades=8)):
            monthly.run(self.args)
        self.args.resume=True;self.args.tests=4
        with self.assertRaisesRegex(ValueError,'frozen'):
            monthly.run(self.args)
        self.args.tests=3
        target=self.path/'months/2025-01/selected_params.json'
        monthly.write(target,{'period':999})
        with self.assertRaisesRegex(ValueError,'changed'):
            monthly.run(self.args)

    def test_result_or_calendar_tampering_is_not_accepted_on_resume(self):
        with patch.object(monthly,'search_fold',side_effect=self.fake_search), patch.object(monthly,'evaluate_month',return_value=dict(total_profit_percent=1.,maximum_drawdown=-4.,closed_trades=8)):
            monthly.run(self.args)
        self.args.resume=True
        target=self.path/'months/2025-01/evaluation_result.json'
        monthly.write(target,dict(total_profit_percent=99.,maximum_drawdown=-4.,closed_trades=8))
        with self.assertRaisesRegex(ValueError,'result changed'):
            monthly.run(self.args)

    def test_training_fallback_after_failed_validation_is_not_promoted(self):
        def load(path,default=None):
            return [dict(index=1,robust_score=None)] if path.name=='validation_results.json' else dict(completed_tests=2,search_finished=True)
        with patch('optimize.run_optimization',return_value={'index':1}), patch('optimize._load_json',side_effect=load):
            winner=monthly.search_fold(self.args, monthly.calendar_plan('2025-01-01','2025-02-01')[0], self.path,{}, {'period':[2,3]}, 5)
        self.assertIsNone(winner)

    def test_direct_selection_does_not_consult_a_future_validation_result(self):
        best=dict(index=2,params={'period':3},result={'score':2.,'closed_trades':10})
        self.args.tests=2
        with patch('optimize.run_optimization',return_value=best) as run,patch('optimize._objective_score',return_value=2.),patch('optimize._load_json',return_value={'completed_tests':2}) as load:
            winner=monthly.search_fold(self.args,monthly.calendar_plan('2025-01-01','2025-02-01',12,0)[0],self.path,{}, {'period':[2,3]},5)
        self.assertIsNone(run.call_args.args[0].validation_start)
        self.assertIsNone(winner['validation_result'])
        self.assertEqual(winner['params']['period'],3)
        self.assertEqual(load.call_count,1)
        self.assertEqual(load.call_args.args[0].name,'optimization_summary.json')

    def test_auto_stress_and_discovery_are_chronological_and_end_before_reporting_month(self):
        self.args.auto=True
        fold=monthly.calendar_plan('2025-01-01','2025-02-01')[0]
        def run_auto(args,grid):
            ranges=optimize._auto_ranges(args,args.auto_end)
            with patch('optimize._bound_index',side_effect=lambda value:monthly.date(value).toordinal()):
                optimize._validate_auto_ranges(ranges)
            self.assertEqual(ranges['validation'][1],fold['test'][0])
            self.assertTrue(all(monthly.date(bounds[1])<=monthly.date(fold['test'][0]) for bounds in ranges.values()))
            return None
        with patch('optimize.run_auto_optimization',side_effect=run_auto),patch('optimize._load_json',return_value={}):
            self.assertIsNone(monthly.search_fold(self.args,fold,self.path,{}, {'period':[2,3]},5))

    def test_monthly_evaluation_disables_search_early_stop_and_restores_it(self):
        from evaluation_termination import set_policy,reset_policy,current_policy
        token=set_policy(20.)
        self.addCleanup(reset_policy,token)
        def evaluate(*args,**kwargs):
            self.assertIsNone(current_policy())
            return 1,{},dict(total_profit_percent=-30.,maximum_drawdown=-35.,closed_trades=5),0,None
        with patch('optimize._evaluate_candidate',side_effect=evaluate):
            result=monthly.evaluate_month(self.args, monthly.calendar_plan('2025-01-01','2025-02-01')[0],{},0)
        self.assertEqual(result['total_profit_percent'],-30.)
        self.assertEqual(current_policy().max_drawdown_limit,20.)


if __name__ == '__main__':
    unittest.main()
