/* Standalone canvas workspace: shared time, independent panels, no dependencies. */
globalThis.startChartWorkspace = function (D) {
  'use strict';
  const M = globalThis.ChartViewModel, $ = id => document.getElementById(id), N = D.times.length;
  const decisionReview = D.decision_report ? globalThis.TradeDecisionReport : null;
  if (decisionReview) {
    document.documentElement.classList.add('ma-trade-report');
    const header = document.querySelector('.brand-heading');
    header.querySelector('.brand-mark').replaceWith($('magnal-report-brand').content.cloneNode(true));
    header.querySelector('.eyebrow').textContent = 'MAGNAL / BACKTEST';
    $('review-anchor').hidden = false;
  }
  const palette = ['#78b5ff', '#f5bf77', '#c3a6ff', '#65d4b1', '#f38da2', '#e4d17a', '#e79ad4', '#62d1e5'];
  const uiFont = '"Vazirmatn", "Segoe UI", sans-serif';
  const paint = {bg: '#0b101b', plot: '#101927', text: '#edf2fa', muted: '#a2b3c9', grid: '#28384b',
    green: '#56dbab', red: '#fb8396', accent: '#67d9c1', cursor: '#91a9c4', cursorBg: '#273b54', pinBg: '#204c46'};
  const colorProperties = {bg: '--bg', plot: '--plot', text: '--text', muted: '--muted', grid: '--grid',
    green: '--green', red: '--red', accent: '--accent', cursor: '--cursor', cursorBg: '--cursor-bg', pinBg: '--pin-bg'};
  const signalSeriesHelp = {
    active_stop: 'حد ضرر فعال معامله',
    profit_target: 'حد سود معامله',
    capital: 'سرمایه براساس تسویه‌های ثبت‌شده',
    equity: 'ارزش حساب با سود و زیان و هزینهٔ پوزیشن‌های باز',
    volume: 'حجم کل معامله‌شده در هر کندل',
    entry_score: 'تعداد شرایط برقرار برای ورود در این جهت',
    required_score: 'حداقل امتیاز لازم برای تأیید شکست',
    taker_buy_share_pct: 'درصد حجم خرید تهاجمی از کل حجم همان کندل',
    reference_40: 'مرجع ۴۰٪، آستانهٔ پیش‌فرض شورت',
    reference_50: 'مرجع ۵۰٪، نصف حجم از خرید تهاجمی',
    reference_60: 'مرجع ۶۰٪، آستانهٔ پیش‌فرض لانگ',
    buy_threshold: 'آستانهٔ تنظیم‌شدهٔ حجم برای این جهت',
    prior_normalized_atr_pct: 'نسبت ATR به قیمت بسته‌شدن کندل قبلی، بر حسب درصد',
    compression_threshold_pct: 'آستانهٔ فشردگی محاسبه‌شده از کندل‌های پیشین، بر حسب درصد',
    compression_streak: 'تعداد کندل‌های متوالی قبل از این کندل که هرکدام به آستانهٔ فشردگی خود رسیده‌اند',
    required_compression_bars: 'حداقل تعداد کندل‌های متوالی لازم برای تأیید فشردگی',
    box_width_atr_ratio: 'عرض باکس نسبت به بیشترین عرض مجاز',
    box_efficiency_ratio: 'جهت‌داری باکس نسبت به بیشترین مقدار مجاز',
    box_quality_limit: 'هر دو معیار باید روی این خط یا پایین‌تر باشند',
  };
  let offset = 0;
  const seriesOffsets = D.panels.map(panel => { const start = offset; offset += Object.keys(panel.series).length; return start; });
  const numberFormat = new Intl.NumberFormat('en', {maximumFractionDigits: 5});
  const axisFormats = new Map();
  const axisFont = '11px ' + uiFont;
  function axisFormat(step) {
    const digits = M.clamp(1 - Math.floor(Math.log10(step)), 2, 16);
    if (!axisFormats.has(digits)) axisFormats.set(digits, new Intl.NumberFormat('en', {maximumFractionDigits: digits}));
    return axisFormats.get(digits);
  }
  const num = v => M.finite(v) ? numberFormat.format(v) : 'N/A';
  const node = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
  const key = 'backtest-chart:view:v2:' + JSON.stringify([D.title, D.symbol, D.timeframe, D.panels.map(p => [p.title, Object.keys(p.series)])]);
  let saved = null, storageAvailable = true;
  try { saved = JSON.parse(localStorage.getItem(key)); } catch (_) { storageAvailable = false; }
  let prefs = M.preferences(saved, D.panels, N, __WINDOW__);
  if (!saved && innerWidth < 760) { prefs.sidebar = false; prefs.inspector = false; }
  let windowState = M.timeWindow(N, prefs.size, prefs.end, prefs.freePan), selected = M.clamp(windowState.end - 1, 0, Math.max(0, N - 1)), pinned = false;
  let scenes = [], frame = 0, dirty = true, detailDirty = true, eventPage = 0, eventQuery = '', eventKind = 'all', visibleEvents = false;
  let filteredEvents = [], drag = null, saveTimer = 0, toastTimer = 0;
  let exportURL = null;
  let focusMode = false, expandedScene = null, focusScroll = 0;
  let hover = null, hoverDirty = false, eventsDirty = false;
  let hoverEvent = null, hoverTimer = 0, tooltipHeld = false, tradeIndex = -1;
  let tooltipContent = '';
  let measuring = false, measurePoints = [], rangeCache = null;
  let focusedTrade = null, focusDetails = null, focusReturn = null, backdropPress = false;
  let tradeMarkerEvents = [];
  let focusPriceOverlays = false;
  const dirtyScenes = new Set(), inspectorRows = [];
  const viewHistory = [];
  const eventMap = new Map();
  const markerRadius = 8, markerSpacing = 19;
  const markerOffsets = [[0, 0], [0, -1], [0, 1], [-1, 0], [1, 0], [0, -2], [0, 2], [-1, -1], [1, -1], [-1, 1], [1, 1]];
  D.events.forEach(e => { if (!eventMap.has(e.bar)) eventMap.set(e.bar, []); eventMap.get(e.bar).push(e); });
  const reviewedSignals = D.signal_reviews || [];
  const signalMap = new Map(reviewedSignals.map(signal => [signal.bar, signal]));
  const retestMap = new Map(reviewedSignals.filter(signal => M.finite(signal.retest_bar))
    .map(signal => [signal.retest_bar, signal.bar]));
  const followThroughMap = new Map(reviewedSignals.filter(signal => M.finite(signal.follow_through_bar))
    .map(signal => [signal.follow_through_bar, signal.bar]));
  const scenarioLinks = [];
  let showRejectedSignals = true, showTradeLines = true, signalSide = 'all';
  const orderedEvents = [...D.events].sort((a, b) => a.bar - b.bar);
  const tradeCatalog = M.tradeIndex(D.events);
  const profitableExits = orderedEvents.filter(e => e.kind === 'close' && M.finite(e.result?.profit));
  const bestExit = profitableExits.reduce((best, e) => !best || e.result.profit > best.result.profit ? e : best, null);
  const worstExit = profitableExits.reduce((worst, e) => !worst || e.result.profit < worst.result.profit ? e : worst, null);
  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try { localStorage.setItem(key, JSON.stringify(prefs)); $('save-status').textContent = 'Display preferences saved on this device.'; }
      catch (_) { storageAvailable = false; $('save-status').textContent = 'Display preferences stay active for this session.'; }
    }, 250);
  }
  if (!storageAvailable) $('save-status').textContent = 'Display preferences stay active for this session.';
  function rememberView(label, timeline = false) {
    viewHistory.push({label, prefs: JSON.parse(JSON.stringify(prefs)), window: timeline ? {...windowState} : null, selected, pinned,
      measuring, measurePoints: measurePoints.map(p => ({...p})), focusedTrade, focusReturn});
    if (viewHistory.length > 20) viewHistory.shift(); updateUndo();
  }
  function updateUndo() {
    $('undo-view').disabled = !viewHistory.length;
    $('undo-view').title = viewHistory.length ? 'Undo: ' + viewHistory.at(-1).label : 'No display changes to undo';
  }
  function undoView() {
    const previous = viewHistory.pop(); if (!previous) return;
    prefs = M.preferences(previous.prefs, D.panels, N, __WINDOW__);
    if (previous.window) { windowState = previous.window; selected = previous.selected; pinned = previous.pinned; }
    else { prefs.size = windowState.size; prefs.end = windowState.end; }
    measuring = previous.measuring; measurePoints = previous.measurePoints;
    focusedTrade = previous.focusedTrade; focusReturn = previous.focusReturn;
    focusDetails = focusedTrade ? M.describeTrade(focusedTrade, D.times) : null;
    rebuild(); renderEvents(); updateUndo(); save(); toast('Restored: ' + previous.label);
  }
  function toast(text) { $('toast').textContent = text; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 2400); }
  function requestDraw(base = true, details = false, scene = null) {
    if (base) { if (scene) dirtyScenes.add(scene); else dirty = true; }
    detailDirty ||= details;
    if (!frame) frame = requestAnimationFrame(() => {
      frame = 0;
      if (dirty) { scenes.forEach(scene => drawBase(scene)); updateTimeline(); dirty = false; }
      else dirtyScenes.forEach(scene => { if (scenes.includes(scene)) drawBase(scene); });
      dirtyScenes.clear();
      if (hover && !drag && !tooltipHeld && hover.scene.geometry) {
        const hit = pointerAt(hover.scene, hover);
        if (hit.marker !== hover.marker) detailDirty = true;
        if (hit.marker !== hover.marker || hit.bar !== hover.bar || hit.value !== hover.value) hoverDirty = true;
        Object.assign(hover, hit);
        hover.scene.cursor.style.cursor = cursorForHit(hit, hover.scene.state);
        if (hit.zone !== 'value' && !hit.marker && !pinned && hit.bar >= 0 && hit.bar < N && selected !== hit.bar) { selected = hit.bar; detailDirty = true; }
      }
      scenes.forEach(scene => drawCursor(scene));
      if (detailDirty) { showDetails(); detailDirty = false; }
      if (hoverDirty) { showHover(); hoverDirty = false; }
      if (eventsDirty) renderEvents();
    });
  }
  const observer = new ResizeObserver(entries => {
    document.documentElement.style.setProperty('--toolbar-height', ($('toolbar').offsetHeight || 60) + 'px');
    if (!entries || entries.some(entry => entry.target === $('toolbar'))) requestDraw();
    else entries.forEach(entry => { const scene = scenes.find(s => s.wrap === entry.target); if (scene) requestDraw(true, false, scene); });
  });
  const visibility = typeof IntersectionObserver === 'function' ? new IntersectionObserver(entries => {
    entries.forEach(entry => {
      const scene = scenes.find(s => s.card === entry.target); if (!scene) return;
      scene.inView = entry.isIntersecting;
      if (scene.inView) requestDraw(true, false, scene);
      else if (hover?.scene === scene) clearHover();
    });
  }, {rootMargin: '200px 0px'}) : null;
  function applyWindow(next) {
    const bounded = M.timeWindow(N, next.size, next.end, prefs.freePan);
    if (bounded.start === windowState.start && bounded.end === windowState.end) return;
    const wasOutside = selected < windowState.start || selected >= windowState.end;
    windowState = bounded; prefs.size = windowState.size; prefs.end = windowState.end;
    if (!pinned && (selected < windowState.start || selected >= windowState.end)) {
      selected = M.clamp(windowState.end - 1, 0, N - 1); detailDirty = true;
    }
    if (wasOutside !== (selected < windowState.start || selected >= windowState.end)) detailDirty = true;
    requestDraw(true); if (visibleEvents) { eventPage = 0; eventsDirty = true; } save();
  }
  function navigate(amount) { applyWindow({...windowState, end: windowState.end + amount}); }
  function zoom(factor, anchor = .5) { applyWindow(M.zoomWindow(N, windowState, factor, anchor, prefs.freePan)); }
  function updateTimeline() {
    const w = windowState, actual = M.dataWindow(N, w);
    $('range').min = prefs.freePan && N ? 1 - w.size : 0;
    $('range').max = prefs.freePan ? Math.max(0, N - 1) : Math.max(0, N - w.size); $('range').value = w.start; $('window').value = w.size;
    $('status').textContent = N ? `${actual.start + 1}–${actual.end} / ${N}${actual.size < w.size ? ' · empty space' : ''}` : 'No candles';
    updateRangeStats();
  }
  function configureApp() {
    document.documentElement.dataset.theme = prefs.theme;
    $('theme').textContent = prefs.theme === 'light' ? '☾ Dark' : '☀ Light';
    $('theme').setAttribute('aria-label', prefs.theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme');
    $('theme').setAttribute('aria-pressed', String(prefs.theme === 'light'));
    if (typeof getComputedStyle === 'function') {
      const css = getComputedStyle(document.documentElement);
      Object.entries(colorProperties).forEach(([name, property]) => { paint[name] = css.getPropertyValue(property).trim() || paint[name]; });
      palette.forEach((_, i) => { palette[i] = css.getPropertyValue('--series-' + (i + 1)).trim() || palette[i]; });
    }
    $('sidebar').hidden = !prefs.sidebar; $('inspector').hidden = !prefs.inspector;
    $('app').classList.toggle('no-sidebar', !prefs.sidebar); $('app').classList.toggle('no-inspector', !prefs.inspector);
    $('toggle-sidebar').setAttribute('aria-pressed', String(prefs.sidebar)); $('toggle-inspector').setAttribute('aria-pressed', String(prefs.inspector));
    $('layout').value = prefs.layout; $('markers').checked = prefs.markers; $('compare-scale').value = prefs.compareScale; $('compare-price').checked = prefs.comparePrice;
    $('compare-controls').hidden = prefs.layout !== 'compare'; $('workspace-width').value = String(prefs.width);
    $('charts').style.width = prefs.width ? prefs.width + 'px' : '100%';
    $('crosshair').setAttribute('aria-pressed', String(prefs.crosshair));
    $('free-pan').setAttribute('aria-pressed', String(prefs.freePan));
    $('price-volume').setAttribute('aria-pressed', String(prefs.priceVolume));
    $('range-stats').setAttribute('aria-pressed', String(prefs.rangeStats)); updateRangeStats(); updateMeasurement();
    updateTradeFocus();
  }
  function sourceLines(index) {
    const panel = D.panels[index];
    const scoreColors = {long_exit_score: palette[0], short_exit_score: palette[1],
      entry_score: paint.muted, exit_score: palette[2]};
    return Object.entries(panel.series).map(([name, values], i) => ({name, values,
      color: (panel.trade_scores && scoreColors[name.replace(/_threshold$/, '')]) ||
        (/stop|drawdown|short_entry_score/i.test(name) ? paint.red :
        /target|profit|^equity$|long_entry_score/i.test(name) ? paint.green : palette[(seriesOffsets[index] + i) % palette.length]),
      style: panel.series_styles?.[name] || (D.comparison && name.startsWith('short_') ? 'dashed' : 'line'),
      source: index, key: name}));
  }
  function enabledLines(lines) { return lines.filter(line => !prefs.panels[line.source].hidden.includes(line.key) &&
    (showTradeLines || !/(^|_)(active_stop|profit_target)$/.test(line.key)) &&
    (!D.comparison || !/^(long|short)_/.test(line.key) || matchSignalSide(line.key.split('_', 1)[0]))); }
  function comparisonLines() {
    const lines = [];
    if (prefs.comparePrice) {
      lines.push({name: 'Closing price', key: '__close__', values: D.candles.close, source: 0, color: paint.text, priceLine: true});
      sourceLines(0).forEach(line => lines.push({...line, name: 'Price · ' + line.name}));
    }
    D.panels.forEach((panel, i) => {
      if (i > 0 && prefs.panels[i].visible) sourceLines(i).forEach(line => lines.push({...line, name: panel.title + ' · ' + line.name}));
    });
    return lines;
  }
  function activeSceneLines(scene) {
    return decisionReview && focusedTrade && scene.price && !focusPriceOverlays ? [] : enabledLines(scene.lines);
  }
  function makeButton(text, label, click) { const b = node('button', text); b.type = 'button'; b.setAttribute('aria-label', label); b.onclick = click; return b; }
  function restorePanel() {
    if (!expandedScene) return;
    const scene = expandedScene; expandedScene = null;
    scene.card.classList.remove('panel-expanded'); document.body.classList.remove('panel-focus');
    scene.expandButton.textContent = '⛶'; scene.expandButton.setAttribute('aria-label', 'Maximize ' + scene.definition.title);
    scene.expandButton.setAttribute('aria-pressed', 'false'); scene.expandButton.focus({preventScroll: true}); requestDraw();
  }
  function maximizePanel(scene) {
    if (expandedScene === scene) { restorePanel(); return; }
    restorePanel(); expandedScene = scene;
    scene.card.classList.add('panel-expanded'); document.body.classList.add('panel-focus');
    scene.expandButton.textContent = 'Restore'; scene.expandButton.setAttribute('aria-label', 'Restore ' + scene.definition.title);
    scene.expandButton.setAttribute('aria-pressed', 'true'); $('tooltip').hidden = true; requestDraw();
  }
  function setFocusMode(enabled) {
    if (enabled === focusMode) return;
    if (enabled) focusScroll = scrollY;
    focusMode = enabled; document.body.classList.toggle('workspace-focus', enabled);
    $('fullscreen').textContent = enabled ? 'Exit full screen' : 'Full screen';
    $('fullscreen').setAttribute('aria-pressed', String(enabled));
    scrollTo(0, enabled ? 0 : focusScroll); requestDraw();
  }
  async function exitFullscreen() {
    restorePanel(); setFocusMode(false);
    if (document.fullscreenElement && document.exitFullscreen) {
      try { await document.exitFullscreen(); } catch (_) { /* Page view is already restored. */ }
    }
  }
  function setPanelSpan(scene, span) {
    scene.state.span = span; scene.state.manualWidth = true;
    scene.card.style.gridColumn = 'span ' + span; scene.card.style.setProperty('--panel-span', span);
    scene.card.classList.add('width-adjusted');
  }
  function updateAuto(scene) {
    scene.autoButton.textContent = scene.state.auto ? 'Auto: on' : 'Auto: off';
    scene.autoButton.setAttribute('aria-pressed', String(scene.state.auto));
    scene.autoButton.title = scene.state.auto ? 'System fits the visible values · switch off for manual Y control' : 'Manual Y scale · switch on to fit visible values automatically';
    scene.yButtons.forEach(button => { button.disabled = scene.state.auto; });
    scene.card.dataset.auto = String(scene.state.auto);
  }
  function setAuto(scene, auto) {
    if (scene.state.auto === auto) return;
    rememberView(auto ? 'Enable Auto scale' : 'Disable Auto scale');
    if (!auto) {
      drawBase(scene, true);
      if (scene.geometry) scene.state.axis = {...scene.geometry.range, scale: scene.state.scale};
    } else { scene.state.axis = null; scene.state.scale = 1; scene.state.shift = 0; }
    scene.state.auto = auto; updateAuto(scene); requestDraw(true, false, scene); save();
  }
  function changeScale(scene, factor) {
    if (scene.state.auto) return;
    rememberView('Y axis'); scene.state.scale = M.clamp(scene.state.scale * factor, .2, 8);
    requestDraw(true, false, scene); save();
  }
  function movePanel(index, target, after = false) {
    if (expandedScene || index === target) return;
    const order = prefs.order.filter(id => id !== index), position = order.indexOf(target);
    if (position < 0) return;
    order.splice(position + Number(after), 0, index);
    if (order.every((id, i) => id === prefs.order[i])) return;
    rememberView('Panel order'); prefs.order = order; rebuild(); save();
  }
  function movePanelStep(index, direction, renderedOnly = false) {
    const order = prefs.order.filter(id => renderedOnly ? scenes.some(scene => scene.index === id) : id !== 'compare' || prefs.layout === 'compare');
    const i = order.indexOf(index), target = order[i + direction];
    if (target != null) movePanel(index, target, direction > 0);
  }
  function reorderHandle(scene) {
    const handle = makeButton('⠿', 'Reorder ' + scene.definition.title, () => {});
    handle.className = 'reorder-handle'; handle.title = 'Drag to reorder · or use ↑ / ↓';
    let target = null, after = false;
    const clear = () => { scenes.forEach(s => s.card.classList.remove('drop-before', 'drop-after', 'reordering')); target = null; handle.onpointermove = null; };
    handle.onpointerdown = e => {
      if (e.button !== 0 || expandedScene) return;
      e.preventDefault(); handle.setPointerCapture(e.pointerId); scene.card.classList.add('reordering');
      handle.onpointermove = event => {
        scenes.forEach(s => s.card.classList.remove('drop-before', 'drop-after')); target = null;
        for (const candidate of scenes) {
          if (candidate === scene) continue;
          const box = candidate.card.getBoundingClientRect();
          if (event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom) {
            target = candidate; after = event.clientY >= (box.top + box.bottom) / 2;
            candidate.card.classList.add(after ? 'drop-after' : 'drop-before'); break;
          }
        }
      };
    };
    handle.onpointerup = () => { const destination = target; clear(); if (destination) movePanel(scene.index, destination.index, after); };
    handle.onpointercancel = clear; handle.onlostpointercapture = clear;
    handle.onkeydown = e => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
        e.preventDefault(); e.stopPropagation(); movePanelStep(scene.index, e.key === 'ArrowUp' ? -1 : 1, true);
        scenes.find(s => s.index === scene.index)?.reorderButton.focus({preventScroll: true});
      }
    };
    return handle;
  }
  function makeScene(index, definition, state, lines, price = false, comparison = false) {
    const card = node('section', null, 'chart-card'); card.dataset.panel = index;
    card.style.height = state.height + 'px'; card.style.gridColumn = 'span ' + state.span;
    card.style.setProperty('--panel-span', state.span); card.classList.toggle('width-adjusted', state.manualWidth);
    const heading = node('div', null, 'panel-header'), icon = node('span', price ? '↗' : comparison ? '≋' : index === 1 ? '◈' : '∿', 'panel-icon');
    icon.setAttribute('aria-hidden', 'true'); heading.append(icon, node('h3', definition.title));
    const tools = node('div', null, 'panel-tools');
    const width = node('select'); width.setAttribute('aria-label', definition.title + ' width');
    [[12, '100%'], [8, '67%'], [6, '50%'], [4, '33%']].forEach(([v, text]) => { const o = node('option', text); o.value = v; width.appendChild(o); }); width.value = state.span;
    width.onchange = () => { rememberView('Panel width'); setPanelSpan(scene, Number(width.value)); requestDraw(true, false, scene); save(); };
    const height = node('input'); height.type = 'number'; height.min = 180; height.max = 1200; height.step = 20; height.value = state.height;
    height.setAttribute('aria-label', definition.title + ' height'); height.title = 'Panel height in pixels';
    const changeHeight = () => {
      const next = M.clamp(Number(height.value) || 240, 180, 1200);
      if (next !== state.height) rememberView('Panel height');
      state.height = next; height.value = next; card.style.height = next + 'px'; requestDraw(true, false, scene); save();
    };
    height.onchange = changeHeight;
    height.oninput = () => { if (Number(height.value) >= 180 && Number(height.value) <= 1200) changeHeight(); };
    const advanced = node('div', null, 'panel-advanced'), widthLabel = node('label', 'Width '), heightLabel = node('label', 'Height ');
    widthLabel.appendChild(width); heightLabel.appendChild(height);
    advanced.id = 'settings-' + index;
    const yButtons = [makeButton('−Y', 'Expand ' + definition.title + ' Y axis', () => changeScale(scene, 1 / 1.3)),
      makeButton('+Y', 'Zoom ' + definition.title + ' Y axis', () => changeScale(scene, 1.3))];
    advanced.append(widthLabel, heightLabel, ...yButtons);
    const settings = makeButton('Settings', 'Settings for ' + definition.title, () => {
      const opened = !card.classList.contains('controls-open'); card.classList.toggle('controls-open', opened);
      settings.setAttribute('aria-expanded', String(opened)); requestDraw(true, false, scene);
    });
    settings.setAttribute('aria-expanded', 'false'); settings.setAttribute('aria-controls', advanced.id);
    const autoButton = makeButton('Auto', 'Auto scale ' + definition.title, () => setAuto(scene, !state.auto));
    tools.append(settings, autoButton);
    if (!comparison) tools.appendChild(makeButton('×', 'Hide ' + definition.title, () => { rememberView('Hide ' + definition.title); state.visible = false; rebuild(); save(); }));
    heading.appendChild(tools); card.appendChild(heading);
    card.appendChild(advanced);
    const legend = node('div', null, 'legend');
    lines.forEach(line => {
      const b = makeButton(line.name.replaceAll('_', ' '), 'Toggle ' + line.name, () => {
        rememberView('Toggle ' + line.name);
        const hidden = prefs.panels[line.source].hidden;
        if (hidden.includes(line.key)) hidden.splice(hidden.indexOf(line.key), 1); else hidden.push(line.key);
        document.querySelectorAll('.legend button').forEach(button => {
          button.setAttribute('aria-pressed', String(!prefs.panels[Number(button.dataset.source)].hidden.includes(button.dataset.series)));
        });
        scenes.filter(s => s.lines.some(l => l.source === line.source && l.key === line.key)).forEach(s => requestDraw(true, false, s)); save();
      });
      b.dataset.source = line.source; b.dataset.series = line.key;
      b.dataset.style = line.style || 'line';
      const help = D.comparison && signalSeriesHelp[line.key.replace(/^(long|short)_/, '')];
      if (typeof help === 'string') b.title = help;
      b.style.setProperty('--line-color', line.color); b.setAttribute('aria-pressed', String(!prefs.panels[line.source].hidden.includes(line.key))); legend.appendChild(b);
    }); card.appendChild(legend);
    if (price || definition.trade_scores) {
      const guide = node('span', null, 'execution-key');
      guide.dir = 'rtl'; guide.lang = 'fa'; guide.hidden = !prefs.markers || !D.events.length;
      for (const [label, icon, variant] of [['ورود', '▲', ''], ['خروج', '×', ''], ['لانگ', '●', ' long'], ['شورت', '●', ' short']]) {
        const item = node('span', null, 'execution-key-item' + variant);
        const shape = node('b', icon); shape.setAttribute('aria-hidden', 'true');
        item.append(shape, node('span', label)); guide.appendChild(item);
      }
      legend.appendChild(guide);
    }
    const description = comparison
      ? (prefs.compareScale === 'normalized' ? 'Normalized 0–100 · each line uses its visible range · inspector shows raw values' : 'Raw values · one shared Y axis · use lines with comparable units')
      : definition.description;
    if (description) {
      const subtitle = node('p', description, 'panel-subtitle');
      subtitle.dir = 'auto';
      card.appendChild(subtitle);
    }
    const wrap = node('div', null, 'plot-wrap'), canvas = node('canvas'), cursor = node('canvas', null, 'crosshair');
    cursor.setAttribute('aria-label', definition.title + ' chart'); cursor.tabIndex = 0; wrap.append(canvas, cursor); card.appendChild(wrap);
    const axisHint = node('div', null, 'axis-hint'); axisHint.hidden = true; wrap.appendChild(axisHint);
    const timeBand = node('div', null, 'axis-band axis-band-time'), valueBand = node('div', null, 'axis-band axis-band-value');
    wrap.append(timeBand, valueBand);
    const bottom = node('div', '↕', 'resize-bottom'), right = node('div', '↔', 'resize-right'), corner = node('div', '⤢', 'resize-corner');
    bottom.title = '↕ Drag down to increase panel height; up to decrease'; right.title = '↔ Drag right to increase panel width; left to decrease'; corner.title = '⤢ Drag down / right to increase height / width';
    [bottom, right].forEach((handle, i) => { handle.tabIndex = 0; handle.setAttribute('role', 'separator'); handle.setAttribute('aria-orientation', i ? 'vertical' : 'horizontal'); handle.setAttribute('aria-label', 'Resize ' + definition.title + (i ? ' width' : ' height')); });
    card.append(bottom, right, corner);
    const scene = {index, definition, state, lines, price, comparison, card, wrap, canvas, cursor, axisHint, inView: !visibility,
      ctx: canvas.getContext('2d'), overlay: cursor.getContext('2d'), geometry: null, rangeCache: null, autoButton, yButtons};
    updateAuto(scene);
    scene.reorderButton = reorderHandle(scene); heading.insertBefore(scene.reorderButton, heading.firstChild);
    advanced.append(makeButton('↑', 'Move ' + definition.title + ' up', () => movePanelStep(index, -1, true)),
      makeButton('↓', 'Move ' + definition.title + ' down', () => movePanelStep(index, 1, true)));
    scene.expandButton = makeButton('⛶', 'Maximize ' + definition.title, () => maximizePanel(scene));
    scene.expandButton.title = 'Maximize this panel · Esc to restore'; scene.expandButton.setAttribute('aria-pressed', 'false');
    tools.insertBefore(scene.expandButton, tools.firstChild);
    scenes.push(scene); $('charts').appendChild(card); observer.observe(wrap); if (visibility) visibility.observe(card);
    bottom.onpointerdown = e => startResize(e, scene, 'height', height, width);
    right.onpointerdown = e => startResize(e, scene, 'width', height, width);
    corner.onpointerdown = e => startResize(e, scene, 'both', height, width);
    bottom.onkeydown = e => resizeKey(e, scene, 'height', height, width);
    right.onkeydown = e => resizeKey(e, scene, 'width', height, width);
    cursor.onpointerdown = e => {
      if (e.button !== 0 || !scene.geometry || !N) return;
      const hit = pointerAt(scene, e), type = hit.zone === 'value' ? 'axis' : hit.zone === 'time' ? 'time' : 'pan';
      if (type === 'axis' && state.auto) { clearHover(); toast('Switch Auto off on this panel to adjust its Y axis.'); return; }
      if (type === 'axis') rememberView('Y axis drag');
      drag = {type, scene, x: e.clientX, y: e.clientY, end: windowState.end, window: {...windowState},
        range: {...scene.geometry.range},
        anchor: M.clamp((hit.x - scene.geometry.left) / (scene.geometry.right - scene.geometry.left), 0, 1), scale: state.scale, shift: state.shift, moved: false};
      cursor.setPointerCapture(e.pointerId); $('tooltip').hidden = true;
    };
    cursor.onpointermove = e => {
      if (!scene.geometry || !N) return;
      if (drag?.scene === scene) {
        if (!drag.moved && Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 4) {
          if (drag.type === 'pan') rememberView('Pan chart', true);
          drag.moved = true;
        }
        if (!drag.moved) return;
        if (drag.type === 'pan') {
          if (prefs.freePan && !state.auto) {
            const shift = (e.clientY - drag.y) / (scene.geometry.bottom - scene.geometry.top) * (drag.range.hi - drag.range.lo);
            state.axis = {lo: drag.range.lo + shift, hi: drag.range.hi + shift, scale: drag.scale};
            requestDraw(true, false, scene);
          }
          applyWindow({...drag.window, end: drag.end - (e.clientX - drag.x) / (scene.geometry.right - scene.geometry.left) * drag.window.size});
        }
        else if (drag.type === 'time') applyWindow(M.dragTimeWindow(N, drag.window, e.clientX - drag.x, scene.geometry.right - scene.geometry.left, drag.anchor, prefs.freePan));
        else if (drag.type === 'axis') { state.scale = M.clamp(drag.scale * Math.exp((drag.y - e.clientY) / 180), .2, 8); requestDraw(true, false, scene); }
        return;
      }
      const hit = pointerAt(scene, e);
      clearTimeout(hoverTimer); tooltipHeld = false;
      if (hover?.scene !== scene) clearHover();
      if (hover?.marker !== hit.marker) detailDirty = true;
      hover = {scene, ...hit, clientX: e.clientX, clientY: e.clientY}; hoverDirty = true;
      wrap.dataset.zone = hit.zone; cursor.style.cursor = cursorForHit(hit, state);
      axisHint.hidden = hit.zone === 'plot'; axisHint.dataset.zone = hit.zone;
      axisHint.textContent = hit.zone === 'time' ? '← Enlarge · reduce →' : state.auto ? 'Auto on · switch off for manual Y' : '↑ Enlarge · reduce ↓';
      if (hit.zone !== 'value' && !hit.marker && !pinned && hit.bar >= 0 && hit.bar < N && hit.bar !== selected) { selected = hit.bar; detailDirty = true; }
      requestDraw(false);
    };
    cursor.onpointerup = e => {
      if (drag?.scene !== scene) return;
      const hit = pointerAt(scene, e);
      const marker = !drag.moved && drag.type === 'pan' ? hit.marker : null;
      if (!marker && !drag.moved && drag.type === 'pan' && hit.bar >= 0 && hit.bar < N) {
        selected = hit.bar;
        if (measuring && scene.price) {
          rememberView('Price measurement'); measurePoints.push({bar: hit.bar, value: hit.value});
          if (measurePoints.length === 2) measuring = false;
          pinned = true; updateMeasurement();
        } else {
          pinned = !pinned;
        }
        requestDraw(false, true); renderEvents();
      }
      drag = null;
      const box = cursor.getBoundingClientRect();
      if (e.clientX >= box.left && e.clientX <= box.right && e.clientY >= box.top && e.clientY <= box.bottom) cursor.onpointermove(e);
      else clearHover();
      if (marker?.signal) selectSignal(marker.signal.bar);
      else if (marker?.event) openTrade(marker.event, marker.events);
      save();
    };
    cursor.onpointercancel = () => { drag = null; clearHover(); save(); };
    cursor.onlostpointercapture = () => { if (drag?.scene === scene) { drag = null; clearHover(); save(); } };
    cursor.onpointerleave = () => {
      if (drag) return;
      if (hoverEvent) { clearTimeout(hoverTimer); hoverTimer = setTimeout(() => { if (!tooltipHeld) clearHover(); }, 280); }
      else clearHover();
    };
    cursor.ondblclick = e => { if (!scene.geometry) return; const hit = pointerAt(scene, e); if (hit.zone === 'value') setAuto(scene, true); };
    cursor.addEventListener('wheel', e => {
      e.preventDefault(); const box = cursor.getBoundingClientRect(), g = scene.geometry; if (!g) return;
      if (e.clientX - box.left >= g.right || e.shiftKey) changeScale(scene, e.deltaY > 0 ? .8 : 1.25);
      else zoom(e.deltaY > 0 ? 1.25 : .8, M.clamp((e.clientX - box.left - g.left) / (g.right - g.left), 0, 1));
    }, {passive: false});
  }
  function resizeKey(e, scene, mode, heightInput, widthInput) {
    if (expandedScene === scene) return;
    const direction = mode === 'height' ? e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0 : e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!direction) return; e.preventDefault(); e.stopPropagation(); rememberView('Resize ' + scene.definition.title);
    if (mode === 'height') { scene.state.height = M.clamp(scene.state.height + direction * 20, 180, 1200); heightInput.value = scene.state.height; scene.card.style.height = scene.state.height + 'px'; }
    else { const spans = [4, 6, 8, 12]; setPanelSpan(scene, spans[M.clamp(spans.indexOf(scene.state.span) + direction, 0, 3)]); widthInput.value = scene.state.span; }
    requestDraw(true, false, scene); save();
  }
  function startResize(e, scene, mode, heightInput, widthInput) {
    if (e.button !== 0 || expandedScene === scene) return;
    clearHover();
    rememberView('Resize ' + scene.definition.title);
    scene.card.classList.add('resizing');
    e.preventDefault(); const handle = e.currentTarget, initial = {x: e.clientX, y: e.clientY, height: scene.state.height, width: scene.card.clientWidth};
    const grid = $('charts').clientWidth; handle.setPointerCapture(e.pointerId);
    handle.onpointermove = event => {
      if (mode !== 'width') { scene.state.height = Math.round(M.clamp(initial.height + event.clientY - initial.y, 180, 1200)); scene.card.style.height = scene.state.height + 'px'; heightInput.value = scene.state.height; }
      if (mode !== 'height') {
        const pixels = initial.width + event.clientX - initial.x, raw = pixels * 12 / grid;
        const span = [4, 6, 8, 12].reduce((a, b) => Math.abs(b - raw) < Math.abs(a - raw) ? b : a);
        setPanelSpan(scene, span); widthInput.value = span;
      }
      requestDraw(true, false, scene);
    };
    const done = () => { handle.onpointermove = null; scene.card.classList.remove('resizing'); save(); };
    handle.onpointerup = done; handle.onpointercancel = done; handle.onlostpointercapture = done;
  }
  function rebuild() {
    clearHover(); drag = null; dirtyScenes.clear(); if (visibility) visibility.disconnect();
    restorePanel();
    observer.disconnect(); scenes = []; $('charts').replaceChildren(); $('panel-controls').replaceChildren(); configureApp(); observer.observe($('toolbar'));
    prefs.order.forEach(i => {
      if (i === 'compare') {
        if (prefs.layout === 'compare') {
          const lines = comparisonLines();
          if (lines.length) makeScene('compare', {title: 'Overlay comparison', limits: prefs.compareScale === 'normalized' ? [0, 100] : null}, prefs.compare, lines, false, true);
        }
        return;
      }
      const panel = D.panels[i];
      const option = node('label', null, 'panel-option'), input = node('input'); input.type = 'checkbox'; input.checked = prefs.panels[i].visible;
      input.setAttribute('aria-label', 'Show ' + panel.title); input.onchange = () => { rememberView('Panel visibility'); prefs.panels[i].visible = input.checked; rebuild(); save(); };
      option.append(input, node('span', panel.title));
      const row = node('div', null, 'panel-order-row'); row.appendChild(option);
      [-1, 1].forEach(direction => {
        const button = makeButton(direction < 0 ? '↑' : '↓', 'Move ' + panel.title + (direction < 0 ? ' up' : ' down'), () => movePanelStep(i, direction));
        const order = prefs.order.filter(id => id !== 'compare' || prefs.layout === 'compare'), position = order.indexOf(i) + direction;
        button.disabled = position < 0 || position >= order.length;
        row.appendChild(button);
      }); $('panel-controls').appendChild(row);
      if (prefs.panels[i].visible && (prefs.layout !== 'compare' || i === 0)) makeScene(i, panel, prefs.panels[i], sourceLines(i), i === 0);
    });
    $('empty').hidden = scenes.length !== 0; requestDraw(true, true);
  }
  function surface(canvas, ctx, width, height) {
    const dpr = Math.min(devicePixelRatio || 1, 3), w = Math.max(1, Math.round(width * dpr)), h = Math.max(1, Math.round(height * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, width, height);
  }
  function drawFillMarker(ctx, kind, color, x, y) {
    ctx.fillStyle = paint.plot; ctx.strokeStyle = paint.bg; ctx.lineWidth = 4;
    ctx.beginPath(); ctx.arc(x, y, markerRadius, 0, Math.PI * 2); ctx.stroke(); ctx.fill();
    ctx.strokeStyle = ctx.fillStyle = color; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.beginPath();
    if (kind === 'open') {
      ctx.moveTo(x, y - 5); ctx.lineTo(x - 4.5, y + 3.5); ctx.lineTo(x + 4.5, y + 3.5); ctx.closePath(); ctx.fill();
    } else if (kind === 'close') {
      ctx.lineWidth = 2; ctx.moveTo(x - 3.5, y - 3.5); ctx.lineTo(x + 3.5, y + 3.5);
      ctx.moveTo(x + 3.5, y - 3.5); ctx.lineTo(x - 3.5, y + 3.5); ctx.stroke();
    } else {
      ctx.arc(x, y, 2.5, 0, Math.PI * 2); ctx.fill();
    }
  }
  function drawExecutions(scene, executions, position) {
    const {ctx, geometry: g} = scene;
    const occupied = new Map(), markers = [];
    const bucket = (col, row) => `${col},${row}`;
    const collision = (x, y) => {
      const col = Math.floor(x / markerSpacing), row = Math.floor(y / markerSpacing);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        for (const item of occupied.get(bucket(col + dx, row + dy)) || []) {
          if (Math.hypot(item.x - x, item.y - y) < markerSpacing) return item;
        }
      }
      return null;
    };
    for (const event of executions) {
      if (!matchSignalSide(event.side)) continue;
      const originX = g.px(event.bar), {y: originY, top = g.top, bottom = g.bottom} = position(event);
      if (!M.finite(originY) || originY < top || originY > bottom) continue;
      let blockedBy = null;
      for (const [dx, dy] of markerOffsets) {
        const x = M.clamp(originX + dx * markerSpacing, g.left + markerRadius, Math.max(g.left + markerRadius, g.right - markerRadius));
        const y = M.clamp(originY + dy * markerSpacing, top + markerRadius, Math.max(top + markerRadius, bottom - markerRadius));
        const blocker = collision(x, y);
        if (blocker) { blockedBy ||= blocker; continue; }
        const marker = {x, y, originX, originY, event, events: [event]};
        const key = bucket(Math.floor(x / markerSpacing), Math.floor(y / markerSpacing));
        if (!occupied.has(key)) occupied.set(key, []);
        occupied.get(key).push(marker); markers.push(marker);
        blockedBy = null;
        break;
      }
      if (blockedBy) blockedBy.events.push(event);
    }
    for (const marker of markers) {
      const {x, y, originX, originY, event} = marker;
      if (Math.hypot(originX - x, originY - y) < 1) continue;
      ctx.strokeStyle = event.side === 'long' ? paint.green : paint.red; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(originX, originY); ctx.lineTo(x, y); ctx.stroke();
    }
    let nextLabelX = g.left;
    ctx.font = '11px ' + uiFont;
    for (const marker of markers) {
      const {x, y, events} = marker;
      if (focusedTrade) marker.event = events.find(fill => tradeCatalog.byEvent.get(fill) === focusedTrade) || marker.event;
      const {event} = marker;
      const color = event.side === 'long' ? paint.green : paint.red;
      if (focusedTrade && events.some(fill => tradeCatalog.byEvent.get(fill) === focusedTrade)) {
        ctx.strokeStyle = paint.text; ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.arc(x, y, markerRadius + 3, 0, Math.PI * 2); ctx.stroke();
      }
      drawFillMarker(ctx, event.kind, color, x, y);
      scene.markerTargets.push(marker);
      const score = event.decision?.score;
      if (events.length > 1) {
        const label = '+' + (events.length - 1), width = 8 + label.length * 7;
        const left = x + markerRadius + width + 2 < g.right ? x + markerRadius - 2 : x - markerRadius - width + 2;
        const top = M.clamp(y - 16, g.top, Math.max(g.top, g.bottom - 14));
        ctx.fillStyle = paint.plot; ctx.fillRect(left, top, width, 14);
        ctx.strokeStyle = paint.cursor; ctx.lineWidth = 1; ctx.strokeRect(left, top, width, 14);
        ctx.fillStyle = paint.text;
        ctx.fillText(label, left + 4, top + 11);
      } else if (scene.definition.trade_scores && M.finite(score)) {
        const label = num(score);
        const width = label.length * 7;
        const labelX = x + 11 + width < g.right ? x + 11 : x - 11 - width;
        const nearby = collision(labelX + width / 2, y + 4);
        if (labelX >= nextLabelX && (!nearby || nearby === marker)) {
          ctx.fillStyle = color;
          ctx.fillText(label, labelX, y + 4);
          nextLabelX = labelX + width + 10;
        }
      }
    }
  }
  function drawBase(scene, force = false) {
    if (!force && !scene.inView) return;
    const W = scene.wrap.clientWidth, H = scene.wrap.clientHeight; if (!W || !H || !N) return;
    const {start, end, size} = windowState, ctx = scene.ctx;
    const actual = M.dataWindow(N, windowState);
    surface(scene.canvas, ctx, W, H); ctx.fillStyle = paint.plot; ctx.fillRect(0, 0, W, H);
    const lines = activeSceneLines(scene), normalized = scene.comparison && prefs.compareScale === 'normalized';
    const focusLevels = scene.price && focusDetails ? [focusDetails.entryPrice, focusDetails.exitPrice, focusDetails.initialStop, focusDetails.exitStop, focusDetails.target].filter(M.finite) : [];
    const focusVisible = focusDetails && (focusDetails.entryBar ?? focusDetails.exitBar) < end && focusDetails.endBar >= start;
    const scoreFills = !!scene.definition.trade_scores && prefs.markers;
    const priceFills = scene.price && prefs.markers;
    const signature = JSON.stringify([lines.map(line => [line.source, line.key]), focusVisible ? focusLevels : [], scoreFills, priceFills]);
    if (!scene.rangeCache || scene.rangeCache.start !== start || scene.rangeCache.end !== end || scene.rangeCache.signature !== signature) {
      const ranges = new Map();
      if (normalized) lines.forEach(line => ranges.set(line, M.extent([line.values], start, end)));
      const rawRange = normalized ? {lo: 0, hi: 100} : M.extent([...lines.map(l => l.values), ...(scene.price ? [D.candles.low, D.candles.high] : [])], start, end);
      if (focusVisible) focusLevels.forEach(value => { rawRange.lo = Math.min(rawRange.lo, value); rawRange.hi = Math.max(rawRange.hi, value); });
      const fills = [];
      let showRules = false;
      if (scoreFills || priceFills) for (let i = actual.start; i < actual.end; i++) for (const event of eventMap.get(i) || []) {
        if (priceFills) {
          if (!M.finite(event.price)) continue;
          fills.push(event);
          rawRange.lo = Math.min(rawRange.lo, event.price);
          rawRange.hi = Math.max(rawRange.hi, event.price);
          continue;
        }
        if (event.kind !== 'open' && event.kind !== 'close') continue;
        fills.push(event);
        const score = event.decision?.score;
        if (M.finite(score)) {
          rawRange.lo = Math.min(rawRange.lo, score);
          rawRange.hi = Math.max(rawRange.hi, score);
        } else showRules = true;
      }
      let volumeMax = 0;
      if (scene.price) for (let i = actual.start; i < actual.end; i++) {
        const volume = D.candles.volume?.[i]; if (M.finite(volume)) volumeMax = Math.max(volumeMax, volume);
      }
      scene.rangeCache = {start, end, signature, ranges, rawRange, volumeMax, fills, showRules};
    }
    const {ranges, rawRange, fills, showRules} = scene.rangeCache;
    const range = !scene.state.auto && scene.state.axis ? M.manualAxis(scene.state.axis, scene.state.scale) : M.axisRange(normalized ? {lo: 0, hi: 100} : rawRange, scene.state.auto ? 1 : scene.state.scale, scene.state.auto ? 0 : scene.state.shift, scene.definition.limits);
    if (!scene.state.auto && !scene.state.axis) scene.state.axis = {...range, scale: scene.state.scale};
    updateAuto(scene);
    const left = 12, top = 9, bottom = Math.max(top + 1, H - 27);
    const valueBottom = showRules ? Math.max(top + 1, bottom - 30) : bottom;
    const tickStep = (range.hi - range.lo) / 4;
    const tickFormat = axisFormat(tickStep);
    const pointerFormat = axisFormat((range.hi - range.lo) / (valueBottom - top));
    const tickValues = [range.lo, range.lo + tickStep, range.lo + 2 * tickStep, range.hi - tickStep, range.hi];
    ctx.font = axisFont;
    const textWidth = text => ctx.measureText(text)?.width || 0;
    const integerWidth = Math.max(...[range.lo, range.hi].map(value => textWidth((value < 0 ? '-' : '') + Math.ceil(Math.abs(value)).toLocaleString('en'))));
    const decimalWidth = textWidth('.' + '0'.repeat(pointerFormat.resolvedOptions().maximumFractionDigits));
    const axisWidth = Math.min(Math.max(66, Math.ceil(integerWidth + decimalWidth + 16)), Math.max(1, W - left - 12));
    const right = W - axisWidth;
    if (scene.axisWidth !== axisWidth) { scene.axisWidth = axisWidth; scene.wrap.style.setProperty('--value-axis-width', axisWidth + 'px'); }
    const px = i => left + (i - start + .5) / size * (right - left);
    const py = v => valueBottom - (v - range.lo) / (range.hi - range.lo) * (valueBottom - top);
    scene.geometry = {left, right, top, bottom, valueBottom, W, H, px, py, start, end, range, pointerFormat};
    scene.markerTargets = [];
    delete scene.card.dataset.focus;
    scene.card.dataset.window = `${start}:${end}`;
    scene.card.dataset.axis = `${range.lo}:${range.hi}`;
    ctx.lineWidth = .6; ctx.strokeStyle = paint.grid; ctx.fillStyle = paint.muted;
    for (const value of tickValues) {
      const y = py(value); ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
      ctx.fillText(tickFormat.format(value), right + 7, y + 3, Math.max(1, axisWidth - 14));
    }
    if (showRules) ctx.fillText('Rule fills', right + 7, valueBottom + 18);
    const ticks = Math.max(2, Math.min(6, Math.floor((right - left) / 145)));
    for (let j = 0; j < ticks; j++) {
      const i = Math.round(start + (size - 1) * j / (ticks - 1)), x = px(i), text = String(D.times[i]).replace('T', ' ').slice(5, 16);
      if (i < 0 || i >= N) continue;
      ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke(); ctx.fillText(text, M.clamp(x - 34, left, right - 70), H - 8);
    }
    ctx.save(); ctx.beginPath(); ctx.rect(left, top, right - left, valueBottom - top); ctx.clip();
    drawTradeBand(scene, ctx, scene.geometry);
    scene.card.dataset.volume = String(scene.price && prefs.priceVolume && !!D.candles.volume);
    if (scene.price && prefs.priceVolume && D.candles.volume) {
      const max = scene.rangeCache.volumeMax, band = (bottom - top) * .22, barWidth = Math.max(.7, Math.min(14, (right - left) / size * .65));
      ctx.globalAlpha = .27;
      if (max > 0) for (let i = actual.start; i < actual.end; i++) {
        const volume = D.candles.volume[i]; if (!M.finite(volume) || volume <= 0) continue;
        ctx.fillStyle = D.candles.close[i] >= D.candles.open[i] ? paint.green : paint.red;
        const height = volume / max * band; ctx.fillRect(px(i) - barWidth / 2, bottom - height, barWidth, height);
      }
      ctx.globalAlpha = 1; ctx.fillStyle = paint.muted; ctx.font = '10px ' + uiFont;
      ctx.fillText('VOL · independent scale · max ' + num(max), left + 7, bottom - band - 5);
    }
    if (scene.price) {
      const {open, high, low, close} = D.candles, cw = Math.max(.7, Math.min(14, (right - left) / size * .65));
      for (let i = actual.start; i < actual.end; i++) {
        if (!M.finite(open[i]) || !M.finite(high[i]) || !M.finite(low[i]) || !M.finite(close[i])) continue;
        ctx.strokeStyle = ctx.fillStyle = close[i] >= open[i] ? paint.green : paint.red; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(px(i), py(low[i])); ctx.lineTo(px(i), py(high[i])); ctx.stroke();
        ctx.fillRect(px(i) - cw / 2, Math.min(py(open[i]), py(close[i])), cw, Math.max(1, Math.abs(py(open[i]) - py(close[i]))));
      }
    }
    lines.forEach(line => {
      const points = line.style === 'points';
      ctx.strokeStyle = ctx.fillStyle = line.color;
      ctx.lineWidth = 1.5; ctx.setLineDash(line.style === 'dashed' ? [5, 3] : []);
      ctx.beginPath(); let active = false;
      for (let i = actual.start; i < actual.end; i++) {
        const raw = line.values[i], value = normalized ? M.normalize(raw, ranges.get(line)) : raw;
        if (!M.finite(value)) { active = false; continue; }
        const x = px(i), y = py(value);
        if (points) {
          ctx.moveTo(x + 2.5, y);
          ctx.arc(x, y, 2.5, 0, Math.PI * 2);
        } else if (active) ctx.lineTo(x, y);
        else { ctx.moveTo(x, y); active = true; }
      }
      if (points) ctx.fill(); else ctx.stroke();
    });
    ctx.setLineDash([]);
    if (scene.price && prefs.markers && signalMap.size) {
      for (let i = actual.start; i < actual.end; i++) {
        const retest = visibleSignal(retestMap.get(i));
        if (retest) {
          const x = px(i), y = M.clamp(py(retest.retest_price), top + 5, bottom - 5);
          scene.markerTargets.push({x, y, bar: i, signal: retest, label: 'تأیید پولبک', price: retest.retest_price});
          ctx.strokeStyle = palette[2]; ctx.lineWidth = 2;
          ctx.strokeRect(x - 4, y - 4, 8, 8);
        }
        const followThrough = visibleSignal(followThroughMap.get(i));
        if (followThrough) {
          const x = px(i), y = M.clamp(py(followThrough.follow_through_close), top + 5, bottom - 5);
          scene.markerTargets.push({x, y, bar: i, signal: followThrough, label: 'تأیید ادامهٔ حرکت', price: followThrough.follow_through_close});
          ctx.strokeStyle = paint.accent; ctx.lineWidth = 2;
          ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.stroke();
        }
        const signal = visibleSignal(i);
        if (!signal) continue;
        const x = px(i), y = M.clamp(py(signal.close) + (signal.side === 'long' ? -11 : 11), top + 6, bottom - 6);
        const rejected = signal.status !== 'confirmed';
        scene.markerTargets.push({x, y, bar: i, signal, label: rejected ? 'سیگنال شکست ردشده' : 'سیگنال شکست', price: signal.close});
        ctx.strokeStyle = ctx.fillStyle = rejected ? paint.muted : paint.accent;
        ctx.lineWidth = 1.8; ctx.beginPath();
        ctx.moveTo(x, y - 5); ctx.lineTo(x + 5, y); ctx.lineTo(x, y + 5); ctx.lineTo(x - 5, y); ctx.closePath();
        if (rejected) ctx.stroke(); else ctx.fill();
      }
    }
    drawTradeLevels(scene, ctx, scene.geometry);
    ctx.restore();
    if (showRules) {
      ctx.strokeStyle = paint.grid; ctx.lineWidth = 1; ctx.beginPath();
      ctx.moveTo(left, valueBottom); ctx.lineTo(right, valueBottom); ctx.stroke();
    }
    if (scoreFills || priceFills) {
      ctx.save(); ctx.beginPath(); ctx.rect(left, top, right - left, bottom - top); ctx.clip();
      drawExecutions(scene, fills, event => {
        if (priceFills) return {y: py(event.price)};
        if (M.finite(event.decision?.score)) return {y: py(event.decision.score), bottom: valueBottom};
        return {y: valueBottom + (event.kind === 'open' ? 8 : 22), top: valueBottom};
      });
      ctx.restore();
    }
    if (!scene.price && !lines.length) { ctx.fillStyle = paint.muted; ctx.fillText('All lines hidden · click a legend to restore', left + 10, (top + bottom) / 2); }
  }
  function drawCursor(scene, force = false) {
    if (!force && !scene.inView) return;
    const g = scene.geometry; if (!g) return; const ctx = scene.overlay; surface(scene.cursor, ctx, g.W, g.H);
    if (scene.price) drawSignalBox(scene, ctx, g);
    drawMeasurement(scene, ctx, g);
    const pointer = !drag && hover?.scene === scene ? hover : null;
    if (pointer?.marker) {
      const {x, y, bounds} = pointer.marker;
      ctx.strokeStyle = paint.text; ctx.lineWidth = 1.5;
      if (bounds) ctx.strokeRect(bounds.left, bounds.top, bounds.right - bounds.left, bounds.bottom - bounds.top);
      else { ctx.beginPath(); ctx.arc(x, y, pointer.marker.event ? markerRadius + 3 : 9, 0, Math.PI * 2); ctx.stroke(); }
      return;
    }
    if (pointer?.zone === 'value') {
      if (pointer.y <= g.valueBottom) drawAxisValue(ctx, g, pointer.y, pointer.value);
      return;
    }
    if (!prefs.crosshair || (!drag && hover?.marker)) return;
    const bar = pointer ? pointer.bar : selected;
    if (bar < 0 || bar >= N || bar < g.start || bar >= g.end) return;
    const x = g.px(bar); ctx.strokeStyle = pinned && !pointer ? paint.accent : paint.cursor; ctx.lineWidth = 1; ctx.setLineDash([3, 4]);
    ctx.beginPath(); ctx.moveTo(x, g.top); ctx.lineTo(x, g.bottom); ctx.stroke(); ctx.setLineDash([]);
    if (pinned && pointer && selected !== bar && selected >= g.start && selected < g.end) {
      ctx.strokeStyle = paint.accent; ctx.beginPath(); ctx.moveTo(g.px(selected), g.top); ctx.lineTo(g.px(selected), g.bottom); ctx.stroke(); ctx.strokeStyle = paint.cursor;
    }
    const raw = scene.price ? D.candles.close[bar] : activeSceneLines(scene)[0]?.values[bar];
    if (pointer?.zone === 'plot' ? pointer.y <= g.valueBottom : M.finite(raw) && !scene.comparison) {
      const y = pointer?.zone === 'plot' ? pointer.y : g.py(raw);
      if (y >= g.top && y <= g.bottom) { ctx.setLineDash([2, 5]); ctx.beginPath(); ctx.moveTo(g.left, y); ctx.lineTo(g.right, y); ctx.stroke(); ctx.setLineDash([]); }
      if (pointer?.zone === 'plot') drawAxisValue(ctx, g, y, pointer.value);
    }
    ctx.fillStyle = pinned && !pointer ? paint.pinBg : paint.cursorBg; const stamp = String(D.times[bar]).replace('T', ' ').slice(0, 16);
    const width = 137; ctx.fillRect(M.clamp(x - width / 2, g.left, Math.max(g.left, g.right - width)), g.H - 24, width, 22);
    ctx.fillStyle = paint.text; ctx.font = '11px ' + uiFont; ctx.fillText(stamp, M.clamp(x - width / 2 + 5, g.left + 5, Math.max(g.left + 5, g.right - width + 5)), g.H - 9);
  }
  function drawAxisValue(ctx, g, y, value) {
    const top = M.clamp(y - 11, 0, Math.max(0, g.bottom - 22));
    ctx.fillStyle = paint.cursorBg;
    ctx.fillRect(g.right + 1, top, g.W - g.right - 1, 22);
    ctx.fillStyle = paint.text; ctx.font = axisFont;
    ctx.fillText(g.pointerFormat.format(value), g.right + 5, top + 15, Math.max(1, g.W - g.right - 10));
  }
  function pointerAt(scene, event) {
    const box = scene.cursor.getBoundingClientRect();
    const hit = M.pointerLocation(scene.geometry, event.clientX - box.left, event.clientY - box.top);
    const marker = nearestMarker(scene, hit);
    return {...hit, marker, bar: marker?.bar ?? marker?.event?.bar ?? hit.bar};
  }
  function cursorForHit(hit, state) {
    if (hit.marker) return 'pointer';
    if (hit.zone === 'time') return 'ew-resize';
    if (hit.zone === 'value') return state.auto ? 'not-allowed' : 'ns-resize';
    return 'crosshair';
  }
  function indexAt(scene, event) { return pointerAt(scene, event).bar; }
  function clearHover() {
    clearTimeout(hoverTimer); hoverEvent = null; tooltipHeld = false; tooltipContent = '';
    if (hover) { hover.scene.axisHint.hidden = true; hover.scene.wrap.dataset.zone = 'plot'; hover.scene.cursor.style.cursor = 'crosshair'; }
    const changed = !!hover; hover = null; hoverDirty = false; $('tooltip').hidden = true;
    if (changed) requestDraw(false, true);
  }
  function nearestMarker(scene, hit) {
    if (measuring || !prefs.markers || hit.zone !== 'plot') return null;
    let nearest = null, distance = Infinity;
    for (const marker of scene.markerTargets || []) {
      const g = scene.geometry; if (marker.x < g.left || marker.x > g.right || marker.y < g.top || marker.y > g.bottom) continue;
      const dx = hit.x - marker.x, dy = hit.y - marker.y, squared = dx * dx + dy * dy;
      const radius = marker.event ? markerRadius + 5 : 12;
      if (squared <= radius * radius && squared < distance) { nearest = marker; distance = squared; }
    }
    return nearest || scene.signalRegions?.find(({bounds}) =>
      hit.x >= bounds.left - 2 && hit.x <= bounds.right + 2 && hit.y >= bounds.top - 2 && hit.y <= bounds.bottom + 2) || null;
  }
  function showHover() {
    if (!hover || drag) { $('tooltip').hidden = true; return; }
    const {scene, bar, zone, value, y, clientX, clientY, marker} = hover, g = scene.geometry;
    const candleTime = bar >= 0 && bar < N ? String(D.times[bar]).replace('T', ' ').slice(0, 19) + ' UTC' : 'Empty space · no candle data';
    const hit = marker?.event;
    const text = [];
    hoverEvent = hit || null;
    if (marker?.signal) {
      text.push(marker.label);
      if (marker.range) {
        text.push('محدودهٔ قیمت · ' + marker.range.map(num).join(' تا '), `${D.times[marker.start]} → ${D.times[marker.end]} UTC`);
      } else text.push(candleTime);
      if (M.finite(marker.price)) text.push('قیمت علامت · ' + num(marker.price));
      text.push(signalText(marker.signal, true));
    } else if (hit) {
      text.push(`${hit.side.toUpperCase()} ${hit.kind.toUpperCase()} · ${hit.trade_id || 'Execution'} · Fill ${num(hit.price)}`, hit.execution_time ? `${hit.execution_time} UTC` : candleTime);
      if (marker.events?.length > 1) text.push(`${marker.events.length} اجرا کنار هم · برای انتخاب کلیک کنید`);
      if (scene.definition.trade_scores) {
        const decision = hit.decision;
        text.push(M.finite(decision?.score) ? `Score ${num(decision.score)} / ${num(decision.threshold)}` : 'Rule-based fill');
        if (hit.signal_time) text.push(`Signal UTC: ${hit.signal_time}`);
      }
      text.push(M.eventText(hit));
    } else {
      text.push(scene.definition.title + ' · Hover', candleTime);
      if (zone === 'time') text.push('↔ Drag left: zoom in · right: zoom out · all panels linked');
      else if (zone === 'value') { $('tooltip').hidden = true; return; }
      else {
        if (y > g.valueBottom) text.push('Rule-based fills');
        else text.push((scene.comparison && prefs.compareScale === 'normalized' ? 'Normalized axis (0–100): ' : 'Pointer value: ') + g.pointerFormat.format(value));
        if (bar >= 0 && bar < N) {
          if (scene.price) text.push(...['open', 'high', 'low', 'close', 'volume'].map(name => `${name.toUpperCase()}: ${num(D.candles[name]?.[bar])}`));
          if (scene.price && D.indicators?.taker_buy_share_pct) {
            const share = D.indicators.taker_buy_share_pct[bar];
            text.push('Taker buy share: ' + (M.finite(share) ? num(share) + '%' : 'N/A'));
          }
          text.push(...activeSceneLines(scene).map(line => `${line.name.replaceAll('_', ' ')}: ${num(line.values[bar])}`));
        }
      }
    }
    const content = text.join('\n');
    if (tooltipContent !== content) { $('tooltip-text').textContent = content; $('tooltip-text').scrollTop = 0; tooltipContent = content; }
    const tooltip = $('tooltip');
    tooltip.hidden = false;
    tooltip.dataset.kind = marker ? 'marker' : 'candle';
    tooltip.dataset.interactive = String(!!hoverEvent); $('tooltip-actions').hidden = !hoverEvent;
    tooltip.setAttribute('role', hoverEvent ? 'dialog' : 'tooltip');
    const box = scene.cursor.getBoundingClientRect();
    const showAtMarker = marker && !marker.bounds;
    const x = showAtMarker ? box.left + marker.x : clientX, anchorY = showAtMarker ? box.top + marker.y : clientY;
    const width = tooltip.offsetWidth || 310, height = tooltip.offsetHeight || 140, gap = hit ? 10 : 16;
    tooltip.style.left = Math.max(8, Math.min(innerWidth - width - 8, x + gap + width <= innerWidth - 8 ? x + gap : x - width - gap)) + 'px';
    const top = marker ? anchorY - 16 : anchorY + gap + height <= innerHeight - 8 ? anchorY + gap : anchorY - height - gap;
    tooltip.style.top = Math.max(8, Math.min(innerHeight - height - 8, top)) + 'px';
  }
  function valueRow(label, values) { const row = node('div', null, 'value-row'), cell = node('span', num(values[selected])); row.append(node('span', label.replaceAll('_', ' ')), cell); inspectorRows.push({cell, values}); return row; }
  function showDetails() {
    $('focus-selected-trade').disabled = !tradeCatalog.byEvent.has(orderedEvents[tradeIndex]) && !(eventMap.get(selected) || []).some(e => tradeCatalog.byEvent.has(e));
    $('selection-pin').disabled = !N;
    if (!N) { $('selection-brief').textContent = 'No candles in this chart.'; return; }
    const outside = selected < windowState.start || selected >= windowState.end;
    const marker = hover?.marker;
    $('selection-brief').textContent = marker ? `${marker.label || executionName[marker.event.kind] || marker.event.kind} · ${String(D.times[hover.bar]).slice(0, 19)} UTC`
      : `${pinned ? 'PINNED' : 'LIVE'} · ${String(D.times[selected]).slice(0, 19)} UTC · Close ${num(D.candles.close[selected])}${outside ? ' · outside visible window' : ''}`;
    $('selection-pin').textContent = pinned ? 'Follow mouse' : 'Freeze candle'; $('selection-pin').setAttribute('aria-pressed', String(pinned));
    $('inspector').dataset.hover = marker ? 'marker' : 'candle';
    if (D.comparison) {
      const signal = visibleSignal(selected) || visibleSignal(focusedTrade?.entry?.signal_bar);
      $('signal-details').hidden = !signal;
      $('signal-text').textContent = signal ? signalText(signal) : '';
      const direction = signalSide === 'all' ? '' : '&side=' + signalSide;
      scenarioLinks.forEach(({link, path}) => { link.href = path + '#candle=' + selected + direction; });
    }
    if (!prefs.inspector) return;
    if (marker) { $('selection-state').textContent = $('selection-brief').textContent; return; }
    $('selection-state').textContent = `${pinned ? 'PINNED' : 'LIVE CROSSHAIR'}${outside ? ' · outside visible window' : ''} · Candle ${selected}\nOpen UTC: ${D.times[selected]}\nClose UTC: ${D.close_times[selected]}`;
    $('selection-state').style.whiteSpace = 'pre-line'; $('unpin').hidden = !pinned;
    if (!inspectorRows.length) {
      const fragment = document.createDocumentFragment();
      fragment.appendChild(node('div', 'OHLCV', 'value-group'));
      Object.entries(D.candles).forEach(([name, values]) => fragment.appendChild(valueRow(name, values)));
      D.panels.forEach(panel => { fragment.appendChild(node('div', panel.title.toUpperCase(), 'value-group')); Object.entries(panel.series).forEach(([name, values]) => fragment.appendChild(valueRow(name, values))); });
      fragment.append(node('div', 'SIGNALS', 'value-group'), valueRow('Long', D.signals.long), valueRow('Short', D.signals.short));
      $('candle-values').replaceChildren(fragment);
    } else inspectorRows.forEach(row => { row.cell.textContent = num(row.values[selected]); });
    const events = (eventMap.get(selected) || []).filter(event => matchSignalSide(event.side)); $('execution-count').textContent = `(${events.length})`;
    $('candle').textContent = events.length ? events.map(e => M.eventText(e)).join('\n\n────────────────\n\n') : 'No execution at this candle.';
  }
  function jump(bar) { if (!N) return; selected = M.clamp(bar, 0, N - 1); pinned = true; applyWindow({...windowState, end: selected + Math.round(windowState.size * .7)}); requestDraw(false, true); renderEvents(); }
  function matchSignalSide(side) { return signalSide === 'all' || side === signalSide; }
  function visibleSignal(bar) {
    const signal = signalMap.get(bar);
    return signal && matchSignalSide(signal.side) &&
      (showRejectedSignals || signal.status === 'confirmed') ? signal : null;
  }
  function signalText(signal, compact = false) {
    const reasons = {
      zero_volume: 'Zero base-asset volume',
      invalid_base_volume: 'Invalid base-asset volume',
      missing_or_invalid_taker_buy_base_volume: 'Missing or invalid taker buy base volume',
      taker_buy_share_below_long_minimum: 'Taker buy share below the long threshold',
      taker_buy_share_above_short_maximum: 'Taker buy share above the short threshold',
      taker_buy_share_confirmed: 'Taker buy share meets the directional threshold',
      volume_filter_disabled: 'Volume filter off',
      volume_filter_rejected: 'No entry · volume filter rejected the breakout',
      position_already_open: 'No entry · a position was open at the next open',
      entry_open_beyond_stop: 'No entry · next open was at or beyond the stop',
      invalid_stop_distance: 'No entry · invalid distance between fill and stop',
      stop_beyond_liquidation: 'No entry · stop is at or beyond the liquidation price for this leverage',
      invalid_target_price: 'No entry · the target must be a finite positive price',
      insufficient_balance: 'No entry · insufficient available capital',
      missing_next_candle: 'No entry · data gap at the next open',
      no_next_candle: 'No entry · backtest ended before the next open',
      trading_disabled: 'No entry · trading disabled',
      fixed_notional_exceeds_sizing_limits: 'No entry · fixed position size exceeds account limits',
      box_atr_unavailable: 'Box volatility reference unavailable',
      box_too_wide: 'Box exceeded the width limit',
      box_too_directional: 'Box drift exceeded the sideways threshold',
      weak_breakout: 'Breakout distance or close location failed the threshold',
      trend_ema_filter: 'Breakout closed on the wrong side of the trend EMA, or the EMA was unavailable',
      setup_filter_rejected: 'No entry · price setup rejected',
      setup_already_waiting: 'No entry · an earlier setup was waiting for a retest or fill',
      retest_failed: 'No entry · candle closed back through the retest band',
      retest_expired: 'No entry · no valid retest in the allowed candles',
      retest_insufficient_reclaim: 'No entry · retest closed too close to the box edge',
      retest_data_gap: 'No entry · data gap interrupted the retest',
      retest_end_of_data: 'No entry · backtest ended during the retest window',
      retest_follow_through_failed: 'No entry · the weak retest failed before follow-through',
      retest_follow_through_expired: 'No entry · the weak retest had no confirming close in time',
      retest_open_back_inside: 'No entry · the open after the retest was back inside the box',
      entry_risk_too_wide: 'No entry · risk from the slipped fill to the stop exceeded the ATR cap',
      entry_overextended: 'No entry · slipped entry price was too far from the box edge',
      entry_cost_too_high: 'No entry · initial price risk was too small relative to estimated costs',
      filled: signal.follow_through_time ? 'Entered at the open after the follow-through close'
        : signal.retest_time ? 'Entered at the open after retest confirmation' : 'Entered at the next open',
    };
    const outcome = reasons[signal.execution_reason] || signal.execution_reason?.replaceAll('_', ' ');
    const headline = `${signal.side.toUpperCase()} · ${signal.status !== 'confirmed' ? 'REJECTED' : 'CONFIRMED'}`;
    if (compact) return [headline, outcome, signal.fill_time && `Fill: ${signal.fill_time} UTC · ${num(signal.fill_price)}`].filter(Boolean).join('\n');
    const pct = value => M.finite(value) ? num(value * 100) + '%' : 'N/A';
    const range = `${String(D.times[signal.range_start]).slice(0, 16)} to ${String(D.times[signal.range_end]).slice(0, 16)} UTC`;
    const score = M.finite(signal.score) ? [
      `Entry score: ${signal.score} / ${signal.required_score}`,
      `Compression ${signal.compression_points}/1 · Breakout ${signal.breakout_points}/1` +
        (M.finite(signal.volume_points) ? ` · Volume ${signal.volume_points}/1` : ''),
    ] : [];
    const setup = M.finite(signal.breakout_level) ? [
      `Box width: ${num(signal.box_width_atr)} / ${num(signal.max_box_width_atr)} reference ATR`,
      `Box drift: ${pct(signal.box_efficiency)} · Maximum: ${pct(signal.max_box_efficiency)}`,
      `Breakout: ${num(signal.breakout_atr)} ATR · Minimum: ${num(signal.min_breakout_atr)} ATR`,
      `Breakout close location: ${pct(signal.breakout_close_location)} · Minimum: ${pct(signal.min_breakout_close_location)}`,
      ...(M.finite(signal.trend_ema_bars) ? [`Trend EMA(${signal.trend_ema_bars}): ${num(signal.trend_ema)}`] : []),
      ...(M.finite(signal.retest_lower) ? [`Retest band: ${num(signal.retest_lower)} – ${num(signal.retest_upper)}`] : []),
      ...(M.finite(signal.min_retest_reclaim_atr) ? [`Minimum retest reclaim: ${num(signal.min_retest_reclaim_atr)} ATR`] : []),
      ...(signal.retest_time ? [`Retest close: ${signal.retest_time} UTC · ${num(signal.retest_price)}`, `Initial SL: ${num(signal.planned_stop)}`] : []),
      ...(M.finite(signal.refinement_max_atr_percent) ? [
        `Additional retest rules: ${signal.refinement_eligible ? 'active' : 'inactive'} · prior normalized ATR limit ${num(signal.refinement_max_atr_percent)}%`,
      ] : []),
      ...(M.finite(signal.follow_through_level) ? [`Weak retest · required close ${signal.side === 'long' ? 'above' : 'below'} ${num(signal.follow_through_level)}`] : []),
      ...(signal.follow_through_time ? [`Follow-through close: ${signal.follow_through_time} UTC · ${num(signal.follow_through_close)}`] : []),
      ...(M.finite(signal.target_r) ? [`Projected target: ${num(signal.measured_target)} · Selected reward: ${num(signal.target_r)} R`] : []),
      ...(M.finite(signal.initial_target) ? [`Initial TP: ${num(signal.initial_target)} · Initial price risk: ${num(signal.initial_risk)}`] : []),
    ] : [];
    return [headline,
      ...score,
      `Candle open: ${signal.candle_time} UTC`, `Signal close: ${signal.signal_time} UTC`,
      `Close: ${num(signal.close)}`, `Box: ${num(signal.range_low)} – ${num(signal.range_high)}`,
      `Box candles: ${range}`, `Previous ATR / Close: ${pct(signal.prior_normalized_atr)}`,
      `Compression threshold: ${pct(signal.compression_threshold)}`,
      ...(M.finite(signal.compression_streak) && M.finite(signal.compression_confirm_bars)
        ? [`Compression streak: ${signal.compression_streak} candles · Minimum: ${signal.compression_confirm_bars}`] : []),
      ...setup,
      `Taker buy share: ${pct(signal.taker_buy_share)} · Limit: ${pct(signal.volume_limit)}`,
      reasons[signal.filter_reason] || signal.filter_reason,
      outcome,
      ...(signal.fill_time ? [`Fill: ${signal.fill_time} UTC · ${num(signal.fill_price)}`] : [])].join('\n');
  }
  function selectSignal(bar) {
    const signal = visibleSignal(bar);
    if (!signal) { jump(bar); return; }
    if (focusedTrade) clearTradeFocus();
    selected = bar; pinned = true;
    const boxSize = signal.bar - signal.range_start;
    const size = Math.min(N, Math.max(boxSize + 12, Math.min(windowState.size, 72)));
    applyWindow({size, end: bar + Math.max(4, Math.floor((size - boxSize) / 2))});
    requestDraw(true, true); renderEvents();
  }
  function drawSignalBox(scene, ctx, g) {
    const signal = hover?.marker?.signal || visibleSignal(pinned || !hover ? selected : hover.bar) ||
      visibleSignal(focusedTrade?.entry?.signal_bar);
    const half = (g.right - g.left) / windowState.size / 2;
    if (scene.signalRegionGeometry !== g || scene.signalRegionSource !== signal) {
      scene.signalRegionGeometry = g; scene.signalRegionSource = signal; scene.signalRegions = [];
      if (signal) {
        const addRegion = (label, start, end, low, high) => {
          if (![start, end, low, high].every(M.finite)) return;
          const bounds = {left: Math.max(g.left, g.px(start) - half), right: Math.min(g.right, g.px(end) + half),
            top: Math.max(g.top, g.py(high)), bottom: Math.min(g.bottom, g.py(low))};
          if (bounds.right > bounds.left && bounds.bottom > bounds.top) scene.signalRegions.push({label, bounds, start, end, bar: signal.bar, signal, range: [low, high]});
        };
        addRegion('محدودهٔ پیش از شکست', signal.range_start, signal.range_end, signal.range_low, signal.range_high);
        if (signal.status === 'confirmed') addRegion('باند پولبک', signal.bar + 1,
          Math.min(N - 1, signal.retest_bar ?? signal.retest_deadline_bar), signal.retest_lower, signal.retest_upper);
      }
    }
    if (!signal) return;
    const left = Math.max(g.left, g.px(signal.range_start) - half);
    const right = Math.min(g.right, g.px(signal.range_end) + half);
    const top = g.py(signal.range_high), bottom = g.py(signal.range_low);
    ctx.save(); ctx.beginPath(); ctx.rect(g.left, g.top, g.right - g.left, g.bottom - g.top); ctx.clip();
    ctx.strokeStyle = ctx.fillStyle = signal.status === 'confirmed' ? paint.accent : paint.muted;
    if (right > left) {
      ctx.globalAlpha = .15; ctx.fillRect(left, top, right - left, bottom - top);
      ctx.globalAlpha = 1; ctx.lineWidth = 1.4; ctx.strokeRect(left, top, right - left, bottom - top);
    }
    if (signal.status === 'confirmed' && M.finite(signal.retest_upper)) {
      const start = Math.max(g.left, g.px(signal.bar) + half);
      const end = Math.min(g.right, g.px(signal.retest_bar ?? Math.min(N - 1, signal.retest_deadline_bar)) + half);
      if (end > start && M.finite(signal.retest_lower)) {
        const y = g.py(signal.retest_upper), height = g.py(signal.retest_lower) - y;
        ctx.setLineDash([4, 3]); ctx.strokeRect(start, y, end - start, height);
      }
    }
    ctx.restore();
  }
  function initSignalReview() {
    if (!D.comparison) return;
    $('signal-review').hidden = false;
    $('adaptive-retest-legend').hidden = D.parameters.execution_model !== 'adaptive';
    $('follow-through-legend').hidden = !followThroughMap.size;
    const {mode, metrics, links} = D.comparison;
    const table = node('table', null, 'scenario-table');
    const header = node('tr');
    for (const label of ['Mode', 'Closed trades', 'Net PnL (USDT)', 'Max drawdown', 'Avg. net / trade (USDT)']) {
      const cell = node('th', label); cell.scope = 'col'; header.appendChild(cell);
    }
    const head = node('thead'); head.appendChild(header); table.appendChild(head);
    const body = node('tbody');
    for (const [name, label] of [['A', 'Compression + breakout'], ['B', 'With volume confirmation']]) {
      const row = node('tr'); row.dataset.active = String(name === mode);
      const title = node('th'); title.scope = 'row';
      const link = node('a', name + ' · ' + label);
      link.href = links[name]; if (name === mode) link.setAttribute('aria-current', 'page');
      scenarioLinks.push({link, path: links[name]});
      title.appendChild(link); row.appendChild(title);
      const values = metrics[name];
      row.append(node('td', num(values.closed_trades)), node('td', num(values.net_profit)),
        node('td', num(values.maximum_drawdown) + '%'), node('td', num(values.average_trade)));
      body.appendChild(row);
    }
    table.appendChild(body); $('signal-comparison').appendChild(table);
    $('show-rejected-signals').onchange = e => { showRejectedSignals = e.target.checked; requestDraw(true, true); };
    $('show-trade-lines').onchange = e => { showTradeLines = e.target.checked; requestDraw(true); };
    const linkBar = /^#candle=(\d+)(?:&side=(long|short))?$/.exec(window.location.hash);
    if ('enable_long' in D.parameters && 'enable_short' in D.parameters) {
      $('signal-side-control').hidden = !(D.parameters.enable_long && D.parameters.enable_short);
      signalSide = linkBar?.[2] || 'all';
      $('signal-side').value = signalSide;
      $('signal-side').onchange = e => {
        signalSide = e.target.value;
        if (focusedTrade && !matchSignalSide(focusedTrade.side)) clearTradeFocus();
        if (!visibleSignal(selected)) {
          const first = reviewedSignals.find(s => s.bar >= selected && visibleSignal(s.bar)) ||
            reviewedSignals.find(s => visibleSignal(s.bar));
          if (first) selectSignal(first.bar);
        }
        requestDraw(true, true); renderEvents();
      };
    }
    const go = direction => {
      const signal = direction > 0 ? reviewedSignals.find(s => s.bar > selected && visibleSignal(s.bar)) :
        reviewedSignals.findLast(s => s.bar < selected && visibleSignal(s.bar));
      if (signal) selectSignal(signal.bar); else toast('No ' + (direction > 0 ? 'later' : 'earlier') + ' breakout.');
    };
    $('previous-signal').onclick = () => go(-1); $('next-signal').onclick = () => go(1);
    if (linkBar) selectSignal(Number(linkBar[1]));
    else {
      const first = reviewedSignals.find(signal => signal.execution_reason === 'filled') || reviewedSignals[0];
      if (first) selectSignal(first.bar);
    }
  }
  function moveTrade(direction) {
    const event = direction > 0 ? orderedEvents.find(e => e.bar > selected && matchSignalSide(e.side)) :
      orderedEvents.findLast(e => e.bar < selected && matchSignalSide(e.side));
    if (event) jump(event.bar); else toast(direction > 0 ? 'No later execution.' : 'No earlier execution.');
  }
  const tradePair = /^([A-Z0-9]+?)[/_-]?(USDT|USDC|BUSD|FDUSD|USD|BTC|ETH|EUR)$/.exec(String(D.symbol || '').toUpperCase());
  const cashFormat = new Intl.NumberFormat('en', {minimumFractionDigits: 2, maximumFractionDigits: 6});
  const sizeFormat = new Intl.NumberFormat('en', {maximumFractionDigits: 10});
  const tradeTone = value => value > 0 ? 'positive' : value < 0 ? 'negative' : '';
  const tradeSide = {long: 'لانگ', short: 'شورت'};
  const executionName = {open: 'ورود', close: 'خروج', penalty: 'جریمه'};
  const tradeStatus = {Closed: 'بسته‌شده', Open: 'باز', 'Unmatched exit': 'خروج ثبت‌شده',
    'Unresolved position': 'وضعیت نامشخص'};
  const tradeReasons = {pressure_breakout: 'شکست محدودهٔ فشردگی', stop_exit: 'حد ضرر',
    fixed_target_exit: 'حد سود', data_gap_exit: 'وقفهٔ داده', liquidation_exit: 'لیکویید شدن',
    failed_breakout_exit: 'بازگشت قیمت به داخل محدوده', trailing_stop_exit: 'حد ضرر متحرک',
    early_retest_failure_exit: 'خروج زودهنگام پس از شکست ریتست'};
  function tradeNumber(value, unit, format, signed = false) {
    if (!M.finite(value)) return '—';
    const magnitude = Math.abs(value), rounded = format.format(magnitude);
    const digits = magnitude > 0 && Number(rounded) === 0 ? magnitude.toExponential(2) : rounded;
    return (value < 0 ? '−' : signed && value > 0 ? '+' : '') + digits + unit;
  }
  const tradeCash = (value, signed = false) => tradeNumber(value, ' ' + (tradePair?.[2] || 'واحد حساب'), cashFormat, signed);
  const tradeTime = value => value ? String(value).replace('T', ' ')
    .replace(/(?:Z|\+00:00)$/, '').replace(/\.0+$/, '') + ' UTC' : '';
  function tradeRows(host, rows) {
    host.replaceChildren(...rows.map(([label, value, tone]) => {
      const row = node('div'), cell = node('dd', null, tone), number = node('bdi', value);
      number.dir = 'ltr';
      if (value === '—') number.setAttribute('aria-label', 'ثبت نشده');
      cell.append(number);
      row.append(node('dt', label), cell);
      return row;
    }));
  }
  function tradeFill(label, price, time, fill, selected, fallback) {
    const card = node('div', null, 'trade-fill'), header = node('div', null, 'trade-fill-heading');
    const number = node('bdi', tradeCash(price));
    number.dir = 'ltr';
    header.append(node('h4', label), number);
    card.dataset.selected = String(selected);
    if (selected) card.setAttribute('aria-current', 'true');
    card.append(header);
    if (time) {
      const stamp = node('bdi', tradeTime(time));
      stamp.dir = 'ltr';
      const line = node('p');
      line.append(stamp); card.append(line);
    }
    const reason = fill?.decision?.label || tradeReasons[fill?.reason] || fill?.reason?.replaceAll('_', ' ') || fallback;
    const phase = {open: 'بازشدن کندل', intrabar: 'درون کندل'}[fill?.checks?.execution_phase];
    if (reason) card.append(node('p', phase ? reason + ' · ' + phase : reason, 'trade-fill-reason'));
    return card;
  }
  function renderTradeSummary(trade, f, event) {
    $('trade-summary').hidden = !trade;
    if (!trade) return;
    const {entry, exit} = trade;
    const net = $('trade-net');
    net.textContent = exit ? tradeCash(f.pnl, true) : f.status === 'Open' ? 'تسویه نشده' : 'نامشخص';
    net.dir = exit ? 'ltr' : 'rtl';
    net.className = tradeTone(f.pnl);
    net.dataset.unsettled = String(!exit);
    tradeRows($('trade-breakdown'), [
      ['سود و زیان ناخالص', tradeCash(f.grossPnl, true), tradeTone(f.grossPnl)],
      ['مجموع هزینه‌ها', tradeCash(f.fees)],
      ['بازده خالص روی مارجین', tradeNumber(f.netMarginReturn, '٪', cashFormat, true), tradeTone(f.netMarginReturn)],
    ]);
    const fees = [['کارمزد ورود', f.entryFee], [f.liquidation ? 'کارمزد لیکوییدیشن' : 'کارمزد خروج', f.exitFee],
      ['فاندینگ', f.fundingFee]].filter(([, value]) => M.finite(value));
    $('trade-cost-breakdown').hidden = fees.length === 0;
    tradeRows($('trade-cost-breakdown'), fees.map(([label, value]) => [label, tradeCash(value)]));
    $('trade-accounting-note').textContent = exit
      ? 'سود خالص = سود ناخالص منهای مجموع هزینه‌ها. ' + (f.liquidation
        ? 'سود و زیان ناخالص از تسویهٔ مارجین به دست می‌آید.'
        : 'اثر لغزش در قیمت‌های اجرا لحاظ شده است.')
      : 'نتیجهٔ خالص پس از ثبت خروج مشخص می‌شود.';
    const multiEntry = trade.entries.length > 1;
    $('trade-fills').replaceChildren(
      tradeFill(multiEntry ? 'میانگین قیمت ورود' : 'قیمت ورود', f.entryPrice, f.entryTime, entry, trade.entries.includes(event),
        f.entryTime ? '' : 'زمان ورود ثبت نشده'),
      tradeFill(f.liquidation ? 'قیمت فعال‌شدن لیکوییدیشن' : 'قیمت خروج', f.exitPrice, f.exitTime, exit, event === exit,
        exit ? 'دلیل خروج ثبت نشده' : 'خروجی برای این پوزیشن ثبت نشده است.')
    );
    $('trade-duration').hidden = f.minutes == null;
    $('trade-duration').textContent = f.minutes == null ? '' : 'مدت نگهداری · ' + num(f.minutes) + ' دقیقه';
    $('trade-execution-note').hidden = !exit?.checks?.stop_and_target_touched_intrabar;
    $('trade-execution-note').textContent = 'هر دو سطح در یک کندل لمس شدند و موتور حد ضرر را در اولویت اجرا قرار داد.';
    tradeRows($('trade-position'), [
      ['مارجین (وجه تضمین)', tradeCash(f.margin)],
      ['ارزش پوزیشن در ورود', tradeCash(f.notional)],
      ['مقدار دارایی پایه', tradeNumber(f.quantity, tradePair ? ' ' + tradePair[1] : '', sizeFormat)],
      ['اهرم', tradeNumber(f.leverage, '×', sizeFormat)],
      ['حد ضرر اولیه', tradeCash(f.initialStop)],
      ['حد سود ثبت‌شده', tradeCash(f.target)],
      ...(M.finite(focusedTrade.entry?.target_r) ? [['نسبت حد سود به ریسک اولیه', tradeNumber(focusedTrade.entry.target_r, ' R', sizeFormat)]] : []),
      ...(f.exitStop !== null && f.exitStop !== f.initialStop ? [['حد ضرر هنگام خروج', tradeCash(f.exitStop)]] : []),
      ...(exit?.reason === 'early_retest_failure_exit' ? [
        ['کندل تأیید خروج', String(exit.checks.exit_signal_time) + ' UTC'],
        ['بیشترین پیشروی / پیشروی لازم', tradeNumber(exit.checks.peak_close_r, ' R', sizeFormat)
          + ' / ' + tradeNumber(exit.checks.required_progress_r, ' R', sizeFormat)],
      ] : []),
      ...(f.initialRisk !== null ? [['ریسک قیمت تا حد ضرر، پیش از هزینه‌ها', tradeCash(f.initialRisk)]] : []),
    ]);
  }
  function openTrade(event, nearby = tradeMarkerEvents) {
    tradeIndex = orderedEvents.indexOf(event); if (tradeIndex < 0) return;
    tradeMarkerEvents = $('trade-dialog').open || nearby?.includes(event) ? nearby || [] : [];
    const group = [...new Set([...(eventMap.get(event.bar) || []), ...tradeMarkerEvents])].sort((a, b) => a.bar - b.bar);
    $('trade-picker').setAttribute('aria-label', tradeMarkerEvents.length > 1 ? 'انتخاب اجراهای نزدیک این علامت' : 'انتخاب اجرا در این کندل');
    const trade = tradeCatalog.byEvent.get(event);
    $('trade-picker').replaceChildren();
    group.forEach(e => {
      const stamp = e.bar === event.bar ? '' : `${String(D.times[e.bar]).slice(0, 16)} UTC · `;
      const option = node('option', `${stamp}${executionName[e.kind] || e.kind} · ${tradeSide[e.side] || e.side} · ${num(e.price)} · ${e.trade_id || e.reason || ''}`);
      option.value = orderedEvents.indexOf(e);
      $('trade-picker').appendChild(option);
    });
    $('trade-picker').value = tradeIndex;
    $('trade-picker').hidden = group.length < 2;
    $('trade-title').textContent = trade ? 'جزئیات معامله' : 'جزئیات اجرا';
    $('trade-side').textContent = tradeSide[event.side] || '';
    $('trade-side').dataset.side = event.side;
    $('trade-side').hidden = !tradeSide[event.side];
    $('trade-reference').textContent = trade?.id || event.trade_id || '';
    $('trade-context').textContent = [D.symbol, D.timeframe, D.comparison ? 'حالت ' + D.comparison.mode : '', executionName[event.kind]].filter(Boolean).join(' · ');
    $('trade-text').textContent = M.eventText(event);
    $('trade-json').textContent = JSON.stringify(event, null, 2);
    $('trade-prev').disabled = tradeIndex <= 0; $('trade-next').disabled = tradeIndex >= orderedEvents.length - 1;
    if (trade) focusOnTrade(trade, event); else { if (focusedTrade) clearTradeFocus(); jump(event.bar); }
    $('trade-status').textContent = tradeStatus[focusDetails?.status] || '';
    $('trade-status').hidden = !trade;
    renderTradeSummary(trade, focusDetails, event);
    $('trade-decisions').hidden = !(decisionReview && (trade?.entry?.decision || trade?.exit?.decision));
    if (!$('trade-decisions').hidden) decisionReview.explain($('trade-decision-detail'), trade, event, D);
    $('trade-decisions').open = false;
    $('trade-technical').open = !trade;
    $('trade-focus-chart').disabled = !trade; clearHover();
    if (!$('trade-dialog').open) $('trade-dialog').showModal();
    $('trade-dialog').scrollTop = 0;
  }
  function updateTradeFocus() {
    $('trade-focus').hidden = !focusedTrade;
    $('leave-trade').hidden = !focusedTrade;
    $('review-trade-details').hidden = !focusedTrade;
    const selectedTrade = tradeCatalog.byEvent.get(orderedEvents[tradeIndex]) || tradeCatalog.byEvent.get((eventMap.get(selected) || [])[0]);
    $('focus-selected-trade').disabled = !selectedTrade;
    if (decisionReview) {
      decisionReview.focus($('focus-decision-review'), focusedTrade);
      $('review-price-overlays').hidden = !focusedTrade;
      $('review-price-overlays').setAttribute('aria-pressed', String(focusPriceOverlays));
      document.documentElement.classList.toggle('review-clean-price', !!focusedTrade && !focusPriceOverlays);
      $('focus-reasons').hidden = true;
    }
    if (!focusedTrade) return;
    const f = focusDetails, index = tradeCatalog.trades.indexOf(focusedTrade);
    $('focus-title').textContent = `${focusedTrade.side.toUpperCase()} · ${focusedTrade.id ?? 'Trade ' + (index + 1)} · ${f.status}`;
    $('focus-description').textContent = `${f.entryTime ? f.entryTime + ' UTC' : 'Entry not recorded'} → ${f.exitTime ? f.exitTime + ' UTC' : f.status === 'Open' ? 'Still open at end of data' : 'Exit could not be linked'} · ${f.bars == null ? 'Duration unknown' : f.bars + ' candles'}${f.minutes == null ? '' : ' · ' + num(f.minutes) + ' minutes'}`;
    $('focus-entry-label').textContent = focusedTrade.entries.length > 1 ? 'Recorded average entry' : 'Entry price';
    const recorded = value => M.finite(value) ? num(value) : 'Not recorded';
    [['focus-entry', f.entryPrice], ['focus-exit', f.exitPrice], ['focus-stop', f.initialStop], ['focus-target', f.target], ['focus-fees', f.fees], ['focus-pnl', f.pnl]].forEach(([id, value]) => { $(id).textContent = recorded(value); });
    if (decisionReview) {
      $('focus-stop').parentElement.hidden = f.initialStop == null;
      $('focus-target').parentElement.hidden = f.target == null;
    }
    $('focus-pnl').className = M.finite(f.pnl) ? f.pnl >= 0 ? 'positive' : 'negative' : '';
    $('focus-reasons').textContent = `Entry: ${focusedTrade.entry?.reason || 'Not recorded'} · Exit: ${focusedTrade.exit?.reason || (f.status === 'Open' ? 'Still open' : 'Not recorded')}${f.exitStop != null ? ' · Stop at exit: ' + num(f.exitStop) : ''}`;
    const notes = [];
    if (f.pairing === 'sequence') notes.push('Matched by event order and side; no shared trade ID was recorded.');
    if (f.pairing === 'unmatched') notes.push('Entry execution could not be linked reliably; only recorded position / exit fields are shown.');
    if (focusedTrade.uncertain) notes.push('An ambiguous exit exists; this position cannot be confirmed open or closed.');
    if (!decisionReview && (f.initialStop == null || f.target == null)) notes.push('Missing stop / target values are not inferred.');
    if (focusedTrade.entries.length > 1) notes.push(`${focusedTrade.entries.length} recorded entries in this position; ${f.entryPrice == null ? 'average entry was not recorded.' : 'entry line shows the recorded average.'}`);
    if (f.bars > 4000) notes.push('Trade exceeds the 4,000-candle drawing window; use Entry / Exit to navigate.');
    if (f.status === 'Open') notes.push('Fees and net realized PnL are unavailable until an exit receipt is recorded.');
    $('focus-notes').textContent = notes.join(' '); $('focus-notes').hidden = !notes.length;
    $('focus-entry-jump').disabled = f.entryBar == null; $('focus-exit-jump').disabled = f.exitBar == null;
    $('focus-prev').disabled = index <= 0; $('focus-next').disabled = index >= tradeCatalog.trades.length - 1;
    $('trade-focus').dataset.trade = focusedTrade.id ?? index;
  }
  function focusOnTrade(trade, event = trade.entry || trade.exit) {
    if (!N || !trade) return;
    rememberView('Focus trade', true);
    if (!focusReturn) focusReturn = {prefs: JSON.parse(JSON.stringify(prefs)), window: {...windowState}, selected, pinned,
      signalSide, scroll: scrollY, expandedPanel: expandedScene?.index};
    if (!matchSignalSide(trade.side)) { signalSide = trade.side; $('signal-side').value = signalSide; }
    focusedTrade = trade; focusDetails = M.describeTrade(trade, D.times);
    selected = M.clamp(event.bar, 0, N - 1); pinned = true;
    const priceHidden = !prefs.panels[0].visible; prefs.panels[0].visible = true;
    prefs.panels[0].scale = 1; prefs.panels[0].shift = 0; prefs.panels[0].axis = null;
    applyWindow(M.tradeWindow(N, focusDetails, prefs.freePan));
    if (!prefs.panels[0].auto) {
      const actual = M.dataWindow(N, windowState), levels = [focusDetails.entryPrice, focusDetails.exitPrice, focusDetails.initialStop, focusDetails.exitStop, focusDetails.target].filter(M.finite);
      const range = M.extent([D.candles.low, D.candles.high], actual.start, actual.end);
      levels.forEach(value => { range.lo = Math.min(range.lo, value); range.hi = Math.max(range.hi, value); });
      prefs.panels[0].axis = {...M.axisRange(range), scale: 1};
    }
    if (priceHidden) rebuild(); else { updateTradeFocus(); requestDraw(true, true); }
    renderEvents(); save();
  }
  function clearTradeFocus({restorePosition = false} = {}) {
    if (!focusedTrade) return;
    rememberView('Leave trade focus', true);
    const previous = focusReturn; focusedTrade = null; focusDetails = null; focusReturn = null;
    if (previous) {
      prefs = M.preferences(previous.prefs, D.panels, N, __WINDOW__); windowState = previous.window;
      selected = previous.selected; pinned = previous.pinned;
      if (restorePosition) { signalSide = previous.signalSide; $('signal-side').value = signalSide; }
    }
    rebuild(); renderEvents(); save();
    if (restorePosition) {
      const restored = scenes.find(scene => scene.index === previous?.expandedPanel);
      if (restored) maximizePanel(restored);
      (restored || scenes.find(scene => scene.price) || scenes[0])?.cursor.focus({preventScroll: true});
      if (previous) scrollTo(0, previous.scroll);
    }
  }
  function leaveTrade() {
    if ($('trade-dialog').open) $('trade-dialog').close();
    tradeMarkerEvents = [];
    clearHover();
    clearTradeFocus({restorePosition: true});
  }
  function drawTradeBand(scene, ctx, g) {
    if (!focusDetails) return;
    const start = focusDetails.entryBar ?? focusDetails.exitBar, end = focusDetails.endBar;
    if (start == null || end < g.start || start >= g.end) return;
    const cell = (g.right - g.left) / windowState.size;
    const left = Math.max(g.left, g.px(start) - cell / 2), right = Math.min(g.right, g.px(end) + cell / 2);
    ctx.fillStyle = paint.accent; ctx.globalAlpha = .08; ctx.fillRect(left, g.top, right - left, g.bottom - g.top); ctx.globalAlpha = 1;
    ctx.strokeStyle = paint.accent; ctx.lineWidth = 1; ctx.setLineDash([4, 4]);
    for (const bar of [start, end]) if (bar >= g.start && bar < g.end) { ctx.beginPath(); ctx.moveTo(g.px(bar), g.top); ctx.lineTo(g.px(bar), g.bottom); ctx.stroke(); }
    ctx.setLineDash([]);
    scene.card.dataset.focus = `${start}:${end}`;
  }
  function drawTradeLevels(scene, ctx, g) {
    if (!scene.price || !focusDetails || !showTradeLines || !matchSignalSide(focusedTrade.side)) return;
    const f = focusDetails, start = f.entryBar ?? f.exitBar;
    if (start == null || f.endBar < g.start || start >= g.end) return;
    const x1 = Math.max(g.left, g.px(start)), x2 = Math.min(g.right, g.px(f.endBar));
    const level = (value, label, color, dashed = true) => {
      if (!M.finite(value)) return;
      const y = g.py(value); ctx.strokeStyle = ctx.fillStyle = color; ctx.lineWidth = 1.6; ctx.setLineDash(dashed ? [6, 3] : []);
      ctx.beginPath(); ctx.moveTo(x1, y); ctx.lineTo(Math.max(x1 + 1, x2), y); ctx.stroke(); ctx.setLineDash([]);
      if (label && y >= g.top && y <= g.bottom) { ctx.font = '11px ' + uiFont; ctx.fillText(label + ' ' + num(value), Math.max(g.left + 5, x1 + 5), M.clamp(y - 5, g.top + 12, g.bottom - 4)); }
    };
    level(f.entryPrice, decisionReview ? '' : focusedTrade.entries.length > 1 ? 'AVG ENTRY' : 'ENTRY', paint.accent, false);
    level(f.exitPrice, decisionReview ? '' : 'EXIT', f.pnl == null || f.pnl >= 0 ? paint.green : paint.red);
    level(f.initialStop, 'INITIAL STOP', paint.red); level(f.target, 'TARGET', paint.green);
    if (f.exitStop !== f.initialStop) level(f.exitStop, 'STOP AT EXIT', paint.red);
  }
  function updateRangeStats() {
    $('range-summary').hidden = !prefs.rangeStats;
    if (!prefs.rangeStats) return;
    const {start, end} = windowState;
    if (!rangeCache || rangeCache.start !== start || rangeCache.end !== end) rangeCache = {start, end, values: M.rangeStats(D, windowState)};
    const v = rangeCache.values;
    $('range-summary').textContent = `VISIBLE RANGE · ${M.dataWindow(N, windowState).size} candles · Price change ${num(v.change)}% · High ${num(v.high)} · Low ${num(v.low)} · Volume ${num(v.volume)}\nExecutions ${v.executions} · Closed trades ${v.exits} · Realized PnL of exits ${num(v.pnl)} (account currency)`;
  }
  function updateMeasurement() {
    $('measure').setAttribute('aria-pressed', String(measuring)); $('clear-drawings').disabled = !measurePoints.length;
    $('measurement-summary').hidden = !measuring && !measurePoints.length;
    if (!measurePoints.length) $('measurement-summary').textContent = 'MEASURE · Click the start and end points on Price. Drag still pans the charts.';
    else if (measurePoints.length === 1) $('measurement-summary').textContent = `MEASURE · A: ${D.times[measurePoints[0].bar]} UTC · ${num(measurePoints[0].value)} · Click the second point on Price.`;
    else {
      const [a, b] = measurePoints, m = M.measurePrice(D.times, a, b);
      $('measurement-summary').textContent = `MEASURE · Δ price ${num(m.delta)} · ${num(m.percent)}% · ${m.bars} candles · ${num(m.minutes)} minutes\nA ${D.times[a.bar]} UTC · ${num(a.value)} → B ${D.times[b.bar]} UTC · ${num(b.value)}`;
    }
  }
  function drawMeasurement(scene, ctx, g) {
    if (!measurePoints.length) return;
    ctx.save(); ctx.beginPath(); ctx.rect(g.left, g.top, g.right - g.left, g.bottom - g.top); ctx.clip();
    ctx.strokeStyle = paint.accent; ctx.fillStyle = paint.accent; ctx.lineWidth = 1.6; ctx.setLineDash([5, 3]);
    measurePoints.forEach(point => {
      const x = g.px(point.bar); ctx.beginPath(); ctx.moveTo(x, g.top); ctx.lineTo(x, g.bottom); ctx.stroke();
      if (scene.price) { ctx.beginPath(); ctx.arc(x, g.py(point.value), 4, 0, Math.PI * 2); ctx.fill(); }
    });
    if (scene.price && measurePoints.length === 2) {
      const [a, b] = measurePoints; ctx.setLineDash([]); ctx.beginPath(); ctx.moveTo(g.px(a.bar), g.py(a.value)); ctx.lineTo(g.px(b.bar), g.py(b.value)); ctx.stroke();
      const m = M.measurePrice(D.times, a, b); ctx.font = '11px ' + uiFont; ctx.fillText(`Δ ${num(m.delta)} (${num(m.percent)}%) · ${m.bars} bars`, g.left + 10, g.top + 17);
    }
    ctx.restore();
  }
  function renderEvents() {
    eventsDirty = false;
    filteredEvents = D.events.filter(e => matchSignalSide(e.side) &&
      M.eventMatches(e, eventQuery, eventKind, windowState, visibleEvents));
    const pageCount = Math.max(1, Math.ceil(filteredEvents.length / 100)); eventPage = M.clamp(eventPage, 0, pageCount - 1);
    const fragment = document.createDocumentFragment();
    filteredEvents.slice(eventPage * 100, (eventPage + 1) * 100).forEach(e => {
      const tr = node('tr'); tr.tabIndex = 0; tr.dataset.bar = e.bar; if (pinned && e.bar === selected) tr.classList.add('selected');
      const side = node('td'); side.appendChild(node('span', (e.side === 'long' ? '↑ ' : '↓ ') + e.side, 'side-badge ' + e.side));
      const action = node('td'); action.appendChild(node('span', e.kind, 'action-badge ' + e.kind));
      tr.append(node('td', e.execution_time), side, action, node('td', num(e.price)),
        node('td', e.decision?.label || e.reason));
      const pnl = e.result?.profit, cell = node('td', num(pnl), M.finite(pnl) ? pnl >= 0 ? 'positive' : 'negative' : ''); tr.appendChild(cell);
      tr.onclick = () => openTrade(e); tr.onkeydown = event => { if (event.key === 'Enter') openTrade(e); }; fragment.appendChild(tr);
    });
    if (!filteredEvents.length) { const row = node('tr'), cell = node('td', 'No matching execution events.'); cell.colSpan = 6; row.appendChild(cell); fragment.appendChild(row); }
    $('trades').replaceChildren(fragment); $('event-count').textContent = `${filteredEvents.length} / ${D.events.length} events`;
    $('event-page').textContent = `Page ${eventPage + 1} / ${pageCount}`; $('events-prev').disabled = eventPage === 0; $('events-next').disabled = eventPage >= pageCount - 1;
  }
  function exportPreview(blob, suffix, csv = null) {
    if (exportURL) URL.revokeObjectURL(exportURL);
    exportURL = URL.createObjectURL(blob);
    const isCSV = csv !== null;
    $('export-title').textContent = isCSV ? 'Visible candles · CSV preview' : 'Visible charts · PNG preview';
    $('export-description').textContent = isCSV ? `${M.dataWindow(N, windowState).size} candles · original values of all indicators and signals. Save the file or copy the CSV.` : 'Visible panels with current scales. Save the PNG, or right-click the preview to save the image.';
    $('save-export').href = exportURL; $('save-export').download = `${D.title.replace(/[^a-z0-9]+/gi, '_')}_${suffix}`;
    $('copy-csv').hidden = !isCSV; $('csv-preview').hidden = !isCSV; $('png-preview').hidden = isCSV;
    if (isCSV) { $('csv-preview').value = csv; $('png-preview').removeAttribute('src'); }
    else { $('png-preview').src = exportURL; $('csv-preview').value = ''; }
    $('export-dialog').showModal();
  }
  function exportCSV() {
    const financial = D.panels[1]?.series || {};
    const series = [...Object.entries(D.candles), ...Object.entries(D.overlays).map(([name, values]) => ['overlay_' + name, values]), ...Object.entries(D.indicators).map(([name, values]) => ['indicator_' + name, values]),
      ['capital', financial.capital || D.equity.map(r => r[1])], ['equity', financial.equity || D.equity.map(r => r[2])], ['signal_long', D.signals.long], ['signal_short', D.signals.short]];
    const rows = [['open_utc', 'close_utc', ...series.map(([name]) => name)].map(M.csvCell).join(',')];
    const actual = M.dataWindow(N, windowState);
    for (let i = actual.start; i < actual.end; i++) rows.push([D.times[i], D.close_times[i], ...series.map(([, values]) => values[i])].map(M.csvCell).join(','));
    const csv = rows.join('\r\n');
    exportPreview(new Blob(['\ufeff' + csv], {type: 'text/csv;charset=utf-8'}), 'visible_candles.csv', csv);
  }
  async function exportPNG() {
    if (!scenes.length) { toast('Show a panel before exporting.'); return; }
    if (document.fonts) await document.fonts.ready;
    if (!scenes.length) return;
    // Redraw after font/theme changes before copying the canvases.
    scenes.forEach(scene => { drawBase(scene, true); drawCursor(scene, true); });
    const canvas = document.createElement('canvas'), width = Math.max(900, ...scenes.map(s => s.wrap.clientWidth + 32));
    const headerHeight = focusedTrade ? 110 : 75;
    canvas.width = width; canvas.height = headerHeight + scenes.reduce((height, scene) => height + scene.wrap.clientHeight + 65, 0);
    const ctx = canvas.getContext('2d'); ctx.fillStyle = paint.bg; ctx.fillRect(0, 0, canvas.width, canvas.height); ctx.fillStyle = paint.text; ctx.font = '600 18px ' + uiFont; ctx.fillText(D.title + ' | ' + D.symbol + ' | ' + D.timeframe, 18, 29);
    const actual = M.dataWindow(N, windowState);
    ctx.font = '12px ' + uiFont; ctx.fillStyle = paint.muted; ctx.fillText(`${D.times[actual.start] || 'No candles'} — ${D.times[actual.end - 1] || ''} UTC`, 18, 52);
    if (focusedTrade) {
      ctx.fillStyle = paint.accent; ctx.font = '12px ' + uiFont;
      ctx.fillText(`${$('focus-title').textContent} · Fees ${num(focusDetails.fees)} · Net PnL ${num(focusDetails.pnl)}`.slice(0, Math.floor((width - 36) / 7)), 18, 77);
    }
    let y = headerHeight;
    scenes.forEach(scene => {
      ctx.fillStyle = paint.text; ctx.font = '600 14px ' + uiFont; ctx.fillText(scene.definition.title, 18, y + 15); ctx.font = '11px ' + uiFont;
      const text = activeSceneLines(scene).map(l => l.name).join(' · '); ctx.fillStyle = paint.muted; ctx.fillText(text.slice(0, Math.floor(width / 7)), 18, y + 32);
      ctx.drawImage(scene.canvas, 16, y + 40, scene.wrap.clientWidth, scene.wrap.clientHeight); ctx.drawImage(scene.cursor, 16, y + 40, scene.wrap.clientWidth, scene.wrap.clientHeight); y += scene.wrap.clientHeight + 65;
    });
    canvas.toBlob(blob => { if (blob) exportPreview(blob, 'visible_charts.png'); }, 'image/png');
  }
  $('title').textContent = D.title; $('run-context').textContent = `${D.symbol} · ${D.timeframe} · UTC · ${num(N)} candles`; $('notes').textContent = D.execution_notes;
  const statLabels = decisionReview
    ? [['total_profit_percent', 'بازده خالص حساب'], ['maximum_drawdown', 'بیشترین افت'], ['final_balance', 'موجودی پایان']]
    : [['closed_trades', 'Closed trades'], ['total_profit_percent', 'Net return %'], ['maximum_drawdown', 'Max drawdown %'], ['final_balance', 'Final balance'], ['open_positions', 'Open positions']];
  const statNumber = new Intl.NumberFormat('en-US', {maximumFractionDigits: 2});
  statLabels.forEach(([name, label]) => {
    const stat = node('div', null, 'stat'), value = D.summary[name];
    const display = decisionReview && M.finite(value) ? statNumber.format(value) + (name === 'final_balance' ? '' : '%') : num(value);
    stat.append(node('small', label), node('strong', display, name === 'total_profit_percent' ? value >= 0 ? 'positive' : 'negative' : ''));
    $('stats').appendChild(stat);
  });
  $('params').textContent = JSON.stringify(D.parameters, null, 2); $('metrics').textContent = JSON.stringify(D.summary, null, 2);
  $('parameter-search').oninput = e => { const query = e.target.value.toLowerCase(); $('params').textContent = JSON.stringify(Object.fromEntries(Object.entries(D.parameters).filter(([name, value]) => `${name} ${value}`.toLowerCase().includes(query))), null, 2); };
  $('toggle-sidebar').onclick = () => { rememberView('Panels menu'); prefs.sidebar = !prefs.sidebar; configureApp(); save(); };
  $('toggle-inspector').onclick = () => { rememberView('Inspector'); prefs.inspector = !prefs.inspector; configureApp(); requestDraw(false, true); save(); };
  $('tooltip').onpointerenter = () => { if (hoverEvent) { clearTimeout(hoverTimer); tooltipHeld = true; } };
  $('tooltip-text').onfocus = () => $('tooltip').onpointerenter();
  $('tooltip').onpointerleave = () => { tooltipHeld = false; clearHover(); };
  $('tooltip-details').onclick = () => { if (hoverEvent) openTrade(hoverEvent, hover?.marker?.events); };
  $('close-trade').onclick = leaveTrade;
  $('trade-dialog').oncancel = event => { event.preventDefault(); leaveTrade(); };
  $('trade-dialog').onpointerdown = event => { backdropPress = event.target === $('trade-dialog'); };
  $('trade-dialog').onclick = event => {
    if (backdropPress && event.target === $('trade-dialog')) {
      const {top, left, bottom, right} = $('trade-dialog').getBoundingClientRect();
      if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) leaveTrade();
    }
    backdropPress = false;
  };
  $('trade-focus-chart').onclick = () => {
    const event = orderedEvents[tradeIndex], trade = tradeCatalog.byEvent.get(event);
    if (!trade) return;
    if (focusedTrade !== trade) focusOnTrade(trade, event);
    $('trade-dialog').close(); $('trade-focus').scrollIntoView?.({behavior: 'smooth', block: 'start'});
  };
  $('focus-selected-trade').onclick = () => {
    const event = orderedEvents[tradeIndex] || (eventMap.get(selected) || []).find(e => tradeCatalog.byEvent.has(e));
    const trade = tradeCatalog.byEvent.get(event); if (trade) focusOnTrade(trade, event);
    $('tools-menu').open = false;
  };
  $('focus-clear').onclick = $('leave-trade').onclick = leaveTrade;
  $('review-trade-details').onclick = () => {
    if (!focusedTrade) return;
    const event = orderedEvents[tradeIndex];
    openTrade(tradeCatalog.byEvent.get(event) === focusedTrade ? event : focusedTrade.exit || focusedTrade.entry);
  };
  if (decisionReview) {
    $('review-price-overlays').onclick = () => {
      focusPriceOverlays = !focusPriceOverlays; updateTradeFocus(); requestDraw();
    };
    decisionReview.mount($('decision-review'), D, tradeCatalog.trades, openTrade);
  }
  $('focus-refit').onclick = () => { if (focusedTrade) focusOnTrade(focusedTrade); };
  $('focus-entry-jump').onclick = () => { if (focusDetails?.entryBar != null) jump(focusDetails.entryBar); };
  $('focus-exit-jump').onclick = () => { if (focusDetails?.exitBar != null) jump(focusDetails.exitBar); };
  for (const [id, direction] of [['focus-prev', -1], ['focus-next', 1]]) $(id).onclick = () => {
    const trade = tradeCatalog.trades[tradeCatalog.trades.indexOf(focusedTrade) + direction];
    if (trade) focusOnTrade(trade);
  };
  $('trade-prev').onclick = () => { if (tradeIndex > 0) openTrade(orderedEvents[tradeIndex - 1]); };
  $('trade-next').onclick = () => { if (tradeIndex + 1 < orderedEvents.length) openTrade(orderedEvents[tradeIndex + 1]); };
  $('trade-picker').onchange = e => { const event = orderedEvents[Number(e.target.value)]; if (event) openTrade(event); };
  $('measure').onclick = () => {
    rememberView('Measurement tool'); measuring = !measuring;
    if (measuring) { measurePoints = []; if (!scenes.some(scene => scene.price)) { prefs.panels[0].visible = true; rebuild(); save(); } }
    else if (measurePoints.length < 2) measurePoints = [];
    updateMeasurement(); requestDraw(false); $('tools-menu').open = false;
  };
  $('clear-drawings').onclick = () => { rememberView('Clear measurement'); measurePoints = []; measuring = false; updateMeasurement(); requestDraw(false); };
  $('range-stats').onclick = () => { rememberView('Range statistics'); prefs.rangeStats = !prefs.rangeStats; configureApp(); save(); };
  $('crosshair').onclick = () => { rememberView('Crosshair'); prefs.crosshair = !prefs.crosshair; configureApp(); requestDraw(false); save(); };
  $('best-trade').disabled = !bestExit; $('worst-trade').disabled = !worstExit;
  $('best-trade').onclick = () => { if (bestExit) { $('tools-menu').open = false; openTrade(bestExit); } };
  $('worst-trade').onclick = () => { if (worstExit) { $('tools-menu').open = false; openTrade(worstExit); } };
  $('quick-view').onchange = e => {
    const mode = e.target.value; if (!mode) return;
    rememberView('Quick view'); prefs = M.quickView(prefs, mode, D.panels, N, __WINDOW__, innerWidth);
    rebuild(); save(); e.target.value = ''; toast('View updated · Panels restores individual charts · Undo returns your previous view.');
  };
  $('undo-view').onclick = undoView;
  $('theme').onclick = () => { rememberView('Color theme'); prefs.theme = prefs.theme === 'dark' ? 'light' : 'dark'; rebuild(); save(); };
  $('fit-scales').onclick = () => {
    rememberView('Fit charts'); prefs.width = 0;
    [...prefs.panels, prefs.compare].forEach(state => { state.auto = true; state.scale = 1; state.shift = 0; state.axis = null; });
    scenes.forEach(updateAuto);
    configureApp(); requestDraw(); save(); toast('All Y axes fitted · time window preserved.');
  };
  $('date-form').onsubmit = e => {
    e.preventDefault(); const bar = M.nearestBar(D.times, $('jump-date').value);
    if (bar < 0) { toast('Choose a valid UTC date in a chart with candles.'); return; }
    if (visibleSignal(bar)) selectSignal(bar); else jump(bar);
    toast('Selected nearest candle: ' + String(D.times[bar]).slice(0, 19) + ' UTC');
  };
  $('selection-pin').onclick = () => { if (!N) return; pinned = !pinned; requestDraw(false, true); renderEvents(); };
  $('help').onclick = () => $('help-dialog').showModal();
  $('close-help').onclick = () => $('help-dialog').close();
  $('fullscreen').onclick = async () => {
    if (focusMode) { await exitFullscreen(); return; }
    setFocusMode(true);
    if (document.fullscreenEnabled && document.documentElement.requestFullscreen) {
      try {
        await document.documentElement.requestFullscreen();
        if (!focusMode && document.fullscreenElement) await exitFullscreen();
      }
      catch (_) { if (focusMode) toast('Full screen page view · press Esc to exit.'); }
    } else toast('Full screen page view · press Esc to exit.');
  };
  document.addEventListener('fullscreenchange', () => {
    if (!document.fullscreenElement) { restorePanel(); setFocusMode(false); }
    requestDraw();
  });
  $('layout').onchange = e => { rememberView('Layout'); prefs.layout = e.target.value; prefs.panels.forEach(p => { p.span = prefs.layout === 'grid' ? 6 : 12; p.manualWidth = false; }); rebuild(); save(); };
  $('markers').onchange = e => {
    rememberView('Execution markers'); prefs.markers = e.target.checked;
    document.querySelectorAll('.execution-key').forEach(key => { key.hidden = !prefs.markers || !D.events.length; });
    requestDraw(); save();
  };
  $('compare-scale').onchange = e => { rememberView('Comparison scale'); prefs.compareScale = e.target.value; prefs.compare.scale = 1; prefs.compare.shift = 0; prefs.compare.axis = null; rebuild(); save(); };
  $('free-pan').onclick = () => {
    rememberView('Free pan', true); prefs.freePan = !prefs.freePan;
    if (!prefs.freePan) applyWindow(windowState);
    configureApp(); requestDraw(); save();
  };
  $('price-volume').onclick = () => { rememberView('Price volume'); prefs.priceVolume = !prefs.priceVolume; configureApp(); scenes.filter(s => s.price).forEach(s => requestDraw(true, false, s)); save(); };
  $('compare-price').onchange = e => { rememberView('Comparison price'); prefs.comparePrice = e.target.checked; rebuild(); save(); };
  $('workspace-width').onchange = e => { rememberView('Workspace width'); prefs.width = Number(e.target.value); configureApp(); save(); };
  $('show-all').onclick = () => { rememberView('Show all'); prefs.panels.forEach(p => { p.visible = true; p.hidden = []; }); rebuild(); save(); };
  $('restore-empty').onclick = () => $('show-all').click();
  $('reset').onclick = () => { rememberView('Reset view', true); focusedTrade = null; focusDetails = null; focusReturn = null; measuring = false; measurePoints = []; prefs = M.preferences(null, D.panels, N, __WINDOW__); if (innerWidth < 760) { prefs.sidebar = false; prefs.inspector = false; } pinned = false; selected = Math.max(0, N - 1); windowState = M.timeWindow(N, prefs.size, N); rebuild(); renderEvents(); save(); toast('Default panels, sizes and scales restored · Undo returns your previous view.'); };
  $('oldest').onclick = () => applyWindow({...windowState, end: windowState.size}); $('latest').onclick = () => applyWindow({...windowState, end: N});
  $('prev').onclick = () => navigate(-Math.round(windowState.size / 2)); $('next').onclick = () => navigate(Math.round(windowState.size / 2));
  $('zoom-in').onclick = () => zoom(.8); $('zoom-out').onclick = () => zoom(1.25);
  $('window').onchange = e => applyWindow({...windowState, size: Number(e.target.value) || windowState.size});
  $('window').oninput = e => { if (Number(e.target.value) > 0) applyWindow({...windowState, size: Number(e.target.value)}); };
  $('range').oninput = e => applyWindow({...windowState, end: Number(e.target.value) + windowState.size});
  $('unpin').onclick = () => { pinned = false; requestDraw(false, true); renderEvents(); };
  $('event-search').oninput = e => { eventQuery = e.target.value; eventPage = 0; renderEvents(); }; $('event-kind').onchange = e => { eventKind = e.target.value; eventPage = 0; renderEvents(); };
  $('visible-events').onchange = e => { visibleEvents = e.target.checked; eventPage = 0; renderEvents(); };
  $('events-prev').onclick = () => { eventPage--; renderEvents(); }; $('events-next').onclick = () => { eventPage++; renderEvents(); };
  $('previous-trade').onclick = () => moveTrade(-1); $('next-trade').onclick = () => moveTrade(1); $('export-csv').onclick = exportCSV; $('export-png').onclick = exportPNG;
  $('close-export').onclick = () => $('export-dialog').close();
  $('copy-csv').onclick = async () => {
    try { await navigator.clipboard.writeText($('csv-preview').value); toast('CSV copied.'); }
    catch (_) { $('csv-preview').focus(); $('csv-preview').select(); toast('CSV selected · press Ctrl+C to copy.'); }
  };
  window.addEventListener('keydown', e => {
    if ($('export-dialog').open || $('help-dialog').open) return;
    if ($('trade-dialog').open) {
      if (e.key === 'Escape') { e.preventDefault(); leaveTrade(); }
      return;
    }
    if (e.key === 'Escape') {
      if (focusedTrade) { e.preventDefault(); leaveTrade(); return; }
      if (tooltipHeld) { clearHover(); return; }
      if (expandedScene) { e.preventDefault(); restorePanel(); return; }
      if (focusMode) { e.preventDefault(); exitFullscreen(); return; }
    }
    if (e.target === $('tooltip-text') || ['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON', 'SUMMARY'].includes(e.target.tagName) || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key.toLowerCase() === 'm') $('measure').click();
    if (e.key.toLowerCase() === 'r') $('range-stats').click();
    if (e.key.toLowerCase() === 'c') $('clear-drawings').click();
    if (e.key === 'ArrowLeft') { e.preventDefault(); navigate(-Math.round(windowState.size / 2)); }
    if (e.key === 'ArrowRight') { e.preventDefault(); navigate(Math.round(windowState.size / 2)); }
    if (e.key === 'Home') { e.preventDefault(); $('oldest').click(); } if (e.key === 'End') { e.preventDefault(); $('latest').click(); }
    if (e.key === '+' || e.key === '=') zoom(.8); if (e.key === '-') zoom(1.25);
    if (e.key === 'Escape') { pinned = false; clearHover(); if (measuring && measurePoints.length < 2) measurePoints = []; measuring = false; updateMeasurement(); requestDraw(false, true); renderEvents(); }
  });
  rebuild(); initSignalReview(); renderEvents(); updateUndo();
  if (document.fonts) document.fonts.ready.then(() => requestDraw(true, true));
};
