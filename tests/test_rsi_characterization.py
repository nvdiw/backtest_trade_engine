import copy
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.rsi_characterization import (
    COMPONENTS, GOLDENS, capture, differences, digest, fixtures, normalize_csv,
)


class LegacyRSICharacterizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.actual = {name: capture(spec) for name, spec in fixtures().items()}

    def test_committed_goldens_and_all_normalized_hashes(self):
        manifest = json.loads((GOLDENS/'manifest.json').read_text())
        self.assertEqual(set(manifest['fixture_hashes']), set(self.actual))
        for name, actual in self.actual.items():
            with self.subTest(case=name):
                expected = json.loads((GOLDENS/(name+'.json')).read_text())
                self.assertEqual(differences(expected, actual), [])
                for component in COMPONENTS:
                    self.assertEqual(actual['hashes'][component], digest(actual[component]))
                self.assertEqual(actual['hashes'], manifest['fixture_hashes'][name])
        self.assertEqual(manifest['combined_sha256'], digest({name: value['hashes']['combined']
                                                            for name, value in self.actual.items()}))

    def test_observer_does_not_change_legacy_results_or_emit_trade_csv(self):
        from trade_csv_logger import TradeCSVLogger
        for name, spec in fixtures().items():
            with self.subTest(case=name), patch.object(TradeCSVLogger, 'log_trade') as logged:
                self.assertEqual(self.actual[name]['result'], capture(spec, traced=False))
                logged.assert_not_called()
                self.assertFalse(self.actual[name]['trade_csv']['production_emitted'])

    def test_event_order_collisions_and_absent_scale_both_sides(self):
        for side in ('long', 'short'):
            ordinary = self.actual['ordinary_'+side]
            actions = [e for e in ordinary['trace'] if e['event_kind'] in ('intent', 'entry', 'close')]
            self.assertEqual([(e['bar'], e['event_kind']) for e in actions],
                             [(2, 'intent'), (3, 'entry'), (4, 'intent'), (5, 'close')])
            self.assertAlmostEqual(actions[1]['qty'], 1000/actions[1]['price'], places=10)
            self.assertEqual(actions[1]['cash'], 500.)
            self.assertEqual(actions[1]['fee_delta'], 0.)  # Deferred fee liability.
            for case, reason in [('stop_liquidation_collision', 'liquidation'),
                                 ('pending_exit_stop_collision', 'pending_rsi_exit'),
                                 ('signal_stop_collision', 'stop'), ('gap_stop', 'stop'), ('target', 'target')]:
                closes = [e for e in self.actual[case+'_'+side]['trace'] if e['event_kind'] == 'close']
                self.assertEqual(len(closes), 1)
                self.assertEqual(closes[0]['reason'], reason)
                self.assertEqual(closes[0]['bar'], 4)
                self.assertIsNone(closes[0]['position_after'])
            scaled = self.actual['scale_unsupported_'+side]
            self.assertEqual(sum(e['event_kind'] == 'entry' for e in scaled['trace']), 1)
            self.assertEqual(scaled['trades'], [])
            self.assertEqual(scaled['result']['open_positions'], 1)
            self.assertEqual(len(self.actual['month_boundary_'+side]['month_ends']), 2)
            terminal = self.actual['end_open_'+side]
            self.assertEqual(terminal['result']['closed_trades'], 0)
            self.assertEqual(terminal['trace'][-1]['event_kind'], 'terminal_mark')
            self.assertIsNotNone(terminal['trace'][-1]['position_after'])

    def test_funding_boundary_and_per_trade_reconciliation(self):
        for side in ('long', 'short'):
            capture_ = self.actual['funding_boundary_'+side]
            marks = {e['bar']: e for e in capture_['trace'] if e['event_kind'] == 'bar_mark'}
            for bar, expected in ((3, 0.), (4, .1), (5, .1), (6, .2)):
                self.assertAlmostEqual(marks[bar]['funding_accrued'], expected)
            self.assertAlmostEqual(capture_['trades'][0]['accounting']['funding_fee'], .2)
        for payload in self.actual.values():
            for event in payload['trace']:
                margin = (event['position_after'] or {}).get('margin', 0.)
                self.assertAlmostEqual(event['equity'], event['cash']+margin+event['unrealized_pnl'], places=9)
            for trade in payload['trades']:
                accounting = trade['accounting']
                self.assertAlmostEqual(accounting['profit'], accounting['pnl']-accounting['total_fee'], places=9)
                self.assertAlmostEqual(accounting['total_fee'], sum(accounting[k] for k in
                                       ('entry_fee', 'exit_fee', 'funding_fee')), places=9)

    def test_ordered_diff_detects_trace_accounting_result_and_csv_changes(self):
        expected = self.actual['ordinary_long']
        for field in ('trace', 'trades', 'result', 'trade_csv'):
            actual = copy.deepcopy(expected)
            if field == 'trace': actual[field][0], actual[field][1] = actual[field][1], actual[field][0]
            elif field == 'trades': actual[field][0]['accounting']['profit'] += 1
            elif field == 'result': actual[field]['final_balance'] += 1
            else: actual[field]['rows'].append({'price': 1})
            self.assertTrue(differences(expected, actual))
            self.assertNotEqual(digest(expected[field]), digest(actual[field]))
        self.assertEqual(normalize_csv('qty,price\r\n1.0,100\r\n'), normalize_csv('qty,price\n1,100.0\n'))
        self.assertNotEqual(normalize_csv('qty\n1\n2\n'), normalize_csv('qty\n2\n1\n'))
        self.assertNotEqual(normalize_csv('trade_id\n001\n'), normalize_csv('trade_id\n1\n'))

    def test_regeneration_requires_explicit_acknowledgement(self):
        command = [sys.executable, 'tools/characterize_rsi_execution.py', 'regenerate']
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--accept-current-legacy-baseline', result.stderr)


if __name__ == '__main__':
    unittest.main()
