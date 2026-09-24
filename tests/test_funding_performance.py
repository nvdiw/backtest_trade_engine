"""Funding hot-path equivalence and a structural performance regression guard."""
import math
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import pandas as pd

from trade_engine import TradeEngine


class FundingPerformanceTests(unittest.TestCase):
    def test_scalar_path_matches_previous_parser_and_interval_boundaries(self):
        engine = TradeEngine(optimize=True, verbose=False, funding_rate_per_8h=.001)
        samples = [
            ('2026-01-01', '2026-01-01 08:00:00'),
            ('2026-01-01', '2026-01-01 08:00:00.000000001'),
            ('2026-01-01', '2026-01-01 08:00:00.000001'),
            ('2026-01-01', '2026-01-01 07:59:59.999999999'),
            ('2026-01-01T03:30:00+03:30', '2026-01-01T08:00:00Z'),
            ('2026-01-01', '2025-12-31'),
            (datetime(2026,1,1), datetime(2026,1,1,9,tzinfo=timezone.utc)),
            (pd.Timestamp('2026-01-01'), pd.Timestamp('2026-01-02')),
            (1767225600000000000, 1767258000000000000),
            ('NaT', '2026-01-01'),
        ]
        for start,end in samples:
            with self.subTest(start=start,end=end):
                hours = max(0., (pd.to_datetime(end,utc=True)-pd.to_datetime(start,utc=True)).total_seconds()/3600.)
                expected = 1000.*.001*max(0,math.ceil(max(0.,hours)/8.-1e-12))
                self.assertEqual(engine._funding_cost(1000.,start,end), expected)

    def test_hot_path_does_not_call_array_datetime_inference(self):
        engine = TradeEngine(optimize=True, verbose=False, funding_rate_per_8h=.001)
        with patch('trade_engine.pd.to_datetime', side_effect=AssertionError('array parser in funding loop')):
            for _ in range(100):
                self.assertEqual(engine._funding_cost(1000.,'2026-01-01','2026-01-01 09:00:00'),2.)

    def test_invalid_dates_and_zero_cost_keep_existing_behavior(self):
        engine = TradeEngine(optimize=True, verbose=False, funding_rate_per_8h=.001)
        self.assertEqual(engine._funding_cost(1000.,'invalid','2026-01-01'),0.)
        self.assertEqual(engine._funding_cost(0.,'invalid','invalid'),0.)
        engine.funding_rate_per_8h = 0.
        self.assertEqual(engine._funding_cost(1000.,'invalid','invalid'),0.)
