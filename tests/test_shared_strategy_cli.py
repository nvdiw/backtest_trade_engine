"""Real strategy runs must share presentation, output schemas and CLI controls."""
import contextlib
import importlib
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from strategies._shared.cli import build_parser, main
from strategy_adapter import resolve_strategy
from reporting_job import ReportJob
from tests.test_strategy_plugins import _write_minute_candles


STRATEGIES = ('ma', 'pulse', 'example', 'trend_pullback', 'bb_reversion', 'squeeze_breakout')


class SharedStrategyCliTests(unittest.TestCase):
    def data(self, root, minutes):
        path = root / f'candles_{minutes}m.csv'
        if not path.exists():
            _write_minute_candles(path, rows=600)
            frame = pd.read_csv(path)
            frame['Open time'] = pd.date_range('2025-01-01', periods=len(frame), freq=f'{minutes}min')
            frame['Close time'] = frame['Open time'] + pd.Timedelta(minutes=minutes) - pd.Timedelta(milliseconds=1)
            frame.to_csv(path, index=False)
        return path

    def arguments(self, root, strategy, *extra):
        minutes = 1 if strategy in ('pulse', 'example') else 15
        return ['--data-file', str(self.data(root, minutes)), '--start', '300', '--end', '600',
                '--output-dir', str(root / strategy), '--no-chart', '--no-excel', '--color', 'never', *extra]

    def test_six_strategies_share_logs_artifacts_and_unchanged_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            schemas, event_types = [], []
            for name in STRATEGIES:
                with self.subTest(strategy=name):
                    output = root / name
                    stream = io.StringIO()
                    events = root / f'{name}.jsonl'
                    with patch.object(ReportJob, 'publish_result', autospec=True,
                                      side_effect=ReportJob.publish_result) as publication, contextlib.redirect_stdout(stream):
                        result = main(name, self.arguments(root, name, '--runtime-events', str(events)))
                    self.assertEqual(publication.call_count, 1)
                    self.assertFalse(publication.call_args.kwargs['excel'])
                    lines = stream.getvalue().splitlines()
                    self.assertTrue(lines[0].startswith('BACKTEST START | '))
                    self.assertTrue(lines[1].startswith('PARAMETERS | '))
                    self.assertTrue(lines[2].startswith('BACKTEST RUNNING | '))
                    self.assertTrue(lines[3].startswith('REPORTS | '))
                    self.assertTrue(lines[4].startswith('BACKTEST COMPLETE | '))
                    self.assertTrue(lines[5].startswith('Trades: '))
                    self.assertTrue(lines[6].startswith('OUTPUTS | '))
                    self.assertEqual(len(lines), 7)
                    self.assertNotIn('\x1b', stream.getvalue())
                    for filename in ('result.json', 'params.json', 'run_summary.csv', 'metric_availability.csv',
                                     'output_contract.json', 'job.log', 'report_index.html', 'artifact_manifest.json',
                                     'monthly/monthly_equity.csv', 'monthly_dashboard.html'):
                        self.assertTrue((output / filename).is_file(), filename)
                    import csv
                    with (output / 'monthly/monthly_equity.csv').open(encoding='utf8', newline='') as handle:
                        capital_rows = list(csv.DictReader(handle))
                    self.assertAlmostEqual(float(capital_rows[-1]['closing_equity']), result['final_balance'], places=5)
                    self.assertFalse(list(output.rglob('*.xlsx')))
                    from strategy_scoring import OBJECTIVE_POLICY, objective_breakdown
                    self.assertEqual(result['objective_policy'], OBJECTIVE_POLICY)
                    self.assertEqual(result['objective_score'], objective_breakdown(result, result['score'])['objective_score'])
                    self.assertIn('monthly_reliability_score', result)
                    saved = json.loads((output / 'result.json').read_text())
                    self.assertEqual(saved['monthly_reliability_score'], result['monthly_reliability_score'])
                    self.assertEqual(saved['score_breakdown'], result['score_breakdown'])
                    schemas.append(json.loads((output / 'output_contract.json').read_text())['columns'])
                    recorded = [json.loads(line) for line in events.read_text().splitlines()]
                    event_types.append([event['type'] for event in recorded])
                    self.assertNotIn('\x1b', events.read_text())
                    adapter = resolve_strategy(name)
                    with contextlib.redirect_stdout(io.StringIO()):
                        baseline = adapter.function({'optimize': True}, 300, 600,
                            data_file=self.data(root, 1 if name in ('pulse', 'example') else 15),
                            timeframe='auto', verbose=False)
                    for metric in ('score', 'closed_trades', 'total_profit_percent', 'maximum_drawdown'):
                        self.assertAlmostEqual(result[metric], baseline[metric], msg=metric)
            self.assertTrue(all(schema == schemas[0] for schema in schemas))
            self.assertTrue(all(events == event_types[0] for events in event_types))

    def test_quiet_and_no_trade_log_have_same_meaning_for_all_strategies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in STRATEGIES:
                with self.subTest(strategy=name):
                    stream = io.StringIO()
                    with contextlib.redirect_stdout(stream):
                        main(name, self.arguments(root, name, '--quiet', '--no-trade-log'))
                    self.assertEqual(stream.getvalue(), '')
                    output = root / name
                    self.assertFalse((output / 'result.json').exists())
                    self.assertFalse((output / 'trades/data_orders.csv').exists())
                    self.assertFalse((output / 'daily_report.csv').exists())

    def test_copied_template_runs_as_script_with_shared_cli_and_separate_default_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Path('strategies/example/strategy.py').read_text(encoding='utf-8')
            script = root / 'new_strategy.py'
            script.write_text(source, encoding='utf-8')
            sys.path.insert(0, str(root))
            try:
                importlib.invalidate_caches()
                parser = build_parser('new_strategy:run')
                self.assertEqual(Path(parser.parse_args([]).output_dir), Path('outputs/new_strategy_run/backtest'))
                stream = io.StringIO()
                with patch.object(sys, 'argv', [str(script), *self.arguments(root, 'example')]), contextlib.redirect_stdout(stream):
                    runpy.run_path(str(script), run_name='__main__')
                self.assertIn('BACKTEST COMPLETE |', stream.getvalue())
                owner = json.loads((root / 'example/strategy_workspace.json').read_text())
                self.assertEqual(owner['strategy'], 'new_strategy:run')
            finally:
                sys.path.remove(str(root))
                sys.modules.pop('new_strategy', None)

    def test_result_only_plugin_gets_excel_report_from_shared_cli(self):
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / 'result_only_strategy.py'
            script.write_text(
                'DISPLAY_NAME = "Result Only"\n'
                'def run(tune, start, end):\n'
                '    return {"strategy_name": DISPLAY_NAME, "closed_trades": 0, "custom_metric": 17}\n',
                encoding='utf-8',
            )
            output = root / 'report'
            args = ['--output-dir', str(output), '--no-chart', '--quiet']
            sys.path.insert(0, str(root))
            try:
                main('result_only_strategy:run', args)
                book = load_workbook(output / 'run_report.xlsx', read_only=True)
                try:
                    self.assertIn(('custom_metric', 17), list(book['Plugin Data'].values))
                finally:
                    book.close()
                main('result_only_strategy:run', [*args, '--no-excel'])
                self.assertFalse((output / 'run_report.xlsx').exists())
                self.assertTrue((output / 'report_index.html').is_file())
            finally:
                sys.path.remove(str(root))
                sys.modules.pop('result_only_strategy', None)

    def test_all_parsers_expose_common_options_and_json_output(self):
        for name in STRATEGIES:
            with self.subTest(strategy=name):
                args = build_parser(name).parse_args(['--quiet', '--color', 'never', '--print-result'])
                self.assertTrue(args.quiet)
                self.assertTrue(args.print_result)
                self.assertTrue(args.show_chart)
                self.assertTrue(args.excel)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                result = main('example', self.arguments(root, 'example', '--quiet', '--print-result',
                    '--result-json', str(root / 'extra.json')))
            self.assertEqual(json.loads(stream.getvalue()), json.loads((root / 'extra.json').read_text(encoding='utf-8')))
            self.assertEqual(json.loads(stream.getvalue())['closed_trades'], result['closed_trades'])

    def test_trace_uses_one_decision_schema_for_all_strategies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in STRATEGIES:
                with self.subTest(strategy=name), contextlib.redirect_stdout(io.StringIO()):
                    result = main(name, self.arguments(root, name, '--quiet', '--trace'))
                    self.assertIsInstance(result['decision_trace'], list)
                    for decision in result['decision_trace']:
                        self.assertEqual(set(decision), {'candle_index', 'timestamp', 'action', 'side', 'reason', 'position_id'})


if __name__ == '__main__':
    unittest.main()
