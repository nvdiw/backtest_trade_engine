"""Counterexamples for inconsistent optimizer accounting and presentation."""
import contextlib
import copy
import csv
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import optimize
from campaign_reporting import publish_campaign
from live_progress import StageConsole
from optimization_persistence import load_candidates
from optimization_ranking import AnalysisConfig
from optimizer_progress import StageProgress
from tests.test_auto_stability import observation, result


class ReportingConsistencyTests(unittest.TestCase):
    def test_progress_and_checkpoint_agree_when_qualification_precedes_score(self):
        good = observation('qualified', {}, result(monthly=.075, dd=-4.))
        unsafe = observation('unqualified', {}, result(monthly=.15, dd=-20.1))
        self.assertGreater(unsafe['objective_score'], good['objective_score'])
        progress = StageProgress(0, None)
        for row in (good, unsafe):
            progress.observe(row)
        self.assertEqual(progress.best_eligible['record']['candidate_id'],
                         optimize._auto_stage_best([good, unsafe])['candidate_id'])

    def test_missing_month_does_not_shift_later_month_to_an_earlier_label(self):
        rows = optimize._monthly_return_rows([.1, None, -.2], '2025-01-01')
        self.assertEqual([r['Month'] for r in rows], ['2025-01', '2025-02', '2025-03'])
        self.assertIsNone(rows[1]['Return %'])
        self.assertIsNone(rows[1]['Profitable'])
        self.assertEqual(rows[2]['Return %'], -20.)

    def test_recorded_month_labels_take_priority_over_implied_consecutive_months(self):
        rows = optimize._monthly_return_rows([.1, -.2], '2025-01-01', ['2025-01', '2025-03'])
        self.assertEqual([r['Month'] for r in rows], ['2025-01', '2025-03'])

    def test_best_eligible_display_uses_actual_stability_preference(self):
        progress = StageProgress(0, None)
        spiky = observation('spiky', {})
        spiky.update(time_normalized_score=90., search_stability_score=50.)
        stable = observation('stable', {})
        stable.update(time_normalized_score=80., search_stability_score=75.)
        progress.observe(spiky)
        progress.observe(stable)
        self.assertEqual(progress.best_eligible['record']['candidate_id'], 'stable')

    def test_console_obeys_production_best_decision_even_when_scalar_is_lower(self):
        args = SimpleNamespace(log_every=1, verbose_optimize=True)
        progress = StageProgress(0, None)
        with contextlib.redirect_stdout(io.StringIO()):
            console = StageConsole(args, 'smart', 2, 0, 1)
            for cid, score in [('unqualified', 90.), ('qualified', 80.)]:
                row = observation(cid, {})
                progress.observe(row)
                console.completed(row, 1 if cid == 'unqualified' else 2, progress, True, score)
        self.assertEqual(console.best_record['candidate_id'], 'qualified')

    def test_compute_counts_partition_success_rejection_and_technical_error(self):
        rows = [observation('eligible', {}), dict(candidate_id='rejected', objective_score=None),
                dict(candidate_id='error', error='timeout', objective_score=None)]
        state = {}
        optimize._record_stage_compute(state, 1, 'discovery', rows, .1)
        info = state['compute_budget']['1:discovery']
        self.assertEqual(info['rejected'], 1)
        self.assertEqual(info['errors'], 1)
        self.assertEqual(sum(info[k] for k in ('eligible', 'rejected', 'errors')), info['evaluations'])

    def test_error_display_does_not_present_stale_cash_and_trade_metrics(self):
        progress = StageProgress(30, 20.)
        row = observation('broken', {})
        row.update(error='timed out', result=dict(total_profit=123456., closed_trades=12345, maximum_drawdown=-17.))
        progress.observe(row)
        text = progress.render_test(1, 1)
        self.assertNotIn('123456', text)
        self.assertNotIn('12345', text)
        self.assertNotIn('17.00%', text)


class RandomWindowAccountingTests(unittest.TestCase):
    def test_contradictory_same_window_results_are_rejected_not_silently_selected(self):
        row = {**observation('a', {}), 'window_id': 'w'}
        conflicting = copy.deepcopy(row)
        conflicting['result']['total_profit_percent'] = -100.
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.summarize([row, conflicting], expected=1)

    def test_halving_promotion_preserves_stability_preference_and_ignores_errors(self):
        spiky, stable = observation('spiky', {}), observation('stable', {})
        spiky.update(objective_score=90., search_stability_score=50.)
        stable.update(objective_score=80., search_stability_score=75.)
        self.assertEqual(optimize._promote_candidates([spiky, stable], 1)[0]['candidate_id'], 'stable')
        self.assertEqual(optimize._promote_candidates([{**spiky, 'error': 'timeout'}], 1), [])

    def test_uncertainty_reserve_does_not_restore_raw_score_ranking_or_worker_errors(self):
        from optimizer_discovery import promote_with_uncertainty
        spiky, stable = observation('spiky', {}), observation('stable', {})
        spiky.update(objective_score=90., search_stability_score=50.)
        stable.update(objective_score=80., search_stability_score=75.)
        uncertain = dict(candidate_id='uncertain', params={}, sample_uncertain=True, objective_score=None)
        failed = dict(candidate_id='failed', params={}, sample_uncertain=True, error='timeout')
        picked = promote_with_uncertainty([spiky, stable, uncertain, failed], 2)
        self.assertEqual({r['candidate_id'] for r in picked}, {'stable', 'uncertain'})

    def summarize(self, rows, expected=2):
        candidates = [dict(candidate_id=cid, effective_params={}) for cid in dict.fromkeys(r['candidate_id'] for r in rows)]
        return {r['candidate_id']: r for r in optimize._aggregate_random_audit(rows, candidates, expected)}

    def test_worker_error_cannot_supply_a_valid_random_window(self):
        row = {**observation('broken', {}), 'window_id': 'w', 'error': 'timeout'}
        self.assertEqual(self.summarize([row], expected=1)['broken']['valid_windows'], 0)

    def test_worst_drawdown_uses_magnitude_for_both_supported_sign_conventions(self):
        rows = [{**observation('a', {}, result(dd=dd)), 'window_id': str(i)} for i, dd in enumerate((-5., 20.))]
        self.assertEqual(self.summarize(rows)['a']['worst_drawdown'], 20.)

    def test_known_percentage_return_works_without_optional_cash_profit(self):
        financial = result()
        financial['total_profit'] = None
        rows = [{**observation('a', {}, financial), 'window_id': 'w'}]
        self.assertEqual(self.summarize(rows, expected=1)['a']['positive_window_ratio'], 1.)

    def test_duplicate_window_measurement_does_not_inflate_coverage(self):
        row = {**observation('a', {}), 'window_id': 'w'}
        summary = self.summarize([row, copy.deepcopy(row)], expected=1)['a']
        self.assertEqual(summary['valid_windows'], 1)
        self.assertEqual(summary['valid_ratio'], 1.)

    def test_partial_fold_count_is_unknown_instead_of_a_misleading_total(self):
        left, right = observation('a', {}), observation('a', {})
        right['result'].pop('long_trades')
        folded = optimize._aggregate_walk_forward_records({'one': [left], 'two': [right]},
            [dict(candidate_id='a', params={})], .2)[0]
        self.assertIsNone(folded['result']['long_trades'])
        self.assertEqual(folded['result']['closed_trades'], left['result']['closed_trades'] + right['result']['closed_trades'])


class PersistedReportingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / 'cycles' / 'cycle_000001'
        self.folder.mkdir(parents=True)
        self.state = dict(status='interrupted', cycle=2, cycles_completed=1, total_evaluations=2,
            config=dict(strategy='tests.fixtures.stability_native:run', parameter_grid={'period': [1, 2]},
                        minimum_trades=0, ranges={'final': [0, 100]}))
        (self.root / 'auto_state.json').write_text(json.dumps(self.state), encoding='utf-8')

    def write_stage(self, folder=None, extra_fields=(), financial=None):
        folder = folder or self.folder
        folder.mkdir(parents=True, exist_ok=True)
        row = optimize._auto_result_row(('period',), 'candidate', int(folder.name.split('_')[-1]), 'discovery', 0, 60,
            {'period': 1}, financial or result(), .01, 90., None, time_normalized_score=42.125, range_candles=60)
        row.update({k: 'legacy' for k in extra_fields})
        path = folder / 'discovery_results.csv'
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=optimize._auto_stage_fieldnames(('period',)) + list(extra_fields))
            writer.writeheader()
            writer.writerow(row)
        return path

    def test_schema_upgrade_does_not_recompute_existing_observed_scores(self):
        path = self.write_stage(extra_fields=('custom_column',))
        with patch('optimize._range_candle_count', return_value=60):
            optimize._upgrade_auto_stage_csv(path, ('period',))
        with path.open(newline='', encoding='utf-8') as handle:
            row = next(csv.DictReader(handle))
        self.assertEqual(float(row['time_normalized_score']), 42.125)
        self.assertEqual(row['custom_column'], 'legacy')

    def test_experiment_checkpoint_tolerates_transient_windows_replacement_lock(self):
        import os
        from optimizer_experiments import save
        path = self.root / 'experiment.json'
        path.write_text('{"version": 1}', encoding='utf-8')
        replace, attempts = os.replace, []
        def transient(source, destination):
            attempts.append(1)
            if len(attempts) == 1:
                raise PermissionError('transient file sharing denial')
            return replace(source, destination)
        with patch('os.replace', side_effect=transient), patch('optimize.time.sleep'):
            save(path, {'version': 2})
        self.assertEqual(json.loads(path.read_text()), {'version': 2})
        self.assertEqual(len(attempts), 2)

    def test_long_windows_atomic_report_temporary_path_is_supported(self):
        from analytics_export import atomic_export_path
        parent = self.root
        while len(str(parent.resolve())) < 220:
            parent /= 'nested'
        parent.mkdir(parents=True)
        path = parent / 'artifact_manifest.json'
        with atomic_export_path(path) as temporary:
            temporary.write_text('{"complete": true}', encoding='utf-8')
        self.assertEqual(json.loads(path.read_text()), {'complete': True})
        self.assertEqual([p.name for p in parent.iterdir()], ['artifact_manifest.json'])

    def test_actual_stage_live_best_matches_checkpoint_priority(self):
        args = optimize.build_parser().parse_args(['--strategy', self.state['config']['strategy'], '--auto',
            '--workers', '1', '--excel-top', '0', '--log-every', '0', '--output-dir', str(self.root)])
        state = dict(cycle=1, stage='discovery', stage_completed=0, total_evaluations=0,
                     config=self.state['config'], optimizer_features={})
        candidates = [dict(candidate_id='qualified', params={'period': 1}),
                      dict(candidate_id='unqualified', params={'period': 2})]
        def evaluate(cid, params, *unused):
            return cid, params, result(monthly=.075, dd=-4.) if params['period'] == 1 else result(monthly=.15, dd=-20.1), .01, None
        with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                patch('optimize._evaluate_candidate', side_effect=evaluate), \
                patch('live_progress.StageConsole.completed', autospec=True) as completed:
            rows, interrupted = optimize._run_auto_stage(args, 1, 'discovery', candidates, 0, 60, {},
                self.folder, state, self.root / 'auto_state.json')
        self.assertFalse(interrupted)
        self.assertEqual(optimize._auto_stage_best(rows)['candidate_id'], 'qualified')
        self.assertEqual([call.args[4] for call in completed.call_args_list], [True, False])

    def test_excel_month_rows_preserve_missing_values_and_recorded_labels(self):
        from openpyxl import load_workbook
        row = optimize._flatten_hall_record(dict(candidate_id='winner', robust_score=80., params={'period': 1},
            stage_metrics={'final': result()}, cycle=1), ('period',), 1, self.state)
        path = optimize._save_auto_workbook(self.root, [row], [], state=self.state,
            best_monthly_returns=[.1, None, -.2], best_monthly_return_months=['2025-01', '2025-02', '2025-04'])
        book = load_workbook(path)
        try:
            values = list(book['Best Monthly Returns'].values)
            self.assertEqual([r[0] for r in values[1:]], ['2025-01', '2025-02', '2025-04'])
            self.assertIsNone(values[2][1])
            self.assertEqual(values[3][1], -20.)
        finally:
            book.close()

    def test_reporting_includes_active_cycle_when_given_last_completed_cycle(self):
        self.write_stage()
        active = self.root / 'cycles' / 'cycle_000002'
        self.write_stage(active)
        publish_campaign(self.root, state=self.state, excel=False, cycle=1)
        evidence = json.loads((self.root / 'stage_evidence.json').read_text())
        self.assertIn('cycle_000002/discovery', evidence)

    def test_report_without_existing_summary_reads_available_journals(self):
        self.write_stage()
        publish_campaign(self.root, state=self.state, excel=False)
        evidence_path = self.root / 'stage_evidence.json'
        self.assertTrue(evidence_path.exists())
        self.assertIn('cycle_000001/discovery', json.loads(evidence_path.read_text()))

    def test_extended_result_metrics_fill_old_blank_columns_for_every_metric(self):
        path = self.write_stage()
        with path.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            fields, row = reader.fieldnames, next(reader)
        # Old fixed columns can exist without a value while the full payload is known.
        row['maximum_drawdown'] = row['total_profit'] = ''
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerow(row)
        frame, _, _ = load_candidates(self.root, AnalysisConfig())
        self.assertEqual(float(frame.maximum_drawdown.iloc[0]), -4.)
        self.assertEqual(float(frame.total_profit.iloc[0]), result()['total_profit'])
        compact, _, _ = load_candidates(self.root, AnalysisConfig(), compact=True)
        self.assertEqual(float(compact.maximum_drawdown.iloc[0]), -4.)
        self.assertEqual(float(compact.total_profit.iloc[0]), result()['total_profit'])

    def test_filling_missing_metrics_preserves_the_recorded_gate_and_error_envelope(self):
        financial = result()
        financial.update(objective_score=999., error='strategy diagnostic')
        path = self.write_stage(financial=financial)
        with path.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            fields, row = reader.fieldnames, next(reader)
        row['objective_score'] = row['error'] = ''
        with path.open('w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerow(row)
        for compact in (False, True):
            frame, _, _ = load_candidates(self.root, AnalysisConfig(), compact=compact)
            self.assertFalse(frame.eligible.iloc[0])
            self.assertEqual(frame.error.iloc[0], '')
            self.assertEqual(frame.objective_score.iloc[0], '')


class LedgerIdentityTests(unittest.TestCase):
    def test_account_closed_and_open_positions_reconcile_for_both_directions_and_costs(self):
        from tests import test_financial_accounting as financial
        fixture = financial.FinancialAccountingTests()
        for side in ('long', 'short'):
            for fee in (0., .0005, .001):
                for funding in (0., .001):
                    for mark in (90., 100., 110.):
                        with self.subTest(side=side, fee=fee, funding=funding, mark=mark):
                            engine = fixture.engine(fee_rate=fee, funding_rate_per_8h=funding)
                            account = financial.AccountState(1000.)
                            closed = fixture.open(engine, account, side=side, fraction=.1, leverage=2.)
                            engine.close_at_reference(closed, account, mark, financial.CLOSE, reason='audit')
                            remaining = fixture.open(engine, account, side='short' if side == 'long' else 'long',
                                                     fraction=.1, leverage=2.)
                            actual = fixture.finish(engine, account, [remaining], price=mark)
                            self.assertAlmostEqual(actual['total_profit'], actual['final_balance'] - 1000., places=5)
                            self.assertAlmostEqual(actual['total_profit'], actual['realized_profit'] + actual['unrealized_profit'], places=5)
                            self.assertAlmostEqual(actual['realized_profit'], actual['long_profit'] + actual['short_profit'], places=5)
                            self.assertEqual(actual['closed_trades'], actual['long_trades'] + actual['short_trades'])
                            self.assertEqual(actual['wins'] + actual['losses'], actual['closed_trades'])
                            self.assertEqual(actual['open_positions'], 1)
                            self.assertGreaterEqual(actual['total_fees'], 0.)
                            if fee == funding == 0.:
                                self.assertAlmostEqual(actual['final_balance'], actual['final_balance_without_fee'], places=5)


if __name__ == '__main__':
    unittest.main()
