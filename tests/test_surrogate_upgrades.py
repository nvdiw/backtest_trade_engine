import hashlib
import unittest

import optimize
from surrogate_history import balanced_history, cycle_number
from surrogate_diagnostics import rolling_probe_splits, conservative_trust
from surrogate_reporting import bind_selection_provenance, selection_outcomes


class SurrogateUpgradeTests(unittest.TestCase):
    def history(self, cycles=12, per_cycle=20):
        return [dict(candidate_id=f'c{cycle:06d}-{i:06d}', params={'x': cycle*100+i},
                     learning_score=(i % 10)/10)
                for cycle in range(1, cycles+1) for i in range(per_cycle)]

    def test_memory_retains_uniform_core_after_repeated_compaction(self):
        rows = self.history(30)
        retained = []
        for cycle in range(1, 31):
            retained = balanced_history(retained + [r for r in rows if cycle_number(r) == cycle], 40)
        uniform = sorted(rows, key=lambda r: hashlib.sha256(r['candidate_id'].encode()).hexdigest())[:20]
        self.assertTrue({r['candidate_id'] for r in uniform} <= {r['candidate_id'] for r in retained})
        self.assertEqual(len(retained), 40)
        self.assertGreaterEqual(sum(cycle_number(r) == 30 for r in retained), 10)
        self.assertEqual(max(r['learning_score'] for r in retained), .9)

    def test_memory_order_independent_and_preserves_failure_anchor(self):
        rows = self.history()
        self.assertEqual(balanced_history(rows, 40), balanced_history(list(reversed(rows)), 40))
        self.assertEqual(min(r['learning_score'] for r in balanced_history(rows, 40)), 0)

    def test_rolling_folds_are_disjoint_with_strictly_earlier_training(self):
        rows = self.history()
        folds = rolling_probe_splits(rows)
        self.assertEqual(len(folds), 3)
        seen = set()
        for valid, fit in folds:
            self.assertFalse(seen.intersection(valid))
            self.assertLess(max(cycle_number(rows[i]) for i in fit), min(cycle_number(rows[i]) for i in valid))
            seen.update(valid)
        self.assertEqual(rolling_probe_splits([{'candidate_id': 'legacy'}]*30), [])

    def test_unstable_model_gets_less_trust_and_no_gain_gets_none(self):
        stable = conservative_trust([dict(rank_correlation=.6, mean_label_gain_over_random=.1)]*3)
        unstable = conservative_trust([dict(rank_correlation=r, mean_label_gain_over_random=.1) for r in (.2,.6,1)])
        self.assertLess(unstable['model_trust'], stable['model_trust'])
        self.assertEqual(conservative_trust([dict(rank_correlation=.9, mean_label_gain_over_random=0)])['model_trust'], 0)

    def test_realized_mix_counts_fallback_and_conserves_candidates(self):
        history = [dict(params={'x': i}, learning_score=i/40) for i in range(40)]
        selected, metadata = optimize._select_surrogate_candidates(
            [{'x': i} for i in range(50,90)], history, 12, ('x',), {'x':[0,1]},
            dict(surrogate_min_samples=4, surrogate_trees=4), 42)
        self.assertEqual(sum(metadata['actual_selection_counts'].values()), len(selected))
        self.assertAlmostEqual(sum(metadata['actual_selection_mix'].values()), 1)
        self.assertEqual(metadata['actual_selection_counts']['fallback_quality'], 10)
        self.assertEqual(len({r['pool_index'] for r in metadata['selection_provenance']}), 12)

    def test_transfer_rebinds_ids_and_counts_after_reordering(self):
        metadata = {'selection_provenance': [{'source':'random'}, {'source':'uncertainty'}]}
        plan = [dict(candidate_id='new-1',params={'x':3}),dict(candidate_id='new-2',params={'x':1})]
        bind_selection_provenance(metadata,[{'x':1},{'x':2}],plan,('x',),[{'x':3}])
        self.assertEqual([r['source'] for r in metadata['selection_provenance']], ['transfer','random'])
        self.assertEqual(metadata['actual_selection_counts']['uncertainty'], 0)
        self.assertEqual(metadata['actual_selection_counts']['transfer'], 1)

    def test_outcomes_keep_missing_and_errors_separate_from_losses(self):
        metadata={'selection_provenance':[dict(candidate_id=str(i),source='random') for i in range(4)]}
        records=[dict(candidate_id='0',objective_score=2,result={'total_profit_percent':1}),
                 dict(candidate_id='1',objective_score=-1,result={'total_profit_percent':-2}),
                 dict(candidate_id='2',error='failed',result={})]
        result=selection_outcomes(metadata,{'final':records})['by_source']['random']['stages']['final']
        self.assertEqual(result['not_observed'],1)
        self.assertEqual(result['errors'],1)
        self.assertEqual(result['positive_net_return_rate'],.5)
        self.assertEqual(result['mean_net_return_percent'],-.5)

    def test_rolling_validation_drives_live_selection_metadata(self):
        rows = self.history(6, 8)
        _, metadata = optimize._select_surrogate_candidates(
            [{'x':i} for i in range(800,840)],rows,12,('x',),{'x':[0,1000]},
            dict(surrogate_min_samples=4,surrogate_trees=2),42)
        validation = metadata['validation_diagnostics']['rolling_validation']
        self.assertEqual(validation['fold_count'],3)
        self.assertTrue(validation['chronological'])
        self.assertAlmostEqual(metadata['selection_mix']['quality_acquisition'], .25+.25*validation['model_trust'])


if __name__ == '__main__':
    unittest.main()
