import contextlib
import copy
from dataclasses import asdict
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from optimizer_evidence import CandidateEvidence
from optimizer_policy import resolve_sample_policy
from optimizer_temporal import TemporalPolicy


class SampleGateConsistencyTests(unittest.TestCase):
    def record(self, trades=18, long=9, short=9):
        metrics = dict(score=10, total_profit_percent=10, maximum_drawdown=-2,
                       strategy_contract_version='pulse_generic_v1',
                       liquidations=0, closed_trades=trades, long_trades=long,
                       short_trades=short, long_profit=5, short_profit=5,
                       backtest_days=90, range_start='2025-01-01', range_end='2025-04-01')
        return dict(candidate_id='sample', params={}, effective_params={}, cycle=1,
                    robust_score=90, recency_score=85, stage_consistency_score=90,
                    worst_stage_percentile=.8, sample_policy=resolve_sample_policy(),
                    stage_metrics={stage: copy.deepcopy(metrics) for stage in optimize.AUTO_STAGE_ORDER})

    def state(self, duration=True):
        return dict(config={'strategy': 'pulse_strategy:pulse_strategy',
                            'parameter_grid': {}, 'ranges': {'final': ['2025-01-01', '2025-04-01']}},
                    cycle=1, total_evaluations=0, optimizer_features={},
                    temporal_policy=asdict(TemporalPolicy(version=2, sample_mode='duration')
                                           if duration else TemporalPolicy()))

    def test_current_parent_and_finalist_use_candidate_evidence_below_30(self):
        record = self.record()
        before = copy.deepcopy(record)
        sample = CandidateEvidence.from_record(record).sample_quality
        self.assertEqual(sample['sample_status'], 'SUFFICIENT')
        self.assertLess(sample['closed_trades'], 30)
        for strategy in ('pulse_strategy:pulse_strategy', 'ma', 'rsi', 'generic_plugin'):
            state = self.state()
            state['config']['strategy'] = strategy
            # The evidence consumer itself is strategy neutral. Its existing
            # invocation scope in run_auto_optimization is unchanged.
            self.assertEqual(optimize._eligible_continuation_parents([record], state, {}), [record])
        decision = optimize._auto_candidate_decision(record)
        self.assertEqual(decision['decision'], 'WATCH')
        self.assertFalse(decision['economic_evidence']['economic_qualified'])
        self.assertTrue(any('economic target' in r for r in decision['decision_reasons']))
        self.assertEqual(decision['directional_evidence'], sample['directional'])
        self.assertEqual(optimize._candidate_summary(record, 1, 'params.json')['directional_evidence'],
                         sample['directional'])
        self.assertEqual(optimize._flatten_hall_record(record, (), 1)['long_evidence_status'], 'SUFFICIENT')
        self.assertEqual(record, before)

    def test_insufficient_and_directionally_marginal_parents_still_fail(self):
        for trades, side, status in [(2, 1, 'INSUFFICIENT'), (6, 3, 'MARGINAL')]:
            record = self.record(trades, side, side)
            self.assertEqual(CandidateEvidence.from_record(record).sample_quality['sample_status'], status)
            self.assertEqual(optimize._eligible_continuation_parents([record], self.state(), {}), [])
            self.assertEqual(optimize._auto_candidate_decision(record)['decision'], 'WATCH')

    def test_marginal_total_does_not_create_a_new_parent_gate(self):
        record = self.record(4, 4, 0)
        record['effective_params'] = {'enable_short': False}
        evidence = CandidateEvidence.from_record(record).sample_quality
        self.assertEqual(evidence['sample_status'], 'MARGINAL')
        self.assertEqual(evidence['directional']['long']['status'], 'SUFFICIENT')
        self.assertEqual(optimize._eligible_continuation_parents([record], self.state(), {}), [record])
        self.assertEqual(optimize._auto_candidate_decision(record)['decision'], 'WATCH')

    def test_legacy_saved_policy_and_missing_policy_keep_fixed_gate(self):
        # Campaign compatibility takes precedence even if a supplied record
        # happens to carry newer duration-policy metadata.
        self.assertEqual(optimize._eligible_continuation_parents([self.record()], self.state(False), {}), [])
        for temporal in (asdict(TemporalPolicy()), {}):
            record = self.record()
            record.pop('sample_policy')
            state = self.state(False)
            state['temporal_policy'] = temporal
            self.assertEqual(optimize._eligible_continuation_parents([record], state, {}), [])
            for metrics in record['stage_metrics'].values():
                metrics.update(closed_trades=60, long_trades=30, short_trades=30)
            self.assertEqual(optimize._eligible_continuation_parents([record], state, {}), [record])
        record = self.record()
        record['sample_policy'] = {'mode': 'fixed', 'minimum_trades': 30}
        self.assertEqual(optimize._eligible_continuation_parents([record], self.state(), {}), [])

    def test_live_and_resumed_stage_share_directional_evidence(self):
        for duration, trades, side, eligible in [(True, 18, 9, True), (True, 2, 1, False),
                                                (True, 6, 3, False), (False, 18, 9, False)]:
            with self.subTest(duration=duration, trades=trades), tempfile.TemporaryDirectory() as temp:
                args = optimize.build_parser().parse_args(['--workers', '1', '--log-every', '0'])
                state = self.state(duration)
                metrics = self.record(trades, side, side)['stage_metrics']['final']
                candidates = [{'candidate_id': 'sample', 'params': {}}]
                root = Path(temp)
                with contextlib.redirect_stdout(io.StringIO()), patch('optimize._init_worker'), \
                        patch('optimize._maximum_candidate_warmup', return_value=0), \
                        patch('optimize._range_candle_count', return_value=8640), \
                        patch('optimize._format_range_bound', side_effect=str):
                    with patch('optimize._evaluate_candidate', return_value=('sample', {}, metrics, .01, None)):
                        rows, _ = optimize._run_auto_stage(args, 1, 'final', candidates,
                            '2025-01-01', '2025-04-01', {}, root, state, root / 'state.json')
                    with patch('optimize._evaluate_candidate', side_effect=AssertionError('must reuse checkpoint')):
                        resumed, _ = optimize._run_auto_stage(args, 1, 'final', candidates,
                            '2025-01-01', '2025-04-01', {}, root, state, root / 'state.json')
                self.assertEqual(bool(optimize._promote_candidates(rows, 1)), eligible)
                self.assertEqual(bool(optimize._promote_candidates(resumed, 1)), eligible)
                self.assertEqual(rows[0]['result'], resumed[0]['result'])

    def test_next_campaign_cycle_actually_uses_sufficient_under_30_parent(self):
        args = optimize.build_parser().parse_args([
            '--strategy', 'pulse', '--auto', '--auto-tests', '4',
            '--auto-validation-top', '1', '--auto-stress-top', '1', '--auto-final-top', '1',
            '--auto-cycles', '2', '--auto-stress-start', '2025-01-01',
            '--auto-validation-start', '2025-02-01', '--auto-discovery-start', '2025-03-01',
            '--auto-end', '2025-04-01', '--workers', '1', '--log-every', '0', '--excel-top', '0'])
        metrics = self.record()['stage_metrics']['final']

        def evaluate(index, params, *unused, **kwargs):
            return index, params, copy.deepcopy(metrics), .01, None

        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()), \
                patch('optimize._init_worker'), \
                patch('optimize._maximum_candidate_warmup', return_value=0), \
                patch('optimize._evaluate_candidate', side_effect=evaluate):
            args.output_dir = temp
            optimize.run_auto_optimization(args, grid={'stop_atr_mult': [1., 2., 3., 4.]})
            root = Path(temp)
            parent = json.loads((root / 'cycles/cycle_000002/training_parent.json').read_text())
            hall = json.loads((root / 'hall_of_fame.json').read_text())
        self.assertEqual(parent['source'], 'hall_of_fame')
        self.assertIn(parent['candidate_id'], [row['candidate_id'] for row in hall])
        selected = next(row for row in hall if row['candidate_id'] == parent['candidate_id'])
        self.assertEqual(CandidateEvidence.from_record(selected).sample_quality['sample_status'], 'SUFFICIENT')
        self.assertEqual(selected['stage_metrics']['final']['closed_trades'], 18)


if __name__ == '__main__':
    unittest.main()
