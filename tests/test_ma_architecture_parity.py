"""Frozen pre-migration oracle. Never regenerated as part of running tests."""
import gzip
import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from strategy_output import portable
from tests.ma_parity_support import CASES, run_case, run_annotations, write_candles


class MAArchitectureParityTests(unittest.TestCase):
    def test_detailed_reasons_and_chart_events_match_archived_source(self):
        from ma_strategy import ma_strategy
        expected = json.loads(gzip.decompress(
            (Path(__file__).parent / 'fixtures/ma_architecture/annotations.json.gz').read_bytes()))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            write_candles(path)
            for name, annotations in expected.items():
                with self.subTest(case=name):
                    actual = portable(run_annotations(ma_strategy, path, CASES[name], Path(directory) / name))
                    self.assertEqual(actual, annotations)

    def test_optimizer_best_params_roundtrip_preserves_every_optimized_field(self):
        from optimize import _write_staged_ranking
        from strategy_adapter import resolve_strategy
        adapter = resolve_strategy('ma')
        domains = adapter.discovered_profiles()['directional']
        candidate = {key: values[len(values) // 2] for key, values in domains.items()}
        expected = adapter.build_config(candidate)
        records = [dict(candidate_id='roundtrip', robust_score=99, cycle=1, block=1,
                        phase='signal', effective_params=candidate,
                        stage_metrics={'final': {'score': 88, 'total_profit': 123}})]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            _write_staged_ranking(path, records, 1)
            loaded = adapter.load_tune(path / 'best_params.json')
            actual = adapter.create(adapter.build_config(loaded))
        self.assertEqual(asdict(expected), asdict(actual.config))
        for key, value in candidate.items():
            self.assertEqual(getattr(actual.config, key), value)

    def test_stale_parameters_fail_before_running_strategy(self):
        from strategy_adapter import resolve_strategy
        adapter = resolve_strategy('ma')
        with self.assertRaisesRegex(ValueError, 'unknown strategy parameter.*obsolete_signal'):
            adapter.build_config({'obsolete_signal': 5})
        with self.assertRaises(ValueError):
            adapter.build_config({'ema_16_period': 'unsupported'})
        with self.assertRaises(ValueError):
            adapter.validate_profile({'ema_16_period': [999999]}, profile_name='stale')

    def test_optimizer_contract_and_public_wrapper_have_identical_results(self):
        import ma_strategy
        from strategy_adapter import resolve_strategy
        adapter = resolve_strategy('ma')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            write_candles(path)
            with patch.object(ma_strategy, 'DATA_FILE', path):
                direct = ma_strategy.ma_strategy(CASES['scale'], start=300, end=7000, research=True)
                generic = adapter.evaluate(tune=CASES['scale'], start=300, end=7000, research=True)
        self.assertEqual(direct, generic)

    def test_all_execution_events_and_results_match_pre_migration(self):
        baseline = json.loads(gzip.decompress((Path(__file__).parent / 'fixtures/ma_architecture/baseline.json.gz').read_bytes()))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            write_candles(path)
            import hashlib
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), baseline['data_sha256'])
            for name, tune in CASES.items():
                with self.subTest(case=name):
                    actual = portable(run_case(path, tune))
                    expected = baseline['cases'][name]
                    # Only the temporary directory is intentionally variable.
                    actual['result']['data_file'] = expected['result']['data_file']
                    if name == 'scale':
                        # The archive includes the old bug that valued other
                        # open tranches at collateral alone. Preserve every
                        # fill/cash/cost field, while regression tests separately
                        # require correct marked equity and monthly account P/L.
                        def fill_facts(events):
                            return [{**event, 'result': {k:v for k,v in event['result'].items()
                                if k not in ('max_drawdown', 'profit_percent_per_month')}} for event in events]
                        self.assertEqual(fill_facts(actual['events']), fill_facts(expected['events']))
                        self.assertLess(abs(actual['result']['maximum_drawdown']), abs(expected['result']['maximum_drawdown']))
                    else:
                        self.assertEqual(actual['events'], expected['events'])
                    # New scoring/report fields are additive. Every archived
                    # financial metric and every execution event stays exact.
                    changed_diagnostics = {'maximum_drawdown', 'score', 'calmar_ratio'} if name == 'scale' else set()
                    self.assertEqual({key: actual['result'][key] for key in expected['result'] if key not in changed_diagnostics},
                                     {key: value for key,value in expected['result'].items() if key not in changed_diagnostics})
