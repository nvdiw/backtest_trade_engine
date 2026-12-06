/* Decision analysis is a view of settled trades and their recorded signals. */
(function (root) {
  'use strict';

  const integer = new Intl.NumberFormat('fa-IR');
  const points = new Intl.NumberFormat('fa-IR', {maximumFractionDigits: 8});
  const money = new Intl.NumberFormat('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const priceNumber = new Intl.NumberFormat('en-US', {maximumSignificantDigits: 12});
  const finite = Number.isFinite;
  const missing = {kind: 'unknown', label: 'دلیل ثبت نشده', components: []};
  const sideName = {long: 'Long', short: 'Short'};
  const tone = value => value < 0 ? 'review-loss' : value > 0 ? 'review-win' : '';
  const signedCash = value => finite(value)
    ? (value < 0 ? '−' : value > 0 ? '+' : '') + money.format(Math.abs(value)) : '—';
  const timestamp = value => value ? String(value).replace('T', ' ').slice(0, 19) : '—';
  const currencyOf = symbol => /USDT/i.test(symbol) ? 'USDT' : 'واحد حساب';
  const active = decision => decision.components.filter(component => component.points !== 0);

  function signature(decision) {
    const components = active(decision).map(({code, points}) => [code, points ?? null]);
    components.sort(([a], [b]) => a.localeCompare(b));
    return [decision.kind, decision.score ?? null, decision.threshold ?? null, components];
  }

  function summarize(trades, mode = 'pair', side = 'all') {
    const totals = {closed: 0, wins: 0, losses: 0, flat: 0, unknown: 0, open: 0, net: 0};
    const groups = new Map();
    for (const trade of trades) {
      if (side !== 'all' && trade.side !== side) continue;
      if (!trade.exit) {
        if (!trade.uncertain) totals.open++;
        continue;
      }
      const entry = (trade.pairing === 'id' && trade.entry?.decision) || missing;
      const exit = trade.exit.decision || missing;
      const key = JSON.stringify([trade.side, mode !== 'exit' && signature(entry), mode !== 'entry' && signature(exit)]);
      let group = groups.get(key);
      if (!group) {
        group = {key, side: trade.side, entry, exit, trades: [], wins: 0, losses: 0, flat: 0, unknown: 0, net: 0};
        groups.set(key, group);
      }
      totals.closed++;
      group.trades.push(trade);
      const profit = trade.exit.result?.profit;
      const outcome = !finite(profit) ? 'unknown' : profit > 0 ? 'wins' : profit < 0 ? 'losses' : 'flat';
      totals[outcome]++;
      group[outcome]++;
      if (finite(profit)) {
        group.net += profit;
        totals.net += profit;
      }
    }
    return {totals, groups: [...groups.values()]};
  }

  function withoutComponent(decision, omitted) {
    // Replay the actual order of the signed additions on this signal candle.
    return decision.components.reduce((sum, component, index) =>
      sum + (index !== omitted && finite(component.points) ? component.points : 0), 0);
  }

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function numeric(label, value, className = '') {
    const span = el('bdi', value, className);
    span.dir = 'ltr';
    if (label) span.setAttribute('aria-label', label);
    return span;
  }

  function appendCell(row, name, item, className) {
    const cell = el('td', null, className);
    cell.dataset.label = name;
    cell.append(item);
    row.append(cell);
    return cell;
  }

  function scoreLabel(decision) {
    return finite(decision.score) && finite(decision.threshold)
      ? points.format(decision.score) + ' / ' + points.format(decision.threshold) : decision.label;
  }

  function componentText(component) {
    const weight = component.points;
    return finite(weight)
      ? component.label + ' (' + (weight > 0 ? '+' : '') + points.format(weight) + ')' : component.label;
  }

  function decisionSummary(decision) {
    const box = el('div', null, 'review-combination');
    const label = finite(decision.score) ? decision.label + ' · ' + scoreLabel(decision) : decision.label;
    box.append(el('strong', label));
    const reasons = active(decision).map(componentText).join(' · ');
    if (reasons) {
      const list = el('span', reasons);
      list.title = reasons;
      box.append(list);
    }
    return box;
  }

  function outcomeBar(group) {
    const box = el('div', null, 'review-outcomes');
    const words = el('div', null, 'review-outcome-counts');
    words.append(el('span', integer.format(group.wins) + ' سودده', 'review-win'),
      el('span', integer.format(group.losses) + ' زیان‌ده', 'review-loss'));
    if (group.flat) words.append(el('span', integer.format(group.flat) + ' سربه‌سر'));
    if (group.unknown) words.append(el('span', integer.format(group.unknown) + ' نامشخص'));
    const bar = el('div', null, 'review-distribution');
    bar.setAttribute('aria-hidden', 'true');
    for (const [key, className] of [['wins', 'review-win'], ['losses', 'review-loss'], ['flat', 'review-flat']]) {
      const segment = el('i', null, className);
      segment.style.width = 100 * group[key] / group.trades.length + '%';
      bar.append(segment);
    }
    box.append(words, bar);
    return box;
  }

  function mount(host, data, trades, openTrade) {
    const currency = currencyOf(data.symbol);
    host.innerHTML = `
      <header class="review-heading">
        <div><h2 id="decision-review-title">دلیل معاملات</h2><p>ورود و خروج هر معامله را کنار سود و زیان واقعی‌اش ببینید.</p></div>
        <a class="review-button" href="#toolbar">چارت معاملات ↓</a>
      </header>
      <div class="review-kpis" aria-live="polite"></div>
      <div class="review-workspace">
        <div class="review-controls">
          <div class="review-tabs" role="group" aria-label="نمای دلیل معاملات">
            <button type="button" data-review-view="pair" aria-pressed="true">ترکیب ورود و خروج</button>
            <button type="button" data-review-view="entry" aria-pressed="false">ورودها</button>
            <button type="button" data-review-view="exit" aria-pressed="false">خروج‌ها</button>
          </div>
          <div class="review-filters">
            <label>جهت <select data-review-side><option value="all">همه</option><option value="long">Long</option><option value="short">Short</option></select></label>
            <label>ترتیب <select data-review-sort><option value="loss">بیشترین زیان خالص</option><option value="gain">بیشترین سود خالص</option><option value="count">بیشترین معامله</option></select></label>
          </div>
        </div>
        <div class="review-table-wrap"><table class="review-table"><thead><tr></tr></thead><tbody></tbody></table></div>
        <footer class="review-footer">
          <p>هر معاملهٔ بسته در هر نما یک‌بار شمرده می‌شود. امتیازها از کندل تصمیم و سود خالص از رسید تسویه است.</p>
          <div class="review-pages"><button type="button" data-review-prev>قبلی</button><span aria-live="polite"></span><button type="button" data-review-next>بعدی</button></div>
        </footer>
      </div>`;
    const find = selector => host.querySelector(selector);
    const tabs = [...host.querySelectorAll('[data-review-view]')];
    const direction = find('[data-review-side]'), order = find('[data-review-sort]');
    const previous = find('[data-review-prev]'), next = find('[data-review-next]');
    const head = find('thead tr'), body = find('tbody');
    let mode = 'pair', page = 0, expanded = null;
    const limit = 6;

    function groupDetails(group, columns, detailId) {
      const row = el('tr', null, 'review-detail-row');
      row.id = detailId;
      const cell = el('td'); cell.colSpan = columns;
      const panel = el('div', null, 'review-group-detail');
      const reasons = el('div', null, 'review-group-reasons');
      if (mode !== 'exit') reasons.append(decisionSummary(group.entry));
      if (mode !== 'entry') reasons.append(decisionSummary(group.exit));
      panel.append(reasons, el('h3', 'معاملات این ردیف · ' + integer.format(group.trades.length)));
      const list = el('div', null, 'review-trade-list');
      for (const trade of group.trades) {
        const button = el('button', null, 'review-trade-button');
        button.type = 'button';
        button.append(numeric(null, trade.id || '—'), numeric('زمان خروج UTC', timestamp(trade.exit.execution_time)),
          numeric('سود و زیان خالص', signedCash(trade.exit.result?.profit), tone(trade.exit.result?.profit)),
          el('span', 'جزئیات ↗'));
        button.onclick = () => openTrade(trade.exit);
        list.append(button);
      }
      panel.append(list); cell.append(panel); row.append(cell);
      return row;
    }

    function render() {
      const {totals, groups} = summarize(trades, mode, direction.value);
      const netKnown = totals.closed > totals.unknown;
      const kpi = (label, value, note) => {
        const card = el('div', null, 'review-kpi');
        card.append(el('span', label), value, el('small', note));
        return card;
      };
      const outcomes = el('div', null, 'review-result-kpi');
      outcomes.append(el('strong', integer.format(totals.wins) + ' سودده', 'review-win'),
        el('strong', integer.format(totals.losses) + ' زیان‌ده', 'review-loss'));
      find('.review-kpis').replaceChildren(
        kpi('معاملات بسته', el('strong', integer.format(totals.closed)),
          totals.open ? integer.format(totals.open) + ' باز در پایان بازه' : 'تسویه‌شده در این بازه'),
        kpi('نتیجهٔ معاملات', outcomes,
          [totals.flat && integer.format(totals.flat) + ' سربه‌سر',
            totals.unknown && integer.format(totals.unknown) + ' نامشخص'].filter(Boolean).join(' · ') || 'بر اساس سود خالص'),
        kpi('خالص معاملات بسته', numeric(null, signedCash(netKnown ? totals.net : null), 'review-value ' + tone(totals.net)),
          currency + (totals.unknown ? ' · فقط نتایج ثبت‌شده' : ' · پس از هزینه‌ها'))
      );
      function netOrder(a, b) {
        const unknownA = a.unknown === a.trades.length, unknownB = b.unknown === b.trades.length;
        return Number(unknownA) - Number(unknownB) || (order.value === 'gain' ? b.net - a.net : a.net - b.net);
      }
      groups.sort((a, b) => (order.value === 'count' ? b.trades.length - a.trades.length : netOrder(a, b)) ||
        b.trades.length - a.trades.length || a.key.localeCompare(b.key));
      const columns = ['جهت', ...(mode !== 'exit' ? ['ترکیب ورود'] : []), ...(mode !== 'entry' ? ['ترکیب خروج'] : []),
        'تعداد', 'نتیجهٔ معاملات', 'سود و زیان خالص', 'جزئیات'];
      head.replaceChildren(...columns.map(text => {
        const th = el('th', text); th.scope = 'col'; return th;
      }));
      host.dataset.view = mode;
      const pages = Math.max(1, Math.ceil(groups.length / limit));
      page = Math.min(page, pages - 1);
      body.replaceChildren();
      for (const [index, group] of groups.slice(page * limit, (page + 1) * limit).entries()) {
        const row = el('tr', null, 'review-group-row');
        const open = expanded === group.key, detailId = 'review-group-' + index;
        row.classList.toggle('review-selected', open);
        appendCell(row, 'جهت', numeric(null, sideName[group.side] || group.side, 'review-side ' + group.side), 'review-side-cell');
        if (mode !== 'exit') appendCell(row, 'ترکیب ورود', decisionSummary(group.entry), 'review-reason-cell');
        if (mode !== 'entry') appendCell(row, 'ترکیب خروج', decisionSummary(group.exit), 'review-reason-cell');
        appendCell(row, 'تعداد', integer.format(group.trades.length), 'review-count-cell');
        appendCell(row, 'نتیجهٔ معاملات', outcomeBar(group));
        appendCell(row, 'سود و زیان خالص', numeric(null,
          signedCash(group.unknown === group.trades.length ? null : group.net), 'review-value ' + tone(group.net)));
        const button = el('button', open ? 'بستن' : 'معاملات', 'review-details-button');
        button.type = 'button'; button.setAttribute('aria-expanded', String(open));
        if (open) button.setAttribute('aria-controls', detailId);
        button.onclick = () => {
          expanded = open ? null : group.key; render();
          body.querySelectorAll('.review-details-button')[index]?.focus({preventScroll: true});
        };
        appendCell(row, 'جزئیات', button, 'review-detail-cell');
        body.append(row);
        if (open) body.append(groupDetails(group, columns.length, detailId));
      }
      if (!groups.length) {
        const row = el('tr'), cell = el('td', 'معاملهٔ بسته‌ای برای این نما ثبت نشده است.', 'review-empty');
        cell.colSpan = columns.length; row.append(cell); body.append(row);
      }
      find('.review-pages span').textContent = integer.format(groups.length) + ' ترکیب · ' +
        integer.format(page + 1) + ' از ' + integer.format(pages);
      previous.disabled = page === 0; next.disabled = page === pages - 1;
    }

    function reset() { page = 0; expanded = null; render(); }
    tabs.forEach(button => {
      button.onclick = () => {
        mode = button.dataset.reviewView;
        tabs.forEach(tab => tab.setAttribute('aria-pressed', String(tab === button)));
        reset();
      };
    });
    direction.onchange = order.onchange = reset;
    previous.onclick = () => { page--; expanded = null; render(); };
    next.onclick = () => { page++; expanded = null; render(); };
    host.hidden = false;
    render();
  }

  function explain(host, trade, event, data) {
    host.replaceChildren();
    host.hidden = !trade;
    if (!trade) return;
    const entry = trade.pairing === 'id' ? trade.entry : null;
    for (const [heading, fill] of [['ورود', entry], ['خروج', trade.exit]]) {
      const decision = fill?.decision || missing;
      const card = el('section', null, 'review-decision-card');
      card.classList.toggle('review-current', fill === event);
      const title = el('div', null, 'review-decision-title');
      title.append(el('h3', heading), el('span', decision.label));
      card.append(title);
      if (!fill) {
        card.append(el('p', heading === 'خروج' ? 'خروجی برای این موقعیت ثبت نشده است.' : 'ورود با شناسهٔ معامله پیوند نخورده است.'));
        host.append(card);
        continue;
      }
      const time = el('dl', null, 'review-fill-data');
      for (const [label, value] of [
        ['شروع کندل تصمیم · UTC', timestamp(data.times[fill.signal_bar])],
        ['اجرا · UTC', timestamp(fill.execution_time)],
        ['قیمت اجرا', finite(fill.price) ? priceNumber.format(fill.price) : '—']
      ]) {
        if (value === '—') continue;
        const item = el('div'), dd = el('dd');
        dd.append(numeric(null, value)); item.append(el('dt', label), dd); time.append(item);
      }
      card.append(time);
      if (finite(decision.score) && finite(decision.threshold)) {
        const score = el('div', null, 'review-score-total');
        score.append(el('span', 'امتیاز / آستانه'), numeric(null, scoreLabel(decision)),
          el('small', points.format(decision.score - decision.threshold) + ' امتیاز فاصله از آستانه'));
        card.append(score);
      }
      const list = el('ul', null, 'review-components');
      decision.components.forEach((part, index) => {
        const item = el('li');
        item.append(el('span', part.label));
        if (finite(part.points)) {
          const without = withoutComponent(decision, index);
          const weight = (part.points > 0 ? '+' : part.points < 0 ? '−' : '') + points.format(Math.abs(part.points));
          if (part.points !== 0 && without < decision.threshold) {
            item.append(el('small', 'بدون این امتیاز: ' + points.format(without) + ' · زیر آستانه', 'review-decisive'));
          }
          item.append(numeric('سهم از امتیاز', weight, 'review-weight ' + tone(part.points)));
        }
        list.append(item);
      });
      card.append(list);
      if (decision.batch_size > 1) {
        const note = el('p', 'خروج گروهی ' + integer.format(decision.batch_size) + ' موقعیت · سیگنال از ');
        note.append(numeric(null, decision.trigger_trade_id)); card.append(note);
      }
      host.append(card);
    }
    if (finite(trade.exit?.result?.profit)) {
      const pnl = trade.exit.result.profit;
      const footer = el('div', null, 'review-trade-net');
      footer.append(el('span', 'نتیجهٔ خالص معامله پس از هزینه‌ها'),
        numeric(null, signedCash(pnl) + ' ' + currencyOf(data.symbol), 'review-value ' + tone(pnl)));
      host.append(footer);
    }
  }

  function focus(host, trade) {
    host.hidden = !trade;
    host.replaceChildren();
    if (!trade) return;
    const entry = trade.pairing === 'id' ? trade.entry?.decision : null;
    for (const [heading, decision] of [['ورود', entry], ['خروج', trade.exit?.decision]]) {
      const box = el('div');
      box.append(el('h3', heading), decisionSummary(decision || missing));
      host.append(box);
    }
  }

  root.TradeDecisionReport = {mount, explain, focus};
  if (typeof module !== 'undefined') module.exports = {summarize, withoutComponent};
})(globalThis);
