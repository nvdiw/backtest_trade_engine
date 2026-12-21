'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const M = require('../chart_ui/model.js');
const panels = [{title: 'Price', series: {'EMA': [1, 2]}}, {title: 'Arbitrary widget', series: {x: [0, 1]}}];

test('free windows allow bounded edge space, zoom anchors remain linked and data slices exclude empty space', () => {
  const last = M.timeWindow(1000, 500, 1250, true), first = M.timeWindow(1000, 500, 250, true);
  assert.deepEqual(last, {start: 750, end: 1250, size: 500});
  assert.deepEqual(M.dataWindow(1000, last), {start: 750, end: 1000, size: 250});
  assert.deepEqual(M.dataWindow(1000, first), {start: 0, end: 250, size: 250});
  assert.equal(M.timeWindow(1000, 500, Infinity, true).end, 1000);
  assert.equal(M.timeWindow(1000, 500, 90000, true).end, 1499);
  assert.equal(M.timeWindow(1000, 500, -90000, true).end, 1);
  assert.deepEqual(M.timeWindow(0, 500, 0, true), {size: 0, start: 0, end: 0});
  const zoomed = M.zoomWindow(1000, last, .5, .25, true);
  assert.ok(Math.abs(last.start + .25 * last.size - (zoomed.start + .25 * zoomed.size)) <= .5, 'Integer candle snapping stays within half a bar');
});

test('trade indexing respects IDs for overlapping positions, scale entries, reused IDs and same-candle executions', () => {
  const events = [
    {kind: 'open', bar: 1, side: 'long', trade_id: 'A', price: 100},
    {kind: 'open', bar: 1, side: 'long', trade_id: 'B', price: 101},
    {kind: 'open', bar: 2, side: 'long', trade_id: 'A', price: 102},
    {kind: 'penalty', bar: 3, side: 'long', trade_id: 'A'},
    {kind: 'close', bar: 3, side: 'long', trade_id: 'B', price: 105},
    {kind: 'close', bar: 4, side: 'long', trade_id: 'A', position: {entry_index: 2, entry_price: 101}, price: 110, result: {total_fee: 0, profit: 5}},
    {kind: 'open', bar: 4, side: 'long', trade_id: 'A', price: 111},
    {kind: 'close', bar: 4, side: 'long', trade_id: 'A', price: 110, result: {total_fee: 1, profit: -2}},
  ], before = JSON.stringify(events), catalog = M.tradeIndex(events);
  assert.equal(catalog.trades.length, 3); assert.equal(catalog.byEvent.get(events[0]), catalog.byEvent.get(events[5]));
  assert.equal(catalog.byEvent.get(events[0]).entries.length, 2); assert.equal(catalog.byEvent.get(events[3]), catalog.byEvent.get(events[0]));
  assert.notEqual(catalog.byEvent.get(events[5]), catalog.byEvent.get(events[6]));
  const details = M.describeTrade(catalog.byEvent.get(events[5]), Array(10).fill('2025-01-01T00:00:00Z'));
  assert.equal(details.entryPrice, 101); assert.equal(details.entryBar, 1); assert.equal(details.fees, 0); assert.equal(details.pnl, 5);
  assert.equal(JSON.stringify(events), before);
  const unknownAverage = M.describeTrade(M.tradeIndex(events.slice(0, 3)).trades[0], Array(5).fill('2025-01-01'));
  assert.equal(unknownAverage.entryPrice, null, 'Multiple fill prices must not be presented as a recorded average');
});

test('legacy fills pair only when unambiguous, including exits followed by entries on the same candle', () => {
  const events = [{kind: 'open', bar: 1, side: 'short', price: 100}, {kind: 'close', bar: 2, side: 'short', price: 99},
    {kind: 'open', bar: 2, side: 'long', price: 99}, {kind: 'close', bar: 3, side: 'long', price: 101}];
  const catalog = M.tradeIndex(events); assert.equal(catalog.trades.length, 2);
  assert.equal(catalog.byEvent.get(events[0]), catalog.byEvent.get(events[1]));
  assert.equal(catalog.byEvent.get(events[2]), catalog.byEvent.get(events[3]));
  assert.equal(catalog.trades[0].pairing, 'sequence');
  const ambiguous = M.tradeIndex([{kind: 'open', bar: 1, side: 'long'}, {kind: 'open', bar: 2, side: 'long'}, {kind: 'close', bar: 3, side: 'long'}]);
  assert.equal(ambiguous.trades.length, 3); assert.equal(ambiguous.trades[2].entry, null);
  assert.equal(M.describeTrade(ambiguous.trades[0], Array(5).fill('2025-01-01')).status, 'Unresolved position');
  assert.equal(M.describeTrade(ambiguous.trades[2], Array(5).fill('2025-01-01')).entryPrice, null);
});

test('trade summaries preserve receipts, missing risk, open positions, snapshots and actual intrabar times', () => {
  const events = [{kind: 'open', bar: 2, side: 'long', trade_id: 'A', price: 100, result: {stop: 95}, execution_time: '2025-01-01T00:30:00Z'},
    {kind: 'close', bar: 2, side: 'long', trade_id: 'A', price: 94, result: {total_fee: .1, profit: -6.1}, execution_time: '2025-01-01T00:31:00Z'}];
  const times = Array.from({length: 5}, (_, i) => new Date(Date.UTC(2025,0,1) + i * 900000).toISOString());
  const d = M.describeTrade(M.tradeIndex(events).trades[0], times);
  assert.equal(d.minutes, 1); assert.equal(d.bars, 1); assert.equal(d.initialStop, 95); assert.equal(d.target, null); assert.equal(d.pnl, -6.1);
  assert.equal(d.grossPnl, -6);
  assert.equal(d.netMarginReturn, null);
  const open = M.describeTrade(M.tradeIndex([events[0]]).trades[0], times);
  assert.equal(open.status, 'Open'); assert.equal(open.pnl, null); assert.equal(open.fees, null); assert.equal(open.endBar, 4);
  assert.equal(open.grossPnl, null);
  const snapshot = M.describeTrade(M.tradeIndex([{kind:'close', side:'short', bar:4, position:{entry_index:1,entry_price:101}, price:100}]).trades[0], times);
  assert.equal(snapshot.entryPrice, 101); assert.equal(snapshot.entryBar, 1); assert.equal(snapshot.pairing, 'unmatched');
});

test('trade focus windows include context and bound long / open positions without losing their entry', () => {
  const small = M.tradeWindow(1000, {entryBar: 100, exitBar: 120, endBar:120});
  assert.ok(small.start < 100); assert.ok(small.end > 120);
  const long = M.tradeWindow(100000, {entryBar:1000,exitBar:null,endBar:99999});
  assert.equal(long.size, 4000); assert.ok(long.start <= 1000 && long.end > 1000);
  const boundary = M.tradeWindow(10, {entryBar:0,exitBar:9,endBar:9});
  assert.ok(boundary.start <= 0 && boundary.end > 9);
});

test('manual axes preserve their exact centre and respond to later zoom without adding padding repeatedly', () => {
  const axis = {lo: 10, hi: 30, scale: 2};
  assert.deepEqual(M.manualAxis(axis, 2), {lo: 10, hi: 30});
  assert.deepEqual(M.manualAxis(axis, 4), {lo: 15, hi: 25});
  assert.equal(M.validAxis({lo: 10, hi: 10}), null); assert.equal(M.validAxis({lo: NaN, hi: 1}), null);
});

test('Auto defaults on, restores explicit per-pane modes and migrates old manual views without resetting them', () => {
  const defaults = M.preferences(null, panels, 1000, 500); assert.ok(defaults.panels.every(p => p.auto)); assert.equal(defaults.compare.auto, true);
  const legacy = M.preferences({panels:[{scale:2}, {axis:{lo:5,hi:20,scale:1}}]}, panels, 1000, 500);
  assert.ok(legacy.panels.every(p => !p.auto)); assert.equal(legacy.panels[0].scale, 2);
  const explicit = M.preferences({panels:[{auto:true,scale:2,axis:{lo:5,hi:20,scale:1}}, {auto:false}]}, panels, 1000, 500);
  assert.equal(explicit.panels[0].axis, null); assert.equal(explicit.panels[0].scale, 1); assert.equal(explicit.panels[1].auto, false);
  assert.deepEqual(M.preferences(JSON.parse(JSON.stringify(explicit)), panels, 1000, 500), explicit);
});

test('pane identities and volume defaults survive storage and stale order is repaired', () => {
  const list = [...panels, {title: 'Volume', series: {volume: []}}];
  const saved = {order: [2, 0, 2, -1, '0', 'compare', 90], priceVolume: false, freePan: false, panels: [{axis: {lo: 2, hi: 8, scale: 1.5}}]};
  const p = M.preferences(saved, list, 1000, 500);
  assert.deepEqual(p.order, [2, 0, 'compare', 1]); assert.equal(p.panels[2].visible, false);
  assert.equal(p.priceVolume, false); assert.equal(p.freePan, false);
  assert.deepEqual(M.preferences(JSON.parse(JSON.stringify(p)), list, 1000, 500), p);
  assert.equal(M.preferences({panels: [{}, {}, {visible: true}]}, list, 1000, 500).panels[2].visible, true);
});

test('time windows stay within all candles, including short/empty histories', () => {
  assert.deepEqual(M.timeWindow(8, 500, 1), {size: 8, end: 8, start: 0});
  assert.deepEqual(M.timeWindow(0, 500, 0), {size: 0, end: 0, start: 0});
  assert.deepEqual(M.timeWindow(100000, 100000, 100000), {size: 4000, end: 100000, start: 96000});
  assert.deepEqual(M.timeWindow(100, 40, -1), {size: 40, end: 40, start: 0});
});
test('zoom keeps the cursor anchor and preserves a common window', () => {
  const w = M.timeWindow(1000, 200, 700), zoomed = M.zoomWindow(1000, w, .5, .25);
  assert.equal(w.start + .25 * w.size, zoomed.start + .25 * zoomed.size);
  assert.equal(zoomed.size, 100);
  assert.equal(M.zoomWindow(1000, w, 100, 1).end, 1000);
});
test('normalization uses only the displayed interval and leaves inputs unchanged', () => {
  const data = [null, 10, 20, 30, 100000], before = [...data];
  const range = M.extent([data], 1, 4);
  assert.deepEqual(range, {lo: 10, hi: 30, empty: false});
  assert.equal(M.normalize(10, range), 0); assert.equal(M.normalize(20, range), 50); assert.equal(M.normalize(30, range), 100);
  assert.equal(M.normalize(null, range), null); assert.equal(M.normalize(0, {lo: 0, hi: 0}), 50);
  assert.deepEqual(data, before);
});
test('axes handle nulls, flat/negative data and independent zoom', () => {
  assert.deepEqual(M.extent([[null, NaN, Infinity]], 0, 3), {lo: 0, hi: 1, empty: true});
  const range = M.extent([[-10, -5, 0]], 0, 3), a = M.axisRange(range), b = M.axisRange(range, 2);
  assert.equal(a.hi - a.lo, 2 * (b.hi - b.lo)); assert.ok(M.axisRange({lo: 0, hi: 0}).hi > 0);
});
test('visibility, hidden lines and custom dimensions survive storage', () => {
  const saved = {layout: 'grid', width: 1600, size: 80, compare: {height: 550, span: 6},
    panels: [{visible: false, height: 600, span: 8, hidden: ['EMA', '__close__']}, {scale: 2, hidden: ['x']}]};
  const p = M.preferences(saved, panels, 1000, 500);
  assert.equal(p.panels[0].visible, false); assert.equal(p.panels[0].height, 600); assert.equal(p.panels[0].span, 8);
  assert.deepEqual(p.panels[0].hidden, ['EMA', '__close__']); assert.deepEqual(p.panels[1].hidden, ['x']); assert.equal(p.compare.span, 6);
  assert.deepEqual(M.preferences(JSON.parse(JSON.stringify(p)), panels, 1000, 500), p);
});
test('malformed and stale preferences are bounded and unknown lines discarded', () => {
  const p = M.preferences({layout: 'bad', width: Infinity, size: 90000, panels: [{height: -1, span: 100, hidden: ['unrelated'], scale: Infinity}, null]}, panels, 8000, 500);
  assert.equal(p.layout, 'stack'); assert.equal(p.width, 0); assert.equal(p.size, 4000); assert.equal(p.panels[0].height, 180);
  assert.equal(p.panels[0].span, 12); assert.deepEqual(p.panels[0].hidden, []); assert.equal(p.panels[0].scale, 1);
});
test('event filters retain every fill at a candle and exclude the end boundary', () => {
  const events = [{bar: 4, kind: 'open', side: 'long', reason: 'Signal'}, {bar: 4, kind: 'close', side: 'short', reason: 'Stop'}, {bar: 5, kind: 'close'}];
  const w = {start: 4, end: 5};
  assert.equal(events.filter(e => M.eventMatches(e, '', 'all', w, true)).length, 2);
  assert.equal(events.filter(e => M.eventMatches(e, 'stop', 'close', w, true)).length, 1);
  assert.equal(events.filter(e => M.eventMatches(e, '', 'close', w, false)).length, 2);
  assert.equal(M.eventMatches({kind: 'close', reason: 'fixed_target_exit', tooltip: 'Initial stop: 10'}, 'stop', 'all', w, false), false);
});
test('CSV keeps raw numeric negatives and protects quoted/formula text', () => {
  assert.equal(M.csvCell(-2.5), '"-2.5"'); assert.equal(M.csvCell('=SUM(A1)'), '"\'=SUM(A1)"');
  assert.equal(M.csvCell('a,"b"'), '"a,""b"""'); assert.equal(M.csvCell(null), '""');
});
test('quick views recognize financial series and preserve hidden lines and time-window size', () => {
  const panels = [{title: 'Price', series: {ema: []}}, {title: 'Balance', series: {capital: []}}, {title: 'Momentum', series: {rsi: []}}];
  const saved = {size: 120, width: 1600, panels: [{hidden: ['ema'], height: 700}, {}, {}]};
  const before = JSON.stringify(saved), view = M.quickView(saved, 'performance', panels, 1000, 500, 390);
  assert.deepEqual(view.panels.map(p => p.visible), [true, true, false]);
  assert.deepEqual(view.panels[0].hidden, ['ema']); assert.equal(view.size, 120);
  assert.equal(view.width, 0); assert.equal(view.inspector, false);
  assert.equal(JSON.stringify(saved), before);
  const compare = M.quickView(saved, 'compare', panels, 1000, 500, 1400);
  assert.equal(compare.layout, 'compare'); assert.equal(compare.compareScale, 'normalized');
});

test('date jump finds the nearest candle in UTC, clamps boundaries, and handles invalid/empty input', () => {
  const times = ['2025-01-01 00:00:00.000000', '2025-01-01 00:15:00.000000', '2025-01-01 00:30:00.000000'];
  assert.equal(M.nearestBar(times, '2025-01-01T00:16'), 1);
  assert.equal(M.nearestBar(times, '2025-01-01T00:08'), 1);
  assert.equal(M.nearestBar(times, '2025-01-01T03:45:00+03:30'), 1);
  assert.equal(M.nearestBar(times, '2024-12-31T00:00'), 0);
  assert.equal(M.nearestBar(times, '2025-02-01T00:00'), 2);
  assert.equal(M.nearestBar(times, 'invalid'), -1);
  assert.equal(M.nearestBar([], '2025-01-01T00:00'), -1);
});

test('theme preferences survive storage and quick views; stale values default to dark', () => {
  const light = M.preferences({theme: 'light'}, panels, 1000, 500);
  assert.equal(M.preferences(JSON.parse(JSON.stringify(light)), panels, 1000, 500).theme, 'light');
  assert.equal(M.quickView(light, 'price', panels, 1000, 500, 1400).theme, 'light');
  assert.equal(M.preferences({theme: 'invalid'}, panels, 1000, 500).theme, 'dark');
});

test('pointer locations separate plot, time axis and value axis and map the cursor to a value', () => {
  const g = {left: 10, right: 510, top: 10, bottom: 210, start: 100, end: 600, range: {lo: -20, hi: 80}};
  assert.deepEqual(M.pointerLocation(g, 260, 110), {zone: 'plot', bar: 350, value: 30, x: 260, y: 110});
  assert.equal(M.pointerLocation(g, 260, 230).zone, 'time');
  assert.equal(M.pointerLocation(g, 540, 110).zone, 'value');
  assert.equal(M.pointerLocation(g, 540, 110).bar, 599);
  assert.equal(M.pointerLocation(g, -20, -20).value, 80);
});

test('dragging the time axis keeps its anchor, changes the common window and respects bounds', () => {
  const original = M.timeWindow(10000, 500, 5000), anchor = .4;
  const next = M.dragTimeWindow(10000, original, -100, 600, anchor);
  assert.ok(next.size < original.size);
  assert.ok(Math.abs(next.start + anchor * next.size - (original.start + anchor * original.size)) <= 1);
  assert.equal(M.dragTimeWindow(10000, original, 100000, 600, anchor).size, 4000);
  assert.ok(M.dragTimeWindow(10000, original, -100000, 600, anchor).size >= 1);
  assert.deepEqual(original, {size: 500, start: 4500, end: 5000});
});

test('manual panel widths persist and quick views restore automatic responsive sizing', () => {
  const saved = M.preferences({panels: [{span: 8, manualWidth: true}], compare: {span: 6, manualWidth: true}}, panels, 1000, 500);
  assert.equal(saved.panels[0].manualWidth, true);
  assert.equal(M.preferences(JSON.parse(JSON.stringify(saved)), panels, 1000, 500).panels[0].span, 8);
  assert.equal(M.quickView(saved, 'overview', panels, 1000, 500, 390).panels[0].manualWidth, false);
  const restored = M.preferences(JSON.parse(JSON.stringify(saved)), panels, 1000, 500);
  assert.equal(restored.compare.manualWidth, true);
  assert.equal(restored.compare.span, 6);
  assert.equal(M.quickView(saved, 'compare', panels, 1000, 500, 390).compare.manualWidth, false);
});

test('price measurements preserve signed change and use actual UTC duration across gaps', () => {
  const times = ['2025-01-01 00:00:00.000000', '2025-01-02 00:00:00.000000'];
  assert.deepEqual(M.measurePrice(times, {bar: 0, value: 100}, {bar: 1, value: 90}), {delta: -10, percent: -10, bars: 1, minutes: 1440});
  assert.equal(M.measurePrice(times, {bar: 0, value: 0}, {bar: 1, value: 5}).percent, null);
});

test('visible range statistics use candle bounds and realized exit PnL only', () => {
  const data = {candles: {close: [5, 10, 12, 15, 20], high: [6, 11, 13, 16, 21], low: [4, 9, 11, 14, 19], volume: [1, 2, 3, 4, 5]},
    events: [{bar: 0, kind: 'close', result: {profit: 100}}, {bar: 1, kind: 'open', result: {profit: 500}},
      {bar: 2, kind: 'close', result: {profit: 10}}, {bar: 3, kind: 'close', result: {profit: -2}}, {bar: 4, kind: 'close', result: {profit: 100}}]};
  assert.deepEqual(M.rangeStats(data, {start: 1, end: 4}), {high: 16, low: 9, volume: 9, executions: 3, exits: 2, pnl: 8, change: 50});
  assert.equal(M.rangeStats({candles: {}, events: []}, {start: 0, end: 0}).change, null);
});

test('journal execution details show actual UTC, fees and zero PnL alongside strategy notes', () => {
  const event = {kind: 'close', side: 'long', bar: 1, price: 100,
    execution_time: '2025-01-02 00:14:59.999', tooltip: 'Custom exit signal',
    result: {profit: 0, fee_paid: .2, leverage: 3, amount: 50}};
  const text = M.eventText(event);
  assert.match(text, /Execution UTC: 2025-01-02 00:14:59.999/);
  assert.match(text, /Net profit \(account currency\): 0/);
  assert.match(text, /Fees \(account currency\): 0.2/);
  assert.match(text, /Custom exit signal/);
  assert.doesNotMatch(text, /Trade return/);
  const percentages = M.eventText({...event, result: {profit_percent: 1, pnl_percent: 4}});
  assert.match(percentages, /recorded balance before close \(%\): 1/);
  assert.match(percentages, /trade margin \(%\): 4/);
  const entry = {kind: 'open', side: 'long', bar: 0, price: 100, trade_id: 'a'};
  const exit = {...event, trade_id: 'a'};
  const catalog = M.tradeIndex([entry, exit]);
  assert.equal(M.describeTrade(catalog.trades[0], ['2025-01-01', '2025-01-02']).fees, .2);
});
