"""Display isolation and real worksheet chart semantics."""
import copy
import io
import json
from pathlib import Path
import random
import tempfile
import types
import unittest

from live_progress import LiveProgress, StageConsole
from optimizer_progress import StageProgress

class TTY(io.StringIO):
    def isatty(self): return True

class PolishTests(unittest.TestCase):
    def test_normal_snapshots_from_real_strategy_observations(self):
        from tests.phase11_1_snapshot_support import normal_snapshot, ROOT
        for label in ('ma','pulse','generic','analytics'):
            self.assertEqual(normal_snapshot(label),(ROOT/(label+'_normal.txt')).read_text(encoding='utf-8'))
    def test_every_best_recorded_but_normal_throttled(self):
        stream = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            p = LiveProgress(stream=stream,clock=lambda:0,events_path=Path(tmp)/'events.jsonl')
            for i in range(2000):
                p.new_best({'candidate_id':i,'result':{}},100+i*.00001,i,'discovery')
            self.assertEqual(len(p.history),2000)
            self.assertEqual(p.displayed_bests,40)
            events = [json.loads(line) for line in p.events_path.read_text().splitlines()]
            self.assertEqual(len(events),2000)
            self.assertEqual(events[-1]['candidate_id'],1999)
            self.assertNotIn('\x1b', stream.getvalue())

    def test_restored_candidate_without_comparable_score(self):
        c=StageConsole(types.SimpleNamespace(log_every=10),'discovery',1,1,1)
        c.live.stream=io.StringIO();c.best_record={'candidate_id':'restored','result':{}}
        c.finish(1)
        self.assertIn('Best restored score=NA',c.live.stream.getvalue())

    def test_normal_checkpoint_cadence_does_not_enable_debug_blocks(self):
        c=StageConsole(types.SimpleNamespace(log_every=1),'discovery',2000,0,1,clock=lambda:0)
        c.live.stream=io.StringIO();e=StageProgress(0,None)
        for i in range(1,2001):
            r={'candidate_id':i,'objective_score':1.,'result':{'score':1.}}
            e.observe(r);c.completed(r,i,e,False,1.)
        self.assertNotIn('Current Score',c.live.stream.getvalue())
        self.assertLess(len(c.live.stream.getvalue().splitlines()),50)

    def test_tty_replaces_block_and_preserves_warning(self):
        stream=TTY();p=LiveProgress(stream=stream)
        p.emit('PROGRESS','Progress 1/3\nBest A')
        p.emit('WARNING','WARNING: retained')
        p.emit('PROGRESS','Progress 2/3\nBest B')
        p.emit('STAGE_COMPLETED','Done')
        self.assertIn('\x1b[2F\x1b[J',stream.getvalue())
        self.assertEqual(stream.getvalue().count('WARNING: retained'),1)
        self.assertEqual(p._lines,0)

    def test_stage_final_exact_best_rng_and_payload(self):
        args=types.SimpleNamespace(log_every=10)
        c=StageConsole(args,'discovery',2000,0,8,clock=lambda:0)
        c.live.stream=io.StringIO();e=StageProgress(0,None)
        state=random.getstate()
        records=[dict(candidate_id=i,objective_score=100+i*.00001,
                      result=dict(score=100+i*.00001,closed_trades=10)) for i in range(1,2001)]
        original=copy.deepcopy(records)
        for i,r in enumerate(records,1):
            e.observe(r);c.completed(r,i,e,True,r['objective_score'])
        c.finish(2000)
        self.assertEqual(random.getstate(),state)
        self.assertEqual(records,original)
        self.assertEqual(len(c.live.history),2000)
        self.assertIn('Best 2000',c.live.stream.getvalue())
        self.assertEqual(c.live.stream.getvalue().count('SAMPLE'),3)

    def test_real_chart_titles_ranges_positions_and_csv_values(self):
        from openpyxl import load_workbook
        import pandas as pd
        root=Path('outputs/phase11_1')
        for workload in ('ma','pulse','generic'):
            measurement=root/f'after_{workload}.json'
            if not measurement.exists(): self.skipTest('Run matched benchmark first')
            out=Path(json.loads(measurement.read_text())['output'])
            manifest=json.loads((out/'chart_manifest.json').read_text())
            book=load_workbook(out/'report/optimization_report.xlsx',read_only=False)
            try:
                self.assertEqual(sum(len(s._charts) for s in book),len(manifest))
                for item in manifest:
                    source=book[item['source_sheet']]
                    plots=book[item['sheet']]._charts
                    matches=[p for p in plots if item['title'] in str(p.title)]
                    self.assertEqual(len(matches),1,item)
                    plot=matches[0]
                    from openpyxl.utils.cell import coordinate_to_tuple
                    row,col=coordinate_to_tuple(item['anchor'])
                    self.assertEqual((plot.anchor._from.row,plot.anchor._from.col),(row-1,col-1))
                    ref = plot.series[0].yVal.numRef.f if item['chart_type']=='scatter' else plot.series[0].val.numRef.f
                    self.assertEqual(ref,item['y_range'])
                    self.assertGreater(item['point_count'],0)
                    self.assertEqual(source.sheet_state in ('visible','hidden'),True)
                csv=pd.read_csv(out/'analysis/optimization_progress.csv')
                sheet=book['Optimization Progress']
                self.assertEqual(sheet.max_row,len(csv)+1)
                for col in ('cycle','evaluated','best_objective_score'):
                    index=list(csv).index(col)+1
                    for row,value in enumerate(csv[col],2):
                        if pd.notna(value): self.assertAlmostEqual(sheet.cell(row,index).value,value)
                funnel=pd.read_csv(out/'analysis/stage_funnel.csv')
                sheet=book['Stage Funnel']
                self.assertEqual(list(funnel),[c.value for c in sheet[1]])
                for col in ('entered','promoted','not_promoted'):
                    if col not in funnel: continue
                    index=list(funnel).index(col)+1
                    for row,value in enumerate(funnel[col],2):
                        if pd.notna(value): self.assertEqual(sheet.cell(row,index).value,value)
                risk_path = out/'analysis/candidate_risk_reward.csv'
                if any(item['chart_type'] == 'scatter' for item in manifest):
                    risk = pd.read_csv(risk_path)
                    self.assertEqual(len(risk),book['Chart Data'].max_row-1)
                    for row,record in enumerate(risk.itertuples(),2):
                        self.assertAlmostEqual(book['Chart Data'].cell(row,1).value,abs(record.maximum_drawdown))
                        self.assertAlmostEqual(book['Chart Data'].cell(row,2).value,record.total_profit_percent)
                else:
                    self.assertFalse(risk_path.exists())
                    self.assertNotIn('Chart Data', book.sheetnames)
                self.assertEqual(book['All Results'].max_row-1,12900 if workload=='archive' else json.loads((out/'run_metadata.json').read_text())['evaluation_count'])
            finally: book.close()

if __name__ == '__main__': unittest.main()
