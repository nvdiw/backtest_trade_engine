import unittest

from ma_strategy_config import (
    build_ma_strategy_config,
    directional_config,
    normalize_ma_strategy_tune,
)


class MAFeatureSwitchTests(unittest.TestCase):
    def test_explicitly_enabled_features(self):
        cfg = build_ma_strategy_config({'scale_enabled': True, 'rsi_enabled': True,
                                        'scale_in_enabled': True, 'rsi_trade_monthly_filter_on': True})
        self.assertTrue(cfg.scale_enabled)
        self.assertTrue(cfg.rsi_enabled)
        for side in ('long', 'short'):
            resolved = directional_config(cfg, side)
            self.assertTrue(resolved.scale_in_enabled)
            self.assertTrue(resolved.rsi_trade_monthly_filter_on)

    def test_master_switches_override_side_settings_independently(self):
        for master, feature, other in (
            ('scale_enabled', 'scale_in_enabled', 'rsi_trade_monthly_filter_on'),
            ('rsi_enabled', 'rsi_trade_monthly_filter_on', 'scale_in_enabled'),
        ):
            cfg = build_ma_strategy_config(normalize_ma_strategy_tune({
                'scale_enabled': True, 'rsi_enabled': True, other: True,
                master: 'False', 'long_' + feature: True, 'short_' + feature: True,
            }))
            for side in ('long', 'short'):
                resolved = directional_config(cfg, side)
                self.assertFalse(getattr(resolved, feature))
                self.assertTrue(getattr(resolved, other))
                self.assertTrue(getattr(cfg, side + '_' + feature))

    def test_enabled_masters_preserve_legacy_disabled_controls(self):
        cfg = build_ma_strategy_config({
            'scale_enabled': True, 'rsi_enabled': True,
            'scale_in_enabled': False, 'rsi_trade_monthly_filter_on': False,
        })
        for side in ('long', 'short'):
            resolved = directional_config(cfg, side)
            self.assertFalse(resolved.scale_in_enabled)
            self.assertFalse(resolved.rsi_trade_monthly_filter_on)
