import copy
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace, ModuleType
import unittest
from unittest.mock import patch

import optimize
from optimizer_policy import resolve_sample_policy, sample_evidence, MONTH_DAYS
from optimizer_temporal import (TemporalPolicy, policy_from_args, sample_policy, aggregate_temporal,
                                transition_temporal, digest, environment_identity)
from optimizer_evidence import CandidateEvidence, temporal_learning_evidence, temporal_learning_overlay
from optimizer_discovery import canonical_groups, annotate_rung, promote_with_uncertainty, funnel_metrics, bounded_coverage
from strategy_adapter import StrategyAdapter
from tests.test_optimizer_temporal import metrics


def observations(profit=10, trades=18, days=180, count=12):
    return [dict(pair_id=str(i), window_id=i, objective_score=profit,
                 result={**metrics(profit, trades), 'backtest_days': days}) for i in range(count)]


class AdaptiveEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.policy = TemporalPolicy(version=2, sample_mode='duration')
        self.sample = sample_policy(self.policy)

    def test_three_and_nine_month_requirements(self):
        for months, required in [(3,8), (9,23)]:
            evidence=sample_evidence({**metrics(trades=100), 'backtest_days':months*MONTH_DAYS}, self.sample)
            self.assertEqual(evidence['required_trades'], required)

    def test_same_rate_equivalent_sufficiency(self):
        for months in (3,9):
            result={**metrics(trades=months*4), 'backtest_days':months*MONTH_DAYS}
            evidence=sample_evidence(result,self.sample)
            self.assertEqual(evidence['sample_status'],'SUFFICIENT')
            self.assertAlmostEqual(evidence['trades_per_month'],4)

    def test_low_frequency_fixed_vs_normalized(self):
        rows=observations()
        self.assertEqual(aggregate_temporal(rows,12,TemporalPolicy())['status'],'WATCH')
        self.assertEqual(aggregate_temporal(rows,12,self.policy)['status'],'ACCEPT')

    def test_adapter_metadata_then_cli(self):
        module=ModuleType('generic_plugin')
        module.RESEARCH_SAMPLE_POLICY={'minimum_per_month':7,'directional_per_month':2}
        adapter=StrategyAdapter('test','test','f',lambda **kwargs:{},module)
        self.assertEqual(resolve_sample_policy(adapter)['minimum_per_month'],7)
        self.assertEqual(resolve_sample_policy(adapter,3)['minimum_per_month'],3)
        self.assertEqual(resolve_sample_policy(adapter,3)['directional_per_month'],2)

    def test_callable_hook_and_invalid_rate(self):
        module=ModuleType('generic_plugin')
        module.research_sample_policy=lambda: {'minimum_per_month':4}
        adapter=StrategyAdapter('test','test','f',lambda **kwargs:{},module)
        self.assertEqual(resolve_sample_policy(adapter)['minimum_per_month'],4)
        for value in (0,-1,float('nan'),float('inf')):
            with self.assertRaises(ValueError): resolve_sample_policy(adapter,value)

    def test_old_saved_fixed_policy_retained(self):
        args=optimize.build_parser().parse_args(['--sample-min-trades-per-month','99'])
        old=asdict(TemporalPolicy())
        for key in ('sample_mode','minimum_per_month','directional_per_month','sample_source'): old.pop(key)
        optimize._restore_auto_resume_args(args,dict(config={'strategy':'ma_strategy:ma_strategy'},temporal_policy=old))
        self.assertEqual(policy_from_args(args).sample_mode,'fixed')
        self.assertEqual(policy_from_args(args).version,1)

    def test_new_campaign_duration_and_explicit_fixed(self):
        args=optimize.build_parser().parse_args([])
        self.assertEqual(policy_from_args(args).sample_mode,'duration')
        self.assertEqual(policy_from_args(args).version,2)
        args.temporal_sample_policy='fixed'
        self.assertEqual(policy_from_args(args).sample_mode,'fixed')

    def test_positive_sample_shortage_not_economic_loss(self):
        summary=aggregate_temporal(observations(trades=2,count=36),36,self.policy)
        self.assertEqual(summary['status'],'WATCH')
        self.assertEqual(summary['positive_window_ratio'],1)
        self.assertEqual(summary['qualified_window_ratio'],0)
        self.assertEqual(summary['insufficient_sample_windows'],36)

    def test_imbalanced_directions_not_sufficient(self):
        result={**metrics(trades=100),'long_trades':1,'short_trades':99,'backtest_days':180}
        self.assertEqual(sample_evidence(result,self.sample)['sample_status'],'INSUFFICIENT')
        self.assertEqual(sample_evidence(result,self.sample,{'enable_long':False})['sample_status'],'SUFFICIENT')

    def test_missing_metrics_are_none(self):
        evidence=CandidateEvidence.from_record({'sample_policy':self.sample}).to_dict()['sample_quality']
        for key in ('closed_trades','evaluation_days','trades_per_month','long_actual','required_trades'):
            self.assertIsNone(evidence[key])

    def test_marginal_status(self):
        evidence=sample_evidence({**metrics(trades=12),'backtest_days':180},self.sample)
        self.assertEqual(evidence['sample_status'],'MARGINAL')

    def test_accept_watch_accept_recovery(self):
        good=aggregate_temporal(observations(),12,self.policy)
        weak=aggregate_temporal(observations(profit=-1),12,self.policy)
        first=transition_temporal({},good,good,25,'one')
        second=transition_temporal(first,good,weak,50,'two')
        third=transition_temporal(second,good,good,75,'three')
        self.assertEqual([first['status'],second['status'],third['status']],['ACCEPT','WATCH','ACCEPT'])
        self.assertEqual(third['transition_history'][-1]['previous_status'],'WATCH')
        self.assertEqual(third['transition_history'][-1]['audit_id'],'three')

    def test_hard_risk_sticky_reject(self):
        rows=observations()
        rows[0]['result']['liquidations']=1
        hard=aggregate_temporal(rows,12,self.policy)
        good=aggregate_temporal(observations(),12,self.policy)
        rejected=transition_temporal({'status':'ACCEPT'},hard,hard,25,'risk')
        self.assertEqual(rejected['status'],'REJECT')
        self.assertEqual(transition_temporal(rejected,good,good,50,'later')['status'],'REJECT')

    def test_nonfinite_observed_vs_missing_infrastructure(self):
        rows=observations()
        rows[0]['result']['total_profit_percent']=float('nan')
        self.assertEqual(aggregate_temporal(rows,12,self.policy)['status'],'REJECT')
        rows[0]={'pair_id':'0','error':'worker unavailable'}
        self.assertEqual(aggregate_temporal(rows,12,self.policy)['status'],'WATCH')

    def test_repeated_negative_and_idempotent_transition(self):
        bad=aggregate_temporal(observations(profit=-10),12,self.policy)
        first=transition_temporal({},bad,bad,25,'one')
        self.assertEqual(first['status'],'WATCH')
        self.assertEqual(transition_temporal(first,bad,bad,25,'one'),first)
        self.assertEqual(transition_temporal(first,bad,bad,50,'two',False)['status'],'WATCH')
        self.assertEqual(transition_temporal(first,bad,bad,50,'two')['status'],'REJECT')

    def test_no_temporal_learning_zero_for_missing(self):
        self.assertIsNone(temporal_learning_evidence(None)['value'])
        sparse=aggregate_temporal(observations(trades=2),12,self.policy)
        self.assertFalse(temporal_learning_evidence(sparse)['observed'])

    def test_success_and_failure_bounded_feedback_compatible_only(self):
        adapter=optimize._adapter_from_spec('tests.fixtures.temporal_plugin:run')
        params={'allocation':.2}
        effective=adapter.canonicalize_candidate(adapter.default_values(params),adapter.default_values({}))
        history=[dict(candidate_id='x',params=params,learning_score=.7)]
        before=copy.deepcopy(history)
        good=aggregate_temporal(observations(),12,self.policy)
        bad=aggregate_temporal(observations(profit=-10),12,self.policy)
        for summary, direction in [(good,1),(bad,-1)]:
            table={digest(effective):{**summary,'environment':'compatible'}}
            value=temporal_learning_overlay(history,table,adapter,{},'compatible','bounded')[0]['learning_score']
            self.assertGreater((value-.7)*direction,0)
            self.assertEqual(temporal_learning_overlay(history,table,adapter,{},'other','bounded')[0]['learning_score'],.7)
        self.assertEqual(before,history)

    def test_environment_policy_and_fingerprints_isolation(self):
        state=dict(config={'strategy':'generic','timeframe':'1m'},temporal_policy=asdict(self.policy),temporal_fingerprints={'code_sha256':'a','data_sha256':'b'})
        identity=environment_identity(state)
        for field in ('code_sha256','data_sha256','strategy_code_sha256'):
            changed=copy.deepcopy(state); changed['temporal_fingerprints'][field]='new'
            self.assertNotEqual(identity,environment_identity(changed))
        changed=copy.deepcopy(state); changed['temporal_policy']['minimum_per_month']=10
        self.assertNotEqual(identity,environment_identity(changed))

    def test_sparse_rung_is_uncertain_but_risk_is_not(self):
        row=observations(trades=2)[0]; row.update(candidate_id='slow',params={})
        rows=annotate_rung([row],self.sample,None,None,{})
        self.assertTrue(rows[0]['sample_uncertain'])
        self.assertEqual(promote_with_uncertainty(rows,1)[0]['candidate_id'],'slow')
        row['result']['liquidations']=1
        self.assertFalse(annotate_rung([row],self.sample,None,None,{})[0]['sample_uncertain'])

    def test_duplicate_canonical_full_configuration(self):
        class Adapter:
            def default_values(self,params): return {'active':False,'x':1,**params}
            def canonicalize_candidate(self,params,base): return {**params,'x':params['x'] if params['active'] else 1}
            def validate_candidate(self,params): return True
        rows=[dict(candidate_id=str(i),params={'x':i}) for i in range(4)]
        self.assertEqual(len(canonical_groups(rows,Adapter(),{})),1)
        rows[-1]['params']['active']=True
        self.assertEqual(len(canonical_groups(rows,Adapter(),{})),2)

    def test_unknown_parameter_prevents_reuse(self):
        adapter=optimize._adapter_from_spec('tests.fixtures.temporal_plugin:run')
        rows=[dict(candidate_id=str(i),params={'unknown_parameter':i}) for i in range(3)]
        self.assertEqual(len(canonical_groups(rows,adapter,{})),3)

    def test_timeframe_never_defines_sample_rate(self):
        one=policy_from_args(SimpleNamespace(_detected_timeframe='1m'))
        other=policy_from_args(SimpleNamespace(_detected_timeframe='15m'))
        self.assertEqual(sample_policy(one),sample_policy(other))

    def test_strategy_quality_hard_safety(self):
        rows=observations()
        for row in rows:
            row['result']['research_quality_policy']=dict(minimum_per_day=.01,preferred_min=.02,
                preferred_max=10,extreme_max=20,max_drawdown=3)
        self.assertEqual(aggregate_temporal(rows,12,self.policy)['status'],'REJECT')
        rows[0]['result']['closed_trades']=float('nan')
        self.assertEqual(aggregate_temporal(rows,12,self.policy)['status'],'REJECT')

    def test_temporal_work_in_compute_denominator(self):
        rows=[dict(candidate_id='one',objective_score=1,result=metrics(),duration=2)]
        report=funnel_metrics({'final':rows},['one'],temporal_compute=dict(evaluations_executed=12,evaluation_service_seconds=6))
        self.assertEqual(report['evaluations'],13)
        self.assertEqual(report['service_seconds_per_accept'],8)
        self.assertAlmostEqual(report['accepted_per_1000'],1000/13)

    def test_duplicate_executor_evaluates_once_and_preserves_ids(self):
        adapter=optimize._adapter_from_spec('tests.fixtures.temporal_plugin:run')
        candidates=[dict(candidate_id=k,params={'allocation':.2}) for k in ('a','b')]
        state=dict(config={'strategy':adapter.identifier,'parameter_grid':{'allocation':[.2]},'indicator_warmup':False},
                   temporal_policy=asdict(self.policy),temporal_fingerprints=dict(code_sha256='a',data_sha256='b',strategy_code_sha256='c'))
        def execute(*args):
            self.assertEqual(len(args[3]),1)
            return ([dict(candidate_id='a',params={'allocation':.2},result=metrics(),objective_score=10,duration=1)],False)
        with tempfile.TemporaryDirectory() as directory, patch.object(optimize,'_run_auto_stage_observations',side_effect=execute) as worker:
            rows,_=optimize._run_auto_stage(SimpleNamespace(max_drawdown=None),1,'discovery',candidates,'2025-01-01','2026-01-01',{},directory,state,Path(directory)/'state.json')
            self.assertEqual(worker.call_count,1)
            self.assertEqual([r['candidate_id'] for r in rows],['a','b'])
            self.assertEqual(rows[1]['duration'],0)
            self.assertTrue((Path(directory)/'discovery_reuse.json').exists())

    def test_rung_recall_unknown_without_counterfactual(self):
        rows=[dict(candidate_id=str(i),objective_score=1,result=metrics(),duration=1) for i in range(4)]
        report=funnel_metrics(dict(discovery_rung_01=rows,discovery=rows[:2],final=rows[:1]))
        self.assertEqual(report['stages']['discovery_rung_01']['promotion_precision'],.5)
        self.assertIsNone(report['stages']['discovery_rung_01']['counterfactual_recall'])
        self.assertEqual(report['unknown_outcomes'],3)

    def test_coverage_category_order_invariant(self):
        candidates=[dict(x=x,c=c) for x in range(10) for c in ['a','b']]
        a=bounded_coverage(candidates,{'x':list(range(10)),'c':['a','b']})
        b=bounded_coverage(candidates,{'x':list(range(10)),'c':['b','a']})
        self.assertEqual(a['effective_regions'],b['effective_regions'])

    def test_resume_freezes_experimental_settings(self):
        args=optimize.build_parser().parse_args(['--auto-temporal-learning','bounded','--auto-rung-sample-uncertainty'])
        optimize._restore_auto_resume_args(args,dict(config={'strategy':'ma_strategy:ma_strategy'},optimizer_features={}))
        self.assertEqual(args.auto_temporal_learning,'off')
        self.assertFalse(args.auto_rung_sample_uncertainty)

    def test_matched_benchmark_learning_exploration_and_controls(self):
        from optimizer_experiments import adaptive_evidence_benchmark
        with tempfile.TemporaryDirectory() as directory:
            report=adaptive_evidence_benchmark(directory,seeds=(11,),budget=128)
        before,after,_=report['learning']
        self.assertEqual(before['total_evaluations'],after['total_evaluations'])
        self.assertGreater(after['exploitation_A'],after['exploitation_B'])
        self.assertGreater(after['random_B'],0)
        self.assertGreater(after['temporal_accepts'],before['temporal_accepts'])
        self.assertEqual(report['controls']['low_frequency_robust']['normalized']['status'],'ACCEPT')
        self.assertNotEqual(report['controls']['high_frequency_weak']['normalized']['status'],'ACCEPT')
        self.assertEqual(len({r['evaluations'] for r in report['discovery']}),1)
        self.assertTrue(all(0 <= r['finalist_recall'] <=1 for r in report['discovery']))

    def test_benchmark_deterministic_except_wall_time(self):
        from optimizer_experiments import adaptive_evidence_benchmark
        with tempfile.TemporaryDirectory() as directory:
            first=adaptive_evidence_benchmark(directory,seeds=(29,),budget=64)
            second=adaptive_evidence_benchmark(directory,seeds=(29,),budget=64)
        for report in (first,second):
            for key in ('learning','discovery'):
                for row in report[key]: row.pop('wall_seconds')
        self.assertEqual(first,second)


if __name__ == '__main__':
    unittest.main()
