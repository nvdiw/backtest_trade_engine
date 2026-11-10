"""Behavior and engine parity for the confidence-adaptive range entry."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from strategies.range_reversion import strategy as plugin
from strategies.range_reversion.config import build_strategy_config
from tests import test_range_weighted_policy as weighted_tests
from tests.test_research_strategies import candles


class AdaptiveLocationTests(unittest.TestCase):
    def tune(self, **extra):
        return {**weighted_tests.WeightedRangePolicyTests().tune(),
            'use_regime_policy': True, 'regime_enter_threshold': 20.,
            'regime_exit_threshold': 10., 'regime_width_break': 3.,
            'regime_confirm_bars': 1, 'regime_quarantine_bars': 1,
            'use_adaptive_rejection_location': True,
            'adaptive_location_min_band_fraction': .5,
            'adaptive_location_max_band_fraction': 1.25,
            'adaptive_location_confidence': 70., **extra}

    def test_defaults_and_required_inputs(self):
        self.assertFalse(build_strategy_config().use_adaptive_rejection_location)
        with self.assertRaises(ValueError):
            build_strategy_config({'use_adaptive_rejection_location': True})
        with self.assertRaises(ValueError):
            build_strategy_config({'use_rejection_entry': True,
                'use_adaptive_rejection_location': True})
        with self.assertRaises(ValueError):
            build_strategy_config({**self.tune(), 'adaptive_location_max_band_fraction': 1.6})

    def test_real_vector_and_scalar_parity_and_disabled_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / 'market.csv'
            candles(2400).to_csv(data, index=False)
            enabled = {**self.tune(), 'optimize': True}
            disabled = {**enabled, 'use_adaptive_rejection_location': False}
            original = plugin.run(disabled, 0, 2400, data_file=data, trace=True)
            vector = plugin.run(enabled, 0, 2400, data_file=data, trace=True)
            with patch.object(plugin.RangeReversionStrategy, 'prepare_rejection_masks', lambda self: None):
                scalar = plugin.run(enabled, 0, 2400, data_file=data, trace=True)
            keys = ('total_profit_percent', 'closed_trades', 'maximum_drawdown',
                    'profit_factor', 'final_balance')
            self.assertTrue(all(vector[key] == scalar[key] for key in keys))
            self.assertGreaterEqual(vector['closed_trades'], 0)
            self.assertTrue(all(key in vector for key in keys))
            self.assertTrue(all(original[key] == plugin.run(disabled, 0, 2400,
                data_file=data, trace=True)[key] for key in keys))


if __name__ == '__main__':
    unittest.main()
