"""Smart/grid respect their own explicit dates and never invoke Auto implicitly."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
import optimize
import trend_pullback_strategy
from optimize_commands import expand_arguments
from optimize_resume import restore_campaign
from tests.test_research_strategies import candles


class StandardSearchDateTests(unittest.TestCase):
    def test_explicit_dates_and_indices_do_not_resolve_auto_windows(self):
        for mode in ('smart', 'grid'):
            for start, end in (('2026-01-01', '2026-09-01'), ('100', '500')):
                args = optimize.build_parser().parse_args(['--mode', mode, '--start', start, '--end', end])
                auto_dates = (args.auto_stress_start, args.auto_validation_start, args.auto_discovery_start, args.auto_end)
                with patch('optimize._rolling_date_protocol', side_effect=AssertionError('Auto dates invoked')):
                    protocol = optimize._apply_date_policy(args)
                self.assertEqual((args.start, args.end), (start, end))
                self.assertEqual(protocol, {'policy': 'fixed', 'search_start': start, 'search_end': end})
                self.assertEqual(auto_dates, (args.auto_stress_start, args.auto_validation_start,
                                             args.auto_discovery_start, args.auto_end))
                self.assertFalse(args.auto)

    def test_positional_strategy_with_explicit_mode_does_not_enable_auto(self):
        for name in ('ma', 'pulse', 'trend_pullback', 'bb_reversion', 'squeeze_breakout'):
            for mode in ('smart', 'grid'):
                for options in (['--mode', mode], [f'--mode={mode}']):
                    args = optimize.build_parser().parse_args(expand_arguments([name, *options,
                        '--start', '2026-01-01', '--end', '2026-09-01']))
                    self.assertFalse(args.auto)
                    self.assertEqual(args.mode, mode)
            self.assertTrue(optimize.build_parser().parse_args(expand_arguments([name])).auto)
            self.assertTrue(optimize.build_parser().parse_args(
                expand_arguments([name, '--auto', '--mode', 'smart'])).auto)

    def test_existing_auto_folder_cannot_silently_turn_standard_search_into_auto(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'auto_state.json').write_text(json.dumps({'config': {'strategy': 'ma'}}), encoding='utf-8')
            parser = optimize.build_parser()
            argv = ['--mode', 'smart', '--output-dir', directory]
            args = parser.parse_args(argv)
            with self.assertRaisesRegex(ValueError, 'new --output-dir'):
                restore_campaign(parser, args, argv)
            self.assertFalse(args.auto)

    def test_real_search_candidates_and_saved_dates_use_only_requested_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / 'candles.csv'
            frame = candles(500)
            # Include history before the requested start and candles after the end.
            frame['Open time'] += pd.Timedelta(days=364)
            frame['Close time'] += pd.Timedelta(days=364)
            frame.to_csv(data, index=False)
            grid = root / 'grid.json'
            grid.write_text(json.dumps({'long_leverage': [1., 2.]}), encoding='utf-8')
            for mode in ('smart', 'grid'):
                out = root / mode
                start, end = '2026-01-01', '2026-01-03'
                with contextlib.redirect_stdout(io.StringIO()), \
                     patch('optimize._rolling_date_protocol', side_effect=AssertionError('Auto date policy')), \
                     patch('optimize._load_frozen_date_protocol', side_effect=AssertionError('Auto checkpoint dates')), \
                     patch('optimize.run_auto_optimization', side_effect=AssertionError('Auto evaluation')), \
                     patch('trend_pullback_strategy.prepare_backtest', wraps=trend_pullback_strategy.prepare_backtest) as prepared:
                    optimize.main(['trend_pullback', '--mode', mode, '--tests', '2', '--param-grid', str(grid),
                        '--data-file', str(data), '--timeframe', '15m', '--start', start, '--end', end,
                        '--workers', '1', '--excel-top', '0', '--output-dir', str(out)])
                self.assertGreaterEqual(prepared.call_count, 2)
                for call in prepared.call_args_list:
                    self.assertEqual((call.kwargs['start'], call.kwargs['end']), (start, end))
                saved = json.loads((out / 'campaign_config.json').read_text(encoding='utf-8'))
                self.assertEqual((saved['start'], saved['end']), (start, end))
                self.assertEqual(saved['date_policy'], 'fixed')
                self.assertFalse(saved['auto'])
                self.assertFalse((out / 'auto_state.json').exists())


if __name__ == '__main__':
    unittest.main()
