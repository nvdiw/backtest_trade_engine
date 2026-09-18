import gzip
import json
import math
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from campaign_reporting import collect_stage_evidence
from check_monthly_data import summarize_monthly
from optimization_analytics import summary, parameter_analysis
from optimization_persistence import canonical_metrics
from optimization_ranking import AnalysisConfig
from run_reporting import write_metadata
from trade_csv_logger import TradeCSVLogger
from trade_engine import TradeEngine
import optimize


class ReportingAccuracyTests(unittest.TestCase):
    def test_positive_rate_excludes_missing_returns_and_execution_errors(self):
        frame = pd.DataFrame(dict(configuration_id=list('abcd'), eligible=[True,False,False,False],
                                  total_profit_percent=[10,None,float('inf'),100], error=['','','','failed']))
        result = summary(frame)
        self.assertEqual(result['positive_rate'], 1)
        self.assertEqual(result['finite_return_count'], 1)
        self.assertIsNone(summary(frame.iloc[1:])['positive_rate'])

    def test_missing_observations_do_not_establish_region_support(self):
        frame = pd.DataFrame([dict(cohort_id='a', configuration_id=str(i),
            parameters_json=json.dumps({'x':i}), eligible=True, total_profit_percent=1 if i == 0 else None,
            maximum_drawdown=1, closed_trades=100) for i in range(40)])
        _, regions = parameter_analysis(frame,['x'],AnalysisConfig(minimum_region_samples=2))
        self.assertFalse(regions.stable.any())

    def test_canonical_metrics_preserve_explicit_totals_without_side_details(self):
        row = canonical_metrics(dict(gross_profit=90,gross_loss=30,average_win=9,average_loss=-3,
                                     largest_win=15,largest_loss=-8,average_trade=2,expectancy=2))
        for key, expected in dict(gross_profit=90,gross_loss=30,average_win=9,average_loss=-3,
                                  largest_win=15,largest_loss=-8,average_trade=2,expectancy=2).items():
            self.assertEqual(row[key],expected)

    def test_profit_factor_and_payoff_do_not_use_score_cap_in_reports(self):
        metrics = TradeEngine.calculate_side_metrics([10,20],first_balance=1000)
        csv = TradeCSVLogger._summary_record('LONG',pd.DataFrame({'profit':[10,20]}),1000)
        self.assertEqual(metrics['profit_factor'], math.inf)
        self.assertEqual(csv['profit_factor'], math.inf)
        self.assertEqual(metrics['payoff_ratio'], math.inf)
        score = TradeEngine.calculate_performance_score(return_percent=3,max_drawdown=1,win_rate=100,
            profits=[10,20],first_balance=1000,profit_months=1,loss_months=0)
        self.assertTrue(math.isfinite(score['score']))
        self.assertEqual(score['profit_factor'], math.inf)

    def test_metadata_encodes_infinite_ratio_as_explicit_string(self):
        with tempfile.TemporaryDirectory() as directory:
            write_metadata(directory,{'profit_factor':math.inf,'missing':math.nan},{})
            value=json.loads((Path(directory)/'result.json').read_text(),parse_constant=lambda s:self.fail(s))
            self.assertEqual(value['profit_factor'],'inf')
            self.assertIsNone(value['missing'])

    def test_monthly_missing_fees_do_not_crash_or_become_known_zero(self):
        frame=pd.DataFrame([dict(type='LONG',profit=10,open_time='2025-01-01',close_time='2025-01-02')])
        result=summarize_monthly(frame).iloc[0]
        self.assertEqual(result.long_profit_factor,math.inf)
        self.assertTrue(pd.isna(result.long_fees))

    def test_monthly_invalid_close_date_is_not_a_fictitious_month(self):
        frame=pd.DataFrame([dict(type='LONG',profit=10,open_time='2025-01-01',close_time='bad')])
        with self.assertRaises(ValueError):
            summarize_monthly(frame)

    def test_monthly_mixed_timestamp_precision_keeps_stop_and_next_open_exits(self):
        frame = pd.DataFrame([
            dict(type='LONG', profit=10, open_time='2025-01-01 00:00:00', close_time='2025-01-02 00:00:00'),
            dict(type='SHORT', profit=-2, open_time='2025-01-01 00:00:00.000000', close_time='2025-01-02 00:01:00.000000'),
        ])
        result = summarize_monthly(frame).iloc[0]
        self.assertEqual(result.total_trades, 2)
        self.assertEqual(result.monthly_profit, 8)

    def test_campaign_prefers_plain_csv_and_rebuild_removes_stale_stages(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); stage=root/'cycles/cycle_000001';stage.mkdir(parents=True)
            row=dict(candidate_id='a',closed_trades=2,total_profit_percent=1,objective_score=None,
                     maximum_drawdown=-20,maximum_allowed_drawdown=10)
            path=stage/'discovery_results.csv';pd.DataFrame([row]).to_csv(path,index=False)
            with gzip.open(str(path)+'.gz','wt') as f:
                pd.DataFrame([row,row]).to_csv(f,index=False)
            (root/'stage_evidence.json').write_text('{"removed/stage": {}}')
            result=collect_stage_evidence(root,state={'config':{'minimum_trades':1,'maximum_allowed_drawdown':30}})
            self.assertEqual(len(result),1)
            self.assertEqual(result['cycle_000001/discovery']['evaluations'],1)
            self.assertEqual(result['cycle_000001/discovery']['excessive_drawdown'],1)

    def test_walk_forward_rates_use_pooled_counts_and_worst_directional_drawdown(self):
        folds={str(i):[dict(candidate_id='a',objective_score=1,result=dict(
            closed_trades=n,wins=w,win_rate=100*w/n,long_trades=n,long_wins=w,
            long_win_rate=100*w/n,long_maximum_drawdown=dd))]
            for i,n,w,dd in [(1,1,1,-1),(2,99,0,-20)]}
        result=optimize._aggregate_walk_forward_records(folds,[dict(candidate_id='a',params={})],.15)[0]
        self.assertEqual(result['result']['win_rate'],1)
        self.assertEqual(result['result']['long_win_rate'],1)
        self.assertEqual(result['result']['long_maximum_drawdown'],-20)
        self.assertIn('metric_aggregation',result['walk_forward'])


if __name__ == '__main__':
    unittest.main()
