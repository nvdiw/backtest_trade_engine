import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
from evaluate_params import build_parser
from optimizer_audit import resolve_audit_input


class AuditCommandTests(unittest.TestCase):
    def test_backtest_replays_forwarded_report_options(self):
        from tests.test_example_strategy import write_fixture
        import optimizer_backtest
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data, params, output = root / 'data.csv', root / 'params.json', root / 'reports'
            write_fixture(data)
            params.write_text('{}', encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                optimizer_backtest.main([str(params), '--strategy', 'example', '--start', '0',
                    '--end', '20', '--data-file', str(data), '--output-dir', str(output),
                    '--no-chart', '--no-excel'])
            self.assertEqual(json.loads((output / 'result.json').read_text())['closed_trades'], 1)
            self.assertFalse(list(output.rglob('*.png')))
            self.assertFalse(list(output.rglob('*.xlsx')))

    def source(self, root):
        source = root/'campaign'; source.mkdir()
        (source/'best_params.json').write_text('{}')
        (source/'auto_state.json').write_text(json.dumps(dict(config=dict(
            strategy='pulse_strategy:pulse_strategy', data_file=str(root/'candles.csv'), timeframe='15m',
            ranges={'stress':['2025-01-01','2025-02-01'], 'final':['2025-02-01','2025-04-11']}))))
        return source

    def test_help_displays_recipes_and_prioritizes_daily_controls(self):
        text = optimize.build_parser().format_help()
        self.assertIn('python optimize.py audit', text)
        self.assertIn('focused -> full', text)
        self.assertLess(text.index('1. Everyday controls'), text.index('nested walk-forward research'))
        self.assertLess(text.index('--trade-side {'), text.index('--auto-surrogate-trees'))
        for command in ('audit', 'evolve'):
            output = io.StringIO()
            with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as raised:
                optimize.main([command, '--help'])
            self.assertEqual(raised.exception.code, 0)
            self.assertIn('Examples:', output.getvalue())

    def test_inferred_metadata_explicit_overrides_and_output_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=self.source(root)
            args=build_parser(True).parse_args([str(source)])
            resolve_audit_input(args)
            self.assertEqual(args.strategy, 'pulse_strategy:pulse_strategy')
            self.assertEqual(args.timeframe, '15m')
            self.assertEqual(args.start, '2025-01-01')
            self.assertEqual(args.end, '2025-04-11')
            self.assertEqual(Path(args.output_dir), (root/'campaign_audit').resolve())
            replay=build_parser(True).parse_args([str(source)])
            resolve_audit_input(replay, workflow='backtest')
            self.assertEqual(replay.start, '2025-02-01')
            self.assertEqual(Path(replay.output_dir), (root/'campaign_backtest').resolve())
            args=build_parser(True).parse_args([str(source),'--start','2025-02-01','--end','latest','--timeframe','1m'])
            resolve_audit_input(args)
            self.assertEqual((args.start,args.end,args.timeframe), ('2025-02-01','latest','1m'))
            for target in (source,source/'audit',root):
                args=build_parser(True).parse_args([str(source),'--output-dir',str(target)])
                with self.assertRaisesRegex(ValueError,'separate'):
                    resolve_audit_input(args)

    def test_plain_json_requires_strategy_and_snapshot_preserves_its_end(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); params=root/'winner.json'; params.write_text('{}')
            with self.assertRaisesRegex(ValueError,'--strategy'):
                resolve_audit_input(build_parser(True).parse_args([str(params)]))
            args=build_parser(True).parse_args([str(params),'--strategy','pulse','--output-dir',str(root/'audit')])
            resolve_audit_input(args)
            self.assertEqual(args.end, 'latest')
            source=self.source(root); snap=source/'snapshots/old'; snap.mkdir(parents=True)
            (snap/'best_params.json').write_text('{}')
            (snap/'manifest.json').write_text(json.dumps({'development_end_exclusive':'2025-03-01'}))
            args=build_parser(True).parse_args([str(snap)])
            resolve_audit_input(args)
            self.assertEqual(args.end, '2025-03-01')

    def test_dry_run_execution_and_resume_leave_source_unchanged(self):
        import pandas as pd
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); source=self.source(root); output=root/'audit'
            times=pd.date_range('2025-01-01','2025-04-11',freq='15min',inclusive='left')
            pd.DataFrame({'Open time':times,'Close time':times+pd.Timedelta(minutes=15)-pd.Timedelta(milliseconds=1),
                          'Open':100.,'High':101.,'Low':99.,'Close':100.,'Volume':1.}).to_csv(root/'candles.csv',index=False)
            before={p.name:p.read_bytes() for p in source.iterdir()}
            command=['audit',str(source),'--tests','2','--min-months','1','--max-months','1',
                     '--output-dir',str(output),'-w','1']
            with contextlib.redirect_stdout(io.StringIO()), patch('optimize.run_auto_optimization') as search:
                optimize.main([*command,'--dry-run'])
                self.assertFalse(output.exists())
                optimize.main(command)
                self.assertTrue((output/'evaluation_report.xlsx').exists())
                windows={p.name:p.read_bytes() for p in (output/'windows').iterdir()}
                optimize.main([*command,'--resume'])
                self.assertEqual(windows,{p.name:p.read_bytes() for p in (output/'windows').iterdir()})
                search.assert_not_called()
            self.assertEqual(before,{p.name:p.read_bytes() for p in source.iterdir()})
            self.assertFalse((output/'best_params.json').exists())
            manifest=json.loads((output/'manifest.json').read_text())
            self.assertEqual(manifest['plan']['strategy'],'pulse_strategy:pulse_strategy')
            self.assertEqual(len(manifest['plan']['windows']),2)


if __name__ == '__main__':
    unittest.main()
