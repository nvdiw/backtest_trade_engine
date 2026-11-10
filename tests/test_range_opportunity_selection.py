"""Protect fixed risk and cost/year nonregression before expensive searches."""
import copy
import unittest

from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy
from tools.research import range_opportunity_control as study


def samples():
    result = {}
    for name in study.SELECT:
        train = name.startswith('train')
        months = ([f'{year}-{month:02d}' for year in range(2018, 2025) for month in range(1, 13)]
                  if train else [f'2025-{month:02d}' for month in range(1, 13)])
        result[name] = dict(total_profit_percent=100. if train else 10.,
            closed_trades=350 if train else 50, maximum_drawdown=-8. if train else -5.,
            liquidations=0, monthly_return_months=months, monthly_returns=[.005] * len(months),
            regime_groups={'range': dict(net_pnl=500. if train else 75., trades=100 if train else 25)})
    return result


class OpportunitySelectionTests(unittest.TestCase):
    def test_training_gain_cannot_hide_worse_validation_or_cost_return(self):
        baseline = samples()
        for name in ('validation', 'validation_double_cost'):
            changed = copy.deepcopy(baseline)
            changed['train']['total_profit_percent'] *= 3
            changed[name]['total_profit_percent'] -= .01
            self.assertFalse(study.assess(changed, baseline)['eligible'])

    def test_supported_activity_improves_rank_but_fewer_trades_rejected(self):
        baseline = samples()
        changed = copy.deepcopy(baseline)
        for row in changed.values():
            row['closed_trades'] *= 2
        self.assertGreater(study.assess(changed, baseline)['rank'], study.assess(baseline, baseline)['rank'])
        changed['train']['closed_trades'] = 349
        self.assertFalse(study.assess(changed, baseline)['eligible'])

    def test_weak_year_and_range_losses_block_profitable_total(self):
        baseline = samples()
        changed = copy.deepcopy(baseline)
        changed['train']['monthly_returns'][0] = -.15
        self.assertFalse(study.assess(changed, baseline)['eligible'])
        changed = copy.deepcopy(baseline)
        changed['validation_double_cost']['regime_groups']['range']['net_pnl'] = -1
        self.assertFalse(study.assess(changed, baseline)['eligible'])

    def test_annual_compounding_and_input_is_not_mutated(self):
        baseline = samples()
        before = copy.deepcopy(baseline)
        self.assertAlmostEqual(study.annual_returns(baseline['train'])['2018'], (1.005**12-1)*100)
        self.assertTrue(study.assess(baseline, baseline)['eligible'])
        self.assertEqual(before, baseline)
        with self.assertRaises(AssertionError):
            study.assess({**baseline, 'secondary': baseline['validation']}, baseline)

    def test_actual_smart_proposals_preserve_risk_and_explore_each_scope(self):
        params = study.identity(dict(use_rejection_entry=True, use_rejection_structure=True,
            rejection_require_followthrough=True, use_trade_pause=True, use_entry_score=True,
            use_exit_score=True, use_regime_policy=True, max_gross_exposure=1.,
            trade_amount_percent=.5, max_hold_bars=96, rejection_stall_bars=48))[1]
        adapter = resolve_strategy('range_reversion')
        for index in range(4):
            space = study.grid(params, index, 0, study.P)
            generator = SmartCandidateGenerator(space, seed=2303+index*101,
                baseline_params=params, strategy_adapter=adapter)
            candidates = generator.generate(384)
            self.assertEqual(len(candidates), 384)
            for key in study.proposed_grid(index):
                self.assertGreater(len({row[key] for row in candidates}), 1, (index, key))
            for row in candidates:
                self.assertTrue(adapter.validate_candidate(row))
                effective = {**params, **row}
                for name in study.MONEY:
                    self.assertEqual(effective[name], params[name])


if __name__ == '__main__':
    unittest.main()
