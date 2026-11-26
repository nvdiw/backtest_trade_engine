"""Automatic search horizons, common comparison, exact reuse and restart parity."""
import contextlib
import copy
import csv
from datetime import datetime, timedelta
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from optimization_dates import auto_cycle_plan
from optimizer_selection import compare_fixed_reference, _auto_candidate_rank_key


def market_index(value):
    value = optimize._parse_bound(value)
    return value if isinstance(value, int) else datetime.fromisoformat(str(value)).toordinal() * 96


def automatic_args(directory, cycles=4, tests=20):
    args = optimize.build_parser().parse_args(['--auto', '--auto-tests', str(tests),
        '--cycles', str(cycles), '--auto-validation-top', '4', '--auto-stress-top', '3',
        '--auto-final-top', '2', '--auto-walk-forward-top', '2', '--auto-advanced-min-candidates', '4',
        '--auto-surrogate-min-samples', '10000', '--workers', '1', '--excel-top', '0', '--log-every', '0',
        '--output-dir', str(directory)])
    optimize._apply_date_policy(args, dict(first_candle='2020-01-01', last_candle='2026-09-30 23:45:00',
                                          end_exclusive='2026-10-01'))
    return args


def profitable(tune, start, end):
    def bound(value):
        parsed = optimize._parse_bound(value)
        return (datetime.fromordinal(parsed // 96) + timedelta(minutes=15 * (parsed % 96))
                if isinstance(parsed, int) else datetime.fromisoformat(str(parsed)))
    months = max(1, round((bound(end) - bound(start)).days / 30.4375))
    monthly = .09 if tune['x'] == 0 else .06
    return dict(score=10., total_profit=100., total_profit_percent=100 * ((1 + monthly) ** months - 1),
        maximum_drawdown=-2., closed_trades=120 * months, long_trades=60 * months, short_trades=60 * months,
        long_profit=50., short_profit=50., liquidations=0, monthly_returns=[monthly] * months,
        calendar_months=months, monthly_observed_months=months, monthly_full_months=months)


class HorizonPlanningTests(unittest.TestCase):
    def test_default_schedule_repeats_and_keeps_all_common_ranges(self):
        args = automatic_args('unused')
        ranges = optimize._auto_ranges(args, args.auto_end)
        plans = [auto_cycle_plan(args._date_protocol, ranges, 5000, n) for n in range(1, 7)]
        self.assertEqual([p['months'] for p in plans], [12, 18, 36, 12, 18, 36])
        self.assertEqual([p['tests'] for p in plans], [5000, 3000, 2000] * 2)
        self.assertEqual([p['ranges']['discovery'][0] for p in plans[:3]],
                         ['2025-10-01', '2025-04-01', '2023-10-01'])
        for plan in plans:
            for stage in ('validation', 'stress', 'walk_forward', 'final'):
                self.assertEqual(plan['ranges'][stage], ranges[stage])
        self.assertEqual(plans[0], plans[3])

    def test_resume_freezes_anchor_and_legacy_or_fixed_protocol_stays_static(self):
        args = automatic_args('unused')
        frozen = copy.deepcopy(args._date_protocol)
        optimize._apply_date_policy(args, dict(first_candle='2020-01-01', last_candle='2027-01-31',
                                              end_exclusive='2027-02-01'))
        optimize._restore_frozen_date_protocol(args, frozen)
        ranges = optimize._auto_ranges(args, args.auto_end)
        self.assertEqual(auto_cycle_plan(args._date_protocol, ranges, 12000, 2)['tests'], 7200)
        self.assertEqual(auto_cycle_plan(args._date_protocol, ranges, 12000, 3)['ranges']['discovery'][1], '2026-10-01')
        for protocol in ({'policy': 'fixed'}, {'policy': 'auto'}):
            for cycle in (1, 2, 3, 100):
                self.assertEqual(auto_cycle_plan(protocol, ranges, 8000, cycle), dict(tests=8000, ranges=ranges))

    def test_end_of_month_and_explicit_shorter_history(self):
        args = automatic_args('unused')
        protocol = optimize._apply_date_policy(args, dict(first_candle='2018-01-01', last_candle='2024-02-29',
                                                         end_exclusive='2024-02-29'))
        ranges = optimize._auto_ranges(args, args.auto_end)
        plan = auto_cycle_plan(protocol, ranges, 5000, 1)
        self.assertEqual(plan['ranges']['discovery'][0], '2023-02-28')
        args.rolling_development_months = 24
        self.assertNotIn('cycle_schedule', optimize._apply_date_policy(args, dict(
            first_candle='2018-01-01', last_candle='2024-02-29', end_exclusive='2024-02-29')))

    def test_compact_history_keeps_range_identity_and_never_mixes_horizons(self):
        records = [dict(candidate_id=f'c{n:06d}-000001', learning_score=.5,
                        params={'x': n}, range_start=start, range_end='2026-10-01')
                   for n, start in enumerate(('2025-10-01', '2025-04-01', '2023-10-01'), 1)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'history.json.gz'
            optimize._write_surrogate_history_cache(path, records, ('x',), 3)
            restored, cycle = optimize._read_surrogate_history_cache(path, ('x',))
            self.assertEqual(cycle, 3)
            self.assertEqual([r['params']['x'] for r in optimize._horizon_history(
                restored, ['2025-04-01 00:00:00', '2026-10-01'])], [2])
            self.assertEqual(optimize._horizon_history([dict(params={'x': 4}, learning_score=1.)],
                                                     ['2025-04-01', '2026-10-01']), [])

    def test_seen_signatures_are_scoped_to_selected_discovery_range(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contexts = {}
            for cycle, start in ((1, '2025-10-01'), (2, '2025-04-01')):
                folder = root / 'cycles' / f'cycle_{cycle:06d}'
                folder.mkdir(parents=True)
                optimize._write_candidate_plan(folder / 'discovery_candidates.json', cycle, 'discovery',
                    [dict(candidate_id=str(cycle), params={'x': cycle})])
                optimize._write_candidate_plan(folder / 'discovery_pool_candidates.json', cycle, 'discovery_pool',
                    [dict(candidate_id='unselected', params={'x': 99})])
                contexts[str(cycle)] = {'ranges': {'discovery': [start, '2026-10-01']}}
            optimize._write_json(root / 'auto_state.json', dict(horizon_search={'cycles': contexts}))
            self.assertEqual(optimize._load_auto_seen(root, ('x',), ['2025-10-01', '2026-10-01']), {(1,)})
            self.assertEqual(optimize._load_auto_seen(root, ('x',), ['2025-04-01', '2026-10-01']), {(2,)})

    def test_common_reference_ranking_is_unchanged_by_discovery_return_or_rank(self):
        metrics = profitable({'x': 0}, '2023-10-01', '2026-10-01')
        metrics.update(time_normalized_score=10., range_start='2023-10-01', range_end='2026-10-01')
        first = dict(candidate_id='a', params={'x': 0}, robust_score=12.,
            stage_metrics={s: dict(metrics) for s in optimize.AUTO_STAGE_ORDER})
        second = copy.deepcopy(first)
        second['candidate_id'] = 'b'
        second['robust_score'] = 1000.
        first.update(recency_score=1., stage_consistency_score=2.)
        second.update(recency_score=100., stage_consistency_score=99.)
        second['stage_metrics']['discovery'].update(total_profit_percent=999999., monthly_returns=[.50] * 12)
        compare_fixed_reference([first, second])
        self.assertEqual(first['robust_score'], second['robust_score'])
        self.assertEqual(first['comparison_ranges'], second['comparison_ranges'])
        self.assertNotIn('discovery', first['comparison_ranges'])
        self.assertEqual(_auto_candidate_rank_key(first), _auto_candidate_rank_key(second))


class HorizonExecutionTests(unittest.TestCase):
    @patch('ma_strategy.validate_parameter_grid', lambda grid: None)
    def test_cycle_plans_leaders_random_share_and_interrupted_resume_match_fresh(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            observed = {'fresh': [], 'resumed': []}
            interrupted = False
            original = optimize._evaluate_candidate

            def execute(name):
                args = automatic_args(root / name)

                def evaluation(cid, params, base, start, end, warmup=True, spec=None, research=False, indicator_warmup_candles=None):
                    nonlocal interrupted
                    if name == 'resumed' and cid.startswith('c000002-') and len([
                            r for r in observed[name] if r[0].startswith('c000002-')]) == 3 and not interrupted:
                        interrupted = True
                        raise KeyboardInterrupt
                    costs = tuple((key, value) for key, value in sorted({**base, **params}.items())
                                  if key in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h',
                                             'maintenance_margin_rate', 'liquidation_fee_rate'))
                    observed[name].append((cid, params['x'], str(start), str(end), research, indicator_warmup_candles, costs))
                    return original(cid, params, base, start, end, warmup, spec, research, indicator_warmup_candles)

                with patch('optimize._evaluate_candidate', side_effect=evaluation):
                    optimize.run_auto_optimization(args, grid={'x': list(range(200))})
                    if name == 'resumed':
                        saved = json.loads((root / name / 'auto_state.json').read_text())
                        self.assertEqual(saved['status'], 'interrupted')
                        args.resume = True
                        optimize.run_auto_optimization(args, grid={'x': list(range(200))})
                return json.loads((root / name / 'auto_state.json').read_text())

            with contextlib.redirect_stdout(io.StringIO()), patch('optimize._bound_index', side_effect=market_index), \
                    patch('optimize._maximum_candidate_warmup', return_value=0), patch('optimize._init_worker'), \
                    patch('optimize.ma_strategy', side_effect=profitable), \
                    patch('optimize._run_random_window_audit', return_value=None):
                fresh, resumed = execute('fresh'), execute('resumed')
            for state in (fresh, resumed):
                self.assertEqual(state['cycles_completed'], 4)
                self.assertEqual([p['months'] for p in state['horizon_search']['cycles'].values()], [12, 18, 36, 12])
                self.assertEqual([p['tests'] for p in state['horizon_search']['cycles'].values()], [20, 12, 8, 20])
                self.assertEqual(set(state['horizon_search']['leaders']), {'12', '18', '36'})
                self.assertTrue(any(p.get('evaluations_reused', 0) for p in state['compute_budget'].values()))
                self.assertEqual(state['search_progress']['scope'], json.dumps(state['config']['ranges']['final']))
            for cycle, count in enumerate((20, 12, 8, 20), 1):
                folder = Path('cycles') / f'cycle_{cycle:06d}'
                left = optimize._read_candidate_plan(root / 'fresh' / folder / 'discovery_candidates.json')
                right = optimize._read_candidate_plan(root / 'resumed' / folder / 'discovery_candidates.json')
                self.assertEqual(left, right)
                self.assertEqual(len(left), count)
                generated = json.loads((root / 'fresh' / folder / 'candidate_generation.json').read_text())
                self.assertGreaterEqual(generated['random_reserved'], math.ceil(count * .25))
                if cycle in (2, 3):
                    self.assertGreater(generated['horizon_carried'], 0)
            for name, rows in observed.items():
                signatures = [(x, start, end, research, warmup, costs) for _, x, start, end, research, warmup, costs in rows]
                self.assertEqual(len(signatures), len(set(signatures)), name)
            self.assertEqual(len(observed['fresh']), len(observed['resumed']))
            self.assertEqual(fresh['total_evaluations'], len(observed['fresh']))
            self.assertEqual(resumed['total_evaluations'], len(observed['resumed']))

    def test_reuse_respects_warmup_details_range_and_risk_and_survives_plan_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            args = optimize.build_parser().parse_args(['--strategy', 'example', '--auto', '--workers', '1',
                '--excel-top', '0', '--log-every', '0', '--output-dir', directory])
            args._scheduled_observation_index = {}
            state = dict(cycle=1, stage='discovery', total_evaluations=0,
                config=dict(strategy='example', parameter_grid={'period': [2, 3]}, base_tune={},
                            indicator_warmup=True, ranges={'final': [0, 100], 'discovery': [0, 60]}),
                optimizer_features=optimize._auto_feature_configuration(args),
                date_protocol={'cycle_schedule': {'version': 1}})

            def evaluate(cid, params, *unused):
                persisted = json.loads((Path(directory) / 'auto_state.json').read_text())
                self.assertIn('observation_context', persisted['compute_budget'][f'{cycle}:{stage}'])
                return cid, params, dict(score=1., closed_trades=10, total_profit=10.,
                    total_profit_percent=10., maximum_drawdown=-1.), .001, None

            invocations = [(1, 'discovery', 2, 60, 0), (2, 'validation', 2, 60, 0),
                           (3, 'discovery', 2, 60, 1), (4, 'final', 2, 60, 1),
                           (5, 'validation', 2, 70, 0), (6, 'validation', 3, 60, 0),
                           (7, 'validation', 2, 60, 0)]
            with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                    patch('optimize._evaluate_candidate', side_effect=evaluate) as engine:
                for cycle, stage, period, end, warmup in invocations:
                    if cycle == 7:
                        state['config']['max_drawdown_termination_limit'] = 20.
                    folder = Path(directory) / 'cycles' / f'cycle_{cycle:06d}'
                    folder.mkdir(parents=True)
                    state.update(cycle=cycle, stage=stage, stage_completed=0)
                    plan = [dict(candidate_id=f'c{cycle}', params={'period': period})]
                    plan_path = folder / f'{stage}_candidates.json'
                    optimize._write_candidate_plan(plan_path, cycle, stage, plan)
                    rows, interrupted = optimize._run_auto_stage(args, cycle, stage, plan, 0, end,
                        {}, folder, state, Path(directory) / 'auto_state.json', fixed_warmup_override=warmup)
                    self.assertFalse(interrupted)
                    if cycle == 2:
                        self.assertEqual(rows[0]['observation_reused_from'], '1:discovery:c1')
                    else:
                        self.assertNotIn('observation_reused_from', rows[0])
                    plan_path.unlink()  # Production removes redundant completed plans.
                self.assertEqual(engine.call_count, 6)
                self.assertEqual(state['total_evaluations'], 6)

    @patch('ma_strategy.validate_parameter_grid', lambda grid: None)
    def test_finite_space_finishes_all_three_horizons_and_then_stops(self):
        with tempfile.TemporaryDirectory() as directory:
            args = automatic_args(directory, cycles=0, tests=4)
            with contextlib.redirect_stdout(io.StringIO()), patch('optimize._bound_index', side_effect=market_index), \
                    patch('optimize._maximum_candidate_warmup', return_value=0), patch('optimize._init_worker'), \
                    patch('optimize.ma_strategy', side_effect=profitable), \
                    patch('optimize._run_random_window_audit', return_value=None):
                optimize.run_auto_optimization(args, grid={'x': [0]})
            state = json.loads((Path(directory) / 'auto_state.json').read_text())
            self.assertEqual(state['status'], 'exhausted')
            self.assertEqual(set(state['horizon_search']['exhausted_months']), {12, 18, 36})
            self.assertEqual(set(state['horizon_search']['leaders']), {'12', '18', '36'})

    def test_reconciliation_does_not_count_reused_rows_as_new_backtests(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / 'cycles' / 'cycle_000001'
            folder.mkdir(parents=True)
            (folder / 'final_results.csv').write_text('candidate_id,observation_reused_from\na,\nb,1:final:old\nc,\n')
            state = dict(total_evaluations=10, cycle=1, stage='final', stage_completed=1,
                         date_protocol={'cycle_schedule': {'version': 1}})
            self.assertEqual(optimize._reconcile_auto_evaluations(directory, state), 11)
            state['total_evaluations'] = 11
            state['stage_completed'] = optimize._stage_resume_count(state, folder, 'final')
            self.assertEqual(state['stage_completed'], 3)
            self.assertEqual(optimize._reconcile_auto_evaluations(directory, state), 11)


if __name__ == '__main__':
    unittest.main()
