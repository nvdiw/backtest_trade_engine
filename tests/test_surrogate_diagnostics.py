import unittest

from surrogate_diagnostics import selection_metrics, probe_diagnostics, TwoStageSurrogate


class SurrogateDiagnosticsTests(unittest.TestCase):
    def test_perfect_ranking_beats_exact_random_baseline(self):
        result = selection_metrics([0, 0, 1, 3], [0, 0, 1, 3], .5)
        self.assertEqual(result['top_mean_label'], 2)
        self.assertEqual(result['random_expected_mean_label'], 1)
        self.assertEqual(result['top_nonzero_rate'], 1)
        self.assertEqual(result['nonzero_rank_correlation'], 1)

    def test_constant_predictions_do_not_exploit_input_order(self):
        for labels in ([0, 0, 1, 3], [3, 1, 0, 0]):
            result = selection_metrics(labels, [1]*4, .25)
            self.assertEqual(result['mean_label_gain_over_random'], 0)
            self.assertEqual(result['rank_correlation'], 0)

    def test_zero_gate_can_hide_bad_nonzero_ranking(self):
        result = selection_metrics([0]*20+[1, 2, 3, 4], [0]*20+[4, 3, 2, 1], .25)
        self.assertGreater(result['rank_correlation'], .9)
        self.assertEqual(result['nonzero_rank_correlation'], -1)

    def test_all_zero_and_single_sample_are_serializable(self):
        result = selection_metrics([0], [0], 1)
        self.assertIsNone(result['nonzero_rank_correlation'])
        self.assertEqual(result['random_mean_standard_error'], 0)
        self.assertEqual(result['mean_label_gain_over_random'], 0)

    def test_full_pool_has_no_selection_gain(self):
        result = selection_metrics([1, 2, 4], [4, 2, 1], 1)
        self.assertEqual(result['mean_label_gain_over_random'], 0)
        self.assertEqual(result['random_mean_standard_error'], 0)

    def test_two_stage_learns_gate_and_conditional_quality(self):
        x = [[gate, quality] for gate in range(4) for quality in range(20)]
        y = [0 if gate < 2 else (quality+1)/20 for gate, quality in x]
        model = TwoStageSurrogate(n_trees=12, min_leaf=2, seed=7).fit(x, y)
        predictions = model.predict_mean_std([[0, 18], [3, 2], [3, 18]])
        self.assertLess(predictions[0][0], predictions[1][0])
        self.assertLess(predictions[1][0], predictions[2][0])

    def test_shadow_model_skips_ineligible_targets(self):
        report = probe_diagnostics([[i] for i in range(40)], [0]*40,
                                   [[41], [42]], [0, 0], [0, 0], .5, 4, 7)
        self.assertFalse(report['two_stage']['enabled'])

    def test_shadow_evaluation_uses_training_labels_only(self):
        x = [[i] for i in range(80)]
        y = [0]*40 + [i/80 for i in range(40, 80)]
        args = (x, y, [[10], [70]], [0, .9], [0, .8], .5, 4, 7)
        report = probe_diagnostics(*args)
        self.assertTrue(report['two_stage']['enabled'])
        self.assertEqual(report['two_stage']['mode'], 'shadow_only')
        self.assertEqual(report['two_stage']['top_mean_label'], .9)


if __name__ == '__main__':
    unittest.main()
