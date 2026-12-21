"""Bounded reports preserve full-population statistics and original evidence."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd
from openpyxl import load_workbook

from optimization_analytics import build_report, parameter_analysis, recommendations, direction_leaders
from optimization_persistence import load_candidates
from optimization_ranking import AnalysisConfig
from report_options import ReportOptions


class SummaryReportingTests(unittest.TestCase):
    def campaign(self, root, count=37):
        config = dict(strategy='unknown:run', timeframe='1m', seed=42,
            minimum_trades=0, maximum_allowed_drawdown=35,
            parameter_grid={'x':[1,2],'constant':[9]},
            base_tune={'x':1,'constant':9,'enable_long':True,'enable_short':False,
                       'large_constant':'fixed'*1000, 'nested':{'a':[1,2]}})
        (root/'auto_state.json').write_text(json.dumps(dict(config=config,total_evaluations=count)))
        stage=root/'cycles/cycle_000001'
        stage.mkdir(parents=True)
        rows=[]
        for i in range(count):
            params={**config['base_tune'],'x':1+i%2,'plugin_extra':3}
            result=dict(score=float(i),closed_trades=100,total_profit_percent=10+i,
                maximum_drawdown=-2,profit_factor=2, long_trades=100,short_trades=0,
                long_profit=10+i,short_profit=0,diagnostics={'large':'detail'*1000})
            rows.append(dict(candidate_id='c'+str(i),cycle=1,stage='final',range_start='2025-01-01',
                range_end='2026-01-01',objective_score=i,error='',
                parameters_json=json.dumps(params),result_json=json.dumps(result)))
        pd.DataFrame(rows).to_csv(stage/'final_results.csv',index=False)
        return config

    def test_compact_load_preserves_ids_scores_gates_and_effective_parameters(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);config=self.campaign(root)
            full,_,keys=load_candidates(root,AnalysisConfig())
            compact,metadata,_=load_candidates(root,AnalysisConfig(),compact=True)
            for key in ('configuration_id','evaluation_id','cohort_id','eligible',
                        'research_safe','research_robust_score','all_rejection_reasons'):
                self.assertEqual(full[key].tolist(),compact[key].tolist(),key)
            self.assertNotIn('raw_result_json',compact)
            self.assertNotIn('result_json',compact)
            self.assertNotIn('diagnostics',compact)
            self.assertEqual(metadata['load_mode'],'compact')
            for a,b in zip(full.parameters_json,compact.parameters_json):
                self.assertEqual(json.loads(a),{**config['base_tune'],**json.loads(b)})
            self.assertLess(compact.memory_usage(deep=True).sum(),full.memory_usage(deep=True).sum()*.4)
            a,b=parameter_analysis(full,keys,AnalysisConfig())
            c,d=parameter_analysis(compact,keys,AnalysisConfig(),parameter_base=config['base_tune'])
            pd.testing.assert_frame_equal(a,c)
            pd.testing.assert_frame_equal(b,d)
            full_choices=recommendations(full,direction_leaders(full,AnalysisConfig()))
            compact_choices=recommendations(compact,direction_leaders(compact,AnalysisConfig()),config['base_tune'])
            self.assertEqual(full_choices,compact_choices)

    def test_summary_bounds_files_without_bounding_aggregates_or_mutating_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.campaign(root)
            source=root/'cycles/cycle_000001/final_results.csv'
            before=source.read_bytes()
            result=build_report(root,options=ReportOptions(mode='summary',row_limit=7))
            self.assertEqual(source.read_bytes(),before)
            self.assertFalse((result/'candidates.csv.gz').exists())
            self.assertFalse((result/'candidates.parquet').exists())
            self.assertTrue((result/'source_dataset.json').exists())
            metadata=json.loads((result/'run_metadata.json').read_text())
            self.assertEqual(metadata['evaluation_count'],37)
            self.assertEqual(metadata['detail_view']['displayed_rows'],7)
            self.assertEqual(metadata['table_coverage']['job_results']['total_rows'],37)
            self.assertEqual(metadata['dataset_export']['mode'],'source_reference')
            for path in (result/'analysis').glob('*.csv'):
                if path.name=='chart_coverage.csv':continue
                with path.open(encoding='utf-8',newline='') as handle:
                    self.assertLessEqual(sum(1 for _ in csv.DictReader(handle)),7,path.name)
            cohorts=pd.read_csv(result/'analysis/cohort_summary.csv')
            self.assertEqual(cohorts.evaluation_count.sum(),37)
            book=load_workbook(result/'report/optimization_report.xlsx')
            try:
                self.assertEqual(book['Candidate Details'].max_row-1,7)
                self.assertIn('7 of 37',book['Dashboard']['C69'].value)
            finally:book.close()
            coverage=json.loads((result/'chart_coverage.json').read_text())
            self.assertIn('Deferred',next(r['reason'] for r in coverage if r['chart']=='parameter_importance'))

    def test_full_archive_is_opt_in_and_auto_uses_summary_for_large_campaign(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.campaign(root,10)
            result=build_report(root,excel=False,options=ReportOptions(mode='full',row_limit=2))
            meta=json.loads((result/'run_metadata.json').read_text())
            self.assertIn(meta['dataset_export']['primary'],('candidates.csv.gz','candidates.parquet'))
            self.assertEqual(len(pd.read_csv(result/'analysis/job_results.csv')),10)
            state=json.loads((root/'auto_state.json').read_text());state['total_evaluations']=570114
            (root/'auto_state.json').write_text(json.dumps(state))
            self.assertTrue(ReportOptions().compact(root))
            self.assertFalse(ReportOptions(mode='full').compact(root))
        with self.assertRaises(ValueError):ReportOptions(row_limit=0)

    def test_large_smart_run_uses_summary_by_default(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            summary = root / 'optimization_summary.json'
            summary.write_text(json.dumps(dict(mode='smart', completed_tests=25000)))
            self.assertFalse(ReportOptions().compact(root))
            summary.write_text(json.dumps(dict(mode='smart', completed_tests=100000)))
            self.assertTrue(ReportOptions().compact(root))
            self.assertFalse(ReportOptions(mode='full').compact(root))

    def test_chunked_archive_matches_pandas_bytes_and_reports_real_row_progress(self):
        import gzip
        from analytics_export import export_gzip_csv
        frame=pd.DataFrame({'float':[1.23456789012345,float('nan'),float('inf'),-.1]*4,
                            'text':['سلام','quote"','line\ntext',None]*4})
        class Progress:
            def __init__(self):self.calls=[]
            def progress(self,label,completed,total,**kwargs):self.calls.append((completed,total))
        p=Progress()
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'chunked.csv.gz'
            export_gzip_csv(frame,path,progress=p,chunk_rows=5)
            self.assertEqual(gzip.decompress(path.read_bytes()).decode(),frame.to_csv(index=False))
            self.assertEqual(p.calls,[(5,16),(10,16),(15,16),(16,16)])


if __name__=='__main__':unittest.main()
