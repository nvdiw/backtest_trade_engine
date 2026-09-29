import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from openpyxl import load_workbook
from campaign_reporting import publish_campaign


class CampaignDirectionTests(unittest.TestCase):
    def test_summary_uses_stored_finalists_and_compute_without_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hall = [dict(candidate_id='a', robust_score=80, temporal_evidence={'status': 'ACCEPT'}),
                    dict(candidate_id='b', temporal_evidence={'status': 'WATCH'}),
                    dict(candidate_id='c')]
            (root / 'hall_of_fame.json').write_text(json.dumps(hall))
            state = dict(status='completed', cycles_completed=3, total_evaluations=20,
                         temporal_audits={'3': dict(evaluations_executed=4, evaluations_reused=2, wall_time=1.5)})
            before = json.dumps(state)
            with patch('optimizer_selection._auto_candidate_decision', side_effect=[
                    {'decision': status} for status in ('ACCEPT', 'WATCH', 'REJECT')]) as decision:
                summary = publish_campaign(root, state=state)
            self.assertEqual(decision.call_count, 3)
            self.assertEqual(json.dumps(state), before)
            self.assertEqual(json.loads((root / 'hall_of_fame.json').read_text()), hall)
            for status in ('accept', 'watch', 'reject'):
                self.assertEqual(summary[f'finalist_{status}_count'], 1)
            self.assertEqual(summary['best_qualified_candidate_id'], 'a')
            self.assertEqual(summary['temporal_unavailable_count'], 1)
            self.assertEqual(summary['temporal_reject_count'], 0)
            self.assertEqual(summary['temporal_compute_evaluations_executed'], 4)
            self.assertEqual(summary['temporal_compute_wall_time'], 1.5)
            book = load_workbook(root / 'campaign_report.xlsx')
            self.assertEqual(book.sheetnames[:2], ['Campaign', 'Stage Summary'])
            csv_frame = pd.read_csv(root / 'stage_observations.csv')
            self.assertEqual(list(csv_frame.columns), [cell.value for cell in book['Stage Observations'][1]])
            book.close()

    def test_shared_style_formats_points_and_ratios_without_changing_values(self):
        from openpyxl import Workbook
        from openpyxl.worksheet.table import Table
        from report_style import style_report
        book = Workbook()
        sheet = book.active
        sheet.append(['candidate_id', 'final_win_rate', 'final_calmar_ratio', 'final_total_profit', 'parameter.x'])
        sheet.append(['a', 12.5, 1.25, 1234.5, 0.2])
        style_report(book)
        self.assertEqual(sheet.freeze_panes, 'A2')
        self.assertEqual(sheet.auto_filter.ref, 'A1:E2')
        self.assertIn('"%"', sheet['B2'].number_format)
        self.assertNotIn('%', sheet['C2'].number_format)
        self.assertEqual(sheet['B2'].value, 12.5)
        self.assertEqual(sheet['E2'].number_format, 'General')
        table_sheet = book.create_sheet('Table')
        table_sheet.append(['score'])
        table_sheet.append([1])
        table_sheet.add_table(Table(displayName='Metrics', ref='A1:A2'))
        style_report(book)
        self.assertIsNone(table_sheet.auto_filter.ref)

    def test_long_evidence_survives_short_only_overall_winner(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stage = root / 'cycles/cycle_000001'
            stage.mkdir(parents=True)
            state = {'config': {'strategy': 'pulse', 'minimum_trades': 1}}
            rows = [dict(candidate_id='short-winner', total_profit_percent=10,
                         objective_score=2, closed_trades=5, long_trades=0, long_profit=0,
                         short_trades=5, short_profit=100, enable_long=False, enable_short=True),
                    dict(candidate_id='long-trial', total_profit_percent=4,
                         objective_score=1, closed_trades=3, long_trades=3, long_profit=40,
                         short_trades=0, short_profit=0, enable_long=True, enable_short=False)]
            pd.DataFrame(rows).to_csv(stage / 'discovery_results.csv', index=False)
            publish_campaign(root, state=state, rebuild=True)
            evidence = json.loads((root / 'stage_evidence.json').read_text())['cycle_000001/discovery']
            self.assertEqual(evidence['best_observed']['candidate_id'], 'short-winner')
            self.assertEqual(evidence['direction_best']['long']['candidate_id'], 'long-trial')
            frame = pd.read_csv(root / 'direction_observations.csv')
            self.assertEqual(set(frame.candidate_id), {'short-winner', 'long-trial'})
            book = load_workbook(root / 'campaign_report.xlsx')
            sheet = book['Direction Leaders']
            self.assertEqual(sheet.freeze_panes, 'C2')
            headers = {cell.value: cell for cell in sheet[1]}
            self.assertNotEqual(headers['long_profit'].fill.fgColor.rgb,
                                headers['short_profit'].fill.fgColor.rgb)
            book.close()
