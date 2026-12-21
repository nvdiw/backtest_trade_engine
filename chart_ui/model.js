/* Pure view calculations. Raw candles, fills and indicator arrays stay untouched. */
(function (root) {
  'use strict';
  const finite = v => typeof v === 'number' && Number.isFinite(v);
  const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
  function bounded(value, fallback, lo, hi) {
    return finite(value) ? clamp(value, lo, hi) : fallback;
  }
  function timeWindow(count, size, end, free = false) {
    const n = Math.max(0, Math.floor(count));
    size = n ? Math.round(bounded(size, Math.min(500, n), 1, Math.min(4000, n))) : 0;
    end = Math.round(bounded(end, n, free && n ? 1 : size, free && n ? n + size - 1 : n));
    return {size, end, start: end - size};
  }
  function zoomWindow(count, window, factor, anchor = .5, free = false) {
    const fraction = bounded(anchor, .5, 0, 1);
    const size = clamp(Math.round(window.size * factor), Math.min(20, count), Math.min(4000, count));
    const bar = window.start + fraction * window.size;
    return timeWindow(count, size, bar + (1 - fraction) * size, free);
  }
  function dataWindow(count, window) {
    const start = clamp(window.start, 0, count), end = clamp(window.end, 0, count);
    return {start, end, size: Math.max(0, end - start)};
  }
  function validAxis(axis) {
    return axis && finite(axis.lo) && finite(axis.hi) && axis.hi > axis.lo ?
      {lo: axis.lo, hi: axis.hi, scale: bounded(axis.scale, 1, .2, 8)} : null;
  }
  function manualAxis(axis, scale) {
    if (scale === axis.scale) return {lo: axis.lo, hi: axis.hi};
    const center = (axis.lo + axis.hi) / 2, half = (axis.hi - axis.lo) * axis.scale / scale / 2;
    return {lo: center - half, hi: center + half};
  }
  function panelOrder(order, count) {
    const ids = [...Array(count).keys(), 'compare'];
    return [...new Set([...(Array.isArray(order) ? order.filter(id => ids.includes(id)) : []), ...ids])];
  }
  function extent(series, start, end) {
    let lo = Infinity, hi = -Infinity;
    for (const values of series) for (let i = start; i < end; i++) {
      const value = values[i];
      if (finite(value)) { lo = Math.min(lo, value); hi = Math.max(hi, value); }
    }
    return lo === Infinity ? {lo: 0, hi: 1, empty: true} : {lo, hi, empty: false};
  }
  function normalize(value, range) {
    if (!finite(value)) return null;
    return range.hi === range.lo ? 50 : (value - range.lo) * 100 / (range.hi - range.lo);
  }
  function axisRange(range, scale = 1, shift = 0, limits = null) {
    let {lo, hi} = limits ? {lo: limits[0], hi: limits[1]} : range;
    const gap = Math.max((hi - lo) * .08, Math.abs(hi) * .001, 1e-8);
    const width = (hi - lo + gap * 2) / bounded(scale, 1, .2, 8);
    const center = (hi + lo) / 2 + width * bounded(shift, 0, -20, 20);
    return {lo: center - width / 2, hi: center + width / 2};
  }
  function preferences(saved, panels, count, initialSize) {
    saved = saved && typeof saved === 'object' ? saved : {};
    const axes = value => {
      const scale = bounded(value?.scale, 1, .2, 8), shift = bounded(value?.shift, 0, -20, 20), axis = validAxis(value?.axis);
      const auto = typeof value?.auto === 'boolean' ? value.auto : !axis && scale === 1 && shift === 0;
      return {auto, scale: auto ? 1 : scale, shift: auto ? 0 : shift, axis: auto ? null : axis};
    };
    const layout = ['stack', 'grid', 'compare'].includes(saved.layout) ? saved.layout : 'stack';
    const result = {
      layout, theme: saved.theme === 'light' ? 'light' : 'dark', compareScale: saved.compareScale === 'raw' ? 'raw' : 'normalized',
      comparePrice: saved.comparePrice === true, markers: saved.markers !== false,
      sidebar: saved.sidebar !== false, inspector: saved.inspector !== false,
      crosshair: saved.crosshair !== false, rangeStats: saved.rangeStats === true,
      freePan: saved.freePan !== false, priceVolume: saved.priceVolume !== false,
      order: panelOrder(saved.order, panels.length),
      width: saved.width === 0 ? 0 : Math.round(bounded(saved.width, 0, 720, 2400)),
      size: timeWindow(count, saved.size ?? initialSize, count).size,
      end: timeWindow(count, saved.size ?? initialSize, saved.end ?? count, saved.freePan !== false).end,
      panels: panels.map((panel, i) => {
        const p = saved.panels?.[i] && typeof saved.panels[i] === 'object' ? saved.panels[i] : {};
        const hidden = Array.isArray(p.hidden) ? p.hidden.filter(k => Object.hasOwn(panel.series, k) || (i === 0 && k === '__close__')) : [];
        const volumeOnly = i > 0 && Object.keys(panel.series).length === 1 && Object.hasOwn(panel.series, 'volume');
        const height = i === 0 ? 410 : panel.trade_scores ? 280 : 240;
        return {visible: p.visible == null ? !volumeOnly : p.visible !== false, height: Math.round(bounded(p.height, height, 180, 1200)),
          span: [4, 6, 8, 12].includes(p.span) ? p.span : layout === 'grid' ? 6 : 12, manualWidth: p.manualWidth === true,
          ...axes(p), hidden};
      }),
      compare: {height: Math.round(bounded(saved.compare?.height, 380, 180, 1200)),
        span: [4, 6, 8, 12].includes(saved.compare?.span) ? saved.compare.span : 12,
        manualWidth: saved.compare?.manualWidth === true,
        ...axes(saved.compare)}
    };
    return result;
  }
  function eventMatches(event, query, kind, window, visibleOnly) {
    if (kind !== 'all' && event.kind !== kind) return false;
    if (visibleOnly && (event.bar < window.start || event.bar >= window.end)) return false;
    return !query || [event.side, event.kind, event.reason, event.execution_time, event.trade_id]
      .join(' ').toLowerCase().includes(query.toLowerCase());
  }
  function csvCell(value) {
    const text = value == null ? '' : String(value);
    // Spreadsheet formulas must remain literal text when exported.
    const safe = /^[=+@\t\r]/.test(text) || (/^-/.test(text) && !finite(value)) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
  }
  function quickView(saved, mode, panels, count, initialSize, screenWidth) {
    const result = preferences(saved, panels, count, initialSize);
    if (!['overview', 'price', 'performance', 'compare'].includes(mode)) return result;
    result.layout = mode === 'compare' ? 'compare' : 'stack'; result.width = 0;
    result.sidebar = false; result.inspector = mode === 'overview' && screenWidth >= 1250;
    result.panels.forEach((state, i) => {
      const financial = Object.keys(panels[i].series).some(key => ['capital', 'equity'].includes(key));
      state.visible = mode === 'price' ? i === 0 : mode === 'performance' ? i === 0 || financial : true;
      state.span = 12; state.manualWidth = false;
      state.height = i === 0 ? mode === 'price' ? 560 : 410 : financial || panels[i].trade_scores ? 280 : 240;
    });
    if (mode === 'compare') { result.compareScale = 'normalized'; result.compare.auto = true; result.compare.scale = 1; result.compare.shift = 0; result.compare.axis = null; result.compare.span = 12; result.compare.manualWidth = false; }
    return result;
  }
  function utcTime(value) {
    let text = String(value ?? '').trim().replace(' ', 'T').replace(/(\.\d{3})\d+/, '$1');
    if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(text)) text += 'Z';
    return Date.parse(text);
  }
  function nearestBar(times, date) {
    const target = utcTime(date); if (!times.length || !Number.isFinite(target)) return -1;
    let left = 0, right = times.length;
    while (left < right) { const mid = Math.floor((left + right) / 2); if (utcTime(times[mid]) < target) left = mid + 1; else right = mid; }
    if (left === 0) return 0; if (left === times.length) return left - 1;
    return target - utcTime(times[left - 1]) <= utcTime(times[left]) - target ? left - 1 : left;
  }
  function pointerLocation(g, x, y) {
    const zone = x >= g.right ? 'value' : y >= g.bottom ? 'time' : 'plot';
    const bar = clamp(Math.floor(g.start + (x - g.left) / (g.right - g.left) * (g.end - g.start)), g.start, g.end - 1);
    const value = g.range.hi - clamp((y - g.top) / ((g.valueBottom ?? g.bottom) - g.top), 0, 1) * (g.range.hi - g.range.lo);
    return {zone, bar, value, x: clamp(x, g.left, g.right), y: clamp(y, g.top, g.bottom)};
  }
  function dragTimeWindow(count, window, deltaX, width, anchor, free = false) {
    const factor = Math.exp(clamp(deltaX / Math.max(80, width * .65), -5, 5));
    const size = clamp(Math.round(window.size * factor), 1, Math.min(4000, count));
    const fraction = bounded(anchor, .5, 0, 1), bar = window.start + fraction * window.size;
    return timeWindow(count, size, bar + (1 - fraction) * size, free);
  }
  function measurePrice(times, a, b) {
    const delta = b.value - a.value;
    return {delta, percent: a.value === 0 ? null : delta / Math.abs(a.value) * 100,
      bars: Math.abs(b.bar - a.bar), minutes: Math.abs(utcTime(times[b.bar]) - utcTime(times[a.bar])) / 60000};
  }
  function rangeStats(data, window) {
    const {close, high, low, volume} = data.candles, {start, end} = dataWindow(close?.length || 0, window);
    let hi = -Infinity, lo = Infinity, totalVolume = 0, executions = 0, exits = 0, pnl = 0;
    for (let i = start; i < end; i++) {
      if (finite(high?.[i])) hi = Math.max(hi, high[i]);
      if (finite(low?.[i])) lo = Math.min(lo, low[i]);
      if (finite(volume?.[i])) totalVolume += volume[i];
    }
    for (const event of data.events) if (event.bar >= start && event.bar < end) {
      executions++;
      if (event.kind === 'close') { exits++; if (finite(event.result?.profit)) pnl += event.result.profit; }
    }
    const first = close?.[start], last = close?.[end - 1];
    return {high: hi === -Infinity ? null : hi, low: lo === Infinity ? null : lo,
      volume: volume ? totalVolume : null, executions, exits, pnl,
      change: finite(first) && finite(last) && first !== 0 ? (last - first) / Math.abs(first) * 100 : null};
  }
  function tradeIndex(events) {
    const trades = [], byEvent = new Map(), active = [];
    const idOf = e => e.trade_id ?? e.position?.trade_id ?? e.result?.trade_id;
    const sameSide = (trade, e) => trade.side === e.side;
    for (const event of [...events].sort((a, b) => a.bar - b.bar)) {
      const id = idOf(event), hasId = id != null && id !== '';
      let trade = null;
      if (event.kind === 'open') {
        // Additional entries with an explicit position ID belong to that position.
        trade = hasId ? active.find(t => t.id === id && sameSide(t, event)) : null;
        if (!trade) {
          trade = {id: hasId ? id : null, side: event.side, entry: event, exit: null, entries: [], events: [], pairing: hasId ? 'id' : 'sequence'};
          trades.push(trade); active.push(trade);
        }
        trade.entries.push(event);
      } else if (event.kind === 'close') {
        let candidates = active.filter(t => sameSide(t, event) && (!hasId || t.id === id));
        if (!hasId && Number.isInteger(event.position?.entry_index)) candidates = candidates.filter(t => t.entry.bar === event.position.entry_index);
        if (candidates.length === 1) {
          trade = candidates[0]; active.splice(active.indexOf(trade), 1);
          if (!hasId) trade.pairing = 'sequence';
        } else {
          candidates.forEach(t => { t.uncertain = true; });
          trade = {id: hasId ? id : null, side: event.side, entry: null, exit: null, entries: [], events: [], pairing: 'unmatched'};
          trades.push(trade);
        }
        trade.exit = event;
      } else if (hasId) {
        const candidates = active.filter(t => t.id === id && sameSide(t, event));
        if (candidates.length === 1) trade = candidates[0];
      }
      if (trade) { trade.events.push(event); byEvent.set(event, trade); }
    }
    return {trades, byEvent};
  }
  function describeTrade(trade, times) {
    const first = (...values) => values.find(finite) ?? null;
    const entry = trade.entry, exit = trade.exit, latest = trade.entries.at(-1), position = exit?.position ?? latest?.position;
    const settled = exit?.result, opened = latest?.result;
    const snapshotBar = position?.entry_index;
    const entryBar = entry ? entry.bar : Number.isInteger(snapshotBar) && snapshotBar >= 0 && snapshotBar < times.length && snapshotBar <= exit?.bar ? snapshotBar : null;
    const exitBar = exit?.bar ?? null, endBar = exitBar ?? times.length - 1;
    const entryTime = entry?.execution_time ?? position?.open_time_value ?? settled?.open_time ?? (entryBar == null ? null : times[entryBar]);
    const exitTime = exit?.execution_time ?? settled?.close_time_value ?? (exitBar == null ? null : times[exitBar]);
    const elapsed = entryTime && exitTime ? (utcTime(exitTime) - utcTime(entryTime)) / 60000 : null;
    const entryPrice = first(position?.entry_price, settled?.entry_price, opened?.entry_price, trade.entries.length === 1 ? latest?.price : null);
    const initialStop = first(entry?.stop, entry?.result?.stop);
    const margin = first(settled?.margin, settled?.amount, position?.margin, opened?.margin, opened?.amount);
    const leverage = first(settled?.leverage, position?.leverage, opened?.leverage);
    const size = first(position?.position_size, settled?.position_size, opened?.position_size);
    const notional = first(size !== null && entryPrice > 0 ? size * entryPrice : null, opened?.position_value,
      margin !== null && leverage > 0 ? margin * leverage : null);
    const quantity = first(size, notional !== null && entryPrice > 0 ? notional / entryPrice : null);
    const stopDistance = entryPrice > 0 && initialStop > 0 && trade.entries.length === 1
      ? trade.side === 'short' ? initialStop - entryPrice : entryPrice - initialStop : null;
    const fees = first(settled?.total_fee, settled?.fee_paid), pnl = first(settled?.profit);
    // Older journal rows store net and costs, while new receipts also store settled gross PnL.
    const grossPnl = first(settled?.pnl, pnl !== null && fees !== null ? pnl + fees : null);
    return {entryBar, exitBar, endBar, entryTime, exitTime,
      entryPrice, exitPrice: first(exit?.price, settled?.close_price),
      initialStop, exitStop: first(exit?.stop, settled?.stop), target: first(entry?.target, entry?.result?.target, exit?.target, settled?.target),
      margin, leverage, notional, quantity, initialRisk: stopDistance > 0 && quantity > 0 ? stopDistance * quantity : null,
      fees, pnl, grossPnl, netMarginReturn: pnl !== null && margin > 0 ? pnl / margin * 100 : null,
      entryFee: first(settled?.entry_fee), exitFee: first(settled?.exit_fee), fundingFee: first(settled?.funding_fee),
      liquidation: settled?.liquidated === true || settled?.close_price_role === 'trigger_not_fill' ||
        settled?.metadata?.close_price_role === 'trigger_not_fill' || exit?.reason === 'liquidation_exit',
      bars: entryBar == null ? null : endBar - entryBar + 1, minutes: finite(elapsed) && elapsed >= 0 ? elapsed : null,
      status: exit ? entryBar == null ? 'Unmatched exit' : 'Closed' : trade.uncertain ? 'Unresolved position' : 'Open', pairing: trade.pairing};
  }
  function tradeWindow(count, details, free = true) {
    const start = details.entryBar ?? details.exitBar ?? 0, end = details.endBar;
    const duration = Math.max(1, end - start + 1), padding = Math.min(500, Math.max(8, Math.ceil(duration * .15)));
    // Long trades remain navigable through Entry / Exit; drawing is still bounded.
    const size = Math.min(count, 4000, Math.max(20, duration + padding * 2));
    const right = duration <= size ? end + 1 + Math.floor((size - duration) / 2) : start + size - Math.min(padding, Math.floor(size * .2));
    return timeWindow(count, size, right, free);
  }
  function eventText(event) {
    const r = event.result || {}, lines = [];
    if (event.tooltip && !event.execution_time && !Object.values(r).some(finite)) return event.tooltip;
    if (event.execution_time) lines.push(`Execution UTC: ${event.execution_time}`);
    if (finite(event.price)) lines.push(`Fill price: ${event.price}`);
    for (const [label, values] of [
      ['Margin (account currency)', [r.margin, r.amount]], ['Leverage', [r.leverage]],
      ['Net profit (account currency)', [r.profit]], ['Fees (account currency)', [r.total_fee, r.fee_paid]],
      ['Net profit / recorded balance before close (%)', [r.profit_percent]],
      ['Gross P/L / trade margin (%)', [r.pnl_percent]], ['Account assets (account currency)', [r.total_assets]]
    ]) {
      const value = values.find(finite);
      if (value !== undefined) lines.push(`${label}: ${value}`);
    }
    if (event.tooltip) lines.push('', 'Strategy notes:', event.tooltip);
    return lines.length ? lines.join('\n') : JSON.stringify(event, null, 2);
  }
  const api = {finite, clamp, timeWindow, zoomWindow, dataWindow, validAxis, manualAxis, panelOrder, extent, normalize, axisRange, preferences, eventMatches, csvCell, quickView, nearestBar, pointerLocation, dragTimeWindow, measurePrice, rangeStats, tradeIndex, describeTrade, tradeWindow, eventText};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.ChartViewModel = api;
})(globalThis);
