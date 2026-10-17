import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from openpyxl import load_workbook

from trade_csv_logger import TradeCSVLogger


class TradeCSVLoggerWorkbookTests(unittest.TestCase):
    def test_dimension_scans_do_not_scale_per_trade_row(self):
        from openpyxl.worksheet.worksheet import Worksheet
        original = Worksheet.max_column.fget
        counts = []
        for count in (20, 200):
            scans = []
            def tracked(sheet):
                scans.append(sheet.title)
                return original(sheet)
            logger = TradeCSVLogger()
            logger.rows = [dict(trade_id=f'pulse_{i}', type='LONG', side='LONG', profit=1.,
                                open_time='2026-01-01 00:00:00', close_time='2026-01-01 00:01:00')
                           for i in range(count)]
            with tempfile.TemporaryDirectory() as directory, patch.object(Worksheet, 'max_column', property(tracked)):
                logger.save_csv(first_balance=1000, final_balance=1000+count,
                                total_profit=count, total_profit_percent=count/10, total_fee=0,
                                start_time='2026-01-01', end_time='2026-01-02', days=1, hours=0, minutes=0,
                                file_name=str(Path(directory)/'trades.csv'))
            counts.append(len(scans))
        self.assertLessEqual(counts[1], counts[0] + 10)

    def test_default_workbook_has_frozen_separate_strategy_sheets(self):
        logger = TradeCSVLogger()
        logger.rows = [
            {"trade_id": "ma_strategy_0001", "type": "LONG", "profit": 10},
            {"trade_id": "rsi_ma_strategy_0002", "type": "SHORT", "profit": -2},
            {"trade_id": "scale_ma_strategy_0003", "type": "LONG", "profit": 3},
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "data_orders.csv"
            logger.save_csv(
                first_balance=1000,
                final_balance=1011,
                total_profit=11,
                total_profit_percent=1.1,
                total_fee=0.5,
                start_time="2026-01-01 00:00:00",
                end_time="2026-01-02 00:00:00",
                days=1,
                hours=0,
                minutes=0,
                overview_metrics={
                    "Run": {"Start time": "2026-01-01 00:00:00"},
                    "Capital": {"Final balance": 1011, "Total profit %": 1.1},
                    "Performance": {"Maximum drawdown %": -2.5},
                    "Trades": {"Closed trades": 3},
                    "RSI": {"RSI trades": 1},
                    "Scale": {"Scale trades": 1},
                },
                file_name=str(csv_path),
            )
            workbook = load_workbook(csv_path.with_suffix(".xlsx"), read_only=False)
            sheet_names = workbook.sheetnames
            freeze_panes = {worksheet.title: worksheet.freeze_panes for worksheet in workbook.worksheets}
            visible = [s.title for s in workbook if s.sheet_state=='visible']
            row_counts = {
                name: workbook[name].max_row
                for name in ("Main Strategy", "RSI Strategy", "Scale Strategy")
            }
            overview_headers = [cell.value for cell in workbook["Overview"][1]]
            overview_metrics = [
                workbook["Overview"].cell(row=row, column=2).value
                for row in range(2, workbook["Overview"].max_row + 1)
            ]
            dashboard = workbook["Dashboard"]
            dashboard_chart_count = len(workbook["Charts"]._charts)
            labeled_charts = [
                chart for chart in workbook["Charts"]._charts
                if chart.dLbls is not None and chart.dLbls.showVal
            ]
            dashboard_title = dashboard["A2"].value
            comparison_title = dashboard["A16"].value
            workbook.close()
            summary_rows = pd.read_csv(
                csv_path.with_name("data_orders_summary.csv")
            )

        self.assertEqual(visible, ['Dashboard','Monthly Report','All Trades','Exit Reasons','Charts'])
        self.assertEqual(sheet_names[:5], visible)
        self.assertTrue({'Side Comparison','Overview','Monthly Analysis','Long Trades','Short Trades',
                         'Main Strategy','RSI Strategy','Scale Strategy'} <= set(sheet_names))
        self.assertIsNone(freeze_panes['Dashboard'])
        self.assertEqual(freeze_panes['Monthly Report'], 'B6')
        self.assertEqual(freeze_panes['All Trades'], 'D2')
        self.assertEqual(row_counts["Main Strategy"], 2)
        self.assertEqual(row_counts["RSI Strategy"], 2)
        self.assertEqual(row_counts["Scale Strategy"], 2)
        self.assertEqual(overview_headers, ["Section", "Metric", "Value"])
        self.assertIn("Maximum drawdown %", overview_metrics)
        self.assertEqual(summary_rows["scope"].tolist(), ["TOTAL", "LONG", "SHORT"])
        self.assertEqual(summary_rows.loc[1, "net_profit"], 13)
        self.assertEqual(summary_rows.loc[2, "net_profit"], -2)
        self.assertGreaterEqual(dashboard_chart_count, 2)
        self.assertGreaterEqual(len(labeled_charts), 2)
        self.assertEqual(dashboard_title, 'Backtest overview')
        self.assertEqual(comparison_title, 'Direction comparison')


if __name__ == "__main__":
    unittest.main()
