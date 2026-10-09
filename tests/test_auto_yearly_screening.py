"""Calendar screening durations and parameter identity during Auto promotion."""
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

import optimize


class AutoYearlyScreeningTests(unittest.TestCase):
    epoch = datetime(2018, 1, 1)

    def index(self, value):
        return int((datetime.fromisoformat(str(value)) - self.epoch).total_seconds() // 900)

    def ranges(self, start='2024-03-01', end='2026-09-01', count=2, months=12):
        with patch('optimize._bound_index', side_effect=self.index):
            return optimize._expanding_discovery_ranges(start, end, count, months)

    def test_first_rung_is_last_calendar_year_and_later_rungs_expand(self):
        for end, expected in [('2026-09-01', '2025-09-01'), ('2026-11-01', '2025-11-01')]:
            with self.subTest(end=end):
                ranges = self.ranges(end=end)
                self.assertEqual(ranges[0], (self.index(expected), self.index(end)))
                self.assertLess(self.index('2024-03-01'), ranges[1][0])
                self.assertLess(ranges[1][0], ranges[0][0])
                self.assertEqual(ranges[1][1], self.index(end))

    def test_leap_day_and_time_of_day_follow_calendar_shift(self):
        ranges = self.ranges(start='2022-03-01', end='2024-02-29 12:15:00')
        self.assertEqual(ranges[0][0], self.index('2023-02-28 12:15:00'))

    def test_short_discovery_and_disabled_halving_need_no_duplicate_rung(self):
        self.assertEqual(self.ranges(start='2026-03-01'), [])
        self.assertEqual(self.ranges(start='2025-09-01'), [])
        self.assertEqual(self.ranges(count=0), [])

    def test_legacy_fractional_ranges_are_preserved(self):
        ranges = self.ranges(months=0)
        start, end = self.index('2024-03-01'), self.index('2026-09-01')
        self.assertEqual(ranges, [(end - round((end-start) / 3), end),
                                  (end - round((end-start) * 2 / 3), end)])

    def test_feature_default_only_applies_to_new_auto_date_protocol(self):
        args = optimize.build_parser().parse_args(['--auto'])
        args._date_protocol = {'policy': 'auto'}
        self.assertEqual(optimize._auto_feature_configuration(args)['discovery_first_months'], 12)
        args._date_protocol = {'policy': 'fixed'}
        self.assertEqual(optimize._auto_feature_configuration(args)['discovery_first_months'], 0)

    def test_promotion_keeps_parameter_identity_and_filters_failed_observations(self):
        records = [dict(candidate_id='a', params={'fast': 10, 'slow': 50}, objective_score=10),
                   dict(candidate_id='b', params={'fast': 20, 'slow': 80}, objective_score=20),
                   dict(candidate_id='failed', params={'fast': 30, 'slow': 90}, objective_score=float('-inf'))]
        promoted = optimize._promote_candidates(records, 3)
        self.assertEqual([r['candidate_id'] for r in promoted], ['b', 'a'])
        originals = {r['candidate_id']: r['params'] for r in records}
        self.assertTrue(all(row['params'] == originals[row['candidate_id']] for row in promoted))


if __name__ == '__main__':
    unittest.main()
