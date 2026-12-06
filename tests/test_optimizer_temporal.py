import contextlib
import copy
from dataclasses import asdict, replace
from datetime import datetime
import io
import json
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from optimizer_evidence import CandidateEvidence
from optimizer_temporal import (TemporalPolicy, aggregate_temporal, audit_due,
    calendar_windows, eligible_pool, parameter_distance, run_periodic_audit, select_candidates)


def metrics(profit=10, trades=80, dd=-5, liquidations=0):
    return dict(score=profit, total_profit=profit, total_profit_percent=profit,
                maximum_drawdown=dd, liquidations=liquidations, closed_trades=trades,
                long_trades=trades//2, short_trades=trades//2, long_profit=profit/2, short_profit=profit/2)


def candidate(name='a', allocation=.2, score=90):
    return dict(candidate_id=name, params={'allocation': allocation}, robust_score=score,
                recency_score=85, stage_consistency_score=90, worst_stage_percentile=.8,
                stage_metrics={stage: {**metrics(100 * (1.08 ** 4 - 1)),
                    'monthly_returns': [.08] * 4, 'calendar_months': 4,
                    'monthly_full_months': 4, 'monthly_observed_months': 4}
                    for stage in optimize.AUTO_STAGE_ORDER})


def observations(returns, **kwargs):
    return [dict(window_id=i, start=str(i), end=str(i+1), result=metrics(profit, **kwargs),
                 objective_score=profit) for i, profit in enumerate(returns)]


class TemporalPolicyTests(unittest.TestCase):
    def test_defaults_and_schedule(self):
        policy = TemporalPolicy()
        self.assertEqual((policy.top, policy.windows, policy.recent_months), (20, 12, 36))
        self.assertEqual([c for c in range(1, 76) if audit_due(c, policy)], [25, 50, 75])
        self.assertFalse(audit_due(0, policy))
        self.assertEqual(optimize.build_parser().parse_args([]).temporal_audit_cycle_interval, 25)

    def test_resume_restores_policy(self):
        args = optimize.build_parser().parse_args([])
        state = dict(config={'strategy': 'ma_strategy:ma_strategy'},
                     temporal_policy=asdict(replace(TemporalPolicy(), top=7, cycle_interval=10)))
        optimize._restore_auto_resume_args(args, state)
        self.assertEqual((args.temporal_audit_top, args.temporal_audit_cycle_interval), (7, 10))

    def test_calendar_window_matrix_determinism_durations_unique_recent(self):
        windows = calendar_windows('2023-02-01', '2026-02-01', 12, 42, 3, 9)
        self.assertEqual(windows, calendar_windows('2023-02-01', '2026-02-01', 12, 42, 3, 9))
        self.assertNotEqual(windows, calendar_windows('2023-02-01', '2026-02-01', 12, 43, 3, 9))
        self.assertEqual(len(windows), 12)
        self.assertEqual(len({(w['start'], w['end']) for w in windows}), 12)
        for w in windows:
            start, end = datetime.fromisoformat(w['start']), datetime.fromisoformat(w['end'])
            self.assertEqual(end, optimize._shift_calendar_months(start, w['months']))
            self.assertTrue(3 <= w['months'] <= 9)
            self.assertGreaterEqual(w['start'], '2023-02-01')
            self.assertLess(w['end'], '2026-02-02')

    def test_short_history_is_explicit_and_never_uses_old_fallback(self):
        self.assertEqual(calendar_windows('2026-01-01', '2026-03-01', 12, 1, 3, 9), [])
        coverage = dict(first_candle='2025-01-01', end_exclusive='2026-01-01')
        pool = eligible_pool(dict(config={'ranges': {'final': ['2018-01-01', '2026-01-01']}}), coverage, TemporalPolicy())
        self.assertTrue(pool['history_clipped'])
        self.assertEqual(pool['start'], '2025-01-01 00:00:00')

    def test_holdout_is_frozen_across_resume_extension_and_transfer(self):
        state = dict(config={'ranges': {'final': ['2018-01-01', '2028-01-01']}},
                     date_protocol={'holdout_start': '2026-01-01', 'research_end': '2025-12-01'})
        for extension in ('2026-06-01', '2027-12-01', '2028-01-01'):
            for seed in range(6):
                resumed = json.loads(json.dumps(state))
                pool = eligible_pool(resumed, dict(first_candle='2018-01-01', end_exclusive=extension), TemporalPolicy())
                self.assertEqual(pool['end'], '2025-12-01 00:00:00')
                for w in calendar_windows(pool['start'], pool['end'], 12, seed, 3, 9):
                    self.assertLess(w['end'], state['date_protocol']['holdout_start'])
                    self.assertGreaterEqual(w['start'], pool['start'])

    def test_old_final_range_does_not_override_explicit_recent_research_pool(self):
        state = dict(config={'ranges':{'final':['2018-01-01','2020-01-01']}},
                     date_protocol={'research_end':'2026-01-01','holdout_start':'2026-01-01'})
        pool = eligible_pool(state, dict(first_candle='2018-01-01', end_exclusive='2026-09-01'), TemporalPolicy())
        self.assertEqual(pool['start'], '2023-01-01 00:00:00')
        self.assertEqual(pool['end'], '2026-01-01 00:00:00')

    def test_qualified_and_positive_are_different_missing_not_zero(self):
        rows = observations([10]*12, trades=2)
        result = aggregate_temporal(rows, 12, TemporalPolicy())
        self.assertEqual(result['positive_window_ratio'], 1)
        self.assertEqual(result['qualified_window_ratio'], 0)
        self.assertEqual(result['status'], 'WATCH')
        missing = aggregate_temporal([dict(window_id=1, result={}, error='failed')], 12, TemporalPolicy())
        self.assertIsNone(missing['median_return'])
        self.assertIsNone(missing['total_liquidations'])
        self.assertEqual(missing['failed_window_count'], 12)
        self.assertIsNone(CandidateEvidence.from_record({}).profitability['total_profit_percent'])

    def test_stable_beats_fixed_date_spike_and_no_fabricated_accept(self):
        stable, spike = candidate(), candidate('spike', .8, 999)
        for row, returns in [(stable, [12,9,15,-2,7,11,4,13,8,5,9,6]),
                             (spike, [90,-35,-20,80,-40,75,-30,100,-45,60,-25,95])]:
            row['temporal_required'] = True
            row['temporal_evidence'] = aggregate_temporal(observations(returns), 12, TemporalPolicy())
        self.assertEqual(optimize._auto_candidate_decision(stable)['decision'], 'ACCEPT')
        self.assertEqual(optimize._auto_candidate_decision(spike)['decision'], 'WATCH')
        self.assertGreater(optimize._auto_candidate_rank_key(stable), optimize._auto_candidate_rank_key(spike))
        self.assertFalse(any(optimize._auto_candidate_decision(row)['decision'] == 'ACCEPT' for row in [spike]))

    def test_liquidations_hard_downside_failed_windows_and_duplicate_evidence(self):
        for kwargs in ({'liquidations':1}, {'dd':float('nan')}, {'dd':-80}):
            result = aggregate_temporal(observations([10]*12, **kwargs), 12, TemporalPolicy())
            self.assertNotEqual(result['status'], 'ACCEPT')
        rows = observations([10]*12)
        self.assertEqual(aggregate_temporal(rows+rows, 12, TemporalPolicy())['windows_evaluated'], 12)
        rows[0]['error'] = 'worker failed'
        self.assertNotEqual(aggregate_temporal(rows, 12, TemporalPolicy())['status'], 'ACCEPT')
        later = observations([10]*24)
        later[0]['error'] = 'historical infrastructure failure'
        recovered = aggregate_temporal(later, 24, TemporalPolicy(), require_complete=False)
        self.assertEqual(recovered['status'], 'ACCEPT')
        self.assertEqual(recovered['failed_window_count'], 1)

    def test_prior_to_audit_accept_is_watch_and_raw_metrics_unchanged(self):
        row = candidate()
        raw = copy.deepcopy(row['stage_metrics'])
        row['temporal_required'] = True
        self.assertEqual(optimize._auto_candidate_decision(row)['decision'], 'WATCH')
        self.assertEqual(raw, row['stage_metrics'])

    def test_diverse_canonical_top_and_only_eligible_final_candidates(self):
        adapter = optimize._adapter_from_spec('tests.fixtures.temporal_plugin:run')
        rows = [candidate(str(i), allocation=i/100, score=100-i) for i in range(20, 30)]
        rows += [candidate('other_region', .9, 70), candidate('duplicate', .2, 1000)]
        bad = candidate('bad', .5, 10000)
        bad['stage_metrics']['final'] = metrics(-1)
        missing = candidate('missing', .7)
        missing['stage_metrics'].pop('final')
        selected = select_candidates([*rows, bad, missing], {'allocation':[.1,.2,.3,.4,.5,.6,.7,.8,.9,1.]}, {}, adapter, 3)
        self.assertIn('other_region', [r['candidate_id'] for r in selected])
        self.assertNotIn('bad', [r['candidate_id'] for r in selected])
        self.assertEqual(len({r['evidence_id'] for r in selected}), len(selected))
        self.assertEqual(parameter_distance({'x':'a'}, {'x':'c'}, {'x':['a','b','c']}), 1)

    def test_nonfinite_observation_is_rejected_without_mutation(self):
        for key in ('total_profit_percent','maximum_drawdown','closed_trades','liquidations'):
            raw = metrics()
            raw[key] = float('nan')
            self.assertEqual(optimize._objective_score(raw, max_drawdown=40), -math.inf)
            self.assertTrue(math.isnan(raw[key]))

    def test_exploration_floor_survives_bucket_collapse_and_fixed_seed(self):
        history = [dict(params={'x':i}, learning_score=i/40) for i in range(40)]
        proposals = [{'x':i} for i in range(50,90)]
        features = dict(surrogate_min_samples=4, surrogate_trees=4, exploration_floor=True)
        with contextlib.redirect_stdout(io.StringIO()):
            first, info = optimize._select_surrogate_candidates(proposals, history, 12, ('x',), {'x':[0,1]}, features, 42)
            second, repeated = optimize._select_surrogate_candidates(proposals, history, 12, ('x',), {'x':[0,1]}, features, 42)
        self.assertEqual(first, second)
        self.assertGreaterEqual(info['actual_selection_counts']['random'], info['random_exploration_floor'])
        self.assertGreater(info['random_exploration_floor'], 0)
        self.assertEqual(info, repeated)
        floors = []
        for trust in (0., 1.):
            with contextlib.redirect_stdout(io.StringIO()), patch('optimize.conservative_trust', return_value={'model_trust':trust}):
                _, observed = optimize._select_surrogate_candidates(proposals, history, 12, ('x',), {'x':[0,1]}, features, 42)
            floors.append(observed['random_exploration_floor'])
            self.assertGreaterEqual(observed['actual_selection_counts']['random'], floors[-1])
        self.assertGreater(floors[0], floors[1])
        self.assertGreater(floors[1], 0)

    def test_conditional_canonicalization_prevents_duplicate_evaluations(self):
        from types import SimpleNamespace
        from optimizer_candidates import SmartCandidateGenerator
        adapter = SimpleNamespace(default_values=lambda base: {'enabled':False,'period':10},
            canonicalize_candidate=lambda p,b: {**p, 'period':p['period'] if p['enabled'] else 10},
            validate_candidate=lambda p:True, module=SimpleNamespace())
        generator = SmartCandidateGenerator({'enabled':[False,True], 'period':[10,20]}, strategy_adapter=adapter)
        candidates = generator.generate(4)
        self.assertEqual(len(candidates), 3)
        self.assertEqual(generator.generation_stats['canonical_unique'], 3)
        self.assertGreater(generator.generation_stats['canonicalized'], 0)
        self.assertGreater(generator.generation_stats['previously_seen'], 0)

    def test_failed_walk_forward_fold_is_not_hidden_by_high_mean(self):
        candidate_rows = [dict(candidate_id='a', params={})]
        folds = {str(i): [dict(candidate_id='a', objective_score=score,
                              time_normalized_score=score, result=metrics(100))]
                 for i, score in enumerate((10000, None, 10000))}
        result = optimize._aggregate_walk_forward_records(folds, candidate_rows, .15)[0]
        self.assertIsNone(result['objective_score'])
        self.assertIn('failed', result['error'])

    def test_plateau_is_supported_and_categorical_order_is_irrelevant(self):
        from research_statistics import parameter_plateau_scores
        rows = [dict(candidate_id=str(x), params={'x':x}, robust_score=score)
                for x,score in enumerate((0,20,0,0,15,16,15))]
        measured = parameter_plateau_scores(rows, {'x':list(range(7))})
        self.assertGreater(measured['5']['plateau_stability'], measured['1']['plateau_stability'])
        categories = [dict(candidate_id=label, params={'category':label}, robust_score=i+1)
                      for i,label in enumerate(('a','b','c'))]
        first = parameter_plateau_scores(categories, {'category':['a','b','c']})
        second = parameter_plateau_scores(categories, {'category':['c','a','b']})
        self.assertEqual(first, second)

    def test_synthetic_benchmark_discovers_broad_region_at_equal_budgets(self):
        from optimizer_experiments import synthetic_intelligence_benchmark
        with tempfile.TemporaryDirectory() as directory:
            report = synthetic_intelligence_benchmark(directory, seeds=(11,29), budget=128)
        self.assertTrue(all(r['candidate_evaluations'] == 128 and r['synthetic_backtests'] == 1664 for r in report['runs']))
        self.assertTrue(all(r['accepted_winner'] is not None and r['canonical_unique_ratio']==1 for r in report['runs']))
        self.assertTrue(report['controls']['stable']['eligible'])
        self.assertFalse(report['controls']['date_spike']['eligible'])
        self.assertFalse(report['controls']['negative']['eligible'])
        for seed in (11,29):
            rows = {r['method']:r for r in report['runs'] if r['seed']==seed}
            # Continuous economic labels can tie on the number of temporally
            # eligible candidates while finding a stronger qualified candidate.
            self.assertGreaterEqual(rows['single_stage']['qualified'], rows['random']['qualified'])
            self.assertGreaterEqual(rows['single_stage']['best_qualified_evidence'], rows['random']['best_qualified_evidence'])
        totals = {method: sum(r['qualified'] for r in report['runs'] if r['method']==method)
                  for method in ('single_stage','random')}
        self.assertGreater(totals['single_stage'], totals['random'])
        for comparison in report['exploration_floor_comparison']:
            self.assertEqual(comparison['qualified'], 12)
            if comparison['exploration_floor']:
                self.assertGreater(comparison['actual_sources']['random'], 0)


class TemporalExecutionTests(unittest.TestCase):
    def setUp(self):
        self.args = optimize.build_parser().parse_args(['--strategy','tests.fixtures.temporal_plugin:run','-w','1','--log-every','0'])
        self.adapter = optimize._adapter_from_spec('tests.fixtures.temporal_plugin:run')
        self.grid = {'allocation':[.2,.5,.8]}
        self.state = dict(config=dict(strategy=self.adapter.identifier, parameter_grid=self.grid,
            ranges={'final':['2023-01-01','2026-01-01'], 'discovery':['2025-01-01','2026-01-01']},
            seed=42, indicator_warmup=False), optimizer_features={}, temporal_policy=asdict(TemporalPolicy()),
            date_protocol={'holdout_start':'2026-01-01'}, temporal_fingerprints={'data_sha256':'d','code_sha256':'c'})
        self.calls = []
        self.coverage = dict(first_candle='2020-01-01', end_exclusive='2026-09-01')
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.stack.enter_context(patch('optimize._market_data_coverage', return_value=self.coverage))
        self.stack.enter_context(patch('optimize._init_worker'))
        self.stack.enter_context(patch('optimize._range_candle_count', return_value=1000))
        self.worker = self.stack.enter_context(patch('optimize._evaluate_candidate', side_effect=self.evaluate))

    def evaluate(self, cid, params, base, start, end, *args):
        self.calls.append((cid, str(start), str(end)))
        return cid, params, metrics(), .01, None

    def run_audit(self, directory, cycle, rows=None):
        return run_periodic_audit(self.args, rows or [candidate(),candidate('b', .8)], directory, cycle,
                                  self.state, self.grid, self.adapter, {})

    def test_cycle_24_25_50_shared_matrix_and_completed_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertIsNone(self.run_audit(temp, 24))
            self.assertEqual(self.calls, [])
            report = self.run_audit(temp, 25)
            self.assertEqual(len(self.calls), 24)
            a, b = sorted({c[0] for c in self.calls})
            self.assertEqual({c[1:] for c in self.calls if c[0]==a}, {c[1:] for c in self.calls if c[0]==b})
            self.state = json.loads(json.dumps(self.state))
            self.assertEqual(report, self.run_audit(temp, 25))
            self.assertEqual(len(self.calls), 24)
            second = self.run_audit(temp, 50)
            self.assertNotEqual(report['windows'], second['windows'])
            self.assertEqual(len(self.calls), 48)
            self.assertEqual(second['candidate_evidence'][a]['windows_evaluated'], 24)

    @unittest.skipUnless(os.name == 'nt', 'Windows extended-length paths')
    def test_cycle_25_long_output_path_and_partial_resume(self):
        def interrupted(*args):
            if len(self.calls) == 3:
                raise KeyboardInterrupt()
            return self.evaluate(*args)
        # Cleanup also needs extended paths once the test creates long filenames.
        from optimizer_temporal import extended_path
        temp_root = extended_path(tempfile.gettempdir())
        with tempfile.TemporaryDirectory(dir=temp_root) as temp:
            output = Path(temp.removeprefix('\\\\?\\')) / ('campaign_' + 'x' * 55)
            self.worker.side_effect = interrupted
            with self.assertRaises(KeyboardInterrupt):
                self.run_audit(output, 25)
            self.worker.side_effect = self.evaluate
            report = self.run_audit(output, 25)
            self.assertTrue(report['completed'])
            self.assertEqual(len(self.calls), 24)
            self.assertEqual(len(set(self.calls)), 24)
            self.assertEqual(report, self.run_audit(output, 25))
            self.assertEqual(len(self.calls), 24)

    def test_cache_reuses_compatible_pairs_but_never_incompatible_fingerprints(self):
        with tempfile.TemporaryDirectory() as temp:
            first = self.run_audit(temp, 25)
            with patch('optimize._generate_random_audit_windows', return_value=first['windows']):
                second = self.run_audit(temp, 50)
                self.assertEqual(len(self.calls), 24)
                self.assertEqual(second['compute']['evaluations_reused'], 24)
                self.assertEqual(second['compute']['evaluations_executed'], 0)
                self.state['temporal_fingerprints']['data_sha256'] = 'changed'
                self.run_audit(temp, 75)
                self.assertEqual(len(self.calls), 48)

    def test_partial_window_resume_does_not_repeat_flushed_results(self):
        def interrupted(*args):
            if len(self.calls) == 3:
                raise KeyboardInterrupt()
            return self.evaluate(*args)
        with tempfile.TemporaryDirectory() as temp:
            self.worker.side_effect = interrupted
            with self.assertRaises(KeyboardInterrupt):
                self.run_audit(temp, 25)
            self.worker.side_effect = self.evaluate
            report = self.run_audit(temp, 25)
            self.assertEqual(len(self.calls), 24)
            self.assertEqual(len(set(self.calls)), 24)
            self.assertTrue(report['completed'])

    def test_missing_fingerprint_cannot_accept_and_does_not_execute(self):
        self.state['temporal_fingerprints'] = {}
        with tempfile.TemporaryDirectory() as temp:
            rows = [candidate()]
            report = self.run_audit(temp, 25, rows)
            self.assertFalse(report['completed'])
            self.assertEqual(rows[0]['decision'], 'WATCH')
            self.assertEqual(self.calls, [])

    def test_auto_integration_uses_global_staged_cycle_and_research_manifest(self):
        args = optimize.build_parser().parse_args([
            '--strategy','tests.fixtures.temporal_plugin:run','--auto','--auto-tests','2',
            '--auto-validation-top','2','--auto-stress-top','2','--auto-final-top','2',
            '--auto-cycles','1','--workers','1','--log-every','0','--excel-top','0',
            '--auto-stress-start','2023-01-01','--auto-stress-end','2024-01-01',
            '--auto-validation-start','2024-01-01','--auto-discovery-start','2025-01-01',
            '--auto-end','2026-01-01'])
        args._temporal_cycle_offset = 24
        args._temporal_fingerprints = self.state['temporal_fingerprints']
        args._date_protocol = self.state['date_protocol']
        def index(value):
            return int(value) if isinstance(value, int) else (datetime.fromisoformat(str(value))-datetime(2020,1,1)).days*96
        with tempfile.TemporaryDirectory() as temp, patch('optimize._bound_index', side_effect=index):
            args.output_dir = temp
            optimize.run_auto_optimization(args, grid={'allocation':[.1,.2]})
            reports = list((Path(temp)/'temporal_audit').glob('*/cycle_000025/report.json'))
            self.assertEqual(len(reports), 1)
            report = json.loads(reports[0].read_text())
            self.assertTrue(report['completed'])
            self.assertGreater(report['candidate_count'], 0)
            manifest = json.loads((Path(temp)/'best_params_manifest.json').read_text())
            # Small legacy funnel omits WF, so temporal success alone cannot fabricate ACCEPT.
            self.assertEqual(manifest['status'], 'WATCH_research_candidate')
            state = json.loads((Path(temp)/'auto_state.json').read_text())
            self.assertIn('25', state['temporal_audits'])


if __name__ == '__main__':
    unittest.main()
