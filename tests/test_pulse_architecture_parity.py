"""Frozen results captured before migration or sizing/search changes."""
import gzip
import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import pulse_strategy as pulse
from strategy_adapter import resolve_strategy
from strategy_output import portable
from tests.pulse_parity_support import CASES, run_case, write_candles, run_protection_case


class PulseArchitectureParityTests(unittest.TestCase):
    def test_liquidation_and_protective_settlement_match_frozen_source(self):
        expected = json.loads(gzip.decompress((Path(__file__).parent /
            'fixtures/pulse_architecture/protection.json.gz').read_bytes()))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            for side in ('long', 'short'):
                for scenario in ('gap_liquidation', 'gap_stop', 'entry_bar_stop'):
                    with self.subTest(side=side, scenario=scenario):
                        result = portable(run_protection_case(pulse.pulse_strategy, path, side, scenario))
                        baseline = expected[side + '_' + scenario]
                        self.assertEqual({k: result[k] for k in baseline}, baseline)
                        self.assertEqual(result['liquidations'], int(scenario == 'gap_liquidation'))

    def test_all_original_events_and_financial_metrics(self):
        baseline = json.loads(gzip.decompress((Path(__file__).parent /
            'fixtures/pulse_architecture/baseline.json.gz').read_bytes()))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            write_candles(path)
            openings = pd.read_csv(path, usecols=['Open'])['Open']
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), baseline['data_sha256'])
            for name, tune in CASES.items():
                with self.subTest(case=name):
                    actual = portable(run_case(pulse.pulse_strategy, path, tune))
                    expected = baseline['cases'][name]
                    original_events = expected['events']
                    first_changed = next((index for index, event in enumerate(original_events)
                        if event.get('reason') in ('data_gap_exit', 'fixed_target_exit')
                        and event['kind'] == 'exit'), None)
                    if first_changed is None:
                        self.assertEqual({k: actual[k] for k in expected}, expected)
                        continue
                    # Preserve the frozen signal and ledger evidence through
                    # the first order whose fill model changed.
                    self.assertEqual(actual['events'][:first_changed], original_events[:first_changed])
                    old_exit = original_events[first_changed]
                    new_exit = actual['events'][first_changed]
                    self.assertEqual((new_exit['bar'], new_exit['reason']), (old_exit['bar'], old_exit['reason']))
                    if old_exit['reason'] == 'data_gap_exit':
                        self.assertEqual(new_exit['execution_phase'], 'open')
                        self.assertAlmostEqual(new_exit['reference'], openings.iloc[new_exit['bar']])
                    else:
                        self.assertEqual(new_exit['price'], old_exit['reference'])
                    self.assertAlmostEqual(sum(actual['trade_profits']), actual['realized_profit'], places=5)
                    self.assertAlmostEqual(sum(event['fees'] for event in actual['events'] if event['kind'] == 'exit'),
                                           actual['settled_fees'], places=5)
                    self.assertAlmostEqual(math.prod(1 + r for r in actual['monthly_returns']) * actual['initial_balance'],
                                           actual['final_balance'], places=5)

    def test_optimizer_and_direct_wrapper_share_the_job(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            write_candles(path)
            with patch.object(pulse, 'DATA_FILE', path):
                direct = pulse.pulse_strategy({'optimize': True}, 0, 5000)
                generic = resolve_strategy('pulse').evaluate(tune={}, start=0, end=5000)
            self.assertEqual(direct, generic)

    def test_strategy_has_no_ledger_access(self):
        import ast
        import pulse_logic
        tree = ast.parse(Path(pulse_logic.__file__).read_text())
        forbidden = {'TradeEngine', 'BacktestExecution', 'AccountState', 'Position',
                     'open_risk_position', 'finalize_account', 'position_equity', 'close_at_reference'}
        self.assertFalse(any(isinstance(node, ast.Name) and node.id in forbidden or
                             isinstance(node, ast.Attribute) and node.attr in forbidden
                             for node in ast.walk(tree)))
