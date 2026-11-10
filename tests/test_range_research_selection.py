"""Guard research selection against profitable-trend/unprofitable-range drift."""
import copy
import unittest

from tools.research.range_staged_selection import range_priority


class RangePrioritySelectionTests(unittest.TestCase):
    def sample(self,train_pnl=42.6092,val_pnl=18.5244,train_range=73,val_range=20,
               train_trades=261,val_trades=38):
        return (dict(closed_trades=train_trades,regime_groups={'range':dict(net_pnl=train_pnl,trades=train_range)}),
                dict(closed_trades=val_trades,regime_groups={'range':dict(net_pnl=val_pnl,trades=val_range)}))

    def test_globally_higher_activity_cannot_displace_positive_range_control_with_range_losses(self):
        baseline = range_priority(*self.sample(),1000.,[1,1.62,4.27,.38,9.4068])
        # Observed stage-A failure: larger global return/activity, negative 2025 range PnL.
        globally_stronger = range_priority(*self.sample(47.2793,-8.3142,75,19,286,48),
            1000.,[1,2.49,5.24,.4767,6.5135])
        self.assertGreater(baseline['rank'],globally_stronger['rank'])
        self.assertFalse(globally_stronger['both_range_positive_and_risk_valid'])

    def test_one_trade_outlier_does_not_outrank_supported_control(self):
        baseline = range_priority(*self.sample(),1000.,[1,1.62,4.27,.38,9.4068])
        outlier = range_priority(*self.sample(200.,200.,1,1,600,100),1000.,[1,20.,20.,1.,20.])
        self.assertGreater(baseline['rank'],outlier['rank'])

    def test_supported_profitable_range_improvement_can_advance(self):
        baseline = range_priority(*self.sample(),1000.,[1,1.62,4.27,.38,9.4068])
        improved = range_priority(*self.sample(100.,40.,100,30,600,100),1000.,[1,5.,5.,1.,10.])
        self.assertGreater(improved['rank'],baseline['rank'])
        self.assertEqual(improved['range_sample_support'],1.)

    def test_global_risk_failure_still_blocks_range_positive_candidate(self):
        rejected = range_priority(*self.sample(100.,40.,100,30,600,100),1000.,[0,5.,5.,1.,10.])
        self.assertFalse(rejected['both_range_positive_and_risk_valid'])

    def test_attribution_and_original_rank_are_not_mutated(self):
        inputs = [*self.sample(),1000.,[1,1.62,4.27,.38,9.4068]]
        before = copy.deepcopy(inputs)
        range_priority(*inputs)
        self.assertEqual(inputs,before)

    def test_missing_or_nonfinite_attribution_cannot_create_a_positive_range_case(self):
        train,val = self.sample()
        val['regime_groups'] = {}
        self.assertFalse(range_priority(train,val,1000.,[1,1.,1.,1.,1.])['both_range_positive_and_risk_valid'])
        for cash in (0.,float('nan')):
            with self.assertRaises(ValueError):
                range_priority(train,val,cash,[1,1.,1.,1.,1.])
        val['regime_groups']={'range':dict(net_pnl=float('nan'),trades=20)}
        with self.assertRaises(ValueError):
            range_priority(train,val,1000.,[1,1.,1.,1.,1.])


if __name__=='__main__':
    unittest.main()
