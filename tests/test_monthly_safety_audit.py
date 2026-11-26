"""Small counterexamples for the monthly optimizer's failure and resume paths."""
from pathlib import Path
import unittest
from unittest.mock import patch

import optimize
import optimizer_monthly as monthly
from tests.test_optimizer_monthly import MonthlyExecutionTests


class MonthlySafetyAuditTests(unittest.TestCase):
    setUp=MonthlyExecutionTests.setUp
    fake_search=MonthlyExecutionTests.fake_search

    def test_interrupted_search_without_a_winner_is_not_a_cash_month(self):
        fold=monthly.calendar_plan('2025-01-01','2025-02-01',12,0)[0]
        with patch('optimize.run_optimization',return_value=None),patch('optimize._load_json',return_value={'completed_tests':1,'interrupted':True}):
            with self.assertRaises(KeyboardInterrupt):
                monthly.search_fold(self.args,fold,self.path,{}, {'period':[2,3,4]},0)

    def test_interrupted_validation_cannot_reuse_a_stale_validation_winner(self):
        best={'index':1,'params':{'period':3},'result':{'score':2,'closed_trades':10}}
        records=[dict(index=1,params={'period':3},robust_score=2,result=best['result'],training_result=best['result'])]
        def load(path,default=None):
            return records if Path(path).name=='validation_results.json' else {'completed_tests':1,'interrupted':True}
        with patch('optimize.run_optimization',return_value=best),patch('optimize._load_json',side_effect=load):
            with self.assertRaises(KeyboardInterrupt):
                monthly.search_fold(self.args,monthly.calendar_plan('2025-01-01','2025-02-01')[0],self.path,{}, {'period':[2,3,4]},0)

    def test_worker_failures_are_not_reported_as_a_valid_zero_return(self):
        fold=monthly.calendar_plan('2025-01-01','2025-02-01',12,0)[0]
        with patch('optimize.run_optimization',return_value=None),patch('optimize._load_json',return_value={'completed_tests':3,'failed_tests':3,'search_finished':True}):
            with self.assertRaises(RuntimeError):
                monthly.search_fold(self.args,fold,self.path,{}, {'period':[2,3,4]},0)

    def test_different_evaluation_month_cannot_be_labeled_as_the_requested_month(self):
        result=dict(total_profit_percent=2.,maximum_drawdown=-3.,closed_trades=5,
                    monthly_return_months=['2025-02'],monthly_returns=[.02])
        with patch('optimize._evaluate_candidate',return_value=(1,{},result,0,None)):
            with self.assertRaises(ValueError):
                monthly.evaluate_month(self.args,monthly.calendar_plan('2025-01-01','2025-02-01')[0],{},0)

    def _completed_study(self):
        with patch.object(monthly,'search_fold',side_effect=self.fake_search),patch.object(monthly,'evaluate_month',return_value=dict(total_profit_percent=1.,maximum_drawdown=-3.,closed_trades=5)):
            monthly.run(self.args)
        self.args.resume=True

    def test_completed_checkpoint_with_an_unfinished_status_is_rejected(self):
        self._completed_study()
        target=self.path/'months/2025-01/completed.json'
        payload=monthly.read(target);payload['fold']['status']='searching';monthly.write(target,payload)
        with self.assertRaises(ValueError):
            monthly.run(self.args)

    def test_missing_evaluation_attempt_cannot_be_silently_accepted_on_resume(self):
        self._completed_study()
        (self.path/'months/2025-01/evaluation_attempt.json').unlink()
        with self.assertRaises((ValueError,FileNotFoundError)):
            monthly.run(self.args)

    def test_positive_return_cannot_be_fabricated_from_a_no_candidate_checkpoint(self):
        with patch.object(monthly,'search_fold',return_value=None):
            monthly.run(self.args)
        target=self.path/'months/2025-01/completed.json'
        payload=monthly.read(target);payload['fold']['result']['total_profit_percent']=15.;monthly.write(target,payload)
        self.args.resume=True
        with self.assertRaises(ValueError):
            monthly.run(self.args)

    def test_existing_strategy_folder_is_rejected_before_any_monthly_protocol_write(self):
        marker=self.path/'strategy_workspace.json'
        monthly.write(marker,dict(strategy=self.args._strategy_adapter.identifier,workflow='backtest'))
        monthly.write(self.path/'result.json',dict(total_profit_percent=10.))
        before=marker.read_bytes()
        with self.assertRaises((ValueError,FileExistsError)):
            monthly.run(self.args)
        self.assertFalse((self.path/'monthly_protocol.json').exists())
        self.assertEqual(marker.read_bytes(),before)

    def test_transient_windows_replace_lock_is_retried_without_losing_the_previous_file(self):
        target=self.path/'progress.json';monthly.write(target,{'value':1})
        original=Path.replace;attempts=[]
        def replace(source,destination):
            attempts.append(destination)
            if len(attempts)<3:raise PermissionError('temporary reader lock')
            return original(source,destination)
        with patch.object(Path,'replace',replace):
            monthly.write(target,{'value':2})
        self.assertEqual(monthly.read(target),{'value':2})
        self.assertEqual(len(attempts),3)


if __name__=='__main__':
    unittest.main()
