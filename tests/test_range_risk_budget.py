"""The risk-sensitivity search keeps leverage fixed and exposes bounded sizing."""
import unittest

from strategies.range_reversion.config import build_strategy_config, CANONICAL_PARAMETER_DOMAINS
from strategy_adapter import resolve_strategy


class RiskBudgetTests(unittest.TestCase):
    def test_risk_domains_are_public_bounded_and_leverage_is_fixed(self):
        self.assertIn(.05, CANONICAL_PARAMETER_DOMAINS['risk_per_trade'])
        adapter=resolve_strategy('range_reversion')
        grid={'risk_per_trade':[.005,.01,.02,.05],
              'max_gross_exposure':[.5,1.,1.5,2.],
              'trade_amount_percent':[.25,.5,1.], 'leverage':[5.]}
        self.assertEqual(adapter.validate_profile(grid),grid)
        for risk in grid['risk_per_trade']:
            cfg=build_strategy_config({'risk_per_trade':risk,'leverage':5.})
            self.assertEqual(cfg.risk_per_trade,risk)
            self.assertEqual(cfg.leverage,5.)
        with self.assertRaises(ValueError):
            build_strategy_config({'leverage':4.})


if __name__=='__main__':
    unittest.main()
