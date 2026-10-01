import csv
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import optimize
import strategy_output as output
from tools.benchmark_optimizer_storage import run


class OptimizerStorageTests(unittest.TestCase):
    def source(self, root, cycle):
        path = root / 'cycles' / f'cycle_{cycle:06d}' / 'discovery_results.csv'
        row = dict(candidate_id=f'candidate-{cycle}', objective_score='', error='',
                   parameters_json='{"x":1}', result_json=output.dumps({
                       'score': 1, 'unicode': 'روند', 'detail': list(range(1000))}))
        output.atomic_csv(path, row.keys(), [row])
        return path

    def test_archived_exports_grow_once_per_cycle_and_combined_is_lossless(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            published, totals = [], []
            original = output.atomic_csv

            def record(path, *args):
                original(path, *args)
                published.append(Path(path))

            for cycle in range(1, 13):
                self.source(root, cycle)
                optimize._compress_completed_cycle_results(root / 'cycles' / f'cycle_{cycle:06d}')
                with patch('strategy_output.atomic_csv', side_effect=record):
                    entries = output.export_evaluations(root, cycle=cycle)
                self.assertEqual(len(entries), cycle)
                totals.append(sum((root / row['csv']).stat().st_size for row in entries))
            # Exactly one new stage export and one small index per publication;
            # no complete-history rewrite of the previous eleven stage exports.
            self.assertEqual(len(published), 24)
            self.assertTrue(all(row['csv'].endswith('.csv.gz') for row in entries))
            self.assertLess(totals[-1], totals[5] * 2.1)
            before = {row['csv']: (root / row['csv']).stat().st_mtime_ns for row in entries}
            output.export_evaluations(root, combined=True)
            self.assertEqual(before, {name: (root / name).stat().st_mtime_ns for name in before})
            with (root / 'all_evaluations.csv').open(encoding='utf-8', newline='') as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 12)
            self.assertTrue(all(row['evaluation_status'] == 'REJECTED' for row in rows))
            self.assertEqual(json.loads(rows[0]['result.detail']), list(range(1000)))
            self.assertEqual(rows[0]['result.unicode'], 'روند')

    def test_migration_publishes_index_before_removing_legacy_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.source(root, 1)
            entry = output.export_evaluations(root)[0]
            compressed = root / entry['csv']
            plain = compressed.with_suffix('')
            plain.write_bytes(gzip.decompress(compressed.read_bytes()))
            compressed.unlink()
            entry['csv'] = plain.relative_to(root).as_posix()
            output.atomic_csv(root / 'evaluation_index.csv', entry.keys(), [entry])
            old_index = (root / 'evaluation_index.csv').read_bytes()
            original = output.atomic_csv

            def fail_index(path, *args):
                if Path(path).name == 'evaluation_index.csv':
                    raise OSError('simulated publication interruption')
                original(path, *args)

            with patch('strategy_output.atomic_csv', side_effect=fail_index), self.assertRaises(OSError):
                output.export_evaluations(root)
            self.assertEqual((root / 'evaluation_index.csv').read_bytes(), old_index)
            self.assertTrue(plain.exists())
            self.assertTrue(compressed.exists())
            self.assertEqual(plain.read_bytes(), gzip.decompress(compressed.read_bytes()))
            entries = output.export_evaluations(root, combined=True)
            self.assertEqual(entries[0]['csv'], compressed.relative_to(root).as_posix())
            self.assertFalse(plain.exists())

    def test_failed_gzip_write_preserves_valid_previous_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'report.csv.gz'
            output.atomic_csv(path, ['x'], [{'x': 1}])
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                output.atomic_csv(path, ['x'], [{'x': 2}, {'unexpected': 3}])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(gzip.decompress(before), b'x\r\n1\r\n')
            self.assertEqual(list(path.parent.glob('*.tmp')), [])

    def test_interrupted_checkpoint_resume_matches_uninterrupted_advanced_funnel(self):
        with tempfile.TemporaryDirectory() as temp:
            _, continuous = run(Path(temp) / 'continuous', cycles=4)
            _, resumed = run(Path(temp) / 'resumed', cycles=4, interrupt=True)
            self.assertTrue(continuous['hall'])
            self.assertTrue(continuous['learning'])
            self.assertEqual(continuous, resumed)


if __name__ == '__main__':
    unittest.main()
