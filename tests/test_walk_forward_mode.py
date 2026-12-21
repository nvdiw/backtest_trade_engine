"""The fourth mode reuses Smart, with a physical past-only market input."""
import copy
import csv
from datetime import datetime, timedelta
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
import optimizer_monthly as monthly
from market_data import MarketDataSource
from market_identity import market_identity
from optimizer_monthly_selection import STABILITY_POLICY, monthly_evidence
from strategy_adapter import resolve_strategy

ROOT = Path(__file__).resolve().parents[1]


class WalkForwardTests(unittest.TestCase):
    def test_paired_score_controls_are_order_independent_and_share_gates(self):
        import json
        from optimizer_monthly_selection import paired_training_winners
        months = optimize._robust_months('2022-01-01', '2023-01-01')
        rows = []
        for i, returns in enumerate(([.02]*12, [.02]*12, [-.1]*8+[.4]*4, [.3]*12), 1):
            result = dict(total_profit_percent=100 * (math.prod(1+x for x in returns)-1),
                          maximum_drawdown=-50 if i == 4 else -15, closed_trades=30,
                          monthly_returns=returns, monthly_return_months=months,
                          monthly_full_observed_months=12, monthly_partial_months=0)
            rows.append(dict(test_index=i, result_json=json.dumps(result), parameters_json=json.dumps({'n':i})))
        def rank(values):
            return paired_training_winners(values, months, min_trades=1, max_drawdown=35.)
        self.assertEqual(rank(rows), rank(reversed(rows)))
        self.assertEqual(rank(rows)['profit']['index'], 3)
        self.assertEqual(rank(rows)['rolling']['index'], 1)

    def test_optional_rolling_policy_distinguishes_clustered_losses(self):
        from optimizer_monthly_selection import ROLLING_POLICY, training_monthly_evidence
        months = optimize._robust_months('2022-01-01', '2023-01-01')
        self.assertEqual((len(months), months[-1]), (12, '2022-12'))
        for start in ('2022-01-02', '2022-02-01', '0'):
            with self.assertRaises(SystemExit):
                optimize._robust_months(start, '2023-01-01')
        def rank(values, drawdown=-10., policy=ROLLING_POLICY):
            result = dict(total_profit_percent=100 * (math.prod(1+x for x in values)-1),
                          maximum_drawdown=drawdown, closed_trades=30, monthly_returns=values,
                          monthly_return_months=months, monthly_full_observed_months=12, monthly_partial_months=0)
            return training_monthly_evidence(result, months, min_trades=1, max_drawdown=35., policy=policy)
        spread = [.05, .05, -.04] * 4
        clumped = sorted(spread)
        self.assertAlmostEqual(rank(spread, policy=STABILITY_POLICY)['score'],
                               rank(clumped, policy=STABILITY_POLICY)['score'])
        self.assertGreater(rank(spread)['score'], rank(clumped)['score'])
        self.assertGreater(rank(spread)['score'], rank(spread, -30.)['score'])
        self.assertEqual(rank(spread)['positive_rolling_quarters'], 10)
        self.assertIsNone(rank([-.01]*12))

    def test_continuous_training_returns_must_reconcile_before_ranking(self):
        from optimizer_monthly_selection import training_monthly_evidence
        months = ['2025-01', '2025-02']
        result = dict(total_profit_percent=8., maximum_drawdown=-10., closed_trades=8,
                      monthly_returns=[.2, -.1], monthly_return_months=months,
                      monthly_full_observed_months=2, monthly_partial_months=0)
        def score(value):
            return training_monthly_evidence(value, months, min_trades=1, max_drawdown=35.)
        self.assertAlmostEqual(score(result)['total_profit_percent'], 8.)
        self.assertIsNone(score({**result, 'total_profit_percent': -12.}))

    def setUp(self):
        temporary = ROOT / 'outputs/_tmp'
        temporary.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='wf_', dir=temporary)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.source = self.path / 'market.csv'
        with self.source.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow(['Open time', 'Close time', 'Open', 'High', 'Low', 'Close', 'Volume'])
            start = datetime(2023, 12, 1)
            for i in range((datetime(2025, 4, 1) - start).days):
                opened = start + timedelta(days=i)
                writer.writerow([opened.isoformat(), (opened + timedelta(days=1)).isoformat(),
                                 '100.00000000000001', '102', '99', '101', '5'])
        monthly.write(self.source.with_suffix('.source.json'), dict(market='futures_um',
            symbol='BTCUSDT', timeframe='1d', csv_sha256=monthly.file_hash(self.source)))
        self.argv = ['--strategy', 'example', '--mode', 'walk-forward', '--start', '2025-01-01',
                     '--end', '2025-03-01', '--data-file', str(self.source), '--timeframe', '1d',
                     '--workers', '1', '--tests', '3', '--min-trades', '0', '--data-audit', 'off',
                     '--output-dir', str(self.path / 'run')]
        self.args = optimize.build_parser().parse_args(self.argv)
        monthly.configure_walk_forward(self.args, self.argv)
        self.args._strategy_adapter = resolve_strategy('example')
        self.fold = monthly.calendar_plan(self.args.start, self.args.end, 12, 0)[0]

    def test_defaults_are_twelve_past_months_one_reporting_month_and_smart_budget(self):
        self.assertTrue(self.args.monthly_evaluation)
        self.assertEqual(self.args.monthly_train_months, 12)
        self.assertEqual(self.args.monthly_validation_months, 0)
        self.assertFalse(self.args.auto)
        self.assertEqual(self.fold['train'], ['2024-01-01 00:00:00', '2025-01-01 00:00:00'])
        self.assertEqual(self.fold['test'], ['2025-01-01 00:00:00', '2025-02-01 00:00:00'])

    def test_incompatible_modes_and_implicit_best_file_are_rejected(self):
        for extra in (['--auto'], ['--research'], ['--staged'], ['--base-source', 'best'],
                      ['--monthly-validation-months', '3']):
            argv = self.argv + extra
            args = optimize.build_parser().parse_args(argv)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                monthly.configure_walk_forward(args, argv)

    def test_training_csv_ends_before_evaluation_and_preserves_raw_price_tokens(self):
        target = monthly.isolated_csv(self.args, self.fold, self.path, 4, 'training', monthly.file_hash(self.source))
        times = MarketDataSource(target, '1d').open_times()
        self.assertEqual(str(times.iloc[0]), '2023-12-28 00:00:00')
        self.assertEqual(str(times.iloc[-1]), '2024-12-31 00:00:00')
        self.assertIn('100.00000000000001', target.read_text())
        self.assertEqual(market_identity(target)['market_status'], 'verified')
        self.assertFalse((self.path / 'inputs/evaluation.csv').exists())

    def test_future_candle_changes_leave_training_bytes_identical(self):
        first = monthly.isolated_csv(self.args, self.fold, self.path / 'first', 4, 'training', monthly.file_hash(self.source))
        with self.source.open(encoding='utf-8') as handle:
            rows = list(csv.reader(handle))
        for row in rows[1:]:
            if row[0] >= '2025-01-01':
                row[2:7] = ['900', '999', '800', '950', '500']
        with self.source.open('w', newline='', encoding='utf-8') as handle:
            csv.writer(handle).writerows(rows)
        monthly.write(self.source.with_suffix('.source.json'), dict(market='futures_um', symbol='BTCUSDT',
            timeframe='1d', csv_sha256=monthly.file_hash(self.source)))
        second = monthly.isolated_csv(self.args, self.fold, self.path / 'second', 4, 'training', monthly.file_hash(self.source))
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_frozen_slice_tampering_is_rejected(self):
        checksum = monthly.file_hash(self.source)
        target = monthly.isolated_csv(self.args, self.fold, self.path, 4, 'training', checksum)
        target.write_text(target.read_text().replace('101', '100'))
        with self.assertRaisesRegex(ValueError, 'changed'):
            monthly.isolated_csv(self.args, self.fold, self.path, 4, 'training', checksum)

    def test_stage_restores_runtime_source_even_when_search_crashes(self):
        previous = optimize._ACTIVE_MARKET_DATA_SOURCE
        with patch.dict(os.environ, {'BTE_DATA_FILE': str(self.source)}):
            with self.assertRaisesRegex(RuntimeError, 'worker'):
                with monthly.isolated_stage(self.args, self.fold, self.path, 4, 'training', monthly.file_hash(self.source)) as child:
                    self.assertNotEqual(child.data_file, self.args.data_file)
                    self.assertEqual(os.environ['BTE_DATA_FILE'], child.data_file)
                    self.assertLess(monthly.date(optimize._market_data_coverage()['last_candle']), monthly.date(self.fold['test'][0]))
                    raise RuntimeError('worker crashed')
            self.assertEqual(os.environ['BTE_DATA_FILE'], str(self.source))
        self.assertIs(optimize._ACTIVE_MARKET_DATA_SOURCE, previous)

    def test_evaluation_input_is_created_only_after_parameter_seal(self):
        args = self.args
        args._parameter_profiles = {'focused': {'period': [2, 3, 4]}}
        args.profile = 'focused'
        inputs = []
        def search(child, fold, folder, base, grid, warmup):
            self.assertFalse((folder / 'inputs/evaluation.csv').exists())
            self.assertLess(MarketDataSource(child.data_file, '1d').open_times().max(), monthly.date(fold['test'][0]))
            inputs.append(copy.deepcopy((base, grid)))
            return dict(params={**base, 'period':3}, training_result={'total_profit_percent':2}, validation_result=None)
        def evaluate(child, fold, params, warmup):
            folder = Path(args.output_dir) / 'months' / fold['month']
            self.assertTrue((folder / 'selection_seal.json').exists())
            self.assertTrue((folder / 'evaluation_attempt.json').exists())
            self.assertLess(MarketDataSource(child.data_file, '1d').open_times().max(), monthly.date(fold['test'][1]))
            return dict(total_profit_percent=-5., maximum_drawdown=-8., closed_trades=2)
        with patch('optimize._market_data_coverage', return_value=MarketDataSource(self.source, '1d').coverage()), \
                patch('market_data_audit.fingerprint_code', return_value='same-code'), \
                patch.object(monthly, 'search_fold', side_effect=search), patch.object(monthly, 'evaluate_month', side_effect=evaluate):
            monthly.run(args)
            self.assertEqual(inputs[0], inputs[1])
            args.resume = True
            with patch.object(monthly, 'search_fold') as rerun, patch.object(monthly, 'evaluate_month') as reevaluate:
                monthly.run(args)
                rerun.assert_not_called()
                reevaluate.assert_not_called()

    def test_final_selection_rewards_stability_inside_training_and_keeps_budget(self):
        budget = monthly.selection_budget(5000, 12)
        self.assertEqual((budget['search_tests'], budget['finalist_limit']), (4904, 8))
        folder = self.path / 'selection'
        base = {'period': 2}
        monthly.write(folder / 'search/top_results.json', [
            dict(index=1, params={'period': 3}, objective_score=100, result={}),
            dict(index=2, params={'period': 4}, objective_score=50, result={}),
        ])
        seen = []

        def replay(args, month, params, warmup):
            self.assertLessEqual(month['test'][1], self.fold['test'][0])
            seen.append(month['month'])
            value = {2: -1, 3: 30 if len(seen) % 12 == 1 else -1, 4: 2}[params['period']]
            return dict(total_profit_percent=value, maximum_drawdown=-5, closed_trades=3)

        with patch.object(monthly, 'evaluate_month', side_effect=replay), \
                patch('optimize._freeze_strategy_tune', side_effect=lambda _, params: params):
            winner = monthly.select_monthly_finalist(self.args, self.fold, folder, base, 4,
                                                     budget, {'completed_tests': 4904})
        self.assertEqual(winner['params'], {'period': 4})
        self.assertEqual(winner['selection_evidence']['replay_tests'], 36)
        self.assertEqual(set(seen), {f'2024-{month:02d}' for month in range(1, 13)})

    def test_ma_smart_learns_and_ranks_by_training_stability(self):
        args = self.args
        args._strategy_adapter = resolve_strategy('ma')
        args.excel_top = 0
        args.batch_size = 2
        args.log_every = 0
        key = 'long_period_adx'
        grid = {key: [5, 6, 7]}
        args._parameter_profiles = {'focused': grid}
        months = [f'2024-{month:02d}' for month in range(1, 13)]
        returns = {5: [65.] + [-2.] * 11, 6: [1.5] * 12, 7: [20.] * 12}
        folder = self.path / 'ma-search'

        def evaluate(index, params, base, start, end, **kwargs):
            value = params[key]
            self.assertEqual([str(start), str(end)], self.fold['train'])
            fractions = [percent / 100 for percent in returns[value]]
            labels = months if value != 7 else [*months[1:], self.fold['month']]
            result = dict(score=100. if value != 6 else 10., closed_trades=120,
                          maximum_drawdown=-5., liquidations=0, monthly_returns=fractions,
                          monthly_return_months=labels, monthly_full_observed_months=12,
                          monthly_partial_months=0, calendar_months=12, monthly_full_months=12,
                          total_profit_percent=100 * (math.prod(1 + x for x in fractions) - 1))
            return index, params, result, 0., None

        with patch('optimize._init_worker'), patch('optimize._evaluate_candidate', side_effect=evaluate) as evaluation, \
                patch('optimize.SmartCandidateGenerator') as generator_class:
            generator = generator_class.return_value
            generator.generate.side_effect = [[{key: 5}, {key: 6}], [{key: 7}]]
            winner = monthly.search_fold(args, self.fold, folder, {}, grid, 0)
            ranked = monthly.read(folder / 'search/top_results.json')
            learned = generator.learn_from.call_args_list[1].args[0]
            elites = generator.generate.call_args_list[1].kwargs['elites']
            resumed = monthly.search_fold(args, self.fold, folder, {}, grid, 0)
            self.assertEqual(evaluation.call_count, 3)

        self.assertEqual(winner['params'][key], 6)
        self.assertEqual(winner, resumed)
        self.assertEqual(winner['selection_evidence']['policy'], STABILITY_POLICY)
        self.assertEqual([row['params'][key] for row in elites], [6, 5])
        self.assertEqual([row['params'][key] for row in ranked[:2]], [6, 5])
        self.assertEqual({row['index']: row['objective_score'] for row in learned},
                         {row['index']: row['objective_score'] for row in ranked[:2]})
        self.assertIsNone(ranked[2]['objective_score'])
        summary = monthly.read(folder / 'search/optimization_summary.json')
        self.assertEqual(summary['monthly_search'], dict(policy=STABILITY_POLICY, months=months))
        self.assertEqual(summary['best_objective_breakdown']['score'], ranked[0]['objective_score'])
        stable = monthly_evidence([
            dict(total_profit_percent=value, maximum_drawdown=-5., closed_trades=10)
            for value in returns[6]], min_trades=0, max_drawdown=None, policy=STABILITY_POLICY)
        self.assertEqual(winner['selection_evidence']['score'], stable['score'])
        self.assertGreater(stable['return_without_best_month_percent'], 0)
        self.assertGreater(ranked[1]['result']['total_profit_percent'],
                           ranked[0]['result']['total_profit_percent'])


if __name__ == '__main__':
    unittest.main()
