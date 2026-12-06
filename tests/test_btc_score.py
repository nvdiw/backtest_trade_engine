import unittest

import numpy as np

from optimizer_monthly_selection import POLICY, STABILITY_POLICY
from strategies.btc_score.config import build_strategy_config
from strategies.btc_score.features import ENTRY_VOTES, EXIT_VOTES, score_segment
from strategies.btc_score.strategy import BtcScoreStrategy
from strategy_adapter import resolve_strategy


class BtcScoreTests(unittest.TestCase):
    def test_new_runs_use_five_times_leverage_and_old_parameters_replay(self):
        adapter = resolve_strategy('btc_score')
        self.assertEqual(adapter.build_config().leverage, 5.)
        self.assertEqual(adapter.build_config({'leverage': 1.}).leverage, 1.)
        for profile in adapter.discovered_profiles().values():
            self.assertNotIn('leverage', profile)

    def test_votes_are_causal_and_use_strictly_prior_channels_and_volume(self):
        rng = np.random.default_rng(27)
        close = 100 + rng.normal(0., .4, size=220).cumsum()
        opening = np.r_[close[0], close[:-1]]
        high = np.maximum(opening, close) + .2
        low = np.minimum(opening, close) - .2
        volume = rng.uniform(5., 30., size=len(close))
        config = build_strategy_config({'breakout_lookback': 16, 'fast_ema_period': 12,
                                        'slow_ema_period': 24})
        inputs = opening, high, low, close, volume
        scores = score_segment(*inputs, config)
        cutoff = 170
        prefix = score_segment(*(series[:cutoff] for series in inputs), config)
        for key, values in prefix.items():
            np.testing.assert_allclose(values, scores[key][:cutoff], equal_nan=True, err_msg=key)
        self.assertAlmostEqual(scores['range_upper'][cutoff], np.max(high[cutoff - 16:cutoff]))
        self.assertAlmostEqual(scores['volume_ratio'][cutoff], volume[cutoff] / np.mean(volume[cutoff - 96:cutoff]))
        for phase, rules in (('entry', ENTRY_VOTES), ('exit', EXIT_VOTES)):
            reported = scores[f'{phase}_score_long']
            total = np.sum([scores['long_' + reason] for reason in rules], axis=0)
            np.testing.assert_equal(reported[np.isfinite(reported)], total[np.isfinite(reported)])

    def test_score_thresholds_are_applied_to_entry_and_exit_independently(self):
        from types import SimpleNamespace
        config = build_strategy_config()
        strategy = BtcScoreStrategy(config)
        strategy.market = {'close_prices': [103., 103., 100.]}
        strategy.f = {'entry_score_long': [2, 3, 3], 'exit_score_long': [1, 2, 3],
                      'range_upper': [102., 102., 102.], 'atr': [4., 4., 4.],
                      **{f'long_{name}': [False, i != 3, True] for i, name in enumerate(ENTRY_VOTES)},
                      **{f'long_{name}': [False, i != 2, True] for i, name in enumerate(EXIT_VOTES)}}
        self.assertIsNone(strategy.signal_for_side(0, 'long'))
        self.assertIsNone(strategy.signal_for_side(2, 'long'))
        _, _, checks = strategy.signal_for_side(1, 'long')
        self.assertEqual(sum(c['points'] for c in checks['decision']['components']), 3)
        buffered = BtcScoreStrategy(build_strategy_config({'breakout_buffer_atr': .35}))
        buffered.market, buffered.f = strategy.market, strategy.f
        self.assertIsNone(buffered.signal_for_side(1, 'long'))
        buffered.market['close_prices'][1] = 103.5
        _, _, checks = buffered.signal_for_side(1, 'long')
        self.assertAlmostEqual(checks['breakout_distance_atr'], .375)
        position = SimpleNamespace(side='long')
        self.assertEqual(strategy.exit_signal(0, position), (None, {}))
        reason, checks = strategy.exit_signal(1, position)
        self.assertEqual(reason, 'score_exit')
        self.assertEqual(sum(c['points'] for c in checks['decision']['components']), 2)

    def test_strategy_declares_the_same_opt_in_policy_as_ma(self):
        from optimizer_monthly import _walk_forward_selection
        from types import SimpleNamespace
        from unittest.mock import patch
        args = SimpleNamespace(tests=132, monthly_train_months=12)
        for name, expected in (('ma', STABILITY_POLICY), ('btc_score', STABILITY_POLICY), ('example', POLICY)):
            with self.subTest(name=name), patch('optimize._adapter_from_args', return_value=resolve_strategy(name)):
                self.assertEqual(_walk_forward_selection(args)['policy'], expected)
