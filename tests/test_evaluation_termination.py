"""Risk policy is explicit, ledger-owned, censored, and isolated from defaults."""
import copy
import json
import math
from pathlib import Path
import tempfile
import contextlib
import io
from dataclasses import asdict
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np
from backtest_runner import BacktestRunner, ExecutionPolicy
from evaluation_termination import (EvaluationTerminationPolicy, EvaluationTerminationState,
    current_policy, set_policy, reset_policy, hard_rejected, restore_policy)
from strategy_contract import StrategyDecision
from tests.test_backtest_runner import engine, market


class Hold:
    def __init__(self, side='long', leverage=1, allocation=1):
        self.side, self.leverage, self.allocation = side, leverage, allocation
        self.finish = Mock(return_value={})
    def on_start(self, features): pass
    def on_candle(self, context):
        if context.index == 0:
            yield StrategyDecision('open', side=self.side, leverage=self.leverage,
                                   allocation=self.allocation)
    def on_finish(self): return self.finish()


def run(prices, policy=None, side='long', phased=False, fee=0, funding=0,
        data=None, leverage=1):
    execution = engine()
    execution.fee_rate, execution.funding_rate_per_8h = fee, funding
    strategy = Hold(side, leverage)
    if phased:
        strategy.on_open = lambda ctx: strategy.on_candle(ctx) if ctx.index == 1 else None
        # Opening at bar 1, as in the legacy next-open contract.
        strategy.on_open = lambda ctx: [StrategyDecision('open', side=side,
            leverage=leverage, allocation=1)] if ctx.index == 1 else None
        strategy.on_candle = lambda ctx: None
    data = data or market(prices)
    data['open_time_ns'] = np.arange(len(prices))*3_600_000_000_000
    runner = BacktestRunner(execution, data, termination_policy=policy,
        policy=ExecutionPolicy(phased_execution=phased, interval_ns=3_600_000_000_000))
    return runner.run(strategy), runner, strategy


class EvaluationTerminationTests(unittest.TestCase):
    def setUp(self): self.token = set_policy()
    def tearDown(self): reset_policy(self.token)

    def test_strict_unrounded_boundary_both_sign_representations(self):
        for sign in (-1, 1):
            state = EvaluationTerminationState(EvaluationTerminationPolicy())
            self.assertFalse(state.observe(sign*45, 3, 'boundary'))
            self.assertTrue(state.observe(sign*45.00000001, 4, 'breach'))
            self.assertTrue(state.observe(0, 5, 'recovery'))
            self.assertEqual(state.termination_bar, 4)
        for invalid in (0, -1, math.inf, math.nan):
            with self.assertRaises(ValueError): EvaluationTerminationPolicy(invalid)

    def test_long_short_exact_boundary_then_immediate_breach(self):
        for phased in (False, True):
            for side, boundary, breach in [('long',55,54.999999),('short',145,145.000001)]:
                result,runner,strategy=run([100,100,boundary,breach,100],
                    EvaluationTerminationPolicy(),side,phased)
                self.assertEqual(result['termination_bar'],3)
                self.assertEqual(result['processed_bars'],4)
                self.assertEqual(result['total_available_bars'],5)
                self.assertEqual(result['evaluation_status'],'EARLY_REJECTED')
                self.assertTrue(result['evaluation_censored'])
                self.assertEqual(result['closed_trades'],0)
                self.assertEqual(len(runner.engine.positions),1)
                strategy.finish.assert_not_called()

    def test_never_crosses_exact_results_ledger_and_receipts(self):
        for phased in (False,True):
            for prices in ([100,100,90,95,120],[100,100,95,90,85],[100,100,55,60,80]):
                full,a,_=run(prices,phased=phased)
                early,b,_=run(prices,EvaluationTerminationPolicy(),phased=phased)
                self.assertEqual(full,early)
                self.assertEqual(asdict(a.engine.account),asdict(b.engine.account))
                self.assertEqual(a.engine.position_snapshots,b.engine.position_snapshots)
                self.assertNotIn('evaluation_status',early)

    def test_partial_accounting_matches_real_prefix_with_fees_and_funding(self):
        for phased in (False,True):
            for side,prices in [('long',[100,100,80,40,110]),('short',[100,100,120,160,90])]:
                data=market(prices)
                data['open_times']=data['close_times']=[f'2025-01-0{i+1} 00:00:00' for i in range(5)]
                early,a,_=run(prices,EvaluationTerminationPolicy(),side,phased,.001,.001,data=copy.deepcopy(data))
                count=early['processed_bars']
                prefix={k:v[:count] for k,v in data.items()}
                full,b,_=run(prices[:count],None,side,phased,.001,.001,data=prefix)
                self.assertEqual(asdict(a.engine.account),asdict(b.engine.account))
                self.assertEqual(a.engine.position_snapshots,b.engine.position_snapshots)
                for key,value in full.items(): self.assertEqual(early[key],value,key)
                self.assertLess(count,len(prices))

    def test_month_boundary_has_no_future_snapshot_or_custom_finalizer(self):
        data=market([100,100,40,120])
        data['open_times']=data['close_times']=['2025-01-30','2025-01-31','2025-02-01','2025-03-01']
        for phased in (False,True):
            result,runner,_=run([100,100,40,120],EvaluationTerminationPolicy(),phased=phased,data=copy.deepcopy(data))
            self.assertEqual(runner.monthly_return_months if phased else list(runner.month_end_equity),['2025-01','2025-02'])
            self.assertEqual(result['termination_timestamp'],'2025-02-01')
            self.assertEqual(len(result['monthly_returns']),2)
        finalizer=Mock(side_effect=AssertionError('synthetic final close'))
        runner=BacktestRunner(engine(),market([100,100,40,120]),termination_policy=EvaluationTerminationPolicy())
        runner.run(Hold(),finalize=finalizer)
        finalizer.assert_not_called()

    def test_liquidation_settles_then_stops_without_future_trades(self):
        for side,prices in [('long',[100,100,40,150]),('short',[100,100,160,50])]:
            result,runner,_=run(prices,EvaluationTerminationPolicy(),side=side,phased=True,leverage=2)
            self.assertEqual(result['liquidations'],1)
            self.assertEqual(result['termination_bar'],2)
            self.assertEqual(runner.engine.positions,[])
            self.assertEqual(result['evaluation_status'],'EARLY_REJECTED')

    def test_protective_batch_is_fully_settled_before_termination(self):
        execution=engine();data=market([100,100,40,150])
        data['open_time_ns']=np.arange(4)*3_600_000_000_000
        strategy=Hold()
        strategy.on_candle=lambda ctx:None
        strategy.on_open=lambda ctx:[StrategyDecision('open',side='long',leverage=3,allocation=.5),
            StrategyDecision('scale',side='long',leverage=3,allocation=.5)] if ctx.index==1 else None
        runner=BacktestRunner(execution,data,termination_policy=EvaluationTerminationPolicy(),
            policy=ExecutionPolicy(phased_execution=True,interval_ns=3_600_000_000_000))
        result=runner.run(strategy)
        self.assertEqual(result['liquidations'],2)
        self.assertEqual(result['closed_trades'],2)
        self.assertEqual(execution.positions,[])
        self.assertEqual(result['termination_bar'],2)
        self.assertEqual(result['final_balance'],0)
        self.assertEqual(result['maximum_drawdown'], -100.)

    def test_next_open_termination_keeps_settlement_and_uses_candle_month(self):
        for side, price in (('long', 40), ('short', 160)):
            prices = [100, 100, price, 100]
            data = market(prices)
            data['open_times'] = ['2025-01-30', '2025-01-31', '2025-01-31 23:45', '2025-02-01']
            data['close_times'] = ['2025-01-31', '2025-01-31 23:45', '2025-02-01', '2025-02-02']
            result, _, _ = run(prices, EvaluationTerminationPolicy(), side, leverage=2, data=data)
            self.assertEqual((result['liquidations'], result['open_positions'], result['final_balance']), (1, 0, 0.))
            self.assertEqual(result['maximum_drawdown'], -100.)
            self.assertEqual(result['monthly_return_months'], ['2025-01'])
            self.assertEqual(result['monthly_returns'], [-1.])

    def test_configured_full_reference_and_early_share_hard_rejection(self):
        prices=[100,100,52,200]
        original,_,_=run(prices)
        reference,_,_=run(prices,EvaluationTerminationPolicy(45,False))
        early,_,_=run(prices,EvaluationTerminationPolicy())
        self.assertEqual(original['maximum_drawdown'],-48)
        self.assertGreater(original['total_profit_percent'],0)
        self.assertNotIn('evaluation_status',original)
        self.assertEqual(reference['evaluation_status'],'HARD_REJECTED')
        for key,value in original.items(): self.assertEqual(reference[key],value)
        self.assertTrue(hard_rejected(reference));self.assertTrue(hard_rejected(early))

    def test_all_optimizer_eligibility_and_learning_gates(self):
        import optimize
        from optimizer_discovery import promote_with_uncertainty
        from optimizer_learning import _surrogate_target,_importance_target
        from optimizer_evidence import profit_evidence
        from optimizer_selection import _auto_candidate_decision
        result,_,_=run([100,100,40,120],EvaluationTerminationPolicy())
        row=dict(candidate_id='bad',params={'period':1},result=result,objective_score=999,
                 robust_score=999,learning_score=999,sample_uncertain=True,
                 stage_metrics={'final':result})
        self.assertEqual(optimize._score(result),-math.inf)
        self.assertEqual(optimize._promote_candidates([row],1),[])
        self.assertEqual(promote_with_uncertainty([row],1),[])
        self.assertEqual(optimize._merge_hall_of_fame([row],[row],1,('period',),{},5),[])
        self.assertIsNone(optimize._auto_stage_best([row]))
        self.assertIsNone(_surrogate_target(row))
        self.assertIsNone(_importance_target(row,'robust_score'))
        self.assertEqual(profit_evidence(result),0)
        decision=_auto_candidate_decision(row)
        self.assertIn('evaluation hard-risk termination',decision['decision_reasons'])
        self.assertEqual(optimize._aggregate_walk_forward_records({'fold1':[row]},
            [dict(candidate_id='bad',params={'period':1})],.1),[])
        with tempfile.TemporaryDirectory() as temp:
            optimize._write_staged_ranking(Path(temp),[row],1,excel_enabled=False)
            self.assertFalse((Path(temp)/'best_params.json').exists())

    def test_temporal_versions_cannot_accept_lower_configured_risk_limit(self):
        from optimizer_temporal import TemporalPolicy,aggregate_temporal
        result,_,_=run([100,100,75,120],EvaluationTerminationPolicy(20))
        result.update(total_profit_percent=99,closed_trades=100,liquidations=0)
        for version in (1,2):
            policy=TemporalPolicy(version=version,windows=1)
            outcome=aggregate_temporal([dict(result=result,objective_score=99)],1,policy)
            self.assertEqual(outcome['status'],'REJECT')
            self.assertTrue(outcome['hard_failure'])

    def test_adapter_portability_and_native_partial_result_validation(self):
        from strategy_adapter import resolve_strategy
        result,_,_=run([100,100,40,120],EvaluationTerminationPolicy())
        restored=json.loads(json.dumps(result))
        for name in ('ma','pulse','example'):
            resolve_strategy(name).validate_saved_result({},restored)
        invalid={**restored,'observed_max_drawdown':-44}
        with self.assertRaises(ValueError): resolve_strategy('pulse').validate_saved_result({},invalid)
        for key,value in [('processed_bars',999),('termination_threshold',-1),
                          ('evaluation_censored',False),('termination_bar',-1),
                          ('termination_timestamp','')]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                resolve_strategy('pulse').validate_saved_result({},dict(restored,**{key:value}))

    def test_default_off_cli_and_resume_policy_inheritance_or_mismatch(self):
        import optimize
        parser=optimize.build_parser()
        self.assertIsNone(parser.parse_args([]).max_drawdown_termination_limit)
        self.assertEqual(parser.parse_args(['--max-drawdown-termination-limit']).max_drawdown_termination_limit,45)
        args=SimpleNamespace(max_drawdown_termination_limit=None)
        restore_policy(args,{})
        self.assertIsNone(current_policy())
        restore_policy(args,{'max_drawdown_termination_limit':45})
        self.assertEqual(current_policy().max_drawdown_limit,45)
        args.max_drawdown_termination_limit=46
        with self.assertRaisesRegex(ValueError,'new/evolution'): restore_policy(args,{'max_drawdown_termination_limit':45})
        args.max_drawdown_termination_limit=45
        with self.assertRaises(ValueError): restore_policy(args,{})

    def test_threshold_changes_temporal_cache_identity_only_when_configured(self):
        from optimizer_temporal import environment_identity
        state={'config':{},'temporal_policy':{}}
        default=environment_identity(state)
        state['config']['max_drawdown_termination_limit']=None
        self.assertEqual(default,environment_identity(state))
        state['config']['max_drawdown_termination_limit']=45
        active=environment_identity(state)
        self.assertNotEqual(default,active)
        state['config']['max_drawdown_termination_limit']=46
        self.assertNotEqual(active,environment_identity(state))

    def test_censored_records_never_enter_compact_surrogate_cache(self):
        import gzip
        import optimize
        result,_,_=run([100,100,40,120],EvaluationTerminationPolicy())
        bad=dict(candidate_id='bad',params={'period':1},learning_score=999,result=result)
        good=dict(candidate_id='good',params={'period':2},learning_score=.5,result={})
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'cache.json.gz'
            optimize._write_surrogate_history_cache(path,[bad,good],('period',),1)
            stored=json.loads(gzip.decompress(path.read_bytes()))
            self.assertEqual([row[0] for row in stored['rows']],['good'])

    def test_worker_initializer_propagates_policy_without_task_payload_changes(self):
        import optimize
        from unittest.mock import patch
        with patch.object(optimize,'_adapter_from_spec',return_value=Mock()):
            optimize._init_worker(0,5,termination_limit=45)
        result,_,_=run([100,100,40,120])
        self.assertEqual(result['evaluation_status'],'EARLY_REJECTED')
        self.assertEqual(current_policy().max_drawdown_limit,45)

    def test_normal_adapter_uses_native_hooks_while_explicit_legacy_overrides_survive(self):
        import optimize
        from unittest.mock import patch
        adapter=optimize._adapter_from_spec('ma')
        self.assertIs(adapter.function,getattr(adapter.module,adapter.function_name))
        with patch.object(optimize,'ma_strategy',return_value={'score':1}) as override:
            self.assertIs(optimize._adapter_from_spec('ma').function,override)

    def test_censored_stage_checkpoint_interrupt_resume_keeps_exact_results(self):
        import optimize
        from unittest.mock import patch
        risk_result,_,_=run([100,100,40,120],EvaluationTerminationPolicy())
        candidates=[dict(candidate_id=str(i),params={'period':i}) for i in (1,2,3)]
        args=optimize.build_parser().parse_args(['--strategy','example','--workers','1',
            '--log-every','0','--max-drawdown-termination-limit'])
        state=dict(cycle=1,total_evaluations=0,config=dict(strategy='example_strategy:run',
            parameter_grid={'period':[1,2,3]},indicator_warmup=False),optimizer_features={})
        count=0
        def evaluate(candidate_id,params,*options):
            nonlocal count
            count+=1
            if count==3: raise KeyboardInterrupt()
            return candidate_id,params,copy.deepcopy(risk_result),.01,None
        with tempfile.TemporaryDirectory() as temp,contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp)
            def stage(folder,saved):
                folder.mkdir(exist_ok=True)
                return optimize._run_auto_stage(args,1,'discovery',candidates,0,4,{},folder,saved,folder/'state.json')
            with patch.object(optimize,'_init_worker'),patch.object(optimize,'_evaluate_candidate',side_effect=evaluate):
                partial,interrupted=stage(root/'resume',state)
            self.assertTrue(interrupted);self.assertEqual(len(partial),2)
            saved=json.loads((root/'resume/state.json').read_text())
            with patch.object(optimize,'_init_worker'),patch.object(optimize,'_evaluate_candidate',side_effect=evaluate) as worker:
                resumed,interrupted=stage(root/'resume',saved)
                self.assertEqual(worker.call_count,1)
                fresh,_=stage(root/'fresh',dict(cycle=1,total_evaluations=0,config=state['config'],optimizer_features={}))
            self.assertFalse(interrupted)
            self.assertEqual([(r['candidate_id'],r['result'],r['objective_score']) for r in resumed],
                             [(r['candidate_id'],r['result'],r['objective_score']) for r in fresh])
            self.assertTrue(all(hard_rejected(row) for row in resumed))
            self.assertEqual(optimize._promote_candidates(resumed,3),[])
            self.assertFalse((root/'resume/best_params.json').exists())

    def test_main_scope_resets_policy_after_exception(self):
        import optimize
        from unittest.mock import patch
        def fail(argv):
            set_policy(45)
            raise RuntimeError('fixture interruption')
        with patch.object(optimize,'_main',side_effect=fail),self.assertRaises(RuntimeError):
            optimize.main([])
        self.assertIsNone(current_policy())

    def test_native_checkpoint_interrupt_resume_with_explicit_policy(self):
        from dataclasses import asdict
        from discovery_benchmark import RecallCriteria
        from tools.benchmark_discovery import FullPathExperiment
        from tests.test_example_strategy import write_fixture
        from optimizer_temporal import extended_path
        with tempfile.TemporaryDirectory(dir=extended_path(tempfile.gettempdir())) as temp:
            root=Path(temp);data=root/'candles.csv';write_fixture(data)
            argv=['--strategy','example','--auto','--profile','focused','--data-file',str(data),
                '--timeframe','1m','--date-policy','fixed','--auto-stress-start','0',
                '--auto-validation-start','4','--auto-discovery-start','8','--auto-end','20',
                '--auto-tests','64','--auto-validation-top','16','--auto-stress-top','8',
                '--auto-walk-forward-top','6','--auto-final-top','4','--auto-cycles','1',
                '--workers','1','--excel-top','0','--log-every','0','--max-drawdown-termination-limit']
            manifest={'criteria':asdict(RecallCriteria()),'arguments':argv}
            interrupted=FullPathExperiment(root/'interrupted',manifest)
            interrupted.interrupt_after=2
            with self.assertRaises(KeyboardInterrupt): interrupted.run_campaign('baseline',argv)
            restored=FullPathExperiment(root/'interrupted',manifest)
            resumed=restored.run_campaign('baseline',argv)
            fresh=FullPathExperiment(root/'fresh',manifest).run_campaign('baseline',argv)
            def semantic(value):
                cycles=copy.deepcopy(value['cycles'])
                for cycle in cycles:
                    cycle.pop('compute');cycle.pop('rung_information')
                return cycles
            self.assertEqual(semantic(resumed),semantic(fresh))
            state=json.loads((root/'interrupted/baseline/auto_state.json').read_text())
            self.assertEqual(state['config']['max_drawdown_termination_limit'],45)
            self.assertIsNone(current_policy())


if __name__=='__main__': unittest.main()
