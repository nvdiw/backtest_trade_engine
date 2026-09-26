import copy
import json
import math
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

import optimize
from pulse_strategy_config import build_strategy_config, side_value
from pulse_diagnostics import research_policy
from research_quality import frequency_quality
from strategy_adapter import resolve_strategy


class PulseResearchContractTests(unittest.TestCase):
    def test_allocation_boundary_both_sides_and_inheritance(self):
        for side in ('long', 'short'):
            for leverage in (1, 3, 5, 10):
                params = {side + '_leverage': leverage}
                if leverage < 5:
                    params[side + '_trade_amount_percent'] = .5
                cfg = build_strategy_config(params)
                self.assertEqual(side_value(cfg, side, 'trade_amount_percent'), .5 if leverage < 5 else .2)
                params[side + '_trade_amount_percent'] = .5
                if leverage >= 5:
                    with self.assertRaisesRegex(ValueError, '0.20'):
                        build_strategy_config(params)
        with self.assertRaisesRegex(ValueError, '0.20'):
            build_strategy_config({'leverage': 10, 'trade_amount_percent': .5})

    def test_profiles_never_cross_high_leverage_and_variable_allocation(self):
        adapter = resolve_strategy('pulse')
        for name, grid in adapter.discovered_profiles().items():
            adapter.validate_profile(grid, profile_name=name)
        quality = adapter.discovered_profiles()['quality']
        for side in ('long', 'short'):
            self.assertGreater(min(quality[side + '_min_reward_cost_ratio']), 0)
            self.assertGreater(min(quality[side + '_take_profit_r']), 0)
        with self.assertRaisesRegex(ValueError, '0.20'):
            adapter.validate_profile({'leverage': [1., 5.], 'trade_amount_percent': [.1, .2, .5]})
        adapter.validate_profile({'leverage': [1., 3.], 'trade_amount_percent': [.1, .2, .5]})
        generator = optimize.SmartCandidateGenerator(adapter.discovered_profiles()['sizing'],
                                                      strategy_adapter=adapter)
        candidates = generator.generate_auto(100)
        self.assertEqual(len(candidates), len({json.dumps(p, sort_keys=True) for p in candidates}))
        for candidate in candidates:
            cfg = build_strategy_config(candidate)
            for side in ('long', 'short'):
                if side_value(cfg, side, 'leverage') >= 5:
                    self.assertEqual(side_value(cfg, side, 'trade_amount_percent'), .2)

    def test_best_params_and_stale_evidence_cannot_bypass_contract(self):
        adapter = resolve_strategy('pulse')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'best_params.json'
            params = asdict(build_strategy_config({'leverage': 10}))
            path.write_text(json.dumps(params))
            self.assertEqual(adapter.load_tune(path)['trade_amount_percent'], .2)
            params['trade_amount_percent'] = .5
            path.write_text(json.dumps(params))
            with self.assertRaisesRegex(ValueError, '0.20'):
                adapter.load_tune(path)
        cfg = build_strategy_config({'leverage': 5})
        with self.assertRaisesRegex(ValueError, 'Stale Pulse'):
            adapter.validate_saved_result(asdict(cfg), {'score': 99})
        good = {'strategy_contract_version': 'pulse_generic_v1', 'timeframe': '1m',
                'research_quality_policy': research_policy(cfg)}
        adapter.validate_saved_result(asdict(cfg), good)
        with self.assertRaisesRegex(ValueError, 'policy'):
            adapter.validate_saved_result({**asdict(cfg), 'frequency_preferred_max': 9}, good)
        with self.assertRaisesRegex(ValueError, '0.20'):
            adapter.validate_saved_result({**asdict(cfg), 'trade_amount_percent': .5}, good)
        from optimize_resume import restore_campaign
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'campaign_config.json').write_text(json.dumps({
                'strategy': 'pulse', 'frozen_base_tune': {'leverage': 10, 'trade_amount_percent': .5}}))
            parser = optimize.build_parser()
            argv = ['--resume', directory]
            with self.assertRaisesRegex(ValueError, '0.20'):
                restore_campaign(parser, parser.parse_args(argv), argv)

    def test_frequency_ranking_duration_economics_and_raw_metrics(self):
        policy = research_policy(build_strategy_config())
        base = dict(score=100., backtest_days=30., maximum_drawdown=-5.,
                    total_profit_percent=10., liquidations=0, research_quality_policy=policy)
        records = [{**base, 'closed_trades': n} for n in (5, 90, 360, 1200)]
        originals = copy.deepcopy(records)
        scores = [optimize._objective_score(r) for r in records]
        self.assertEqual(scores[0], -math.inf)
        self.assertEqual(scores[1], 100)
        self.assertLess(scores[2], scores[1])
        self.assertEqual(scores[3], -math.inf)
        self.assertEqual(records, originals)
        short = {**base, 'backtest_days': 1 / 24, 'closed_trades': 1}
        self.assertEqual(frequency_quality(short, policy)['minimum_trades'], 1)
        tiny = {**short, 'backtest_days': 1 / 1440}
        self.assertNotIn('extreme_trade_frequency', frequency_quality(tiny, policy)['reasons'])
        self.assertEqual(frequency_quality({**base, 'backtest_days': 365, 'closed_trades': 5}, policy)['minimum_trades'], 183)
        for change in ({'total_profit_percent': -1}, {'liquidations': 1}, {'maximum_drawdown': -30}):
            self.assertEqual(optimize._objective_score({**records[1], **change}), -math.inf)
        high = research_policy(build_strategy_config({'leverage': 5}))
        self.assertEqual(optimize._objective_score({**records[1], 'maximum_drawdown': -22,
                         'research_quality_policy': high}), -math.inf)

    def test_actual_metrics_have_elapsed_time_denominator(self):
        from tests.test_pulse_strategy import candles
        import pulse_strategy as pulse
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            frame = candles()
            frame.to_csv(path, index=False)
            result = pulse.pulse_strategy({'optimize': True}, 0, len(frame), data_file=path)
        self.assertAlmostEqual(result['trades_per_day'], result['closed_trades'] / result['backtest_days'])
        self.assertAlmostEqual(result['long_trades_per_day'] + result['short_trades_per_day'], result['trades_per_day'])
