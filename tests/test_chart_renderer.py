import tempfile
import unittest
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import numpy as np
import pandas as pd
from unittest.mock import patch

from chart_renderer import nearest_marker_in_pixels, render_backtest_chart, journal_events


class ChartRendererTests(unittest.TestCase):
    def test_journal_uses_actual_close_timestamp_and_keeps_multiple_trades_on_one_bar(self):
        market = dict(open_times=['2025-01-01 00:00:00', '2025-01-01 00:15:00'],
                      close_times=['2025-01-01 00:14:59.999', '2025-01-01 00:29:59.999'])
        rows = [dict(trade_id=f'opaque_{i}', side='LONG', entry_price=100., close_price=95.,
                     open_time=market['open_times'][0], close_time=market['close_times'][1],
                     profit=-5., fee_paid=.2, leverage=2, amount=50., reason='protective_exit') for i in range(2)]
        fallback = [dict(kind='close', side='long', bar=1, price=96., tooltip='Strategy reason')]
        events = journal_events(market, rows, fallback)
        exits = [e for e in events if e['kind']=='close']
        self.assertEqual(len(exits), 2)
        self.assertTrue(all(e['execution_time']==market['close_times'][1] for e in exits))
        self.assertTrue(all(e['price']==95. and e['result']['fee_paid']==.2 for e in exits))
        self.assertTrue(all(e['tooltip']=='Strategy reason' for e in exits))
        self.assertTrue(all('profit' not in e['result'] for e in events if e['kind']=='open'))

    def test_journal_normalizes_mixed_precision_and_preserves_open_and_penalty_markers(self):
        market = dict(open_times=['2025-01-01T00:00:00Z'], close_times=['2025-01-01T00:15:00Z'])
        fallback = [dict(kind='open', side='short', bar=0, price=100.),
                    dict(kind='penalty', side='long', bar=0, price=100.)]
        events = journal_events(market, [dict(trade_id='custom', side='LONG', entry_price=100., close_price=101.,
            open_time='2025-01-01 00:00:00.000000', close_time='2025-01-01 00:15:00.000000')], fallback)
        self.assertEqual(len(events), 4)
        self.assertEqual(sum(e['kind']=='open' for e in events), 2)
        self.assertEqual(sum(e['kind']=='penalty' for e in events), 1)

    def test_first_frame_only_parses_visible_timestamps(self):
        original = render_backtest_chart
        parse = pd.to_datetime
        counts = []

        def tracked(values, *args, **kwargs):
            if not isinstance(values, str) and hasattr(values, '__len__'):
                counts.append(len(values))
            return parse(values, *args, **kwargs)

        def large_history(**kwargs):
            count = 100_000
            for key in ('close_prices', 'open_prices', 'high_prices', 'low_prices',
                        'ema_16', 'ma_50', 'ma_100', 'ma_200', 'rsi_values'):
                kwargs[key] = np.resize(kwargs[key], count)
            times = pd.date_range('2025-01-01', periods=count, freq='min').astype(str).tolist()
            kwargs.update(open_times=times, close_times=times,
                          chart_data=np.column_stack((np.arange(count), np.ones(count)*1000, np.ones(count)*1000)))
            with patch('chart_renderer.pd.to_datetime', side_effect=tracked):
                return original(**kwargs)

        with patch(__name__ + '.render_backtest_chart', side_effect=large_history):
            self.test_headless_chart_export()
        self.assertTrue(counts)
        self.assertLessEqual(max(counts), 24)

    def test_marker_hover_uses_rendered_sequential_coordinates(self):
        points = [
            {"x": 3.0, "y": 104.5, "text": "LONG OPEN"},
            {"x": 8.0, "y": 98.0, "text": "SHORT CLOSE"},
        ]

        hit = nearest_marker_in_pixels(lambda point: point, points, 3.5, 105.0)
        miss = nearest_marker_in_pixels(lambda point: point, points, 50.0, 50.0)

        self.assertEqual(hit["text"], "LONG OPEN")
        self.assertIsNone(miss)

    def test_headless_chart_export(self):
        count = 24
        close = np.linspace(100.0, 112.0, count)
        open_ = close - 0.25
        high = close + 1.0
        low = open_ - 1.0
        times = [f"2026-01-01 {hour:02d}:00:00" for hour in range(count)]
        chart_data = [[i, 1000 + i, 1000 + i * 1.1] for i in range(count)]

        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "chart.png"
            with patch('chart_renderer.plt.figure', side_effect=AssertionError('GUI initialized for export')):
                render_backtest_chart(
                    chart_data=chart_data,
                    close_prices=close,
                    close_times=times,
                    open_times=times,
                    open_prices=open_,
                    high_prices=high,
                    low_prices=low,
                    ema_16=close,
                    ma_50=close - 1,
                    ma_100=close - 2,
                    ma_200=close - 3,
                    rsi_values=np.linspace(30, 70, count),
                    long_open_points=[(3, close[3])],
                    long_close_points=[(8, close[8])],
                    short_open_points=[],
                    short_close_points=[],
                    penalty_long_points=[],
                    penalty_short_points=[],
                    long_open_reasons={3: "entry"},
                    long_close_reasons={8: "exit"},
                    short_open_reasons={},
                    short_close_reasons={},
                    penalty_long_reasons={},
                    penalty_short_reasons={},
                    plot_end_offset=0,
                    plot_max_candles=count,
                    plot_step_candles=5,
                    plot_min_zoom_candles=5,
                    plot_max_render_candles=12,
                    plot_zoom_in_factor=0.8,
                    plot_zoom_out_factor=1.6,
                    plot_window_width_scale=0.8,
                    plot_window_height_scale=0.8,
                    plot_drag_preview_factor=0.2,
                    plot_drag_update_interval_ms=75,
                    plot_yscale_drag_sensitivity=0.003,
                    balance=1024,
                    profits_lst=[24],
                    t_profit_percent=2.4,
                    count_closed_orders=1,
                    total_wins=1,
                    total_losses=0,
                    max_drawdown=-1.0,
                    lst_profit_percent_per_month=[2.4],
                    chart_show=False,
                    chart_save_path=output,
                )

            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 1_000)


if __name__ == "__main__":
    unittest.main()
