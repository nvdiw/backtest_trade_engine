"""Selection contracts, not fitted historical profit assertions."""
import copy
import math
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import optimize
from monthly_risk import lower_tail_mean, monthly_risk
from strategy_scoring import objective_breakdown, selection_key, robust_objective
from tests.test_optimizer_economic_targets import result, auto_record


def details(observation):
    return objective_breakdown(observation, observation['score'])


class AdvancedScoringTests(unittest.TestCase):
    def test_repairing_a_bad_month_always_improves_utility(self):
        # DD is controlled independently to isolate the monthly preference.
        rows = [details(result([.08] * 11 + [r], dd=35.))
                for r in (-.30, -.20, -.10, -.05, -.01, 0., .01, .05, .08)]
        scores = [r['objective_score'] for r in rows]
        self.assertTrue(all(a < b for a,b in zip(scores,scores[1:])), scores)
        self.assertGreater(rows[2]['monthly_worst_month_penalty'] - rows[3]['monthly_worst_month_penalty'], 10.)

    def test_tail_uses_fractional_mass_and_is_replication_invariant(self):
        values = [-.2, -.1] + [.08] * 13
        self.assertAlmostEqual(lower_tail_mean(values), (-.2-.05)/1.5)
        self.assertAlmostEqual(lower_tail_mean(values), lower_tail_mean(values * 2))
        for bad in ([], [float('nan')], [float('inf')]):
            with self.assertRaises(ValueError):
                lower_tail_mean(bad)

    def test_risk_is_not_diluted_by_larger_drawdown_or_longer_duration(self):
        months = [.08] * 10 + [-.05, -.10]
        a,b = [details(result(months, dd=dd)) for dd in (10., 60.)]
        for key in ('monthly_total_bonus', 'monthly_downside_penalty', 'monthly_tail_penalty'):
            self.assertEqual(a[key], b[key])
        self.assertGreater(a['objective_score'], b['objective_score'])
        for repeats in (2,3):
            original, repeated = monthly_risk(months,12), monthly_risk(months*repeats,12*repeats)
            for key in original:
                self.assertAlmostEqual(original[key],repeated[key])

    def test_missing_months_do_not_erase_observed_tail_risk(self):
        a,b = monthly_risk([-.1,.08],2), monthly_risk([-.1,.08],4)
        for key in ('monthly_downside_penalty','monthly_worst_month_penalty','monthly_tail_penalty'):
            self.assertEqual(a[key],b[key])
        row = result([.08]*12) | dict(calendar_months=13,monthly_full_months=13)
        self.assertFalse(selection_key(row)[0])

    def test_extra_profit_above_target_never_increases_concentration_penalty(self):
        a,b = [details(result([.08]*11+[r])) for r in (.08,1.)]
        self.assertEqual(a['monthly_concentration_penalty'],b['monthly_concentration_penalty'])
        self.assertGreaterEqual(b['objective_score'],a['objective_score'])

    def test_qualified_candidate_wins_even_if_search_score_is_slightly_lower(self):
        good, risky = result(.06), result(.10,dd=21.)
        self.assertGreater(selection_key(good,search_score=50),selection_key(risky,search_score=51))
        self.assertEqual(selection_key(good,search_score=-math.inf),(False,-math.inf,-math.inf))

    def test_cached_score_and_strategy_label_cannot_manufacture_qualification(self):
        observation = result(.01)
        fake = observation | dict(economic_qualified=True,objective_score=100.,strategy='winner')
        self.assertEqual(selection_key(observation),selection_key(fake))
        self.assertEqual(details(observation),details(fake))

    def test_robust_utility_measures_weakest_window_without_pooling(self):
        good,bad = result(.08),result(.01,count=6)
        mixed = robust_objective([good,bad])
        scores = mixed['robust_observation_scores']
        self.assertEqual(len(scores),2)
        self.assertLess(mixed['robust_objective_score'],sum(scores)/2)
        self.assertEqual(mixed['robust_weakest_score'],min(scores))
        self.assertFalse(mixed['robust_all_qualified'])
        self.assertGreater(robust_objective([good,good])['robust_objective_score'],mixed['robust_objective_score'])
        self.assertEqual(robust_objective([good,bad],[1,0])['robust_objective_score'],details(good)['objective_score'])
        self.assertEqual(robust_objective([good,None],[1,0])['robust_objective_score'],details(good)['objective_score'])

    def test_robust_utility_rejects_invalid_or_unknown_monthly_evidence(self):
        good = result(.08)
        for other in ({'score':42.},good | {'monthly_returns':[float('nan')]*12}):
            self.assertFalse(robust_objective([good,other])['robust_objective_available'])
        for weights in ([1],[-1,2],[0,0],[1,float('inf')]):
            with self.assertRaises(ValueError):
                robust_objective([good,good],weights)

    def test_walk_forward_scores_real_folds_not_median_account(self):
        folds = [result(.08,count=4),result(.01,count=4)]
        summary = {'score':99.,'calendar_months':4,'objective_observations':folds}
        expected = robust_objective(folds)
        actual = robust_objective([summary])
        self.assertTrue(actual['robust_objective_available'])
        self.assertAlmostEqual(actual['robust_objective_score'],expected['robust_objective_score'])
        self.assertFalse(actual['robust_all_qualified'])

    def test_absolute_auto_quality_does_not_depend_on_batch_percentile(self):
        good = auto_record(result(.08))
        good.update(recency_score=0.,worst_stage_percentile=0.,stage_consistency_score=0.)
        self.assertEqual(optimize._auto_candidate_decision(good)['decision'],'ACCEPT')
        bad = auto_record(result(.01))
        self.assertNotEqual(optimize._auto_candidate_decision(bad)['decision'],'ACCEPT')

    def test_auto_weak_batch_has_negative_absolute_utility(self):
        stages = {s:[dict(candidate_id='a',params={},result=result(.01),
                         objective_score=99.,time_normalized_score=99.)]
                  for s in optimize.AUTO_STAGE_ORDER}
        row = optimize._combine_auto_stage_records(stages)[0]
        self.assertTrue(row['robust_objective_available'])
        self.assertLess(row['robust_score'],0.)
        self.assertGreater(row['relative_robust_score'],row['robust_score'])

    def test_funnel_teaches_absolute_quality_and_missing_stage_confidence(self):
        from optimizer_learning import _apply_funnel_learning_scores
        weak = dict(candidate_id='a',params={},result=result(.01),objective_score=90.,time_normalized_score=90.)
        stages = {s:[copy.deepcopy(weak)] for s in optimize.AUTO_STAGE_ORDER}
        history = _apply_funnel_learning_scores([copy.deepcopy(weak)],stages)
        self.assertLess(history[0]['learning_score'],.1)
        self.assertEqual(history[0]['learning_source'],'absolute_robust_funnel_quality')
        stages['validation'].append(dict(candidate_id='other',params={},result=result(.08),objective_score=95.,time_normalized_score=95.))
        stages['discovery'][0]['result'] = result(.08)
        a = _apply_funnel_learning_scores([copy.deepcopy(weak)],stages)[0]['learning_score']
        del stages['validation'][0]
        b = _apply_funnel_learning_scores([copy.deepcopy(weak)],stages)[0]['learning_score']
        self.assertLess(b,a)

    def test_recent_auto_historical_stress_is_risk_evidence_not_profit_weight(self):
        stages = {s:[dict(candidate_id='a',params={},result=result(.08),
                    objective_score=50.,time_normalized_score=50.,selection_scope='recent_chronological')]
                  for s in optimize.AUTO_STAGE_ORDER}
        a = optimize._combine_auto_stage_records(stages)[0]
        changed = copy.deepcopy(stages)
        changed['stress'][0]['result'] = result(.01)
        b = optimize._combine_auto_stage_records(changed)[0]
        self.assertEqual(a['robust_score'],b['robust_score'])
        changed['stress'][0]['result']['liquidations'] = 1
        self.assertEqual(optimize._combine_auto_stage_records(changed)[0]['decision'],'REJECT')

    def test_stage_best_uses_economic_priority_and_preserves_gate(self):
        rows = [dict(result=result(.10,dd=21.),objective_score=51.,time_normalized_score=51.),
                dict(result=result(.06),objective_score=50.,time_normalized_score=50.)]
        self.assertIs(optimize._auto_stage_best(rows),rows[1])

    def test_grid_and_smart_export_the_qualified_winner_not_highest_raw_return(self):
        good,risky = result(.06,dd=19.),result(.10,dd=21.)
        self.assertGreater(details(risky)['objective_score'],details(good)['objective_score'])
        for mode in ('grid','smart'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as temp:
                args = Namespace(output_dir=temp,mode=mode,tests=2,workers=1,batch_size=2,
                    chunksize=1,start='0',end='10',seed=3,log_every=0,elite_size=2,excel_top=0)
                def evaluate(tune,start,end):
                    return copy.deepcopy(good if tune['x']==1 else risky)
                with patch('optimize._init_worker'),patch('optimize.ma_strategy',evaluate), \
                        patch('ma_strategy.validate_parameter_grid',lambda grid:None):
                    best = optimize.run_optimization(args,grid={'x':[1,2]})
                saved = json.loads((Path(temp)/'best_params.json').read_text(encoding='utf8'))
                self.assertEqual(best['params']['x'],1)
                self.assertEqual(saved['x'],1)


if __name__ == '__main__':
    unittest.main()
