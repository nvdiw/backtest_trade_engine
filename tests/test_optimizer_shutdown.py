import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import optimize


class OptimizerShutdownTests(unittest.TestCase):
    def test_interrupted_normal_and_staged_campaigns_skip_analytics(self):
        for staged in (False, True):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                state = root / ('staged_state.json' if staged else 'auto_state.json')
                state.write_text(json.dumps({'status': 'interrupted', 'stage_completed': 104}))
                original = state.read_bytes()
                args = SimpleNamespace(output_dir=temp, staged=staged, excel_top=10)
                output = io.StringIO()
                with patch('optimization_analytics.build_report') as report, contextlib.redirect_stdout(output):
                    code = optimize._export_completed_auto_analytics(args)
                self.assertEqual(code, 130)
                report.assert_not_called()
                self.assertEqual(state.read_bytes(), original)
                self.assertIn('Analytics export skipped', output.getvalue())
                self.assertIn('--resume', output.getvalue())

    def test_completed_campaign_still_exports(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'auto_state.json').write_text('{"status": "completed"}')
            args = SimpleNamespace(output_dir=temp, staged=False, excel_top=0)
            with patch('optimization_analytics.build_report', return_value='report') as report, \
                 contextlib.redirect_stdout(io.StringIO()):
                optimize._export_completed_auto_analytics(args)
            report.assert_called_once()
            self.assertEqual(report.call_args.args, (root,))
            self.assertFalse(report.call_args.kwargs['excel'])
            from live_progress import LiveProgress
            self.assertIsInstance(report.call_args.kwargs['progress'], LiveProgress)

    def test_ctrl_c_during_analytics_exits_without_traceback(self):
        with tempfile.TemporaryDirectory() as temp:
            args = SimpleNamespace(output_dir=temp, staged=False, excel_top=0)
            output = io.StringIO()
            with patch('optimization_analytics.build_report', side_effect=KeyboardInterrupt), \
                 patch('optimize._main', side_effect=lambda argv: optimize._export_completed_auto_analytics(args)), \
                 contextlib.redirect_stdout(output):
                code = optimize.main([])
            self.assertEqual(code, 130)
            self.assertIn('Stopped by Ctrl+C', output.getvalue())
            self.assertNotIn('Traceback', output.getvalue())


if __name__ == '__main__':
    unittest.main()
