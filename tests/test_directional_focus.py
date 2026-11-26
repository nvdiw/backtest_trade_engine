import json
import math
from pathlib import Path
import tempfile
import unittest

from directional_focus import materialize_ma, plan_focus, generate_focused, focus_outcomes, retain_reference, guard_finalists
from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy
from ma_strategy_config import build_ma_strategy_config, directional_config, DIRECTIONAL_FIELDS, EXIT_MA_FIELDS, ma_phase_config


def evidence(long=1000, short=-50, trades=40):
    metrics = dict(long_profit=long, short_profit=short, long_trades=trades, short_trades=trades)
    return [dict(params={}, stage_metrics={'final': metrics, 'validation': dict(metrics)})]


class DirectionFocusTests(unittest.TestCase):
    def setUp(self):
        self.adapter = resolve_strategy('ma')
        self.grid, self.base = materialize_ma(
            {'entry_score_threshold': [4, 5, 6, 7, 8], 'exit_score_threshold': [3, 4, 5, 6],
             'trail_retrace_pct': [1., 2., 3.], 'leverage': [1, 5, 10]}, {})

    def test_materialization_preserves_both_effective_configs_and_exact_off_grid_anchor(self):
        tune = {'entry_score_threshold': 6.25, 'short_entry_score_threshold': 4.75}
        grid, base = materialize_ma({'entry_score_threshold': [4, 6, 8]}, tune)
        before, after = build_ma_strategy_config(tune), build_ma_strategy_config(base)
        self.assertEqual(before.entry_score_threshold,6.25)
        self.assertEqual(before.short_entry_score_threshold,4.75)
        for side in ('long', 'short'):
            self.assertEqual(directional_config(before, side), directional_config(after, side))
            # Preserve the off-grid baseline without changing the requested
            # search range or its Cartesian-product budget.
            self.assertEqual(grid[side+'_entry_score_threshold'], [4,6,8])
        self.assertNotIn('entry_score_threshold', grid)
        # None exit periods intentionally inherit the corresponding entry period.
        self.assertTrue(all(base[side+'_'+key] is not None for side in ('long', 'short')
                            for key in DIRECTIONAL_FIELDS if key not in EXIT_MA_FIELDS))
        for side in ('long','short'):
            self.assertEqual(ma_phase_config(directional_config(before,side),'exit'),
                             ma_phase_config(directional_config(after,side),'exit'))

    def test_ordinary_auto_automatically_creates_independent_space(self):
        from directional_focus import auto_search_space
        grid, base, enabled = auto_search_space({'entry_score_threshold':[4,6,8]},
                                              {'entry_score_threshold':7}, self.adapter.identifier)
        self.assertTrue(enabled)
        self.assertEqual(base['long_entry_score_threshold'], 7)
        self.assertEqual(base['short_entry_score_threshold'], 7)
        self.assertNotIn('entry_score_threshold', grid)
        self.assertFalse(auto_search_space({'x':[1,2]}, {}, self.adapter.identifier)[2])
        self.assertFalse(auto_search_space({'x':[1,2]}, {}, 'pulse_strategy:pulse_strategy')[2])

    def test_explicit_side_grid_wins(self):
        grid, _ = materialize_ma({'entry_score_threshold': [4, 6], 'short_entry_score_threshold': [7, 8]}, {})
        self.assertIn(8, grid['short_entry_score_threshold'])
        self.assertNotIn(4, grid['short_entry_score_threshold'])

    def test_negative_positive_and_both_losing_directions(self):
        for long, short, side in ((1000, -50, 'short'), (-50, 1000, 'long'), (-100, -1000, 'short')):
            plan = plan_focus(evidence(long, short), self.grid, self.adapter.identifier, base=self.base)
            self.assertEqual(plan['side'], side)
            self.assertGreaterEqual(plan['fraction'], .5)
            self.assertLessEqual(plan['fraction'], .75)

    def test_sparse_nonfinite_disabled_and_conflicting_evidence_do_not_focus(self):
        cases = [evidence(trades=2), evidence(long=math.nan), evidence(100, 100)]
        conflicting = evidence()
        conflicting[0]['stage_metrics']['validation'].update(long_profit=-50, short_profit=1000)
        cases.append(conflicting)
        for rows in cases:
            self.assertIsNone(plan_focus(rows, self.grid, self.adapter.identifier)['side'])
        self.assertIsNone(plan_focus(evidence(), self.grid, self.adapter.identifier, base={'short_enabled':False})['side'])

    def test_median_resists_one_extreme_candidate_and_hysteresis(self):
        rows = evidence()*4 + evidence(-100000, 100000)
        self.assertEqual(plan_focus(rows, self.grid, self.adapter.identifier)['side'], 'short')
        rows = evidence(130, 70)  # 30% gap: retain a focus, do not initiate/switch.
        self.assertIsNone(plan_focus(rows, self.grid, self.adapter.identifier)['side'])
        self.assertEqual(plan_focus(rows, self.grid, self.adapter.identifier, {'side':'short'})['side'], 'short')
        self.assertIsNone(plan_focus(rows, self.grid, self.adapter.identifier, {'side':'long'})['side'])

    def test_actual_mutations_only_touch_requested_side_unique_repeatable(self):
        plan = plan_focus(evidence(), self.grid, self.adapter.identifier, base=self.base)
        def generate():
            g = SmartCandidateGenerator(self.grid, seed=19, baseline_params=self.base, strategy_adapter=self.adapter)
            keys_before = g.mutable_keys
            rows = generate_focused(g, 30, plan, self.base)
            self.assertEqual(g.mutable_keys, keys_before)
            return rows
        rows = generate()
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows, generate())
        self.assertEqual(len({tuple(row.values()) for row in rows}), len(rows))
        for row in rows:
            self.assertTrue(any(row[key] != self.base[key] for key in plan['mutable_parameters']))
            projected = SmartCandidateGenerator(self.grid, baseline_params=self.base, strategy_adapter=self.adapter).project(self.base)
            self.assertTrue(all(value == projected[key] for key, value in row.items() if key not in plan['mutable_parameters']))
            self.assertTrue(self.adapter.validate_candidate({**self.base, **row}))

    def test_prepare_reads_source_only_and_preserves_protocol(self):
        from directional_focus_campaign import prepare
        from optimizer_cli import build_parser
        import optimize
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp)/'source', Path(tmp)/'target'
            source.mkdir()
            args = build_parser().parse_args(['--auto', '--date-policy', 'fixed'])
            args.auto_stress_start, args.auto_stress_end = 0, 10
            args.auto_validation_start, args.auto_discovery_start = 10, 20
            config = optimize._auto_configuration(args, 'full', {'entry_score_threshold':[4, 6, 8]}, {}, 'test', 30)
            state = dict(config=config, optimizer_features=optimize._auto_feature_configuration(args), cycles_completed=3)
            rows = evidence()
            rows[0]['effective_params'] = self.base
            for name, value in [('auto_state.json',state), ('hall_of_fame.json',rows)]:
                (source/name).write_text(json.dumps(value), encoding='utf-8')
            before = {p.name:p.read_bytes() for p in source.iterdir()}
            command, payload = prepare(source, target, build_parser())
            restored = build_parser().parse_args(command)
            self.assertTrue(restored.auto_direction_focus)
            self.assertFalse(restored.resume)
            self.assertEqual(restored.date_policy, 'fixed')
            self.assertEqual(str(restored.auto_validation_start), str(config['ranges']['validation'][0]))
            self.assertEqual(payload['initial_signal']['side'], 'short')
            self.assertEqual(before, {p.name:p.read_bytes() for p in source.iterdir()})
            with self.assertRaises(ValueError):
                prepare(source, target, build_parser())
            from directional_focus_campaign import automatic_continuation
            args._resume_state = state
            args.output_dir = str(source)
            args.workers = 3
            self.assertIsNone(automatic_continuation(args, ['--auto', '--resume', str(source), '-w', '3'], build_parser()))
            self.assertFalse(source.with_name('source_adaptive_auto').exists())
            self.assertEqual(before, {p.name:p.read_bytes() for p in source.iterdir()})

    def test_outcomes_count_actual_survivors_not_missing_as_zero_profit(self):
        plan = dict(side='short', candidate_ids=['a','b'])
        rows = {'discovery':[dict(candidate_id='a',result={'short_profit':-5}),
                            dict(candidate_id='b',result={'short_profit':10})],
                'final':[dict(candidate_id='b',result={'short_profit':30})]}
        outcomes = focus_outcomes(plan, rows)
        self.assertEqual(outcomes['final']['evaluated'], 1)
        self.assertEqual(outcomes['final']['median_weak_profit'], 30)

    def test_reference_survives_pruning_without_duplicate_id(self):
        reference = {'candidate_id':'reference', 'params':{}}
        candidates = [{'candidate_id':'a', 'params':{}}]
        kept = retain_reference(candidates, reference)
        self.assertEqual(len(kept), 2)
        self.assertEqual(retain_reference(kept, reference), kept)

    def test_equal_portfolio_results_do_not_penalize_reference_order(self):
        from optimizer_selection import _record_percentiles
        rows = [dict(candidate_id=name, objective_score=100) for name in ('a','b','reference')]
        expected = {name: .5 for name in ('a','b','reference')}
        self.assertEqual(_record_percentiles(rows, average_ties=True), expected)
        self.assertEqual(_record_percentiles(list(reversed(rows)), average_ties=True), expected)
        self.assertEqual(_record_percentiles(rows)['a'], 1.0)  # Legacy campaigns keep their contract.

    def test_paired_guard_rejects_short_gain_paid_by_long_loss_or_validation_regression(self):
        import copy
        baseline = dict(long_profit=1000, short_profit=10, long_trades=40, short_trades=40,
                        total_profit_percent=101, maximum_drawdown=-10)
        reference = dict(candidate_id='ref', robust_score=5, stage_metrics={s:dict(baseline) for s in ('final','validation')})
        good = copy.deepcopy(reference)
        good.update(candidate_id='good', robust_score=10)
        for metrics in good['stage_metrics'].values():
            metrics.update(short_profit=100, total_profit_percent=110)
        long_loss = copy.deepcopy(good)
        long_loss['candidate_id'] = 'long_loss'
        long_loss['stage_metrics']['final']['long_profit'] = 900
        val_loss = copy.deepcopy(good)
        val_loss['candidate_id'] = 'val_loss'
        val_loss['stage_metrics']['validation']['short_profit'] = -100
        dd_loss = copy.deepcopy(good)
        dd_loss['candidate_id'] = 'dd_loss'
        dd_loss['stage_metrics']['final']['maximum_drawdown'] = -15
        guarded, decisions = guard_finalists([reference,good,long_loss,val_loss,dd_loss], dict(side='short',reference_candidate_id='ref'))
        self.assertEqual([r['candidate_id'] for r in guarded if math.isfinite(r['robust_score'])], ['ref','good'])
        self.assertIn('final:strong_side_regressed', decisions['long_loss']['reasons'])
        self.assertFalse(decisions['val_loss']['passed'])
        guarded, _ = guard_finalists([good], dict(side='short',reference_candidate_id='missing'))
        self.assertFalse(math.isfinite(guarded[0]['robust_score']))

        disabled = copy.deepcopy(good)
        disabled['params'] = {'short_enabled': False}
        sparse = copy.deepcopy(good)
        sparse['candidate_id'] = 'sparse'
        sparse['stage_metrics']['final']['short_trades'] = 1
        guarded, decisions = guard_finalists([reference, disabled, sparse], dict(side='short', reference_candidate_id='ref'))
        self.assertIn('direction_disabled', decisions['good']['reasons'])
        self.assertIn('final:insufficient_side_trades', decisions['sparse']['reasons'])


if __name__ == '__main__':
    unittest.main()
