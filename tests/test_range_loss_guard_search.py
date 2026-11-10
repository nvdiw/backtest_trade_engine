"""Check annual safeguards and real public SMART feature coverage."""
import copy
import math
import unittest

from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy
from tools.research import range_loss_guard as study


def sample():
    return {name:dict(total_profit_percent=20. if name=='train' else 5.,
        closed_trades=300 if name=='train' else 30, maximum_drawdown=-5., liquidations=0,
        regime_groups={'range':dict(net_pnl=100.,trades=10)}) for name in study.PRIMARY}


class LossGuardSearchTests(unittest.TestCase):
    def test_latest_year_cannot_deteriorate_while_other_years_improve(self):
        baseline=sample();rows=copy.deepcopy(baseline)
        for name in ('year_a','year_b','year_a_double_cost','year_b_double_cost'):
            rows[name]['total_profit_percent']=100.
        for name in ('year_c','year_c_double_cost'):
            changed=copy.deepcopy(rows);changed[name]['total_profit_percent']=4.99
            self.assertFalse(study.assess(changed,baseline)['eligible'])
        self.assertTrue(study.assess(rows,baseline)['eligible'])

    def test_profitable_latest_year_cannot_hide_other_year_or_range_losses(self):
        base=sample()
        self.assertTrue(study.assess(base)['eligible'])
        for name in ('year_a_double_cost','year_b_double_cost','year_c'):
            rows=copy.deepcopy(base);rows['year_c']['total_profit_percent']=100.
            rows[name]['total_profit_percent']=-.01
            self.assertFalse(study.assess(rows)['eligible'])
        rows=copy.deepcopy(base);rows['year_c_double_cost']['regime_groups']['range']['net_pnl']=-1.
        self.assertFalse(study.assess(rows)['eligible'])

    def test_sparse_or_excess_drawdown_candidate_does_not_pass(self):
        for key,value in (('closed_trades',19),('maximum_drawdown',-10.01),('liquidations',1)):
            rows=sample();rows['year_c'][key]=value
            self.assertFalse(study.assess(rows)['eligible'])
        rows=sample();rows['year_c_double_cost']['regime_groups']['range']['trades']=2
        self.assertFalse(study.assess(rows)['eligible'])

    def test_worst_stressed_annual_return_and_activity_determine_primary_score(self):
        rows=sample();rows['year_a_double_cost']['total_profit_percent']=1.
        before=copy.deepcopy(rows)
        result=study.assess(rows)
        self.assertAlmostEqual(result['rank'][1],1/5*math.sqrt(.5))
        rows['year_c_double_cost']['total_profit_percent']=100.
        self.assertEqual(result['rank'][1],study.assess(rows)['rank'][1])
        self.assertEqual(before['year_a'],rows['year_a'])

    def test_actual_smart_runs_both_guards_on_and_off_without_changing_money(self):
        params=study.identity(dict(use_rejection_entry=True,use_rejection_structure=True,
            rejection_require_followthrough=True,use_entry_score=True,use_exit_score=True,
            use_regime_policy=True,max_hold_bars=96,rejection_stall_bars=48,
            max_gross_exposure=1.,trade_amount_percent=.5))[1]
        adapter=resolve_strategy('range_reversion')
        for index in (0,1):
            space=study.grid(params,index,0,study.P)
            rows=SmartCandidateGenerator(space,seed=3109+101*index,
                baseline_params=params,strategy_adapter=adapter).generate(512)
            self.assertEqual(len(rows),512)
            self.assertGreater(sum(row[study.FLAGS[index]] for row in rows),80)
            self.assertLess(sum(row[study.FLAGS[index]] for row in rows),432)
            for row in rows:
                self.assertTrue(adapter.validate_candidate(row))
                for name in study.MONEY:self.assertEqual({**params,**row}[name],params[name])
                if index==0:self.assertFalse(row['use_exit_guard'])


if __name__=='__main__':unittest.main()
