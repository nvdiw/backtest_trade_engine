/* Exercise the actual workspace handlers; canvas drawing is covered separately. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const model = require('../chart_ui/model.js');
const design = fs.readFileSync(path.join(__dirname, '../chart_ui/design.css'), 'utf8');
const colors = block => Object.fromEntries([...block.matchAll(/(--[\w-]+):\s*(#[\da-f]+)/gi)].map(m => [m[1], m[2]]));
const themeColors = {
  dark: colors(design.match(/:root\s*\{([^}]+)\}/)[1]),
  light: colors(design.match(/:root\[data-theme="light"\]\s*\{([^}]+)\}/)[1]),
};

function workspace(native = 'unsupported', options = {}) {
  const elements = new Map(), listeners = new Map(), pageListeners = new Map();
  const created = [];
  let focused = null;
  class Element {
    constructor(tag = 'div') {
      this.tagName = tag.toUpperCase(); this.children = []; this.attributes = {};
      this.dataset = {}; this.hidden = false; this.open = false; this.className = '';
      this.clientWidth = 600; this.clientHeight = 200;
      this.css = new Map(); this.style = {setProperty: (name, value) => this.css.set(name, value)};
      this.classList = {
        contains: name => this.className.split(' ').includes(name),
        add: name => { if (!this.classList.contains(name)) this.className += ' ' + name; },
        remove: name => { this.className = this.className.split(' ').filter(v => v !== name).join(' '); },
        toggle: (name, enabled) => enabled ? this.classList.add(name) : this.classList.remove(name),
      };
    }
    append(...children) { this.children.push(...children); }
    appendChild(child) { this.append(child); return child; }
    insertBefore(child, before) { this.children.splice(Math.max(0, this.children.indexOf(before)), 0, child); }
    get firstChild() { return this.children[0]; }
    replaceChildren(...children) { this.children = children; this.replaceCount = (this.replaceCount || 0) + 1; }
    setAttribute(name, value) { this.attributes[name] = value; }
    removeAttribute(name) { delete this.attributes[name]; }
    getContext() {
      if (!this.context) {
        const context = {fills: [], rectangles: [], texts: [], images: [], fillRect(...args) { this.fills.push(this.fillStyle); this.rectangles.push({args, alpha: this.globalAlpha, color: this.fillStyle}); }, fillText(text) { this.texts.push(text); }, drawImage(image) { this.images.push(image); }};
        context.arcs = [];
        if (options.measureAxis) context.measureText = text => ({width: String(text).length * 7});
        context.arc = function (x, y, radius) { this.arcs.push({x, y, radius, color: this.fillStyle}); };
        this.context = new Proxy(context, {get: (target, name) => target[name] ?? (() => {})});
      }
      return this.context;
    }
    addEventListener(name, listener) { this.listeners ??= {}; this.listeners[name] = listener; }
    getBoundingClientRect() { return {left: 0, top: 0, right: this.clientWidth, bottom: this.clientHeight, width: this.clientWidth, height: this.clientHeight}; }
    setPointerCapture(id) { this.capturedPointer = id; }
    showModal() { this.open = true; }
    close() { this.open = false; }
    toBlob(callback) { callback(new Blob(['test canvas'], {type: 'image/png'})); }
    focus() { focused = this; }
    click() { return this.onclick?.({target: this}); }
  }
  const get = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
  const count = options.count || 0, times = Array.from({length: count}, (_, i) => new Date(Date.UTC(2025, 0, 1) + i * 900000).toISOString());
  const values = Array.from({length: count}, (_, i) => 100 + i);
  const evidence = options.evidence || {title: 'Controls', symbol: 'TEST', timeframe: '15m', times, close_times: times,
    events: options.events || [], summary: {}, parameters: {}, execution_notes: '', candles: {open: values, high: values, low: values, close: values, volume: values},
    signals: {long: values, short: values}, overlays: {}, indicators: {}, equity: values.map((value, i) => [i, value, value]),
    panels: [{title: 'Price', series: {ema: values}}, {title: 'Equity', series: {equity: values}}]};
  if (options.indicators) evidence.panels.push({title: 'RSI', series: {rsi: values}});
  if (options.risk) Object.assign(evidence.panels[0].series, {active_stop: values, profit_target: values});
  Object.assign(evidence, options.signalData);
  get('chart-data').textContent = options.encoded || JSON.stringify(evidence);
  get('chart-data').dataset.encoding = options.encoding || 'json';
  const document = {body: new Element('body'), documentElement: new Element('html'), fullscreenEnabled: native !== 'unsupported',
    getElementById: get, createElement: tag => { const element = new Element(tag); created.push(element); return element; }, createDocumentFragment: () => new Element(),
    addEventListener: (name, fn) => pageListeners.set(name, fn), querySelectorAll: () => []};
  let calls = 0, stored = null;
  if (options.fontReady) document.fonts = {ready: options.fontReady};
  document.documentElement.requestFullscreen = async () => {
    calls++;
    if (native === 'rejected') throw new Error('Browser denies fullscreen');
    document.fullscreenElement = document.documentElement; pageListeners.get('fullscreenchange')();
  };
  document.exitFullscreen = async () => { document.fullscreenElement = null; pageListeners.get('fullscreenchange')(); };
  const frames = [];
  const timers = new Map(); let timerId = 0;
  let extentCalls = 0, rangeStatsCalls = 0, intersectionCallback = null, loadedEvidence = null;
  const context = {document, ChartViewModel: {...model, extent(...args) { extentCalls++; return model.extent(...args); }, rangeStats(...args) { rangeStatsCalls++; return model.rangeStats(...args); }}, Intl, innerWidth: 1400, innerHeight: 1000, devicePixelRatio: 1, scrollY: 340, scrollTo: (...v) => context.scroll = v,
    JSON, Blob, Response, DecompressionStream, atob, Uint8Array, URL: {createObjectURL: () => 'blob:test-export', revokeObjectURL() {}},
    getComputedStyle: element => ({getPropertyValue: name => themeColors[element.dataset.theme || 'dark'][name] || ''}),
    localStorage: {getItem: () => options.saved ? JSON.stringify(options.saved) : null, setItem(key, value) { stored = JSON.parse(value); }}, setTimeout: fn => { timers.set(++timerId, fn); return timerId; }, clearTimeout: id => timers.delete(id),
    requestAnimationFrame: fn => { frames.push(fn); return frames.length; }, ResizeObserver: class {observe() {} disconnect() {}},
    window: {location: {hash: options.hash || ''}, addEventListener: (name, fn) => listeners.set(name, fn)}};
  if (options.lazy) context.IntersectionObserver = class { constructor(callback) { intersectionCallback = callback; } observe() {} disconnect() {} };
  if (options.scripts) {
    options.scripts.forEach(script => vm.runInNewContext(script, context));
    const start = context.startChartWorkspace;
    context.startChartWorkspace = data => { loadedEvidence = data; start(data); };
  }
  else {
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../chart_ui/view.js'), 'utf8').replaceAll('__WINDOW__', '500'), context);
    context.startChartWorkspace(evidence);
  }
  function buttons(element) { return [element, ...element.children.flatMap(buttons)].filter(e => e.tagName === 'BUTTON'); }
  const find = (card, label) => buttons(card).find(b => b.attributes['aria-label'] === label);
  const escape = () => listeners.get('keydown')({key: 'Escape', target: focused || new Element('body'), preventDefault() {}});
  const flush = () => { while (frames.length) frames.shift()(); };
  const flushAsync = async () => { while (frames.length) await frames.shift()(); };
  const intersect = (card, isIntersecting) => intersectionCallback([{target: card, isIntersecting}]);
  const runTimers = () => { const pending = [...timers.values()]; timers.clear(); pending.forEach(fn => fn()); };
  return {get, document, context, find, escape, evidence, loadedEvidence: () => loadedEvidence, stored: () => stored, calls: () => calls, pageListeners, flush, flushAsync, runTimers, created, intersect, extentCalls: () => extentCalls, rangeStatsCalls: () => rangeStatsCalls, pendingFrames: () => frames.length};
}

for (const native of ['supported', 'unsupported', 'rejected']) {
  test(`fullscreen enters and restores the previous page (${native})`, async () => {
    const w = workspace(native), before = JSON.stringify(w.evidence);
    await w.get('fullscreen').click();
    assert.equal(w.document.body.classList.contains('workspace-focus'), true);
    assert.equal(w.get('fullscreen').attributes['aria-pressed'], 'true');
    assert.equal(w.calls(), native === 'unsupported' ? 0 : 1);
    assert.deepEqual(w.context.scroll, [0, 0]);
    await w.get('fullscreen').click();
    assert.equal(w.document.body.classList.contains('workspace-focus'), false);
    assert.equal(w.get('fullscreen').textContent, 'Full screen');
    assert.deepEqual(w.context.scroll, [0, 340]);
    assert.equal(JSON.stringify(w.evidence), before);
  });
}

test('Escape restores a maximized panel before leaving the workspace, even with button focus', async () => {
  const w = workspace(), card = w.get('charts').children[0], dimensions = {...card.style};
  await w.get('fullscreen').click();
  const expand = w.find(card, 'Maximize Price'); expand.focus(); await expand.click();
  assert.equal(card.classList.contains('panel-expanded'), true);
  assert.equal(w.document.body.classList.contains('panel-focus'), true);
  w.escape();
  assert.equal(card.classList.contains('panel-expanded'), false);
  assert.equal(w.document.body.classList.contains('workspace-focus'), true);
  assert.deepEqual(card.style, dimensions);
  assert.equal(expand.attributes['aria-pressed'], 'false');
  w.escape();
  assert.equal(w.document.body.classList.contains('workspace-focus'), false);
});

test('hiding a maximized panel clears the page scroll lock and restores panel controls', async () => {
  const w = workspace(), card = w.get('charts').children[0];
  await w.find(card, 'Maximize Price').click();
  await w.find(card, 'Hide Price').click();
  assert.equal(w.document.body.classList.contains('panel-focus'), false);
  assert.equal(w.get('charts').children.length, 1);
  await w.get('show-all').click();
  assert.equal(w.get('charts').children.length, 2);
});

test('native Escape restores both workspace and maximized panel without changing sizes', async () => {
  const w = workspace('supported'), card = w.get('charts').children[0], dimensions = {...card.style};
  await w.get('fullscreen').click(); await w.find(card, 'Maximize Price').click();
  await w.document.exitFullscreen();
  assert.equal(w.document.body.classList.contains('workspace-focus'), false);
  assert.equal(w.document.body.classList.contains('panel-focus'), false);
  assert.deepEqual(card.style, dimensions);
});

test('quick views and Undo restore panels and custom dimensions without changing evidence', async () => {
  const w = workspace('unsupported', {count: 600, indicators: true}), before = JSON.stringify(w.evidence);
  let card = w.get('charts').children[0];
  const setting = w.find(card, 'Settings for Price'); await setting.click();
  assert.equal(card.classList.contains('controls-open'), true);
  assert.equal(setting.attributes['aria-expanded'], 'true');
  const advanced = card.children.find(e => e.className === 'panel-advanced'), height = advanced.children[1].children[0];
  height.value = 700; height.onchange();
  w.get('quick-view').onchange({target: {value: 'price'}});
  assert.equal(w.get('charts').children.length, 1);
  assert.equal(w.get('charts').children[0].style.height, '560px');
  await w.get('undo-view').click();
  assert.equal(w.get('charts').children.length, 3);
  assert.equal(w.get('charts').children[0].style.height, '700px');
  w.get('quick-view').onchange({target: {value: 'performance'}});
  assert.deepEqual(w.get('charts').children.map(e => e.dataset.panel), [0, 1]);
  w.get('quick-view').onchange({target: {value: 'compare'}});
  assert.deepEqual(w.get('charts').children.map(e => e.dataset.panel), [0, 'compare']);
  assert.equal(JSON.stringify(w.evidence), before);
});

test('Fit charts preserves the time range and Undo restores each independent Y scale', async () => {
  const w = workspace('unsupported', {count: 600, saved: {panels: [{auto:false}]}});
  const width = w.get('workspace-width'); width.onchange({target: {value: '1600'}});
  await w.find(w.get('charts').children[0], 'Zoom Price Y axis').click();
  w.get('oldest').click(); w.flush();
  const range = w.get('status').textContent, axes = w.get('charts').children.map(e => e.dataset.axis);
  await w.get('fit-scales').click(); w.flush();
  assert.equal(w.get('charts').style.width, '100%');
  assert.equal(w.get('status').textContent, range);
  assert.notEqual(w.get('charts').children[0].dataset.axis, axes[0]);
  assert.equal(w.get('charts').children[1].dataset.axis, axes[1]);
  await w.get('undo-view').click();
  w.flush(); assert.deepEqual(w.get('charts').children.map(e => e.dataset.axis), axes);
  assert.equal(w.get('charts').style.width, '1600px');
  await w.get('undo-view').click(); // independent price-axis change
  assert.equal(w.get('charts').style.width, '1600px');
  w.flush(); assert.equal(w.get('status').textContent, range);
  assert.notEqual(w.get('charts').children[0].dataset.axis, axes[0]);
});

test('date navigation and selection work while the inspector is hidden and survive display Undo', async () => {
  const w = workspace('unsupported', {count: 600});
  w.get('quick-view').onchange({target: {value: 'price'}});
  w.get('jump-date').value = '2025-01-01T07:31';
  w.get('date-form').onsubmit({preventDefault() {}}); w.flush();
  assert.equal(w.get('inspector').hidden, true);
  assert.match(w.get('selection-brief').textContent, /PINNED.*2025-01-01T07:30:00.*Close 130/);
  assert.equal(w.get('selection-pin').textContent, 'Follow mouse');
  await w.get('undo-view').click(); w.flush();
  assert.match(w.get('selection-brief').textContent, /PINNED.*07:30:00/);
  await w.get('selection-pin').click(); w.flush();
  assert.match(w.get('selection-brief').textContent, /^LIVE/);
});

test('Undo can recover Reset and all-hidden panels, and history is bounded', async () => {
  const w = workspace('unsupported', {count: 600});
  w.get('oldest').click(); w.flush(); const initial = w.get('status').textContent;
  await w.get('reset').click(); w.flush(); assert.notEqual(w.get('status').textContent, initial);
  await w.get('undo-view').click(); w.flush(); assert.equal(w.get('status').textContent, initial);
  await w.find(w.get('charts').children[0], 'Hide Price').click();
  await w.find(w.get('charts').children[0], 'Hide Equity').click();
  assert.equal(w.get('empty').hidden, false);
  await w.get('restore-empty').click(); assert.equal(w.get('charts').children.length, 2);
  for (let i = 0; i < 25; i++) await w.get('toggle-sidebar').click();
  for (let i = 0; i < 20; i++) await w.get('undo-view').click();
  assert.equal(w.get('undo-view').disabled, true);
});

test('a help dialog consumes navigation and Escape without closing fullscreen behind it', async () => {
  const w = workspace(); await w.get('fullscreen').click(); await w.get('help').click();
  assert.equal(w.get('help-dialog').open, true); w.escape();
  assert.equal(w.document.body.classList.contains('workspace-focus'), true);
  await w.get('close-help').click(); w.escape();
  assert.equal(w.document.body.classList.contains('workspace-focus'), false);
});

test('a pinned candle is correctly labelled when navigation moves it outside the visible window', async () => {
  const w = workspace('unsupported', {count: 1200});
  w.get('jump-date').value = '2025-01-01T01:00';
  w.get('date-form').onsubmit({preventDefault() {}}); w.flush();
  assert.doesNotMatch(w.get('selection-brief').textContent, /outside/);
  await w.get('latest').click(); w.flush();
  assert.match(w.get('selection-brief').textContent, /PINNED.*outside visible window/);
  await w.get('oldest').click(); w.flush();
  assert.doesNotMatch(w.get('selection-brief').textContent, /outside/);
});

test('theme changes update canvas and risk colors, preserve view state, and can be undone', async () => {
  const w = workspace('unsupported', {count: 600, risk: true, saved: {panels: [{auto:false}]}}), before = JSON.stringify(w.evidence);
  const canvas = card => card.children.find(e => e.className === 'plot-wrap').children[0];
  const legend = card => card.children.find(e => e.className === 'legend');
  w.get('oldest').click();
  await w.find(w.get('charts').children[0], 'Zoom Price Y axis').click(); w.flush();
  const card = w.get('charts').children[0], originalAxis = card.dataset.axis, originalWindow = card.dataset.window;
  assert.equal(canvas(card).context.fills[0], themeColors.dark['--plot']);
  await w.get('theme').click(); w.flush();
  const light = w.get('charts').children[0];
  assert.equal(w.document.documentElement.dataset.theme, 'light');
  assert.equal(canvas(light).context.fills[0], themeColors.light['--plot']);
  assert.equal(light.dataset.axis, originalAxis); assert.equal(light.dataset.window, originalWindow);
  assert.equal(legend(light).children.find(e => e.dataset.series === 'active_stop').css.get('--line-color'), themeColors.light['--red']);
  assert.equal(legend(light).children.find(e => e.dataset.series === 'profit_target').css.get('--line-color'), themeColors.light['--green']);
  await w.get('undo-view').click(); w.flush();
  assert.equal(w.document.documentElement.dataset.theme, 'dark');
  assert.equal(JSON.stringify(w.evidence), before);
});

test('the same indicator keeps its color when switching from separate panels to comparison', () => {
  const w = workspace('unsupported', {count: 600, indicators: true});
  const cardLegend = card => card.children.find(e => e.className === 'legend');
  const rsiColor = cardLegend(w.get('charts').children[2]).children[0].css.get('--line-color');
  w.get('quick-view').onchange({target: {value: 'compare'}});
  const comparison = w.get('charts').children.find(e => e.dataset.panel === 'compare');
  assert.equal(cardLegend(comparison).children.find(e => e.dataset.series === 'rsi').css.get('--line-color'), rsiColor);
});

test('PNG composition waits for the embedded font and redraws the latest theme before export', async () => {
  let releaseFont;
  const fontReady = new Promise(resolve => { releaseFont = resolve; });
  const w = workspace('unsupported', {count: 600, fontReady});
  await w.get('theme').click();
  const pending = w.get('export-png').click();
  assert.equal(w.get('export-dialog').open, false);
  releaseFont(); await pending;
  assert.equal(w.get('export-dialog').open, true);
  const composition = w.created.filter(e => e.tagName === 'CANVAS').at(-1);
  assert.equal(composition.context.fills[0], themeColors.light['--bg']);
  assert.equal(composition.context.images.length, 4); // Base and crosshair for each panel.
  assert.equal(composition.context.images[0].context.fills[0], themeColors.light['--plot']);
  assert.equal(composition.context.images[2].context.fills[0], themeColors.light['--plot']);
  assert.equal(w.get('png-preview').src, 'blob:test-export');
});

function plotOf(card) { return card.children.find(e => e.className === 'plot-wrap'); }
function pointer(x, y, target) { return {clientX: x, clientY: y, pointerId: 1, button: 0, currentTarget: target, preventDefault() {}, stopPropagation() { this.stopped = true; }}; }

test('breakout review follows the selected signal across modes and draws its exact prior range', () => {
  const signal = (bar, status, buyShare, reason, outcome) => ({
    bar, range_start: bar - 12, range_end: bar - 1, side: 'long', status,
    close: 100 + bar, range_high: 99 + bar, range_low: 88 + bar,
    candle_time: '2025-01-01 05:45:00', signal_time: '2025-01-01 06:00:00',
    prior_normalized_atr: .002, compression_threshold: .003, taker_buy_share: buyShare, volume_limit: .6,
    filter_reason: reason, execution_reason: outcome,
  });
  const metrics = {closed_trades: 1, maximum_drawdown: -.1, net_profit: -.2, average_trade: -.2};
  const w = workspace('unsupported', {count: 50, risk: true, hash: '#candle=23', signalData: {
    parameters: {enable_long: true, enable_short: true},
    comparison: {mode: 'B', metrics: {A: metrics, B: metrics}, links: {A: 'without_volume/chart.html', B: 'chart.html'}},
    signal_reviews: [
      signal(23, 'confirmed', .634, 'taker_buy_share_confirmed', 'filled'),
      signal(27, 'rejected_volume', .58, 'taker_buy_share_below_long_minimum', 'volume_filter_rejected'),
      {...signal(36, 'confirmed', .36, 'taker_buy_share_confirmed', 'stop_beyond_liquidation'), side: 'short',
        compression_streak: 6, compression_confirm_bars: 3,
        breakout_level: 122, box_width_atr: 3.2, max_box_width_atr: 5, box_efficiency: .4, max_box_efficiency: .6,
        breakout_atr: .8, min_breakout_atr: .15, breakout_close_location: .8, min_breakout_close_location: .65,
        retest_bar: 38, retest_price: 121.5, retest_lower: 121.5, retest_upper: 122.5,
        retest_time: '2025-01-01 06:30:00', planned_stop: 122.75, measured_target: 111, target_r: 1.8,
        score: 3, required_score: 3, compression_points: 1, breakout_points: 1, volume_points: 1},
    ],
  }});
  w.flush();
  assert.match(w.get('signal-text').textContent, /CONFIRMED[\s\S]*63\.4%/);
  assert.doesNotMatch(w.get('signal-text').textContent, /Compression streak/);
  const comparison = w.get('signal-comparison').children[0];
  const modeA = comparison.children[1].children[0].children[0].children[0];
  assert.equal(modeA.href, 'without_volume/chart.html#candle=23');
  const canvas = plotOf(w.get('charts').children[0]).children[1].context;
  const price = w.get('charts').children[0];
  assert.equal(w.find(price, 'Toggle active_stop').title, 'حد ضرر فعال معامله');
  assert.equal(w.find(price, 'Toggle profit_target').title, 'حد سود معامله');
  const box = canvas.rectangles.find(rectangle => rectangle.alpha === .15);
  assert.ok(box);
  assert.ok(Math.abs(box.args[2] - 12 * (600 - 66 - 12) / 50) < 1e-8);
  w.get('next-signal').click(); w.flush();
  assert.match(w.get('signal-text').textContent, /REJECTED[\s\S]*58%[\s\S]*below the long threshold/);
  assert.equal(modeA.href, 'without_volume/chart.html#candle=27');
  const boxCount = () => canvas.rectangles.filter(rectangle => rectangle.alpha === .15).length;
  const before = boxCount();
  w.get('show-rejected-signals').onchange({target: {checked: false}}); w.flush();
  assert.equal(w.get('signal-details').hidden, true);
  assert.equal(boxCount(), before);
  w.get('signal-side').onchange({target: {value: 'short'}}); w.flush();
  assert.match(w.get('signal-text').textContent, /SHORT · CONFIRMED[\s\S]*Entry score: 3 \/ 3/);
  assert.match(w.get('signal-text').textContent, /Compression streak: 6 candles · Minimum: 3/);
  assert.match(w.get('signal-text').textContent, /Box width: 3\.2 \/ 5 reference ATR/);
  assert.match(w.get('signal-text').textContent, /Retest close: 2025-01-01 06:30:00 UTC/);
  assert.match(w.get('signal-text').textContent, /Initial SL: 122\.75[\s\S]*Selected reward: 1\.8 R/);
  assert.match(w.get('signal-text').textContent, /No entry · stop is at or beyond the liquidation price/);
  assert.equal(modeA.href, 'without_volume/chart.html#candle=36&side=short');
});

test('entry score preserves isolated evaluated candles and uses a distinct threshold legend', () => {
  const score = 'long_entry_score', threshold = 'long_entry_score_threshold', count = 8;
  const w = workspace('unsupported', {count, signalData: {panels: [
    {title: 'Price', series: {}},
    {title: 'Entry score', description: 'Recorded entry evaluations', series: {
      [threshold]: Array(count).fill(4), [score]: [null, 0, null, null, -1, 4, null, null],
    }, series_styles: {[threshold]: 'dashed', [score]: 'points'}},
  ]}}); w.flush();
  const panel = w.get('charts').children[1], plot = plotOf(panel);
  const marks = plot.children[0].context.arcs;
  assert.equal(marks.length, 3);
  assert.ok(marks.every(point => point.color === themeColors.dark['--green']));
  const width = plot.clientWidth - 66 - 12;
  assert.deepEqual(marks.map(point => point.x), [1, 4, 5].map(bar => 12 + (bar + .5) / count * width));
  assert.equal(w.find(panel, 'Toggle ' + score).dataset.style, 'points');
  assert.equal(w.find(panel, 'Toggle ' + threshold).dataset.style, 'dashed');
  assert.ok(panel.children.some(child => child.textContent === 'Recorded entry evaluations'));
});

test('the score panel shows fills on execution candles and keeps rule fills outside the score axis', () => {
  const count = 8, scoreEntry = 'long_entry_score', scoreExit = 'long_exit_score';
  const events = [
    {kind: 'open', side: 'long', trade_id: 'T1', price: 102, bar: 2, signal_bar: 1,
      signal_time: '2025-01-01 00:29', decision: {score: 0, threshold: 0}},
    {kind: 'close', side: 'long', trade_id: 'T1', price: 105, bar: 5, signal_bar: 4,
      decision: {score: 7, threshold: 6}},
    {kind: 'close', side: 'short', trade_id: 'T2', price: 107, bar: 7, decision: {kind: 'liquidation'}},
  ];
  const w = workspace('unsupported', {count, events, signalData: {panels: [
    {title: 'Price', series: {}},
    {title: 'Entry / Exit Scores', trade_scores: true, series: {
      [scoreEntry]: [1, 0, 3, 4, 1, 2, 1, 1], [scoreExit]: [null, null, 2, 2, 7, null, null, null],
    }, series_styles: {[scoreEntry]: 'points', [scoreExit]: 'points'}},
  ]}}); w.flush();
  const panel = w.get('charts').children[1], plot = plotOf(panel), [canvas, cursor] = plot.children;
  const [lo, hi] = panel.dataset.axis.split(':').map(Number);
  const bottom = plot.clientHeight - 27 - 30;
  const hover = (bar, y) => {
    const x = 12 + (bar + .5) / count * (plot.clientWidth - 66 - 12);
    cursor.onpointermove(pointer(x, y, cursor)); w.flush();
    return w.get('tooltip-text').textContent;
  };
  const py = score => bottom - (score - lo) / (hi - lo) * (bottom - 9);
  assert.match(hover(2, py(0)), /LONG OPEN · T1[\s\S]*Score 0 \/ 0[\s\S]*Signal UTC: 2025-01-01 00:29/);
  assert.match(hover(5, py(7)), /LONG CLOSE · T1[\s\S]*Score 7 \/ 6/);
  assert.match(hover(7, bottom + 22), /SHORT CLOSE · T2[\s\S]*Rule-based fill/);
  assert.ok(canvas.context.texts.includes('Rule fills'));
  assert.ok(canvas.context.texts.includes('7'));
  w.get('markers').onchange({target: {checked: false}}); w.flush();
  assert.doesNotMatch(hover(5, py(7)), /LONG CLOSE/);
});

test('hover shows UTC time, panel and raw values without redrawing base charts or rebuilding inspector rows', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  const card = w.get('charts').children[0], plot = plotOf(card), cursor = plot.children[1];
  const fills = plot.children[0].context.fills.length, scans = w.extentCalls(), nodes = w.created.length;
  for (let i = 0; i < 40; i++) cursor.onpointermove(pointer(170 + i, 85, cursor));
  assert.equal(w.pendingFrames(), 1); w.flush();
  assert.match(w.get('tooltip-text').textContent, /Price · Hover/);
  assert.match(w.get('tooltip-text').textContent, /UTC/);
  assert.match(w.get('tooltip-text').textContent, /Pointer value:.*\nOPEN:.*\nHIGH:.*\nLOW:.*\nCLOSE:/s);
  assert.equal(plot.children[0].context.fills.length, fills);
  assert.equal(w.extentCalls(), scans); assert.equal(w.created.length, nodes);
  const first = w.get('tooltip-text').textContent;
  cursor.onpointermove(pointer(209, 125, cursor)); w.flush();
  assert.notEqual(w.get('tooltip-text').textContent, first);
  cursor.onpointerleave(); w.flush(); assert.equal(w.get('tooltip').hidden, true);
});

test('hover remains independent of a pinned candle and normalized comparison explicitly labels its axis', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  w.get('selection-pin').click(); w.flush(); const pinned = w.get('selection-brief').textContent;
  const cursor = plotOf(w.get('charts').children[0]).children[1];
  cursor.onpointermove(pointer(180, 85, cursor)); w.flush();
  assert.equal(w.get('selection-brief').textContent, pinned);
  assert.match(w.get('tooltip-text').textContent, /CLOSE: 760/);
  w.get('quick-view').onchange({target: {value: 'compare'}}); w.flush();
  const comparison = plotOf(w.get('charts').children[1]).children[1];
  comparison.onpointermove(pointer(180, 85, comparison)); w.flush();
  assert.match(w.get('tooltip-text').textContent, /Normalized axis \(0–100\)/);
  assert.match(w.get('tooltip-text').textContent, /Equity · equity: 760/);
});

test('bottom axis advertises horizontal zoom and its drag zooms the shared time range without pinning', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  const plot = plotOf(w.get('charts').children[0]), cursor = plot.children[1];
  cursor.onpointermove(pointer(240, 190, cursor)); w.flush();
  assert.equal(cursor.style.cursor, 'ew-resize'); assert.equal(plot.dataset.zone, 'time');
  assert.equal(plot.children[2].hidden, false); assert.match(plot.children[2].textContent, /Enlarge/);
  cursor.onpointerdown(pointer(330, 190, cursor)); cursor.onpointermove(pointer(240, 190, cursor)); cursor.onpointerup(pointer(240, 190, cursor)); w.flush();
  assert.ok(Number(w.get('window').value) < 500);
  assert.equal(new Set(w.get('charts').children.map(e => e.dataset.window)).size, 1);
  assert.match(w.get('selection-brief').textContent, /^LIVE/);
});

test('right-axis ticks and hover show full grouped prices and preserve small decimals', () => {
  const count = 8, range = {lo: 64000.5, hi: 64250.5};
  const tiny = {lo: 0.000006125, hi: 0.000006375};
  const w = workspace('unsupported', {count, measureAxis: true, saved: {panels: [
    {auto: false, axis: range}, {auto: false, axis: tiny},
  ]}}); w.flush();
  for (const [pane, middle] of [[0, '64,125.5'], [1, '0.00000625']]) {
    const plot = plotOf(w.get('charts').children[pane]), [canvas, cursor] = plot.children;
    const axisWidth = Number.parseInt(plot.css.get('--value-axis-width'), 10);
    assert.ok(axisWidth > 66);
    assert.ok(canvas.context.texts.includes(middle));
    cursor.onpointermove(pointer(plot.clientWidth - 8, (9 + plot.clientHeight - 27) / 2, cursor)); w.flush();
    assert.ok(cursor.context.texts.includes(middle));
    assert.equal(w.get('tooltip').hidden, true);
  }
});

test('right-axis drag changes only its panel, reuses cached extents and advertises vertical scaling', () => {
  const w = workspace('unsupported', {count: 1000, saved: {panels: [{auto:false}]}}); w.flush();
  const [price, equity] = w.get('charts').children, plot = plotOf(price), cursor = plot.children[1];
  const priceAxis = price.dataset.axis, equityAxis = equity.dataset.axis, equityFills = plotOf(equity).children[0].context.fills.length, scans = w.extentCalls();
  cursor.onpointermove(pointer(570, 60, cursor)); w.flush(); assert.equal(cursor.style.cursor, 'ns-resize');
  assert.match(plot.children[2].textContent, /Enlarge/);
  cursor.onpointerdown(pointer(570, 160, cursor)); cursor.onpointermove(pointer(570, 60, cursor)); cursor.onpointerup(pointer(570, 60, cursor)); w.flush();
  const rangeWidth = axis => { const [lo, hi] = axis.split(':').map(Number); return hi - lo; };
  assert.ok(rangeWidth(price.dataset.axis) < rangeWidth(priceAxis), 'Dragging up must make candles taller');
  assert.notEqual(price.dataset.axis, priceAxis); assert.equal(equity.dataset.axis, equityAxis);
  assert.equal(plotOf(equity).children[0].context.fills.length, equityFills);
  assert.equal(w.extentCalls(), scans);
});

test('outer right and bottom handles resize independent dimensions and support keyboard resizing', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  const card = w.get('charts').children[0], right = card.children.find(e => e.className === 'resize-right'), bottom = card.children.find(e => e.className === 'resize-bottom');
  right.onpointerdown(pointer(590, 100, right)); right.onpointermove(pointer(380, 130, right)); right.onpointerup();
  assert.equal(card.style.gridColumn, 'span 8'); assert.equal(card.style.height, '410px');
  assert.equal(card.classList.contains('width-adjusted'), true); assert.equal(card.css.get('--panel-span'), 8);
  bottom.onpointerdown(pointer(250, 200, bottom)); bottom.onpointermove(pointer(350, 290, bottom)); bottom.onpointerup();
  assert.equal(card.style.gridColumn, 'span 8'); assert.equal(card.style.height, '500px');
  bottom.onpointerdown(pointer(250, 200, bottom)); bottom.onpointermove(pointer(250, 160, bottom)); bottom.onpointerup();
  assert.equal(card.style.height, '460px'); assert.equal(card.style.gridColumn, 'span 8');
  const key = {...pointer(0, 0, right), key: 'ArrowRight'}; right.onkeydown(key);
  assert.equal(key.stopped, true); assert.equal(card.style.gridColumn, 'span 12');
  right.onkeydown({...pointer(0, 0, right), key: 'ArrowLeft'}); assert.equal(card.style.gridColumn, 'span 8');
  assert.equal(right.attributes['role'], 'separator');
  bottom.onkeydown({...pointer(0, 0, bottom), key: 'ArrowDown'}); assert.equal(card.style.height, '480px');
  bottom.onkeydown({...pointer(0, 0, bottom), key: 'ArrowUp'}); assert.equal(card.style.height, '460px');
});

test('dragging the corner down and right enlarges both panel dimensions', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  const card = w.get('charts').children[0], settings = card.children.find(e => e.className === 'panel-advanced');
  const width = settings.children[0].children[0]; width.value = 6; width.onchange(); card.clientWidth = 300;
  const corner = card.children.find(e => e.className === 'resize-corner');
  corner.onpointerdown(pointer(300, 200, corner)); corner.onpointermove(pointer(400, 300, corner)); corner.onpointerup(); w.flush();
  assert.equal(card.style.gridColumn, 'span 8'); assert.equal(card.style.height, '510px');
  assert.equal(card.classList.contains('resizing'), false);
});

test('offscreen panes defer rendering until visible and PNG still includes every enabled pane', async () => {
  const w = workspace('unsupported', {count: 1000, lazy: true}); w.flush();
  const [price, equity] = w.get('charts').children;
  assert.equal(w.extentCalls(), 0);
  w.intersect(price, true); w.flush(); assert.equal(w.extentCalls(), 1);
  assert.equal(plotOf(equity).children[0].context.fills.length, 0);
  await w.get('oldest').click(); w.flush(); assert.equal(w.extentCalls(), 2);
  await w.get('export-png').click();
  assert.ok(plotOf(equity).children[0].context.fills.length > 0);
  assert.equal(w.created.filter(e => e.tagName === 'CANVAS').at(-1).context.images.length, 4);
  const scans = w.extentCalls(); w.intersect(equity, true); w.flush(); assert.equal(w.extentCalls(), scans);
});

test('visible-window event filtering is coalesced during rapid dragging', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  w.get('visible-events').onchange({target: {checked: true}});
  const renders = w.get('trades').replaceCount, cursor = plotOf(w.get('charts').children[0]).children[1];
  cursor.onpointerdown(pointer(250, 80, cursor));
  for (let i = 0; i < 30; i++) cursor.onpointermove(pointer(270 + i, 80, cursor));
  assert.equal(w.pendingFrames(), 1); w.flush();
  assert.equal(w.get('trades').replaceCount, renders + 1);
});

test('execution hover retains full fee details and releasing a drag outside the chart clears the tooltip', () => {
  const w = workspace('unsupported', {count: 1000, saved: {panels: [{auto:false}]}, events: [{bar: 660, price: 880, side: 'long', kind: 'close', reason: 'stop', tooltip: 'Fill price 880\nFees 1.5\nNet profit -4'}]});
  w.flush(); const cursor = plotOf(w.get('charts').children[0]).children[1];
  cursor.onpointermove(pointer(180, 83, cursor)); w.flush();
  assert.match(w.get('tooltip-text').textContent, /Fees 1.5\nNet profit -4/);
  cursor.onpointerdown(pointer(570, 60, cursor)); cursor.onpointermove(pointer(570, 320, cursor)); cursor.onpointerup(pointer(570, 320, cursor)); w.flush();
  assert.equal(w.get('tooltip').hidden, true);
});

test('long execution Hover stays open while reading and full details preserve every same-candle fill', () => {
  const full = 'Full execution line\n'.repeat(200) + 'LAST LINE · Fees 1.25 · Net PnL -4.75';
  const events = [{bar: 660, price: 880, side: 'long', kind: 'open', reason: 'entry', tooltip: full, trade_id: 'A'},
    {bar: 660, price: 880, side: 'short', kind: 'close', reason: 'exit', tooltip: 'SECOND FILL · Full closing details', trade_id: 'B'}];
  const w = workspace('unsupported', {count: 1000, events}); w.flush();
  const cursor = plotOf(w.get('charts').children[0]).children[1];
  cursor.onpointermove(pointer(180, 83, cursor)); w.flush();
  assert.ok(w.get('tooltip-text').textContent.endsWith('LAST LINE · Fees 1.25 · Net PnL -4.75'));
  assert.equal(w.get('tooltip').dataset.interactive, 'true'); assert.equal(w.get('tooltip-actions').hidden, false);
  w.get('tooltip-text').scrollTop = 500; cursor.onpointermove(pointer(181, 84, cursor)); w.flush();
  assert.equal(w.get('tooltip-text').scrollTop, 500, 'Moving on the same fill must not reconstruct/reset its long text');
  cursor.onpointerleave(); assert.equal(w.get('tooltip').hidden, false);
  w.get('tooltip').onpointerenter(); w.runTimers(); assert.equal(w.get('tooltip').hidden, false);
  w.get('tooltip-details').click(); w.flush();
  assert.equal(w.get('trade-dialog').open, true); assert.equal(w.get('trade-text').textContent, full);
  assert.equal(w.get('trade-picker').children.length, 2);
  w.get('trade-picker').onchange({target: {value: '1'}}); w.flush();
  assert.equal(w.get('trade-text').textContent, events[1].tooltip);
  assert.match(w.get('trade-json').textContent, /"trade_id": "B"/);
  const before = w.get('status').textContent;
  w.escape(); assert.equal(w.get('status').textContent, before); // Native dialog owns Escape.
  w.get('close-trade').click(); assert.equal(w.get('trade-dialog').open, false);
});

test('same-price fills remain independently clickable in both panes and dense groups keep every execution', () => {
  const bar = 660, price = 880, count = 1000;
  const events = Array.from({length: 28}, (_, i) => ({bar, price, side: i % 2 ? 'short' : 'long',
    kind: i % 2 ? 'close' : 'open', trade_id: 'T' + i, decision: {score: 4}}));
  const w = workspace('unsupported', {count, events, signalData: {panels: [
    {title: 'Price', series: {}}, {title: 'Entry / Exit Scores', trade_scores: true, series: {score: Array(count).fill(4)}},
  ]}}); w.flush();
  for (const card of w.get('charts').children) {
    const [canvas, cursor] = plotOf(card).children;
    const markers = canvas.context.arcs.filter(mark => mark.radius === 8);
    assert.ok(markers.length > 1, 'overlapping fills need separate locations');
    assert.equal(new Set(markers.map(p => `${p.x}:${p.y}`)).size, markers.length);
    const tips = markers.map(({x, y}) => { cursor.onpointermove(pointer(x, y, cursor)); w.flush(); return w.get('tooltip-text').textContent; });
    assert.ok(tips.some(text => /LONG OPEN · T0/.test(text)));
    assert.ok(tips.some(text => /SHORT CLOSE · T1/.test(text)));
    assert.ok(tips.some(text => /اجرا کنار هم/.test(text)));
  }
  const priceCard = w.get('charts').children[0], [canvas, cursor] = plotOf(priceCard).children;
  const point = canvas.context.arcs.find(mark => mark.radius === 8);
  cursor.onpointerdown(pointer(point.x, point.y, cursor)); cursor.onpointerup(pointer(point.x, point.y, cursor)); w.flush();
  assert.equal(w.get('trade-dialog').open, true);
  assert.equal(w.get('trade-picker').children.length, events.length);
  w.get('trade-picker').onchange({target: {value: '27'}}); w.flush();
  assert.match(w.get('trade-json').textContent, /"trade_id": "T27"/);
});

test('clicking a marker opens details and the popover closes after leaving both surfaces', () => {
  const w = workspace('unsupported', {count: 1000, events: [{bar: 660, price: 880, side: 'long', kind: 'close', tooltip: 'Complete exit'}]});
  w.flush(); const cursor = plotOf(w.get('charts').children[0]).children[1];
  cursor.onpointermove(pointer(180, 83, cursor)); w.flush(); cursor.onpointerleave(); w.runTimers(); w.flush();
  assert.equal(w.get('tooltip').hidden, true);
  cursor.onpointerdown(pointer(180, 83, cursor)); cursor.onpointerup(pointer(180, 83, cursor)); w.flush();
  assert.equal(w.get('trade-dialog').open, true); assert.equal(w.get('trade-text').textContent, 'Complete exit');
});

test('a retest square explains its own candle and suppresses candle hover until the pointer leaves', () => {
  const count = 40, signalBar = 25, retestBar = 30, retestPrice = 130;
  const signal = {bar: signalBar, side: 'long', status: 'confirmed', close: 125, range_start: 20,
    range_end: 24, range_high: 125, range_low: 119, retest_bar: retestBar, retest_price: retestPrice,
    execution_reason: 'no_next_candle'};
  const w = workspace('unsupported', {count, signalData: {signal_reviews: [signal]}}); w.flush();
  const card = w.get('charts').children[0], plot = plotOf(card), cursor = plot.children[1];
  const [lo, hi] = card.dataset.axis.split(':').map(Number);
  const x = 12 + (retestBar + .5) / count * (plot.clientWidth - 66 - 12);
  const y = plot.clientHeight - 27 - (retestPrice - lo) / (hi - lo) * (plot.clientHeight - 27 - 9);
  cursor.onpointermove(pointer(x, y, cursor)); w.flush();
  assert.equal(w.get('tooltip').dataset.kind, 'marker');
  assert.equal(w.get('inspector').dataset.hover, 'marker');
  assert.match(w.get('tooltip-text').textContent, /^تأیید پولبک\n2025-01-01 07:30:00 UTC\nقیمت علامت · 130/);
  assert.doesNotMatch(w.get('tooltip-text').textContent, /OPEN:|Pointer value:/);
  assert.equal(cursor.context.arcs.at(-1).radius, 9);
  const [boxX, boxY] = [12 + 22.5 / count * (plot.clientWidth - 78),
    plot.clientHeight - 27 - (122 - lo) / (hi - lo) * (plot.clientHeight - 36)];
  cursor.onpointermove(pointer(boxX, boxY, cursor)); w.flush();
  assert.match(w.get('tooltip-text').textContent, /^محدودهٔ پیش از شکست\nمحدودهٔ قیمت · 119 تا 125/);
  assert.doesNotMatch(w.get('tooltip-text').textContent, /OPEN:/);
  cursor.onpointermove(pointer(x + 24, y, cursor)); w.flush();
  assert.equal(w.get('tooltip').dataset.kind, 'candle');
  assert.equal(w.get('inspector').dataset.hover, 'candle');
  assert.match(w.get('tooltip-text').textContent, /OPEN:/);
});

test('entry and exit markers show the same settled trade with separate margin, gross, costs and net', () => {
  const position = {entry_price: 880, position_size: .25, margin: 110, leverage: 2};
  const events = [
    {kind: 'open', side: 'long', trade_id: 'P1', bar: 660, price: 880, stop: 850, target: 900, position},
    {kind: 'close', side: 'long', trade_id: 'P1', bar: 670, price: 900, position, reason: 'fixed_target_exit',
      result: {pnl: 5, pnl_no_fee: 7, profit: 4.7555, total_fee: .2445, entry_fee: .11, exit_fee: .1125, funding_fee: .022}},
    {kind: 'open', side: 'short', trade_id: 'P2', bar: 690, price: 895, position: {margin: 25}},
  ];
  const w = workspace('unsupported', {count: 1000, events, signalData: {symbol: 'BTCUSDT'}}); w.flush();
  const cursor = plotOf(w.get('charts').children[0]).children[1];
  cursor.onpointerdown(pointer(180, 83, cursor)); cursor.onpointerup(pointer(180, 83, cursor)); w.flush();
  const values = id => w.get(id).children.map(row => row.children[1].children[0].textContent);
  assert.equal(w.get('trade-dialog').open, true);
  assert.equal(w.get('trade-reference').textContent, 'P1');
  assert.equal(w.get('trade-net').textContent, '+4.7555 USDT');
  assert.deepEqual(values('trade-breakdown'), ['+5.00 USDT', '0.2445 USDT', '+4.323182٪']);
  assert.deepEqual(values('trade-cost-breakdown'), ['0.11 USDT', '0.1125 USDT', '0.022 USDT']);
  assert.deepEqual(values('trade-position').slice(0, 4), ['110.00 USDT', '220.00 USDT', '0.25 BTC', '2×']);
  assert.equal(w.get('trade-fills').children[0].dataset.selected, 'true');
  assert.equal(w.get('trade-technical').open, false);
  w.get('trade-next').click(); w.flush();
  assert.equal(w.get('trade-fills').children[1].dataset.selected, 'true');
  assert.equal(w.get('trade-net').textContent, '+4.7555 USDT');
  w.get('trade-next').click(); w.flush();
  assert.equal(w.get('trade-reference').textContent, 'P2');
  assert.equal(w.get('trade-net').textContent, 'تسویه نشده');
  assert.equal(w.get('trade-cost-breakdown').hidden, true);
  assert.deepEqual(values('trade-breakdown'), ['—', '—', '—']);
  assert.equal(values('trade-position')[0], '25.00 USDT');
});

test('measurement uses two chart points, survives navigation and can be cleared and undone without base redraws', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  const plot = plotOf(w.get('charts').children[0]), cursor = plot.children[1], fills = plot.children[0].context.fills.length;
  w.get('measure').click(); w.flush(); assert.equal(w.get('measure').attributes['aria-pressed'], 'true');
  for (const [x, y] of [[170, 75], [260, 110]]) { cursor.onpointerdown(pointer(x, y, cursor)); cursor.onpointerup(pointer(x, y, cursor)); w.flush(); }
  assert.match(w.get('measurement-summary').textContent, /Δ price.*%.*candles.*minutes/);
  assert.equal(w.get('measure').attributes['aria-pressed'], 'false');
  assert.equal(plot.children[0].context.fills.length, fills);
  const measurement = w.get('measurement-summary').textContent;
  w.get('oldest').click(); w.flush(); assert.equal(w.get('measurement-summary').textContent, measurement);
  w.get('clear-drawings').click(); w.flush(); assert.equal(w.get('measurement-summary').hidden, true);
  w.get('undo-view').click(); w.flush(); assert.equal(w.get('measurement-summary').textContent, measurement);
});

test('range stats are cached during Hover and best/worst tools choose net exit profit', () => {
  const events = [{bar: 550, side: 'long', kind: 'close', price: 650, result: {profit: 8}},
    {bar: 700, side: 'short', kind: 'close', price: 800, result: {profit: -5}},
    {bar: 800, side: 'long', kind: 'open', price: 900, result: {profit: 999}}];
  const w = workspace('unsupported', {count: 1000, events}); w.flush();
  w.get('range-stats').click(); w.flush(); assert.match(w.get('range-summary').textContent, /Realized PnL of exits 3/);
  assert.equal(w.rangeStatsCalls(), 1);
  const cursor = plotOf(w.get('charts').children[0]).children[1];
  for (let i = 0; i < 20; i++) cursor.onpointermove(pointer(200 + i, 60, cursor)); w.flush(); assert.equal(w.rangeStatsCalls(), 1);
  w.get('oldest').click(); w.flush(); assert.equal(w.rangeStatsCalls(), 2);
  w.get('best-trade').click(); w.flush(); assert.match(w.get('trade-json').textContent, /"profit": 8/);
  w.get('close-trade').click(); w.get('worst-trade').click(); w.flush(); assert.match(w.get('trade-json').textContent, /"profit": -5/);
});

test('crosshair preference and ruler controls leave raw evidence unchanged', () => {
  const w = workspace('unsupported', {count: 1000}), before = JSON.stringify(w.evidence); w.flush();
  w.get('crosshair').click(); w.flush(); assert.equal(w.get('crosshair').attributes['aria-pressed'], 'false');
  w.get('measure').click(); w.flush(); w.get('clear-drawings').click(); w.flush();
  assert.equal(JSON.stringify(w.evidence), before); w.get('undo-view').click(); w.flush();
});

test('free plot drag moves candles in both dimensions, keeps time linked and Y stable after release', () => {
  const w = workspace('unsupported', {count: 1000, saved: {panels: [{auto:false}]}}); w.flush();
  const [price, equity] = w.get('charts').children, cursor = plotOf(price).children[1], before = JSON.stringify(w.evidence);
  const axis = price.dataset.axis.split(':').map(Number), equityAxis = equity.dataset.axis;
  cursor.onpointerdown(pointer(250, 70, cursor)); cursor.onpointermove(pointer(302, 110, cursor)); w.flush();
  const moved = price.dataset.axis.split(':').map(Number);
  assert.ok(moved[0] > axis[0], 'Dragging down must move candles down');
  assert.ok(Math.abs((moved[1] - moved[0]) - (axis[1] - axis[0])) < 1e-9, 'Pan must preserve Y magnification');
  assert.notEqual(price.dataset.window, '500:1000'); assert.equal(price.dataset.window, equity.dataset.window);
  assert.notEqual(equity.dataset.axis, equityAxis, 'Other panels keep automatic scales for the new interval');
  const released = price.dataset.axis; cursor.onpointerup(pointer(302, 110, cursor)); w.flush();
  w.get('prev').click(); w.flush(); assert.equal(price.dataset.axis, released, 'Horizontal navigation must not snap a manual axis');
  w.find(price, 'Zoom Price Y axis').click(); w.flush();
  const zoomed = price.dataset.axis.split(':').map(Number); assert.ok(zoomed[1] - zoomed[0] < moved[1] - moved[0]);
  w.find(price, 'Auto scale Price').click(); w.flush(); assert.notEqual(price.dataset.axis, released);
  assert.equal(JSON.stringify(w.evidence), before);
});

test('vertical pan is independent; Undo restores the viewport and turning Free pan off restores time-only dragging', () => {
  const w = workspace('unsupported', {count: 1000, saved: {panels: [{auto:false}]}}); w.flush();
  let [price, equity] = w.get('charts').children, cursor = plotOf(price).children[1];
  const initial = price.dataset.axis, other = equity.dataset.axis, timeline = price.dataset.window;
  cursor.onpointerdown(pointer(250, 90, cursor)); cursor.onpointermove(pointer(250, 50, cursor)); w.flush(); cursor.onpointerup(pointer(250, 50, cursor));
  assert.ok(Number(price.dataset.axis.split(':')[0]) < Number(initial.split(':')[0]));
  assert.equal(equity.dataset.axis, other); assert.equal(price.dataset.window, timeline);
  w.get('undo-view').click(); w.flush(); [price, equity] = w.get('charts').children;
  assert.equal(price.dataset.axis, initial); assert.equal(price.dataset.window, timeline);
  w.get('free-pan').click(); w.flush(); cursor = plotOf(price).children[1];
  cursor.onpointerdown(pointer(250, 90, cursor)); cursor.onpointermove(pointer(250, 50, cursor)); w.flush(); cursor.onpointerup(pointer(250, 50, cursor));
  assert.equal(price.dataset.axis, initial); assert.equal(w.get('free-pan').attributes['aria-pressed'], 'false');
});

test('edge space has no fake candles, does not corrupt selection, and exports only actual rows', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  const price = w.get('charts').children[0], cursor = plotOf(price).children[1];
  cursor.onpointerdown(pointer(250, 90, cursor)); cursor.onpointermove(pointer(-11, 90, cursor)); w.flush(); cursor.onpointerup(pointer(-11, 90, cursor));
  assert.match(w.get('status').textContent, /empty space/);
  cursor.onpointermove(pointer(400, 80, cursor)); w.flush();
  assert.match(w.get('tooltip-text').textContent, /Empty space · no candle data/);
  assert.doesNotMatch(w.get('selection-brief').textContent, /undefined|NaN/);
  cursor.onpointerdown(pointer(400, 80, cursor)); cursor.onpointerup(pointer(400, 80, cursor)); w.flush();
  assert.equal(w.get('selection-pin').attributes['aria-pressed'], 'false');
  w.get('export-csv').click(); const rows = w.get('csv-preview').value.split('\r\n');
  const actual = model.dataWindow(1000, {start: 750, end: 1250}); assert.equal(rows.length, actual.size + 1);
  assert.ok(rows.at(-1).includes(w.evidence.times.at(-1))); assert.ok(rows[1].includes(w.evidence.times[750]));
  w.get('range-stats').click(); w.flush(); assert.match(w.get('range-summary').textContent, /250 candles/);
  w.get('free-pan').click(); w.flush(); assert.equal(price.dataset.window, '500:1000');
  w.get('oldest').click(); w.get('free-pan').click(); w.flush();
  cursor.onpointerdown(pointer(250, 90, cursor)); cursor.onpointermove(pointer(511, 90, cursor)); w.flush(); cursor.onpointerup(pointer(511, 90, cursor));
  assert.equal(price.dataset.window, '-250:250'); w.get('export-csv').click();
  assert.equal(w.get('csv-preview').value.split('\r\n').length, 251);
  assert.ok(w.get('csv-preview').value.split('\r\n')[1].includes(w.evidence.times[0]));
});

test('volume draws inside Price on its own scale; toggling leaves price Y and other panels unchanged', () => {
  const w = workspace('unsupported', {count: 1000}); w.flush();
  const [price, equity] = w.get('charts').children, ctx = plotOf(price).children[0].context;
  const axis = price.dataset.axis, otherDraws = plotOf(equity).children[0].context.fills.length;
  const bars = ctx.rectangles.filter(r => r.alpha === .27);
  assert.equal(bars.length, 500); assert.ok(Math.abs(bars.at(-1).args[3] - (173 - 9) * .22) < 1e-9);
  assert.ok(ctx.texts.some(s => s.startsWith('VOL · independent scale')));
  const count = ctx.rectangles.length; w.get('price-volume').click(); w.flush();
  assert.equal(ctx.rectangles.slice(count).filter(r => r.alpha === .27).length, 0);
  assert.equal(price.dataset.axis, axis); assert.equal(plotOf(equity).children[0].context.fills.length, otherDraws);
  w.get('undo-view').click(); w.flush(); assert.equal(w.get('charts').children[0].dataset.volume, 'true');
});

test('panel order follows pointer drop, keyboard and buttons, preserves identities, persists and composes PNG in that order', async () => {
  const w = workspace('unsupported', {count: 1000, indicators: true}); w.flush();
  const before = JSON.stringify(w.evidence), price = w.get('charts').children[0], equity = w.get('charts').children[1];
  equity.getBoundingClientRect = () => ({left: 0, right: 600, top: 210, bottom: 410});
  const handle = w.find(price, 'Reorder Price');
  handle.onpointerdown(pointer(20, 15, handle)); handle.onpointermove(pointer(300, 390, handle));
  assert.equal(equity.classList.contains('drop-after'), true); handle.onpointerup(); w.flush();
  assert.deepEqual(w.get('charts').children.map(c => c.dataset.panel), [1, 0, 2]);
  w.find(w.get('charts').children[1], 'Reorder Price').onkeydown({key: 'ArrowUp', preventDefault() {}, stopPropagation() {}}); w.flush();
  assert.deepEqual(w.get('charts').children.map(c => c.dataset.panel), [0, 1, 2]);
  w.find(w.get('panel-controls'), 'Move RSI up').click(); w.flush();
  assert.deepEqual(w.get('charts').children.map(c => c.dataset.panel), [0, 2, 1]);
  w.runTimers(); const reloaded = workspace('unsupported', {count: 1000, indicators: true, saved: w.stored()}); reloaded.flush();
  assert.deepEqual(reloaded.get('charts').children.map(c => c.dataset.panel), [0, 2, 1]);
  await w.get('export-png').click(); const composition = w.created.filter(e => e.tagName === 'CANVAS').at(-1).context;
  assert.deepEqual(composition.images.filter((_, i) => i % 2 === 0), w.get('charts').children.map(c => plotOf(c).children[0]));
  w.get('undo-view').click(); w.flush(); assert.deepEqual(w.get('charts').children.map(c => c.dataset.panel), [0, 1, 2]);
  assert.equal(JSON.stringify(w.evidence), before);
});

test('reorder survives hidden panes and comparison and cancelled drop changes nothing', () => {
  const w = workspace('unsupported', {count: 1000, indicators: true}); w.flush();
  w.find(w.get('panel-controls'), 'Move RSI up').click(); w.flush();
  w.find(w.get('charts').children[1], 'Hide RSI').click(); w.flush();
  w.get('show-all').click(); w.flush(); assert.deepEqual(w.get('charts').children.map(c => c.dataset.panel), [0, 2, 1]);
  const handle = w.find(w.get('charts').children[0], 'Reorder Price'); handle.onpointerdown(pointer(10, 10, handle)); handle.onpointermove(pointer(20, 150, handle)); handle.onpointercancel();
  assert.deepEqual(w.get('charts').children.map(c => c.dataset.panel), [0, 2, 1]);
  w.get('layout').onchange({target: {value: 'compare'}}); w.flush();
  w.find(w.get('charts').children[1], 'Move Overlay comparison up').click(); w.flush();
  assert.deepEqual(w.get('charts').children.map(c => c.dataset.panel), ['compare', 0]);
  assert.equal(w.get('charts').children[1].dataset.volume, 'true');
});

test('selecting a trade focuses its complete interval, displays exact receipts and includes levels / fees in PNG', async () => {
  const events = [{kind:'open', side:'long', trade_id:'T1', bar:600, price:700, stop:690, target:800, reason:'signal'},
    {kind:'close', side:'long', trade_id:'T1', bar:680, price:780, stop:740, target:800, reason:'target', result:{total_fee:.9,profit:79.1}}];
  const w = workspace('unsupported', {count:1000, indicators:true, events}); w.flush(); const before = JSON.stringify(w.evidence);
  const original = w.get('charts').children.map(c => ({window:c.dataset.window,axis:c.dataset.axis}));
  w.get('trades').children[0].children[1].onclick(); w.flush(); // The table fragment's exit row.
  assert.equal(w.get('trade-dialog').open, true); assert.equal(w.get('trade-focus').hidden, false);
  assert.equal(w.get('focus-entry').textContent, '700'); assert.equal(w.get('focus-exit').textContent, '780');
  assert.equal(w.get('focus-stop').textContent, '690'); assert.equal(w.get('focus-target').textContent, '800');
  assert.equal(w.get('focus-fees').textContent, '0.9'); assert.equal(w.get('focus-pnl').textContent, '79.1');
  const cards = w.get('charts').children, range = cards[0].dataset.window.split(':').map(Number);
  assert.ok(range[0] < 600 && range[1] > 680); assert.equal(new Set(cards.map(c => c.dataset.window)).size, 1);
  assert.ok(cards.every(c => c.dataset.focus === '600:680'));
  const ctx = plotOf(cards[0]).children[0].context;
  assert.ok(ctx.texts.includes('INITIAL STOP 690')); assert.ok(ctx.texts.includes('TARGET 800')); assert.ok(ctx.texts.includes('STOP AT EXIT 740'));
  w.get('trade-focus-chart').click(); assert.equal(w.get('trade-dialog').open, false);
  w.get('focus-entry-jump').click(); w.flush(); assert.match(w.get('selection-brief').textContent, /PINNED/);
  w.get('focus-refit').click(); w.flush(); await w.get('export-png').click();
  assert.ok(w.created.filter(e => e.tagName === 'CANVAS').at(-1).context.texts.some(text => /T1.*Fees 0.9.*Net PnL 79.1/.test(text)));
  w.get('export-dialog').close(); w.get('focus-clear').click(); w.flush();
  assert.equal(w.get('trade-focus').hidden, true);
  assert.deepEqual(w.get('charts').children.map(c => ({window:c.dataset.window,axis:c.dataset.axis})), original);
  assert.equal(JSON.stringify(w.evidence), before);
});

test('closing trade details restores the previous window in one action', () => {
  const events = [{kind: 'open', side: 'long', trade_id: 'T1', bar: 600, price: 700},
    {kind: 'close', side: 'long', trade_id: 'T1', bar: 680, price: 780}];
  for (const dismiss of ['button', 'escape', 'backdrop', 'focused chart']) {
    const w = workspace('unsupported', {count: 1000, events}); w.flush();
    const previousWindow = w.get('charts').children[0].dataset.window;
    w.get('trades').children[0].children[1].onclick(); w.flush();
    assert.notEqual(w.get('charts').children[0].dataset.window, previousWindow);
    if (dismiss === 'button') w.get('close-trade').click();
    if (dismiss === 'escape') w.escape();
    if (dismiss === 'backdrop') {
      const dialog = w.get('trade-dialog');
      dialog.onpointerdown({target: dialog});
      dialog.onclick({target: dialog, clientX: -1, clientY: -1});
    }
    if (dismiss === 'focused chart') {
      w.get('trade-focus-chart').click();
      assert.equal(w.get('leave-trade').hidden, false);
      w.escape();
    }
    w.flush();
    assert.equal(w.get('trade-dialog').open, false, dismiss);
    assert.equal(w.get('trade-focus').hidden, true, dismiss);
    assert.equal(w.get('leave-trade').hidden, true, dismiss);
    assert.equal(w.get('charts').children[0].dataset.window, previousWindow, dismiss);
  }
});

test('trade focus supports legacy sequencing, open trades, missing values, navigation, hidden Price and Undo', () => {
  const events = [{kind:'open',side:'short',bar:600,price:700,result:{stop:710}},
    {kind:'close',side:'short',bar:620,price:695,result:{total_fee:0,profit:5}},
    {kind:'open',side:'long',bar:620,price:695}];
  const w = workspace('unsupported', {count:1000,events}); w.flush();
  w.find(w.get('charts').children[0], 'Hide Price').click(); w.flush();
  w.get('trades').children[0].children[1].onclick(); w.flush();
  assert.equal(w.get('charts').children[0].dataset.panel, 0); assert.equal(w.get('focus-fees').textContent, '0');
  assert.match(w.get('focus-notes').textContent, /event order/); assert.equal(w.get('focus-target').textContent, 'Not recorded');
  w.get('trade-focus-chart').click(); w.get('focus-next').click(); w.flush();
  assert.match(w.get('focus-title').textContent, /Open/); assert.equal(w.get('focus-pnl').textContent, 'Not recorded');
  assert.equal(w.get('focus-exit-jump').disabled, true); assert.equal(w.get('focus-next').disabled, true);
  w.get('undo-view').click(); w.flush(); assert.equal(w.get('focus-pnl').textContent, '5');
  w.get('focus-clear').click(); w.flush(); assert.equal(w.get('charts').children.length, 1); assert.equal(w.get('charts').children[0].dataset.panel, 1);
  w.get('undo-view').click(); w.flush(); assert.equal(w.get('trade-focus').hidden, false);
  w.get('reset').click(); w.flush(); assert.equal(w.get('trade-focus').hidden, true);
  w.get('undo-view').click(); w.flush(); assert.equal(w.get('trade-focus').hidden, false);
});

test('incomplete exits do not fabricate an entry / risk and focus hover does not redraw base charts', () => {
  const w = workspace('unsupported', {count:1000, events:[{kind:'close',side:'long',bar:650,price:750,result:{profit:-3}}]}); w.flush();
  w.get('trades').children[0].children[0].onclick(); w.flush(); w.get('trade-focus-chart').click();
  assert.equal(w.get('focus-entry').textContent, 'Not recorded'); assert.equal(w.get('focus-stop').textContent, 'Not recorded');
  assert.equal(w.get('focus-entry-jump').disabled, true); assert.match(w.get('focus-title').textContent, /Unmatched exit/);
  const plot = plotOf(w.get('charts').children[0]), cursor = plot.children[1], paints = plot.children[0].context.fills.length;
  cursor.onpointermove(pointer(250,80,cursor)); w.flush(); assert.equal(plot.children[0].context.fills.length, paints);
});

test('Auto is a persistent per-pane toggle: automatic scales follow time while manual scales stay fixed', () => {
  const w = workspace('unsupported', {count:1000}); w.flush();
  let [price, equity] = w.get('charts').children;
  const priceAuto = w.find(price, 'Auto scale Price'), equityAuto = w.find(equity, 'Auto scale Equity');
  assert.equal(priceAuto.attributes['aria-pressed'], 'true'); assert.equal(priceAuto.textContent, 'Auto: on');
  assert.equal(w.find(price, 'Zoom Price Y axis').disabled, true);
  const original = price.dataset.axis;
  w.find(price, 'Zoom Price Y axis').click();
  const cursor = plotOf(price).children[1];
  cursor.listeners.wheel({...pointer(570,90,cursor),deltaY:-1});
  cursor.onpointerdown(pointer(250,90,cursor)); cursor.onpointermove(pointer(250,130,cursor)); w.flush(); cursor.onpointerup(pointer(250,130,cursor));
  assert.equal(price.dataset.axis, original, 'Auto must retain system control despite vertical gestures');
  equityAuto.click(); w.flush(); const equityAxis = equity.dataset.axis;
  w.get('prev').click(); w.flush();
  assert.notEqual(price.dataset.axis, original, 'Auto follows the visible data'); assert.equal(equity.dataset.axis, equityAxis, 'Manual pane stays fixed');
  const current = price.dataset.axis; priceAuto.click(); w.flush();
  assert.equal(price.dataset.axis, current, 'Turning Auto off must preserve the exact viewport');
  assert.equal(priceAuto.attributes['aria-pressed'], 'false'); assert.equal(w.find(price, 'Zoom Price Y axis').disabled, false);
  w.find(price, 'Zoom Price Y axis').click(); w.flush(); const manual = price.dataset.axis;
  assert.notEqual(manual, current); w.get('next').click(); w.flush(); assert.equal(price.dataset.axis, manual);
  w.get('free-pan').click(); w.flush(); assert.equal(price.dataset.axis, manual, 'Free pan must not reset a manual axis');
  w.runTimers(); const reloaded = workspace('unsupported', {count:1000,saved:w.stored()}); reloaded.flush();
  assert.equal(reloaded.get('charts').children[0].dataset.axis, manual); assert.equal(reloaded.get('charts').children[0].dataset.auto, 'false');
  priceAuto.click(); w.flush(); assert.equal(price.dataset.auto, 'true'); assert.notEqual(price.dataset.axis, manual);
  w.get('undo-view').click(); w.flush(); [price,equity] = w.get('charts').children;
  assert.equal(price.dataset.auto, 'false'); assert.equal(price.dataset.axis, manual);
  w.get('fit-scales').click(); w.flush(); assert.ok(w.get('charts').children.every(card => card.dataset.auto === 'true'));
  w.get('undo-view').click(); w.flush(); assert.ok(w.get('charts').children.every(card => card.dataset.auto === 'false'));
});

test('comparison Auto is independent, survives layout changes and double-click restores automatic scaling', () => {
  const w = workspace('unsupported', {count:1000,indicators:true}); w.flush();
  w.get('layout').onchange({target:{value:'compare'}}); w.flush();
  let [price, comparison] = w.get('charts').children;
  w.find(comparison, 'Auto scale Overlay comparison').click(); w.flush();
  assert.equal(comparison.dataset.auto, 'false'); assert.equal(price.dataset.auto, 'true');
  w.find(comparison, 'Zoom Overlay comparison Y axis').click(); w.flush(); const axis = comparison.dataset.axis;
  w.get('prev').click(); w.flush(); assert.equal(comparison.dataset.axis, axis);
  w.get('layout').onchange({target:{value:'grid'}}); w.flush(); w.get('layout').onchange({target:{value:'compare'}}); w.flush();
  [price, comparison] = w.get('charts').children; assert.equal(comparison.dataset.axis, axis);
  const cursor = plotOf(comparison).children[1]; cursor.ondblclick(pointer(570,90,cursor)); w.flush();
  assert.equal(comparison.dataset.auto, 'true'); assert.equal(price.dataset.auto, 'true');
});

for (const bundle of JSON.parse(process.env.BTE_CHART_BUNDLES || '[]')) {
  test(`published offline bundle boots, renders and navigates: ${bundle}`, async () => {
    const html = fs.readFileSync(bundle, 'utf8');
    const tags = [...html.matchAll(/<script([^>]*)>([\s\S]*?)<\/script>/g)];
    const data = tags.find(tag => tag[1].includes('id="chart-data"'));
    const encoding = data[1].match(/data-encoding="([^"]+)"/)?.[1] || 'json';
    const w = workspace('unsupported', {encoded: data[2], encoding,
      scripts: tags.filter(tag => tag !== data).map(tag => tag[2])});
    await w.flushAsync();
    assert.equal(w.get('chart-loading').hidden, true, w.get('chart-loading').textContent);
    const expected = JSON.parse(fs.readFileSync(bundle.replace(/\.html$/, '.data.json'), 'utf8'));
    const lazyEquity = Object.getOwnPropertyDescriptor(w.loadedEvidence(), 'equity')?.get;
    assert.ok(w.get('charts').children.length >= 2);
    assert.match(w.get('run-context').textContent, /candles/);
    assert.match(w.get('status').textContent, /\d+–\d+ \/ \d+/);
    assert.ok(plotOf(w.get('charts').children[0]).children[0].context.fills.length > 0);
    assert.match(w.get('event-count').textContent, /\d+ \/ \d+ events/);
    await w.get('oldest').click(); await w.flushAsync(); assert.match(w.get('status').textContent, /^1–/);
    await w.get('latest').click(); await w.flushAsync();
    const price = w.get('charts').children.find(card => card.dataset.panel === 0), beforePan = price.dataset.axis;
    assert.equal(w.find(price, 'Auto scale Price').attributes['aria-pressed'], 'true');
    w.find(price, 'Auto scale Price').click(); await w.flushAsync();
    assert.equal(price.dataset.axis, beforePan); assert.equal(price.dataset.auto, 'false');
    const right = price.children.find(element => element.className === 'resize-right');
    right.onpointerdown(pointer(600, 100, right)); right.onpointermove(pointer(400, 100, right)); right.onpointerup(); await w.flushAsync();
    assert.equal(price.style.gridColumn, 'span 8', 'Right edge dragged left must decrease width in the published file');
    // The adapter does not perform CSS layout; reflect the resized DOM width for the next gesture.
    price.clientWidth = 400;
    right.onpointerdown(pointer(400, 100, right)); right.onpointermove(pointer(600, 100, right)); right.onpointerup(); await w.flushAsync();
    assert.equal(price.style.gridColumn, 'span 12', 'Right edge dragged right must increase width in the published file');
    price.clientWidth = 600;
    const bottom = price.children.find(element => element.className === 'resize-bottom'), initialHeight = parseFloat(price.style.height);
    bottom.onpointerdown(pointer(250, 200, bottom)); bottom.onpointermove(pointer(250, 230, bottom)); bottom.onpointerup(); await w.flushAsync();
    assert.equal(parseFloat(price.style.height), initialHeight + 30, 'Bottom edge dragged down must increase height in the published file');
    bottom.onpointerdown(pointer(250, 230, bottom)); bottom.onpointermove(pointer(250, 200, bottom)); bottom.onpointerup(); await w.flushAsync();
    assert.equal(parseFloat(price.style.height), initialHeight, 'Bottom edge dragged up must decrease height in the published file');
    assert.equal(price.dataset.volume, 'true');
    const panCursor = plotOf(price).children[1];
    panCursor.onpointerdown(pointer(250, 80, panCursor)); panCursor.onpointermove(pointer(302, 100, panCursor)); await w.flushAsync(); panCursor.onpointerup(pointer(302, 100, panCursor));
    assert.notEqual(price.dataset.axis, beforePan); assert.equal(new Set(w.get('charts').children.map(card => card.dataset.window)).size, 1);
    await w.get('undo-view').click(); await w.flushAsync();
    assert.equal(w.get('charts').children[0].dataset.axis, beforePan);
    await w.find(w.get('charts').children[0], 'Move Price down').click(); await w.flushAsync();
    assert.notEqual(w.get('charts').children[0].dataset.panel, 0);
    await w.get('undo-view').click(); await w.flushAsync(); assert.equal(w.get('charts').children[0].dataset.panel, 0);
    w.find(w.get('charts').children[0], 'Auto scale Price').click(); await w.flushAsync();
    assert.equal(w.get('charts').children[0].dataset.auto, 'true');
    const cursor = plotOf(w.get('charts').children[0]).children[1];
    cursor.onpointermove(pointer(250, 80, cursor)); await w.flushAsync();
    assert.match(w.get('tooltip-text').textContent, /UTC/);
    await w.get('export-csv').click(); assert.match(w.get('csv-preview').value, /open_utc/);
    await w.get('export-png').click(); assert.equal(w.get('export-dialog').open, true);
    w.get('export-dialog').close();
    const closed = expected.events.find(event => event.kind === 'close');
    if (closed) {
      const rowIndex = expected.events.indexOf(closed), entry = expected.events.slice(0, rowIndex).find(event => event.kind === 'open' && event.side === closed.side && (closed.trade_id == null || event.trade_id === closed.trade_id));
      assert.ok(entry, 'Real strategy evidence must contain the matching first entry');
      w.get('trades').children[0].children[rowIndex].onclick(); await w.flushAsync();
      assert.equal(w.get('trade-focus').hidden, false); assert.match(w.get('focus-title').textContent, /Closed/);
      const format = value => typeof value === 'number' ? new Intl.NumberFormat('en', {maximumFractionDigits:5}).format(value) : 'Not recorded';
      assert.equal(w.get('focus-entry').textContent, format(closed.position?.entry_price ?? entry.result?.entry_price ?? entry.price));
      assert.equal(w.get('focus-exit').textContent, format(closed.price)); assert.equal(w.get('focus-fees').textContent, format(closed.result?.total_fee));
      assert.equal(w.get('focus-pnl').textContent, format(closed.result?.profit));
      assert.equal(w.get('focus-stop').textContent, format(entry.stop ?? entry.result?.stop));
      assert.equal(w.get('focus-target').textContent, format(entry.target ?? entry.result?.target ?? closed.target));
      assert.ok(w.get('charts').children.every(card => card.dataset.focus === `${entry.bar}:${closed.bar}`));
      w.get('trade-focus-chart').click(); assert.equal(w.get('trade-dialog').open, false);
      await w.get('export-png').click(); assert.ok(w.created.filter(element => element.tagName === 'CANVAS').at(-1).context.texts.some(text => /Net PnL/.test(text)));
      w.get('export-dialog').close(); w.get('focus-clear').click(); await w.flushAsync(); assert.equal(w.get('trade-focus').hidden, true);
      const catalog = model.tradeIndex(expected.events), exits = catalog.trades.filter(trade => trade.exit);
      assert.equal(exits.length, expected.events.filter(event => event.kind === 'close').length);
      assert.equal(exits.filter(trade => !trade.entry).length, 0, 'Every exit in real strategy evidence must pair reliably');
      if (typeof expected.summary.closed_trades === 'number') assert.equal(exits.length, expected.summary.closed_trades);
    }
    if (lazyEquity) assert.equal(Object.getOwnPropertyDescriptor(w.loadedEvidence(), 'equity').get, lazyEquity, 'Display and CSV must use existing columns without rebuilding equity rows');
    const actual = w.loadedEvidence();
    if (lazyEquity) {
      // Lazy rows are constructed in the script VM; normalize their Array
      // prototypes for strict comparison to JSON parsed in the test realm.
      assert.deepEqual(Array.from(actual.equity, row => Array.from(row)), expected.equity);
      assert.deepEqual({...actual, equity: expected.equity}, expected, 'Offline decoding must preserve every candle, series, event and metric');
    } else assert.deepEqual(actual, expected, 'Offline decoding must preserve every candle, series, event and metric');
  });
}
