import unittest
from unittest.mock import patch

import optimize
from optimization_dates import apply_timeframe_defaults
from optimizer_selection import _combine_auto_stage_records
from optimizer_temporal import TemporalPolicy, eligible_pool, calendar_windows


class RecentSelectionTests(unittest.TestCase):
    def args(self, end='2026-08-01', extra=()):
        args = optimize.build_parser().parse_args(['--auto', *extra])
        args._detected_timeframe = '15m'
        apply_timeframe_defaults(args, list(extra))
        coverage = dict(first_candle='2020-01-01', last_candle=end, end_exclusive=end)
        optimize._apply_date_policy(args, coverage)
        return args, coverage

    def test_recent_chronological_ranges_and_new_data(self):
        args, _ = self.args()
        ranges = optimize._auto_ranges(args, args.auto_end)
        self.assertEqual(ranges['discovery'], ['2024-02-01', '2026-08-01'])
        self.assertEqual(ranges['validation'], ['2023-08-01', '2024-02-01'])
        self.assertEqual(ranges['final'], ['2023-08-01', '2026-08-01'])
        with patch('optimize._bound_index', side_effect=lambda x: int(x.replace('-', ''))):
            optimize._validate_auto_ranges(ranges)
            folds = optimize._walk_forward_ranges(ranges, 3)
        self.assertEqual(folds[0][0], 20260201)
        self.assertEqual(folds[-1][1], 20260801)
        frozen = dict(args._date_protocol)
        newer, _ = self.args(end='2026-09-01')
        self.assertEqual(optimize._auto_ranges(newer, newer.auto_end)['validation'],
                         ['2023-09-01', '2024-03-01'])
        optimize._restore_frozen_date_protocol(newer, frozen)
        self.assertEqual(optimize._auto_ranges(newer, newer.auto_end), ranges)

    def test_shorter_window_and_temporal_pool(self):
        args, coverage = self.args(extra=['--rolling-development-months', '3',
                                         '--rolling-validation-months', '1'])
        self.assertEqual(args.temporal_audit_recent_months, 6)
        self.assertEqual(optimize._auto_ranges(args, args.auto_end)['discovery'],
                         ['2026-06-01', '2026-08-01'])
        policy = TemporalPolicy(recent_months=3, min_months=1, max_months=3)
        pool = eligible_pool({'date_protocol': args._date_protocol}, coverage, policy)
        self.assertEqual(pool['end'], '2026-08-01 00:00:00')
        self.assertEqual(pool['start'], '2026-05-01 00:00:00')
        windows = calendar_windows(pool['start'], pool['end'], 12, 42, 1, 3)
        self.assertEqual(len(windows), 12)
        self.assertTrue(all(pool['start'] <= w['start'] < w['end'] <= pool['end'] for w in windows))

    def stages(self, historical=1000, latest=-1):
        stages = {}
        for stage, profit in [('discovery', 20), ('validation', latest),
                              ('stress', historical), ('walk_forward', 10), ('final', 15)]:
            result = dict(score=profit, total_profit_percent=profit, maximum_drawdown=-5,
                          liquidations=0, closed_trades=100, long_trades=50,
                          short_trades=50, long_profit=10, short_profit=10)
            stages[stage] = [dict(candidate_id='a', params={}, result=result,
                objective_score=profit, time_normalized_score=profit,
                selection_scope='recent_chronological')]
        return stages

    def test_old_profit_cannot_rescue_recent_loss(self):
        row = _combine_auto_stage_records(self.stages())[0]
        self.assertEqual(row['decision'], 'REJECT')
        self.assertEqual(row['robust_score'], float('-inf'))

    def test_old_profit_does_not_change_selection_score(self):
        a = _combine_auto_stage_records(self.stages(historical=1000, latest=12))[0]
        b = _combine_auto_stage_records(self.stages(historical=-100, latest=12))[0]
        self.assertEqual(a['robust_score'], b['robust_score'])
        self.assertEqual(a['recency_score'], b['recency_score'])
        self.assertNotEqual(a['decision'], 'REJECT')


if __name__ == '__main__':
    unittest.main()
