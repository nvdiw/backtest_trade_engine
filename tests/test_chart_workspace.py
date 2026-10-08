"""Offline publication must preserve evidence and safely embed arbitrary labels."""
import json
import base64
import hashlib
import gzip
from pathlib import Path
import re
import tempfile
import unittest
from chart_renderer import write_html, chart_payload, compact_view
from chart_contract import ChartSpec, execution_details


class ChartWorkspaceTests(unittest.TestCase):
    def test_embedded_font_is_exact_pinned_woff2_with_its_license_and_no_remote_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'chart.html'
            write_html({'title': 'Font'}, path)
            document = path.read_text(encoding='utf-8')
        encoded = re.search(r'data:font/woff2;base64,([A-Za-z0-9+/=]+)', document).group(1)
        font = base64.b64decode(encoded, validate=True)
        self.assertEqual(font[:4], b'wOF2')
        self.assertEqual(len(font), 111152)
        self.assertEqual(hashlib.sha256(font).hexdigest(), '4e3fa217d38fdafc1fea4414ceb58ca5e662cf0ab5fa735a8c8c20e8b42cad92')
        self.assertIn('SIL OPEN FONT LICENSE Version 1.1', document)
        self.assertNotIn('__FONT_', document)
        self.assertNotIn('__DESIGN__', document)
        self.assertNotRegex(document, r'url\([\s\"\x27]*https?://')

    def test_primary_text_and_chart_labels_have_readable_contrast_in_both_themes(self):
        css = (Path(__file__).resolve().parents[1] / 'chart_ui/design.css').read_text(encoding='utf-8')
        blocks = [re.search(r':root\s*\{([^}]+)\}', css).group(1),
                  re.search(r':root\[data-theme="light"\]\s*\{([^}]+)\}', css).group(1)]
        def luminance(value):
            components = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in components]
            return sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))
        for block in blocks:
            colors = dict(re.findall(r'(--[\w-]+):\s*(#[\da-f]+)', block))
            for foreground in ('--text', '--muted', '--accent', '--green', '--red'):
                for background in ('--surface', '--surface2', '--plot'):
                    a, b = sorted((luminance(colors[foreground]), luminance(colors[background])))
                    self.assertGreaterEqual((b + .05) / (a + .05), 4.5, f'{foreground} on {background}')
            for foreground, background in (('--accent', '--accent-soft'), ('--green', '--positive-soft'),
                                           ('--red', '--negative-soft'), ('--text', '--pin-bg'), ('--text', '--cursor-bg')):
                a, b = sorted((luminance(colors[foreground]), luminance(colors[background])))
                self.assertGreaterEqual((b + .05) / (a + .05), 4.5, f'{foreground} on {background}')

    def test_workspace_control_ids_exist_once_and_match_script_bindings(self):
        ui = Path(__file__).resolve().parents[1] / 'chart_ui'
        template = (ui / 'view.html').read_text(encoding='utf-8')
        script = (ui / 'view.js').read_text(encoding='utf-8')
        ids = re.findall(r'\bid="([^"]+)"', template)
        references = set(re.findall(r"\$\('([^']+)'\)", script))
        self.assertEqual(len(ids), len(set(ids)), 'Duplicate control ids')
        self.assertFalse(references.difference(ids), 'A chart control binding has no template element')

    def test_legacy_evidence_refresh_adds_panels_without_mutating_original_arrays(self):
        value = {'title': 'Legacy', 'equity': [[0, 1000, 1001], [1, 1000, 999]],
                 'candles': {'volume': [20, 30]}, 'overlays': {'ema': [10, 11]},
                 'indicators': {'ema': [10, 11], 'rsi': [30, 40], 'atr': [1, 2]},
                 'summary': {'closed_trades': 1}, 'events': [{'bar': 1, 'price': 11}]}
        before = json.dumps(value)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'chart.html'
            write_html(value, path)
            text = path.read_text(encoding='utf-8')
        embedded = json.loads(re.search(r'<script id="chart-data"[^>]*>(.*?)</script>', text, re.S).group(1))
        self.assertEqual([p['title'] for p in embedded['panels']], ['Price', 'Capital / equity', 'RSI', 'ATR', 'Volume'])
        self.assertEqual(embedded['panels'][2]['limits'], [0, 100])
        self.assertEqual({k: v for k, v in embedded.items() if k != 'panels'}, value)
        self.assertEqual(json.dumps(value), before)

    def test_offline_bundle_preserves_hostile_labels_and_template_tokens_as_data(self):
        value = {'title': 'A < B & __DATA__', 'parameters': {'label': '</script><script>alert(1)</script>',
                 'token': '__WINDOW__ __TITLE__ __SCRIPT__'}, 'events': [{'bar': 1, 'price': 9}]}
        before = json.dumps(value)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'nested/chart.html'
            write_html(value, target)
            document = target.read_text(encoding='utf-8')
        embedded = re.search(r'<script id="chart-data"[^>]*>(.*?)</script>', document, re.S).group(1)
        self.assertEqual(json.loads(embedded), value)
        self.assertNotIn('</script><script>alert(1)</script>', document)
        self.assertEqual(json.dumps(value), before)
        self.assertNotRegex(document, r'<(?:script|link)[^>]+(?:src|href)=')
        self.assertIn('const M = globalThis.ChartViewModel', document)

    def test_window_is_bounded_and_assets_are_bundled_without_external_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'chart.html'
            for window, expected in ((100000, 4000), (0, 1)):
                write_html({'title': 'Custom'}, target, window)
                document = target.read_text(encoding='utf-8')
                self.assertIn(f'M.preferences(saved, D.panels, N, {expected})', document)
                self.assertNotIn('__STYLE__', document)
                self.assertNotIn('__MODEL__', document)
                self.assertNotIn('__SCRIPT__', document)

    def test_fill_details_do_not_duplicate_growing_ledger_or_mutate_receipts(self):
        source = {'profit': 12, 'total_fee': 2, 'balance': 1012,
                  'equity_curve': [1000] * 10000, 'profits_lst': [12] * 1000,
                  'sizing': {'risk': 5}, 'custom_checks': ['filled', 'next_open']}
        details = execution_details(source)
        self.assertEqual(details, {k: v for k, v in source.items() if k not in ('equity_curve', 'profits_lst')})
        details['sizing']['risk'] = 10
        details['custom_checks'].append('test')
        self.assertEqual(source['sizing']['risk'], 5)
        self.assertEqual(len(source['custom_checks']), 2)
        n = 2
        market = {key + '_prices': [100, 101] for key in ('open', 'high', 'low', 'close')}
        market.update(open_times=['2025-01-01'] * n, close_times=['2025-01-01'] * n)
        payload = chart_payload(market, ChartSpec(), {'chart_data': [[0, 1000, 1000], [1, 1012, 1012]]},
                                [{'bar': 1, 'side': 'long', 'kind': 'close', 'result': source}],
                                {'trade_profits': [12]}, {})
        self.assertNotIn('equity_curve', payload['events'][0]['result'])
        self.assertNotIn('profits_lst', payload['events'][0]['result'])
        self.assertEqual(payload['summary']['trade_profits'], [12])
        self.assertEqual(payload['panels'][1]['series']['equity'], [1000, 1012])
        self.assertEqual(len(source['equity_curve']), 10000)

    def test_large_offline_view_is_compressed_losslessly_and_shares_duplicate_series(self):
        values = [i * .0123456789 for i in range(40000)]
        payload = {'title': 'Large < chart', 'times': [str(i) for i in range(len(values))],
                   'candles': {'close': values}, 'overlays': {'ema': list(values)},
                   'panels': [{'title': 'Price', 'series': {'ema': list(values)}, 'limits': None}],
                   'events': [], 'parameters': {}, 'summary': {}}
        before = json.dumps(payload)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'chart.html'
            write_html(payload, path)
            document = path.read_text(encoding='utf-8')
        self.assertIn('data-encoding="gzip-base64"', document)
        encoded = re.search(r'<script id="chart-data"[^>]*>(.*?)</script>', document, re.S).group(1)
        packed = json.loads(gzip.decompress(base64.b64decode(encoded)))
        self.assertEqual(packed['format'], 'chart-workspace-v1')
        self.assertGreaterEqual(len(packed['links']), 2)
        data = packed['data']
        for path, source in packed['links']:
            parent, value = data, data
            for key in path[:-1]:
                parent = parent[key]
            for key in source:
                value = value[key]
            parent[path[-1]] = value
        self.assertEqual(data, payload)
        self.assertEqual(json.dumps(payload), before)
        self.assertLess(len(document), len(before))
        self.assertNotRegex(document, r'<(?:script|link)[^>]+(?:src|href)=')

    def test_saved_legacy_receipts_are_cleaned_only_in_the_view(self):
        payload = {'title': 'Legacy receipt', 'events': [{'bar': 1, 'result': {
            'profit': -2, 'total_fee': .5, 'equity_curve': [1000, 998], 'profits_lst': [-2]}}]}
        before = json.dumps(payload)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'chart.html'
            write_html(payload, path)
            document = path.read_text(encoding='utf-8')
        embedded = json.loads(re.search(r'<script id="chart-data"[^>]*>(.*?)</script>', document, re.S).group(1))
        self.assertEqual(embedded['events'][0]['result'], {'profit': -2, 'total_fee': .5})
        self.assertEqual(json.dumps(payload), before)

    def test_array_sharing_keeps_booleans_distinct_from_numeric_signals(self):
        payload = {'boolean': [True] * 128, 'integer': [1] * 128, 'float': [1.] * 128,
                   'duplicate': [True] * 128}
        packed = compact_view(payload)
        self.assertEqual(packed['links'], [[['duplicate'], ['boolean']]])
        self.assertIs(packed['data']['integer'], payload['integer'])
        self.assertIs(packed['data']['float'], payload['float'])

    def test_equity_rows_share_financial_columns_without_mutating_source(self):
        capital, equity = [1000 + i * .123456789 for i in range(256)], [1000 + i * .987654321 for i in range(256)]
        payload = {'equity': [[i, capital[i], equity[i]] for i in range(256)],
                   'panels': [{}, {'series': {'capital': capital, 'equity': equity}}]}
        before = json.dumps(payload)
        packed = compact_view(payload)
        self.assertIsNone(packed['data']['equity'])
        self.assertEqual(packed['equity_table']['count'], 256)
        self.assertEqual(packed['equity_table']['capital'], ['panels', 1, 'series', 'capital'])
        self.assertEqual(json.dumps(payload), before)

    def test_array_sharing_preserves_signed_zero(self):
        packed = compact_view({'positive': [0.] * 128, 'negative': [-0.] * 128})
        self.assertEqual(packed['links'], [])


if __name__ == '__main__':
    unittest.main()
