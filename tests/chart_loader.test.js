const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {gzipSync} = require('node:zlib');
const {decodeChartData} = require('../chart_ui/codec.js');

test('offline gzip decoding preserves precision, aliases, labels and all events', async () => {
  const data = {times: ['2023-01-01'], candles: {close: [123.123456789]},
    overlays: {ema: null}, panels: [{series: {ema: null}}],
    events: [{bar: 0, result: {profit: -1, total_fee: .1}, tooltip: '</script> __TITLE__'}]};
  const packed = {format: 'chart-workspace-v1', data,
    links: [[['overlays', 'ema'], ['candles', 'close']], [['panels', 0, 'series', 'ema'], ['candles', 'close']]]};
  const decoded = await decodeChartData(gzipSync(JSON.stringify(packed)).toString('base64'), 'gzip-base64');
  assert.equal(decoded.candles.close[0], 123.123456789);
  assert.equal(decoded.overlays.ema, decoded.candles.close);
  assert.equal(decoded.panels[0].series.ema, decoded.candles.close);
  assert.deepEqual(decoded.events, data.events);
  assert.deepEqual(await decodeChartData(JSON.stringify(data)), data);
  await assert.rejects(decodeChartData('not a gzip', 'gzip-base64'));
});

async function boot(options = {}) {
  const status = {hidden: false, dataset: {}, setAttribute(name, value) { this[name] = value; }};
  const source = {textContent: 'encoded', dataset: {encoding: 'gzip-base64'}};
  const frames = [], listeners = {}, calls = [];
  const data = options.data || {times: ['2023-01-01'], panels: [], candles: {}, events: []};
  const context = {document: {getElementById: id => id === 'chart-loading' ? status : source},
    window: {addEventListener: (name, fn) => listeners[name] = fn},
    requestAnimationFrame: fn => frames.push(fn), decodeChartData: async () => {
      if (options.error) throw new Error(options.error); return data;
    }, startChartWorkspace: value => calls.push(value)};
  vm.runInNewContext(fs.readFileSync(require.resolve('../chart_ui/loader.js'), 'utf8'), context);
  assert.equal(calls.length, 0);
  while (frames.length) await frames.shift()();
  return {status, source, calls, listeners};
}

test('loader starts after decoding and releases encoded data', async () => {
  const result = await boot(); assert.equal(result.calls.length, 1);
  assert.equal(result.source.textContent, ''); assert.equal(result.status.hidden, true);
});

test('equity columns restore full legacy rows lazily with exact values', async () => {
  const data = {equity: null, panels: [{}, {series: {capital: [1000, 1001.23456789], equity: [999, 1002.34567891]}}]};
  const packed = {format: 'chart-workspace-v1', data, links: [],
    equity_table: {count: 2, capital: ['panels', 1, 'series', 'capital'], equity: ['panels', 1, 'series', 'equity']}};
  const decoded = await decodeChartData(gzipSync(JSON.stringify(packed)).toString('base64'), 'gzip-base64');
  assert.equal(typeof Object.getOwnPropertyDescriptor(decoded, 'equity').get, 'function');
  assert.deepEqual(decoded.equity, [[0, 1000, 999], [1, 1001.23456789, 1002.34567891]]);
  assert.equal(Object.getOwnPropertyDescriptor(decoded, 'equity').get, undefined);
});

test('invalid and missing data produce visible errors instead of a silent shell', async () => {
  for (const options of [{error: 'Corrupt data'}, {data: {times: []}}]) {
    const result = await boot(options); assert.equal(result.calls.length, 0);
    assert.equal(result.status.hidden, false); assert.equal(result.status.role, 'alert');
    assert.match(result.status.textContent, /Chart error:.*(Corrupt data|Missing candle)/);
  }
  const result = await boot(); result.listeners.error({error: new Error('Draw failed')});
  assert.equal(result.status.hidden, false); assert.match(result.status.textContent, /Draw failed/);
});
