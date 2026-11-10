"""Exercise real SMART proposals; membership alone cannot prove coverage."""
import unittest

from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy
from tools.research import range_weighted_control as study


class WeightedSearchCoverageTests(unittest.TestCase):
    def test_each_new_capability_is_actually_proposed_on_and_off(self):
        adapter=resolve_strategy('range_reversion')
        params=study.identity(dict(use_rejection_entry=True,use_rejection_structure=True,
                                   rejection_require_followthrough=True))[1]
        for index,flag in enumerate(study.FLAGS):
            with self.subTest(flag=flag):
                space=study.grid(params,index,0,study.P)
                generator=SmartCandidateGenerator(space,seed=901+index,
                    baseline_params=params,strategy_adapter=adapter)
                candidates=generator.generate(256)
                self.assertEqual(len(candidates),256)
                self.assertEqual({row[flag] for row in candidates},{False,True})
                self.assertGreater(sum(row[flag] for row in candidates),40)
                for row in candidates:
                    self.assertTrue(adapter.validate_candidate(row))
                    self.assertTrue(row['use_rejection_entry'])
                    self.assertTrue(row['use_rejection_structure'])

    def test_missing_base_mechanism_is_rejected_instead_of_testing_the_feature(self):
        adapter=resolve_strategy('range_reversion')
        self.assertFalse(adapter.validate_candidate(dict(use_entry_score=True)))
        self.assertTrue(adapter.validate_candidate(dict(use_entry_score=True,
            use_rejection_entry=True,use_rejection_structure=True)))

    def test_later_flags_remain_off_while_current_feature_is_explored(self):
        params=study.identity(dict(use_rejection_entry=True,use_rejection_structure=True,
                                   rejection_require_followthrough=True))[1]
        for index in range(4):
            space=study.grid(params,index,0,study.P)
            for flag in study.FLAGS[index+1:]:
                self.assertEqual(space[flag],[False])
            self.assertEqual(space['leverage'],[5.])


if __name__=='__main__':
    unittest.main()
