"""Monthly preferences and bounded, paired, resumable Auto robustness audits."""
import contextlib
import copy
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from optimizer_learning import monthly_stability_evidence, annotate_auto_stability, _record_comparable_score
from optimizer_neighborhood import stability_neighbors, execution_cost_cases, robustness_evidence
from optimizer_selection import _auto_candidate_decision, compare_fixed_reference, prefer_monthly_stability, _auto_candidate_rank_key
from search_progress import update_search_progress


def result(values=None, monthly=.075, dd=-4.):
    values = [monthly] * 36 if values is None else values
    profit = 100 * math.expm1(math.fsum(math.log1p(v) for v in values))
    return dict(score=99., total_profit=profit, total_profit_percent=profit, maximum_drawdown=dd,
        closed_trades=len(values) * 60, long_trades=len(values) * 30, short_trades=len(values) * 30,
        long_profit=profit / 2, short_profit=profit / 2, liquidations=0, monthly_returns=values,
        calendar_months=len(values), monthly_full_months=len(values), monthly_observed_months=len(values))


def observation(cid, params, financial=None):
    financial = financial or result()
    score = optimize._objective_score(financial)
    return dict(candidate_id=cid, params=params, result=financial, objective_score=score,
                time_normalized_score=score, range_start=20, range_end=100, range_candles=80, duration=.001, error=None)


class StabilityPreferenceTests(unittest.TestCase):
    def test_more_profitable_months_and_smaller_losses_and_drawdown_reduce_penalty(self):
        steady = result()
        uneven = result([.12] * 30 + [-.03] * 6, dd=-16.)
        a, b = monthly_stability_evidence(steady), monthly_stability_evidence(uneven)
        self.assertEqual(a['positive_months'], 36)
        self.assertEqual(b['positive_months'], 30)
        self.assertGreater(uneven['total_profit_percent'], steady['total_profit_percent'])
        self.assertLess(a['penalty'], b['penalty'])
        self.assertLess(monthly_stability_evidence(result(dd=-2))['penalty'],
                        monthly_stability_evidence(result(dd=-15))['penalty'])
        small, deep = result([.08] * 35 + [-.01]), result([.08] * 35 + [-.20])
        self.assertLess(monthly_stability_evidence(small)['penalty'], monthly_stability_evidence(deep)['penalty'])

    def test_raw_financials_and_objective_are_not_rewritten_and_annotation_is_idempotent(self):
        financial = result()
        original = copy.deepcopy(financial)
        row = observation('a', {'x': 1}, financial)
        raw = row['time_normalized_score']
        annotate_auto_stability([row])
        preferred = _record_comparable_score(row)
        annotate_auto_stability([row])
        self.assertEqual(financial, original)
        self.assertEqual(row['objective_score'], raw)
        self.assertEqual(row['time_normalized_score'], raw)
        self.assertEqual(_record_comparable_score(row), preferred)
        self.assertLess(preferred, raw)

    def test_equal_net_return_and_drawdown_prefers_more_profitable_months(self):
        positive = math.expm1((36 * math.log1p(.075) - 6 * math.log1p(-.03)) / 30)
        steady, uneven = result(), result([positive] * 30 + [-.03] * 6)
        self.assertAlmostEqual(steady['total_profit_percent'], uneven['total_profit_percent'])
        rows = [dict(robust_score=80., stability_policy_version=1, params={},
                     stage_metrics={s: copy.deepcopy(financial) for s in optimize.AUTO_STAGE_ORDER})
                for financial in (steady, uneven)]
        for row in rows:
            prefer_monthly_stability(row)
        self.assertGreater(_auto_candidate_rank_key(rows[0]), _auto_candidate_rank_key(rows[1]))

    def test_missing_months_or_nonfinite_observations_never_gain_confidence(self):
        for financial in ({'score': 1000}, result(values=[.08, float('nan')]), result(dd=float('inf'))):
            evidence = monthly_stability_evidence(financial)
            self.assertFalse(evidence['available'])
            self.assertEqual(evidence['penalty'], 40.)
        partial = result()
        partial['calendar_months'] = 40
        self.assertLess(monthly_stability_evidence(partial)['positive_ratio'], 1.)

    def test_legacy_campaign_disables_new_preference_and_keeps_new_defaults_internal(self):
        args = optimize.build_parser().parse_args(['--auto'])
        self.assertEqual(optimize._auto_feature_configuration(args)['stability_policy_version'], 1)
        optimize._restore_auto_resume_args(args, dict(config={'strategy': 'ma_strategy:ma_strategy'}, optimizer_features={}))
        self.assertEqual(optimize._auto_feature_configuration(args)['stability_policy_version'], 0)

    def test_progress_recognizes_stability_gains_without_more_raw_profit(self):
        state = dict(config={'ranges': {'final': [0, 100]}, 'stagnation_stop_cycles': 0},
                     optimizer_features={'stability_policy_version': 1})
        row = dict(robust_score=10., decision='WATCH', stage_metrics={'final': result()})
        update_search_progress(state, [row], 1, 1, 10)
        update_search_progress(state, [row], 2, 1, 10)
        self.assertEqual(state['search_progress']['stalled_cycles'], 1)
        improved = {**row, 'robust_score': 11.}
        update_search_progress(state, [improved], 3, 1, 10)
        self.assertEqual(state['search_progress']['stalled_cycles'], 0)
        self.assertTrue(state['search_progress']['stability_improved'])

    def test_real_audit_feedback_teaches_failures_and_preserves_other_candidates(self):
        history = [dict(candidate_id=k, learning_score=.8) for k in ('bad', 'good', 'other')]
        optimize._apply_auto_robustness_feedback(history, [dict(candidate_id='bad', score=80., hard_failure=True),
                                                         dict(candidate_id='good', score=60., hard_failure=False)])
        self.assertEqual(history[0]['learning_score'], 0.)
        self.assertEqual(history[1]['learning_score'], .8)
        self.assertEqual(history[2]['learning_score'], .8)
        self.assertEqual(history[1]['learning_source'], 'monthly_stability_and_execution_robustness')


class RobustnessPlanningTests(unittest.TestCase):
    def test_coupled_adjacent_neighbors_are_reproducible_unique_and_inside_profile(self):
        from types import SimpleNamespace
        adapter = SimpleNamespace(validate_candidate=lambda p: True, canonicalize_candidate=lambda p, b: p)
        grid = {k: list(range(5)) for k in ('a', 'b', 'c')}
        params = {k: 2 for k in grid}
        kwargs = dict(interactions=[{'parameters': ['a', 'b']}], limit=8, seed=42)
        neighbors = stability_neighbors(params, grid, adapter, **kwargs)
        self.assertEqual(neighbors, stability_neighbors(params, grid, adapter, **kwargs))
        self.assertEqual(len(neighbors), 8)
        self.assertEqual(len({tuple(p.values()) for p in neighbors}), 8)
        self.assertTrue(any(sum(p[k] != params[k] for k in grid) == 2 for p in neighbors))
        self.assertTrue(all(p[k] in grid[k] for p in neighbors for k in grid))

    def test_execution_scenarios_are_supported_adverse_and_cannot_change_strategy_parameters(self):
        cases = execution_cost_cases({'adverse': {'fee_rate': .0007}, 'severe': {'fee_rate': .001}}, {'fee_rate': .0005})
        self.assertEqual([c['overrides']['fee_rate'] for c in cases], [.0007, .001])
        self.assertEqual(execution_cost_cases({'adverse': {'fee_rate': .0007}}, {'period': 2}), [])
        self.assertEqual(execution_cost_cases({'adverse': {'fee_rate': .0001}}, {'fee_rate': .0005}), [])
        for bad in ({'leverage': 100}, {'fee_rate': float('nan')}, {'fee_rate': -1}):
            with self.assertRaises(ValueError):
                execution_cost_cases({'bad': bad}, {'fee_rate': .0005})

    def test_cost_failure_or_missing_data_and_fragile_neighbors_cannot_pass(self):
        center = observation('c', {})
        annotate_auto_stability([center])
        lost = observation('lost', {}, result(values=[-.01] * 36))
        annotate_auto_stability([lost])
        case = {'name': 'adverse', 'overrides': {'fee_rate': .001}}
        good = robustness_evidence(center, [center], [(case, center),
                                   ({'name': 'severe', 'overrides': {'fee_rate': .002}}, center)])
        self.assertEqual(good['status'], 'PASS')
        failure = robustness_evidence(center, [center], [(case, lost)])
        self.assertTrue(failure['hard_failure'])
        missing = {**center, 'candidate_id': 'missing', 'error': 'failed', 'result': {}}
        self.assertNotEqual(robustness_evidence(center, [center], [(case, missing)])['status'], 'PASS')
        fragile = robustness_evidence(center, [lost], [(case, center)])
        self.assertEqual(fragile['neighbor_qualified_ratio'], 0.)
        self.assertEqual(fragile['status'], 'WATCH')
        finalist = dict(robust_score=90., stage_metrics={s: result() for s in optimize.AUTO_STAGE_ORDER},
                        robustness_required=True, robustness_audit=failure)
        decision = _auto_candidate_decision(finalist)
        self.assertEqual(decision['decision'], 'REJECT')
        self.assertNotIn('eligible for independent Research validation', decision['decision_reasons'])


class RobustnessExecutionTests(unittest.TestCase):
    def test_bounded_paired_audit_restarts_exactly_and_costs_override_fixed_grid_fees(self):
        with tempfile.TemporaryDirectory() as directory:
            args = optimize.build_parser().parse_args(['--auto', '--date-policy', 'fixed', '--workers', '1',
                '--auto-stress-start', '0', '--auto-validation-start', '20', '--auto-discovery-start', '40',
                '--auto-end', '100', '--output-dir', directory, '--excel-top', '0', '--log-every', '0'])
            grid = dict(entry_score_threshold=list(range(3, 14)), exit_score_threshold=list(range(2, 12)), fee_rate=[.0005])
            adapter = optimize._adapter_from_args(args)
            base = adapter.default_values({})
            config = optimize._auto_configuration(args, 'full', grid, base, 'test', 100)
            config['active_profile'] = {'profile': 'test'}
            state = dict(config=config, optimizer_features=optimize._auto_feature_configuration(args),
                cycle=1, stage='final', stage_completed=0, total_evaluations=0,
                compute_budget={'1:final': {'observation_context': {'warmup': 0}}},
                robustness_policy=dict(version=1, top=5, neighbors=8, tests_per_center=10, maximum_tests=50,
                                       cost_scenarios=optimize.DEFAULT_EXECUTION_SCENARIOS))
            raw = [observation(f'c000001-{n:06d}', dict(entry_score_threshold=5 + n,
                   exit_score_threshold=5, fee_rate=.0005)) for n in range(1, 7)]
            annotate_auto_stability(raw)
            finalists = optimize._combine_auto_stage_records({s: copy.deepcopy(raw) for s in optimize.AUTO_STAGE_ORDER})
            compare_fixed_reference(finalists)
            original_financials = copy.deepcopy([r['stage_metrics']['final'] for r in finalists])
            folder = Path(directory) / 'cycles' / 'cycle_000001'
            folder.mkdir(parents=True)
            calls, interrupted_once = [], False

            def evaluate(cid, params, effective_base, start, end, warmup, spec, detail, fixed_warmup):
                nonlocal interrupted_once
                if cid.endswith('-e02') and not interrupted_once:
                    interrupted_once = True
                    raise KeyboardInterrupt
                effective = {**effective_base, **params}
                calls.append((cid, effective, start, end, detail, fixed_warmup))
                monthly = .065 + effective['entry_score_threshold'] * .0005 - (effective['fee_rate'] - .0005) * 3
                return cid, params, result(monthly=monthly), .001, None

            with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                    patch('optimize._maximum_candidate_warmup', return_value=1), \
                    patch('optimize._evaluate_candidate', side_effect=evaluate):
                _, stopped = optimize._audit_auto_robustness(args, copy.deepcopy(finalists), raw, grid, base,
                    1, folder, state, Path(directory) / 'auto_state.json')
                self.assertTrue(stopped)
                args._scheduled_observation_index = {}  # New process after restart.
                audited, stopped = optimize._audit_auto_robustness(args, copy.deepcopy(finalists), raw, grid, base,
                    1, folder, state, Path(directory) / 'auto_state.json')
            self.assertFalse(stopped)
            self.assertEqual(len(audited), 5)
            plan = json.loads((folder / 'robustness_plan.json').read_text())
            self.assertLessEqual(plan['planned_tests'], 50)
            self.assertLessEqual(len(calls), 50)
            self.assertEqual(state['total_evaluations'], len(calls))
            signatures = [(json.dumps(p, sort_keys=True), start, end, detail, warmup)
                          for _, p, start, end, detail, warmup in calls]
            self.assertEqual(len(signatures), len(set(signatures)))
            self.assertTrue(all(detail and warmup == 1 for _, _, _, _, detail, warmup in calls))
            self.assertTrue({.0005, .0007, .001} <= {p['fee_rate'] for _, p, *_ in calls})
            self.assertTrue(all(r['robustness_required'] for r in audited))
            self.assertTrue(state['robustness_proposals'])
            self.assertEqual([r['stage_metrics']['final'] for r in finalists], original_financials)
            self.assertEqual(len(state['robustness_history']['1']), 5)


if __name__ == '__main__':
    unittest.main()
