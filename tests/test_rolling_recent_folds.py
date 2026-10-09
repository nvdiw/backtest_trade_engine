"""Recent folds follow dataset coverage and preserve saved campaign dates."""
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

import optimize
from optimization_dates import apply_timeframe_defaults
from strategy_adapter import resolve_strategy


class RollingRecentFoldTests(unittest.TestCase):
    epoch = datetime(2020, 1, 1)

    def index(self, value):
        return int((datetime.fromisoformat(str(value)) - self.epoch).total_seconds() // 900)

    def bounds(self, folds):
        return [[(self.epoch + timedelta(minutes=15 * i)).isoformat(sep=' ')
                 for i in fold] for fold in folds]

    def args(self, end, first='2020-01-01', extra=()):
        args = optimize.build_parser().parse_args(['--auto', *extra])
        last = datetime.fromisoformat(end) - timedelta(minutes=15)
        optimize._apply_date_policy(args, dict(first_candle=first,
            last_candle=last.isoformat(sep=' '), end_exclusive=end))
        return args

    def folds(self, args, count=3):
        with patch('optimize._bound_index', side_effect=self.index):
            ranges = optimize._auto_ranges(args, args.auto_end)
            optimize._validate_auto_ranges(ranges)
            return optimize._walk_forward_ranges(ranges, count)

    def test_september_to_november_moves_all_folds_two_months(self):
        for end, expected in [
            ('2026-09-01', [('2026-03-01', '2026-05-01'),
                            ('2026-05-01', '2026-07-01'), ('2026-07-01', '2026-09-01')]),
            ('2026-11-01', [('2026-05-01', '2026-07-01'),
                            ('2026-07-01', '2026-09-01'), ('2026-09-01', '2026-11-01')]),
        ]:
            with self.subTest(end=end):
                args = self.args(end)
                folds = self.folds(args)
                self.assertEqual(folds, [(self.index(a), self.index(b)) for a, b in expected])
                self.assertEqual(args._date_protocol['dataset_end_exclusive'], end)

    def test_resume_preserves_folds_after_data_extension(self):
        old = self.args('2026-09-01')
        newer = self.args('2026-11-01')
        self.assertNotEqual(self.folds(old), self.folds(newer))
        optimize._restore_frozen_date_protocol(newer, old._date_protocol)
        self.assertEqual(self.folds(old), self.folds(newer))

    def test_shared_long_history_schedule_for_all_strategies_and_timeframes(self):
        expected = dict(discovery=['2024-03-01', '2026-09-01'],
                        validation=['2023-09-01', '2024-03-01'],
                        stress=['2023-06-01', '2023-09-01'],
                        final=['2023-09-01', '2026-09-01'],
                        walk_forward=['2026-03-01', '2026-09-01'])
        for strategy in ('trend_pullback', 'pulse', 'ma', 'bb_reversion', 'squeeze_breakout'):
            for timeframe in ('1m', '15m', '1h'):
                with self.subTest(strategy=strategy, timeframe=timeframe):
                    argv = ['--strategy', strategy, '--auto']
                    args = optimize.build_parser().parse_args(argv)
                    optimize._apply_strategy_date_defaults(args, resolve_strategy(strategy).module, argv)
                    args._detected_timeframe = timeframe
                    apply_timeframe_defaults(args, argv)
                    optimize._apply_date_policy(args, dict(first_candle='2020-01-01',
                        last_candle='2026-08-31 23:45:00', end_exclusive='2026-09-01'))
                    self.assertEqual(optimize._auto_ranges(args, args.auto_end), expected)

    def test_short_recent_campaign_resume_retains_its_saved_dates(self):
        args = self.args('2026-11-01')
        saved = dict(selection_scope='recent_chronological', development_start='2026-05-01',
            development_end='2026-09-01', discovery_start='2026-05-01',
            discovery_end='2026-08-01', validation_start='2026-08-01',
            validation_end='2026-09-01', stability_start='2025-11-01', stability_end='2026-05-01',
            walk_forward_start='2026-03-01', walk_forward_end='2026-09-01')
        optimize._restore_frozen_date_protocol(args, saved)
        ranges = optimize._auto_ranges(args, args.auto_end)
        self.assertEqual(ranges['final'], ['2026-05-01', '2026-09-01'])
        self.assertEqual(ranges['validation'], ['2026-08-01', '2026-09-01'])

    def test_legacy_resume_keeps_original_validation_folds(self):
        old = self.args('2026-09-01')
        protocol = dict(old._date_protocol)
        protocol.pop('walk_forward_start')
        protocol.pop('walk_forward_end')
        newer = self.args('2026-11-01')
        optimize._restore_frozen_date_protocol(newer, protocol)
        folds = self.folds(newer)
        self.assertEqual(folds[0][0], self.index('2023-09-01'))
        self.assertEqual(folds[-1][1], self.index('2024-03-01'))

    def test_short_history_clips_pool_and_folds_cover_it_without_gaps(self):
        args = self.args('2026-09-01', first='2026-04-15',
                         extra=['--rolling-development-months', '4', '--rolling-validation-months', '1'])
        self.assertTrue(args._date_protocol['walk_forward_clipped_to_data'])
        folds = self.folds(args)
        self.assertEqual(folds[0][0], self.index('2026-04-15'))
        self.assertEqual(folds[-1][1], self.index('2026-09-01'))
        self.assertTrue(all(a < b for a, b in folds))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(folds, folds[1:])))

    def test_calendar_month_end_and_partial_latest_data(self):
        args = self.args('2026-08-31 12:15:00')
        self.assertEqual(self.bounds(self.folds(args)), [
            ['2026-02-28 12:15:00', '2026-04-30 12:15:00'],
            ['2026-04-30 12:15:00', '2026-06-30 12:15:00'],
            ['2026-06-30 12:15:00', '2026-08-31 12:15:00'],
        ])

    def test_custom_duration_disabled_folds_and_invalid_duration(self):
        args = self.args('2026-11-01', extra=['--rolling-walk-forward-months', '3'])
        self.assertEqual(self.bounds(self.folds(args)), [
            ['2026-08-01 00:00:00', '2026-09-01 00:00:00'],
            ['2026-09-01 00:00:00', '2026-10-01 00:00:00'],
            ['2026-10-01 00:00:00', '2026-11-01 00:00:00'],
        ])
        self.assertEqual(self.folds(args, 0), [])
        with self.assertRaisesRegex(ValueError, 'greater than zero'):
            self.args('2026-11-01', extra=['--rolling-walk-forward-months', '0'])

    def test_fixed_campaign_still_uses_manual_validation(self):
        args = optimize.build_parser().parse_args(['--auto', '--date-policy', 'fixed'])
        optimize._apply_date_policy(args)
        ranges = optimize._auto_ranges(args, '2026-09-01')
        self.assertNotIn('walk_forward', ranges)
        with patch('optimize._bound_index', side_effect=self.index):
            folds = optimize._walk_forward_ranges(ranges, 3)
        self.assertEqual(folds[0][0], self.index(args.auto_validation_start))
        self.assertEqual(folds[-1][1], self.index(args.auto_discovery_start))


if __name__ == '__main__':
    unittest.main()
