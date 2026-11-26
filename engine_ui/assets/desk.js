'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon = name => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const number = value => new Intl.NumberFormat('fa-IR', {maximumFractionDigits:2}).format(value);
const activeStates = new Set(['starting','running','stopping']);
const statusLabels = {starting:'در حال شروع',running:'در حال اجرا',stopping:'در حال توقف',completed:'پایان‌یافته',failed:'ناموفق',cancelled:'متوقف‌شده',interrupted:'ناتمام'};
const sourceLabels = {project:'دادهٔ پروژه',downloader:'Candle Desk',custom:'پوشهٔ انتخابی'};
const marketLabel = data => data?.market_label || 'بازار تأییدنشده';
const modeLabel = mode => ({backtest:'تست استراتژی',smart:'بهینه‌سازی Smart',auto:'بهینه‌سازی Auto',grid:'بهینه‌سازی Grid','walk-forward':'Walk-forward · حرکت رو به جلو'}[mode] || mode);
const CUSTOM_PARAMS = '__custom__';
const badge = status => `<span class="badge ${status === 'completed' ? 'good' : ['failed','interrupted'].includes(status) ? 'bad' : activeStates.has(status) ? 'live' : 'warn'}">${esc(statusLabels[status] || status)}</span>`;
let catalog = null, mode = 'backtest', plan = null, selectedRun = null, selectedSource = 'all', currentView = 'new';
let datasetVersion = 0, formVersion = 0, runsBusy = false, currentRuns = [], activeRun = null, toastTimer;
const comparisonSelection = new Set();
let runsListSignature = '', comparisonResult = null;
let saved = {};
try { saved = JSON.parse(localStorage.getItem('magnal-desk-form') || '{}'); } catch (_) {}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {cache:'no-store'} : {method:'POST',headers:{'Content-Type':'application/json','X-Desk-Token':catalog?.token || ''},body:JSON.stringify(body)});
  } catch (_) {
    const error = new Error('ارتباط با موتور قطع شده است؛ پنجرهٔ اجرای Trade Desk را بررسی کنید.');
    error.connection = true;
    throw error;
  }
  let result;
  try { result = await response.json(); } catch (_) { throw new Error('پاسخ سرویس خوانده نشد؛ اتصال به موتور را بررسی کنید.'); }
  if (!response.ok) throw new Error(result.error || 'درخواست انجام نشد.');
  return result;
}
function showError(id, error) { $(id).textContent = error.message || String(error); $(id).hidden = false; }
function clearError(id) { $(id).hidden = true; $(id).textContent = ''; delete $(id).dataset.connection; }
function toast(text) { clearTimeout(toastTimer); $('toast').textContent = text; $('toast').hidden = false; toastTimer = setTimeout(() => $('toast').hidden = true, 5000); }
function option(value, label) { const node = document.createElement('option'); node.value = value; node.textContent = label; return node; }
function dataset() { return catalog?.datasets.find(d => d.id === $('dataset').value); }
function strategy() { return catalog?.strategies.find(s => s.id === $('strategy').value); }
function dateInput(value) { return DeskTime.dateInput(value); }
function shortDate(value) { return DeskTime.shortDate(value); }
function fileUrl(path) { return '/outputs/' + path.split('/').map(encodeURIComponent).join('/'); }
function sizeLabel(size) { return `${number(size / 1024 / 1024)} MB`; }
function selectValue(id, value) { if ([...$(id).options].some(o => o.value === value && !o.disabled)) $(id).value = value; }
function quality(data) {
  if (!data.supported) return '<span class="badge bad">تایم‌فریم پشتیبانی‌نشده</span>';
  if (data.quality === 'complete') return '<span class="badge good">پوشش کامل دانلودر</span>';
  if (data.missing_candles) return `<span class="badge warn">${number(data.missing_candles)} کندل گمشده</span>`;
  return '<span class="badge">بررسی کامل هنگام اجرا</span>';
}
function formRequest() {
  if ($('params').value === CUSTOM_PARAMS && !$('params-path').value.trim()) throw new Error('مسیر فایل پارامتر دلخواه را در تنظیمات بیشتر وارد کنید.');
  let overrides = {};
  if ($('overrides').value.trim()) {
    try { overrides = JSON.parse($('overrides').value); } catch (_) { throw new Error('JSON تغییر پارامترها معتبر نیست.'); }
    if (!overrides || Array.isArray(overrides) || typeof overrides !== 'object') throw new Error('تغییر پارامترها باید یک شیء JSON باشد.');
  }
  return {strategy:$('strategy').value, dataset:$('dataset').value, mode:mode === 'backtest' ? 'backtest' : $('method').value,
    params:$('params').value === CUSTOM_PARAMS ? '' : $('params').value, params_path:$('params-path').value.trim(),
    start:$('start').value ? $('start').value + 'Z' : '', end:$('end').value ? $('end').value + 'Z' : '',
    profile:$('profile').value, performance:$('performance').value, symbol:$('symbol').value.trim(),
    tests:Number($('tests').value), workers:Number($('workers').value), seed:Number($('seed').value),
    excel:$('excel').checked, chart:$('chart').checked, trace:$('trace').checked,
    label:$('run-label').value.trim(), overrides,
    monthly_evaluation:mode === 'optimize' && $('method').value !== 'grid' && $('monthly-evaluation').checked,
    monthly_train_months:Number($('monthly-train-months').value),
    monthly_validation_months:Number($('monthly-validation-months').value)};
}
function persist() {
  try { localStorage.setItem('magnal-desk-form', JSON.stringify({...formRequest(), start:$('start').value, end:$('end').value})); } catch (_) {}
}
function invalidate() {
  formVersion++; plan = null; $('launch').disabled = true; $('receipt-badge').className = 'badge'; $('receipt-badge').textContent = 'در حال تنظیم';
  $('validation-result').innerHTML = `<div class="validation-placeholder">${icon('check')}<p>ابتدا تنظیمات را بررسی کنید.</p><small>پوشش بازه، فایل پارامتر و دستور اجرا کنترل می‌شوند.</small></div>`;
  $('plan-warnings').textContent = ''; clearError('form-error'); renderReceipt(); persist();
}
function renderReceipt() {
  const data = dataset(), params = catalog?.params.find(p => p.id === $('params').value);
  const parameterFile = params?.label || $('params-path').value.trim();
  const rows = [['نوع اجرا',modeLabel(mode === 'backtest' ? 'backtest' : $('method').value)],['استراتژی',strategy()?.title || '—'],['بازار',marketLabel(data)],['نماد',data ? `${data.symbol || 'نماد نامشخص'} · ${data.timeframe || '—'}` : '—'],['پارامتر',params ? 'فایل ذخیره‌شده' : $('params-path').value.trim() ? 'فایل دلخواه' : 'پیش‌فرض استراتژی']];
  if (mode === 'optimize') rows.push(['پروفایل',$('profile').value || '—'],[$('method').value === 'grid' ? 'دامنهٔ تست' : 'بودجهٔ Smart',$('method').value === 'grid' ? 'تمام ترکیب‌ها' : number(Number($('tests').value)) + ' تست']);
  $('receipt-content').innerHTML = rows.map(([key,value]) => `<div class="receipt-row"><span>${esc(key)}</span><b>${esc(value)}</b></div>`).join('') + (parameterFile ? `<small class="receipt-file">${esc(parameterFile)}</small>` : '') + `<div class="receipt-row"><span>بازهٔ UTC</span><b dir="ltr">${esc($('start').value.slice(0,10) || '—')}<br>↓<br>${esc($('end').value.slice(0,10) || '—')}</b></div>`;
  $('launch').querySelector('span').textContent = mode === 'backtest' ? 'شروع تست' : 'شروع بهینه‌سازی';
}
function fillStrategies() {
  const previous = $('strategy').value || saved.strategy || 'ma';
  $('strategy').replaceChildren(...catalog.strategies.map(s => {const node = option(s.id, s.title); node.disabled = !!s.error; return node;}));
  selectValue('strategy', previous);
  fillParameters();
}
function fillParameters() {
  const previous = $('params').value, previousProfile = $('profile').value;
  const available = catalog.params.filter(p => p.strategy === $('strategy').value);
  $('params').replaceChildren(option('','تنظیمات پیش‌فرض استراتژی'), option(CUSTOM_PARAMS,'فایل دلخواه · ورود مسیر'), ...available.map(p => option(p.id,p.label.replace(/^best[\\/]/,''))));
  selectValue('params',previous);
  $('profile').replaceChildren(...(strategy()?.profiles || []).map(p => option(p,p)));
  selectValue('profile', 'focused'); selectValue('profile', previousProfile);
  $('strategy-note').textContent = strategy()?.error || `${number(strategy()?.parameter_count || 0)} پارامتر · تایم‌فریم پیش‌فرض ${strategy()?.timeframe || 'auto'}`;
  $('params-note').textContent = `${number(available.length)} فایل مرتبط · یا تنظیمات پیش‌فرض استراتژی`;
}
function fillDatasets() {
  const previous = $('dataset').value || saved.dataset;
  $('dataset').replaceChildren(...catalog.datasets.map(d => { const node = option(d.id,`${d.symbol || '—'} · ${marketLabel(d)} · ${d.timeframe || '—'} · ${d.name}`); node.disabled = !d.supported; return node;}));
  if (!catalog.datasets.length) $('dataset').append(option('','فایلی پیدا نشد؛ پوشهٔ داده اضافه کنید.'));
  const preferred = catalog.datasets.find(d => d.supported && d.market === 'futures_um') || catalog.datasets.find(d => d.supported && d.market_status === 'verified') || catalog.datasets.find(d => d.supported);
  if (preferred) selectValue('dataset',preferred.id);
  selectValue('dataset',previous);
  $('data-nav-count').textContent = number(catalog.datasets.length);
}
async function selectDataset(resetRange = true) {
  const version = ++datasetVersion, data = dataset();
  if (!data) { $('data-preview').textContent = 'از کتابخانه یک پوشهٔ داده اضافه کنید.'; invalidate(); return; }
  $('data-preview').innerHTML = `<span class="ticker">${esc(data.symbol || 'UNKNOWN')} <span class="muted">/ ${esc(data.timeframe)}</span></span><strong>${esc(marketLabel(data))}</strong>${quality(data)}<span>${esc(sizeLabel(data.size))}</span><span class="path-line">${esc(data.path)}</span>`;
  if (resetRange) setRange(30);
  $('symbol').value = data.symbol;
  invalidate();
  try {
    const actual = await api('/api/data/' + data.id);
    if (version !== datasetVersion) return;
    Object.assign(data, actual);
    $('start').min = $('end').min = dateInput(actual.first_candle + 'Z');
    $('start').max = $('end').max = dateInput(actual.end_exclusive + 'Z');
    $('range-note').textContent = `${number(actual.candles)} کندل · ${actual.timeframe} · پوشش: ${shortDate(actual.first_candle + 'Z')} تا ${shortDate(actual.end_exclusive + 'Z')} · UTC`;
    if (resetRange) setRange(30);
    renderReceipt();
  } catch(error) { if (version === datasetVersion) { $('range-note').textContent = 'اعتبارسنجی فایل ناموفق بود.'; showError('form-error', error); } }
}
function setRange(days) {
  const data = dataset(); if (!data) return;
  const first = new Date(data.first_candle ? data.first_candle + 'Z' : data.start), end = new Date(data.end_exclusive ? data.end_exclusive + 'Z' : data.end);
  const start = days === 'all' ? first : new Date(Math.max(+first, +end - Number(days) * 86400000));
  $('start').value = dateInput(start); $('end').value = dateInput(end);
  document.querySelectorAll('[data-range]').forEach(b => b.classList.toggle('active', b.dataset.range === String(days)));
  invalidate();
}
function setMode(next) {
  mode = next;
  document.querySelectorAll('[data-mode]').forEach(b => { b.classList.toggle('active',b.dataset.mode === mode); b.setAttribute('aria-pressed',String(b.dataset.mode === mode)); });
  $('optimization-options').hidden = $('budget-fields').hidden = mode !== 'optimize';
  $('report-fields').hidden = mode !== 'backtest';
  $('tests').disabled = mode !== 'optimize' || $('method').value === 'grid';
  $('workers').disabled = $('seed').disabled = mode !== 'optimize';
  monthlyOptions();
  invalidate();
}
function monthlyOptions() {
  const auto=$('method').value==='auto', grid=$('method').value==='grid', forward=$('method').value==='walk-forward';
  $('method-note').textContent = grid ? 'تمام ترکیب‌های پروفایل بررسی می‌شوند؛ بودجهٔ Smart اعمال نمی‌شود.' : forward ? 'Smart ابتدا در ماه‌های گذشته جست‌وجو می‌کند. بخشی از بودجهٔ هر دور صرف بازآزمایی ماهانهٔ فینالیست‌ها می‌شود. پارامتر منتخب برای ماه بعد قفل می‌شود. هر چرخه تا ۱۲ ماه ارزیابی دارد.' : auto ? 'Auto در هر ماه یک دور مستقل با بودجهٔ انتخابی اجرا می‌کند؛ نتیجهٔ ماه بعد فقط گزارش می‌شود.' : 'Smart با بودجهٔ مشخص، پارامترهای پروفایل را جست‌وجو می‌کند.';
  if(auto||forward)$('monthly-evaluation').checked=true;
  if(forward)$('monthly-validation-months').value=0;
  $('monthly-validation-months').disabled=forward;
  $('monthly-evaluation').disabled=auto||grid||forward;
  $('monthly-form-options').hidden=grid;
  $('monthly-window-options').hidden=!$('monthly-evaluation').checked||grid;
}
async function refreshCatalog() {
  const buttons = [$('refresh-inline'),$('refresh-library')]; buttons.forEach(b => b.disabled = true);
  try {
    const fresh = await api('/api/refresh',{}); catalog = {...catalog,...fresh};
    fillStrategies(); fillDatasets(); await selectDataset(false); renderLibrary();
    toast(`فهرست به‌روز شد؛ ${number(catalog.datasets.length)} فایل داده در دسترس است.`);
  } catch (error) { showError('global-error',error); }
  finally { buttons.forEach(b => b.disabled = false); }
}
function renderLibrary() {
  const query = $('data-search').value.trim().toLowerCase();
  const shown = catalog.datasets.filter(d => (selectedSource === 'all' || d.source === selectedSource) && `${d.name} ${d.symbol} ${d.timeframe} ${d.path}`.toLowerCase().includes(query));
  $('library-summary').textContent = `${number(shown.length)} فایل از ${number(catalog.datasets.length)} فایل شناسایی‌شده · هیچ فایلی جابه‌جا نمی‌شود`;
  $('data-list').innerHTML = shown.map(d => `<article class="data-card"><div class="data-card-head"><span class="file-icon">${icon('file')}</span><div><strong>${esc(d.symbol || 'UNKNOWN')} <span class="muted">/ ${esc(d.timeframe || '—')}</span></strong><div class="source-label">${esc(sourceLabels[d.source])}</div></div>${quality(d)}</div><span class="filename" title="${esc(d.path)}">${esc(d.name)}</span><span class="date-span">${shortDate(d.start)} → ${shortDate(d.end)} <span class="muted">UTC</span></span><div class="data-card-footer"><small>${sizeLabel(d.size)}${d.actual_candles != null ? ' · ' + number(d.actual_candles) + ' کندل' : ''}</small><button class="button secondary" data-use="${esc(d.id)}" ${!d.supported ? 'disabled' : ''}>استفاده در تست ${icon('arrow')}</button></div></article>`).join('') || `<div class="empty-state">${icon('data')}<h2>داده‌ای پیدا نشد</h2><p>فیلتر را تغییر دهید یا پوشهٔ داده را اضافه کنید.</p></div>`;
  document.querySelectorAll('#data-list .source-label').forEach((node,index) => { node.textContent = `${marketLabel(shown[index])} · ${sourceLabels[shown[index].source]}`; });
  $('directory-list').innerHTML = catalog.directories.map(d => `<code>${esc(d.path)}</code>`).join('');
}
function navigate() {
  const hash = location.hash.slice(1).split('/'), view = ['new','data','runs'].includes(hash[0]) ? hash[0] : 'new';
  currentView = view;
  if (view === 'runs' && hash[1]) selectedRun = hash[1];
  document.querySelectorAll('[data-view]').forEach(node => node.hidden = node.dataset.view !== view);
  document.querySelectorAll('[data-nav]').forEach(node => { node.classList.toggle('active',node.dataset.nav === view); if(node.dataset.nav === view) node.setAttribute('aria-current','page'); else node.removeAttribute('aria-current'); });
  $('page-label').textContent = {new:'اجرای جدید',data:'کتابخانهٔ داده',runs:'اجراها و نتایج'}[view];
  if (catalog && view === 'data') renderLibrary();
  if (catalog && view === 'runs') refreshRuns();
}
function renderEffectiveSettings(settings = {}) {
  const rows = [];
  if (settings.indicator_precision) rows.push(['دقت محاسبات', settings.indicator_precision === 'full' ? 'کامل' : 'آرشیوی · گرد‌شده']);
  if (settings.balance != null) rows.push(['سرمایهٔ اولیه',number(settings.balance) + ' USDT']);
  if (settings.long_leverage != null || settings.leverage != null) rows.push(['اهرم لانگ / شورت',`${settings.long_leverage ?? settings.leverage}× / ${settings.short_leverage ?? settings.leverage}×`]);
  for (const [key,title] of [['monthly_profit_close_filter','توقف سود ماهانه'],['monthly_loss_close_filter','توقف زیان ماهانه']]) {
    if (typeof settings[key] === 'boolean') rows.push([title,settings[key] ? 'روشن' : 'خاموش']);
  }
  return rows.length ? `<div class="effective-settings">${rows.map(([key,value]) => `<div><span>${esc(key)}</span><b>${esc(value)}</b></div>`).join('')}</div>` : '';
}
function renderMonthly(months) {
  if (!months?.length) return '';
  const valid = months.filter(row => Number.isFinite(row.return_percent));
  if (!valid.length) return '';
  const scale = Math.max(...valid.map(row => Math.abs(row.return_percent)),1);
  const positive = valid.filter(row => row.return_percent > 0).length;
  return `<section class="monthly-preview"><div class="monthly-heading"><b>بازده ماهانه</b><small>${number(positive)} ماه مثبت از ${number(valid.length)} ماه</small></div><div class="month-bars">${valid.map(row => `<div class="month-column" tabindex="0" title="${esc(row.month)} · ${esc(number(row.return_percent))}%" aria-label="${esc(row.month)}، ${esc(number(row.return_percent))} درصد"><span class="month-value ${row.return_percent >= 0 ? 'positive' : 'negative'}">${number(row.return_percent)}%</span><span class="month-track"><i style="height:${Math.max(1,Math.abs(row.return_percent)/scale*35)}px;${row.return_percent >= 0 ? 'bottom' : 'top'}:50%" class="${row.return_percent >= 0 ? 'gain' : 'loss'}"></i></span><small dir="ltr">${esc(row.month.slice(2))}</small></div>`).join('')}</div><p class="field-note">موجودی خالص پایان ماه، شامل ارزش موقعیت‌های باز.</p></section>`;
}
function renderRunsList() {
  const query = $('run-search').value.trim().toLowerCase();
  const shown = currentRuns.filter(run => `${run.request?.label || ''} ${run.strategy} ${run.request?.symbol || ''} ${run.id}`.toLowerCase().includes(query));
  const signature = JSON.stringify([shown,selectedRun,[...comparisonSelection]]);
  $('run-summary').innerHTML = `<span><b>${number(currentRuns.length)}</b> اجرا ثبت شده</span><span><b>${number(currentRuns.filter(run => run.status === 'completed').length)}</b> پایان‌یافته</span><span><i class="${activeRun ? 'dot' : ''}"></i>${activeRun ? 'یک اجرا فعال است' : 'موتور آماده است'}</span>`;
  $('compare-count').textContent = `${number(comparisonSelection.size)} از ۶ اجرا انتخاب شده`;
  $('compare-runs').disabled = comparisonSelection.size < 2;
  if (signature === runsListSignature) return;
  runsListSignature = signature;
  $('runs-list').innerHTML = shown.map(run => {
    const label = run.request?.label || `${run.strategy.toUpperCase()} · ${run.request?.symbol || modeLabel(run.mode)}`;
    const eligible = run.status === 'completed' && run.mode === 'backtest';
    return `<article class="run-card ${selectedRun === run.id ? 'selected' : ''}"><button class="run-open" data-run="${esc(run.id)}" aria-pressed="${selectedRun === run.id}"><span class="row"><b>${esc(label)}</b>${badge(run.status)}</span><p>${esc(modeLabel(run.mode))} · <span dir="ltr">${esc(run.request?.symbol || '')}</span></p><small dir="ltr">${esc(shortDate(run.request?.start))} → ${esc(shortDate(run.request?.end))}</small><small>${esc(new Date(run.created).toLocaleString('fa-IR'))}</small></button>${eligible ? `<label class="compare-toggle"><input type="checkbox" data-compare="${esc(run.id)}" ${comparisonSelection.has(run.id) ? 'checked' : ''} ${comparisonSelection.size >= 6 && !comparisonSelection.has(run.id) ? 'disabled' : ''}>انتخاب برای مقایسه</label>` : ''}</article>`;
  }).join('') || `<div class="panel empty-state">${icon('search')}<h2>${query ? 'اجرایی پیدا نشد' : 'اولین تست شما'}</h2><p>${query ? 'عبارت جست‌وجو را تغییر دهید.' : 'اجراهای این رابط اینجا ثبت می‌شوند.'}</p></div>`;
}
const comparisonColors = ['#65d6c2','#b6a3ff','#f6ad72','#80bfff','#ed91b7','#d3d97a'];
function comparisonPlot(data) {
  const runs = data.runs.filter(run => run.monthly.length);
  if (!runs.length) return '';
  const values = [0,...runs.flatMap(run => run.monthly.map(row => row.cumulative_return_percent))];
  const min = Math.min(...values), max = Math.max(...values), span = Math.max(max-min,1);
  const y = value => 192-(value-min)/span*160;
  const count = Math.max(...runs.map(run => run.monthly.length));
  const x = index => 55+index/Math.max(count,1)*665;
  const guides = [min,(min+max)/2,max].map(value => `<line x1="55" x2="720" y1="${y(value)}" y2="${y(value)}" class="plot-grid"/><text x="46" y="${y(value)+4}" text-anchor="end">${esc(number(value))}%</text>`).join('');
  return `<div class="comparison-plot"><svg viewBox="0 0 760 230" role="img" aria-label="مقایسهٔ بازده تجمعی حساب در پایان هر ماه" dir="ltr">${guides}<line x1="55" x2="720" y1="${y(0)}" y2="${y(0)}" class="plot-zero"/>${runs.map(run => {
    const color = comparisonColors[data.runs.indexOf(run)];
    const points = [0,...run.monthly.map(row => row.cumulative_return_percent)];
    return `<path d="${points.map((value,index) => `${index ? 'L' : 'M'}${x(index)},${y(value)}`).join(' ')}" fill="none" stroke="${color}" stroke-width="2.3"/>`;
  }).join('')}<text x="55" y="221">${esc(shortDate(data.start))}</text><text x="720" y="221" text-anchor="end">${esc(shortDate(data.end))}</text></svg></div>`;
}
function renderComparison(data) {
  comparisonResult = data;
  const titles = [['total_profit_percent','بازده خالص','٪'],['maximum_drawdown','بیشترین افت سرمایه','٪'],['final_balance','موجودی نهایی',' USDT'],['closed_trades','معاملات بسته',''],['win_rate','نرخ برد','٪'],['monthly_positive_months','ماه مثبت',''],['monthly_loss_months','ماه منفی',''],['total_fees','کارمزد و funding',' USDT']];
  const panel = $('comparison-panel');
  panel.hidden = false;
  panel.innerHTML = `<div class="detail-top"><div><span class="eyebrow">SIDE BY SIDE</span><h2>مقایسهٔ ${number(data.runs.length)} تست</h2></div><button class="icon-button" id="close-comparison" aria-label="بستن مقایسه">×</button></div><p class="field-note">${esc(shortDate(data.start))} تا ${esc(shortDate(data.end))} · ${esc(data.timeframe)} · پایان غیرشامل</p>${data.warnings.map(warning => `<p class="plan-warning">${esc(warning)}</p>`).join('')}<div class="comparison-legend">${data.runs.map((run,index) => `<span><i style="background:${comparisonColors[index]}"></i>${esc(run.label)}</span>`).join('')}</div>${comparisonPlot(data)}<p class="field-note">${esc(data.note)}</p><div class="table-scroll"><table class="comparison-table"><thead><tr><th>معیار</th>${data.runs.map((run,index) => `<th style="border-top:2px solid ${comparisonColors[index]}">${esc(run.label)}<small dir="ltr">${esc(run.symbol || '')}</small></th>`).join('')}</tr></thead><tbody>${titles.map(([key,label,suffix]) => `<tr><th>${label}</th>${data.runs.map(run => `<td class="${key === 'total_profit_percent' ? run.metrics[key] >= 0 ? 'positive' : 'negative' : ''}"><bdi>${run.metrics[key] == null ? '—' : number(run.metrics[key]) + suffix}</bdi></td>`).join('')}</tr>`).join('')}<tr><th>گزارش</th>${data.runs.map(run => `<td><a href="${fileUrl(run.report)}" target="_blank" rel="noopener">گزارش کامل ↗</a></td>`).join('')}</tr></tbody></table></div><details class="run-specs"><summary>اختلاف دقیق پارامترها (${number(data.differences.length)})</summary><div class="table-scroll"><table class="comparison-table parameter-diff"><thead><tr><th>پارامتر</th>${data.runs.map(run => `<th>${esc(run.label)}</th>`).join('')}</tr></thead><tbody>${data.differences.map(row => `<tr><th dir="ltr">${esc(row.parameter)}</th>${row.values.map(value => `<td dir="ltr">${esc(JSON.stringify(value))}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>`;
  panel.querySelector('.comparison-table tbody').insertAdjacentHTML('afterbegin', `<tr><th>بازار داده</th>${data.runs.map(run => `<td>${esc(marketLabel(run))}</td>`).join('')}</tr>`);
  $('close-comparison').onclick = () => { panel.hidden = true; };
}
async function refreshRuns() {
  if (runsBusy) return; runsBusy = true;
  try {
    const response = await api('/api/runs'); currentRuns = response.runs; activeRun = response.active;
    if ($('global-error').dataset.connection) clearError('global-error');
    $('running-dot').hidden = !activeRun;
    $('engine-status').innerHTML = `<i></i>${activeRun ? 'موتور در حال اجراست' : 'آمادهٔ پژوهش'}`;
    if (plan) $('launch').disabled = !!activeRun;
    if (currentView !== 'runs') return;
    if (!selectedRun && currentRuns.length) selectedRun = currentRuns[0].id;
    renderRunsList();
    if (selectedRun) renderRun(await api('/api/runs/' + encodeURIComponent(selectedRun)));
  } catch(error) {
    if (error.connection) {
      $('engine-status').textContent = 'ارتباط با موتور قطع است';
      showError('global-error',error); $('global-error').dataset.connection = 'lost';
    } else if (currentView === 'runs') showError('global-error',error);
  }
  finally { runsBusy = false; }
}
function renderRun(run) {
  $('monthly-evaluation-panel').hidden = !run.monthly_evaluation;
  if(run.monthly_evaluation) MonthlyEvaluation.mount($('monthly-evaluation-panel'),run.monthly_evaluation);
  const detail = $('run-detail'), previousLog = $('console-log'), scrollTop = previousLog?.scrollTop || 0;
  const follow = !previousLog || previousLog.scrollHeight - previousLog.clientHeight - scrollTop < 35;
  const oldRun = detail.dataset.run, oldFocus = detail.contains(document.activeElement) ? document.activeElement?.id : null;
  const openDetails = oldRun === run.id ? [...detail.querySelectorAll('details[open]')].map(n => n.id) : [];
  const titles = {total_profit_percent:'بازده کل',maximum_drawdown:'بیشترین افت سرمایه',closed_trades:'معاملات بسته',win_rate:'نرخ برد'};
  const metrics = Object.entries(run.metrics || {}).map(([key,value]) => `<div class="metric"><small>${titles[key]}</small><strong class="${key === 'total_profit_percent' ? value >= 0 ? 'positive' : 'negative' : ''}">${number(value)}${key !== 'closed_trades' ? '%' : ''}</strong></div>`).join('');
  const report = run.files.find(f => f.name === 'monthly_evaluation.html') || run.files.find(f => f.name === 'report_index.html') || run.files.find(f => /report.*\.html$/.test(f.name));
  const links = run.files.filter(f => ['.html','.xlsx','.csv','.png'].some(ext => f.name.endsWith(ext)) || f.name === 'best_params.json' || f.name === 'console.log');
  const actionable = !activeStates.has(run.status);
  detail.dataset.run = run.id;
  detail.innerHTML = `<div class="detail-top"><h2>${esc(run.request.label || modeLabel(run.mode))} · <b dir="ltr">${esc(run.request.symbol || run.strategy.toUpperCase())}</b></h2>${badge(run.status)}</div><div class="detail-path">${esc(run.directory)}</div>${run.error ? `<div class="notice error">${esc(run.error)}</div>` : ''}${run.status === 'failed' ? '<div class="notice error">اجرا با خطا پایان یافت. دلیل خطا در انتهای لاگ ثبت شده است.</div>' : ''}${metrics ? `<div class="metric-grid">${metrics}</div>` : ''}${renderMonthly(run.monthly)}<div class="run-actions">${report ? `<a class="button primary" href="${fileUrl(report.path)}" target="_blank" rel="noopener">${icon('file')} باز کردن گزارش</a>` : ''}${activeStates.has(run.status) ? `<button id="cancel-run" class="button danger" ${run.status === 'stopping' ? 'disabled' : ''}>${run.status === 'stopping' ? 'در حال توقف…' : 'توقف اجرا'}</button>` : ''}${actionable ? '<button id="reuse-run" class="button secondary">تست دوباره با همین پارامترها</button>' : ''}</div><details id="run-settings" class="run-specs"><summary>تنظیمات و ورودی‌های این اجرا</summary>${renderEffectiveSettings(run.effective_settings)}<dl><dt>فایل داده</dt><dd dir="ltr">${esc(run.provenance?.data_path)}</dd><dt>فایل پارامتر مبدا</dt><dd dir="ltr">${esc(run.provenance?.params_origin || 'Strategy defaults')}</dd><dt>بازهٔ UTC</dt><dd dir="ltr">${esc(run.request.start)} → ${esc(run.request.end)}</dd><dt>پوشهٔ خروجی</dt><dd dir="ltr">${esc(run.directory)}</dd></dl><pre>${esc(JSON.stringify(run.request.overrides || {},null,2))}</pre></details>${(run.warnings || []).map(w => `<p class="plan-warning">${esc(w)}</p>`).join('')}<div class="log-heading"><span>لاگ موتور</span><span>${activeStates.has(run.status) ? 'به‌روزرسانی خودکار' : `کد پایان: ${run.returncode ?? '—'}`}</span></div><pre id="console-log" class="log" tabindex="0" aria-label="لاگ اجرای موتور">${esc(run.log || 'در انتظار اولین پیام موتور…')}</pre><details id="run-files" class="run-specs"><summary>فایل‌های خروجی (${number(links.length)})</summary><div class="output-files">${links.map(f => `<a href="${fileUrl(f.path)}" target="_blank" rel="noopener">${esc(f.name)}</a>`).join('') || 'فایل خروجی هنوز ساخته نشده است.'}</div></details>`;
  detail.querySelector('.detail-top').insertAdjacentHTML('afterend', `<p class="field-note">بازار داده: <strong>${esc(marketLabel(run.provenance?.market_identity))}</strong></p>`);
  openDetails.forEach(id => { if ($(id)) $(id).open = true; });
  $('console-log').scrollTop = follow ? $('console-log').scrollHeight : scrollTop;
  if (oldFocus && $(oldFocus)) $(oldFocus).focus({preventScroll:true});
  if ($('cancel-run')) $('cancel-run').onclick = async () => {
    $('cancel-run').disabled = true;
    try { await api('/api/cancel/' + run.id,{}); await refreshRuns(); toast('درخواست توقف ارسال شد.'); } catch(error) { showError('global-error',error); }
  };
  if ($('reuse-run')) $('reuse-run').onclick = () => restoreRun(run);
  if (run.mode !== 'backtest' && run.status === 'completed' && run.files.some(f => f.name === 'best_params.json')) {
    const replay = document.createElement('button');
    replay.type = 'button'; replay.className = 'button secondary';
    replay.textContent = 'تست پارامتر خروجی';
    replay.onclick = () => restoreRun({...run,request:{...run.request,mode:'backtest',params:'',params_path:run.directory + '/best_params.json',overrides:{}}},{useFrozen:false});
    detail.querySelector('.run-actions').append(replay);
  }
}
async function restoreRun(run, {useFrozen = true} = {}) {
  const request = run.request;
  selectValue('strategy', request.strategy); fillParameters(); selectValue('params',request.params);
  // Reuse the immutable input snapshot, even if the original best file changed.
  const frozen = useFrozen && run.files?.some(file => file.name === 'input_params.json');
  const replayRequest = frozen ? {...request,params:'',params_path:run.directory + '/input_params.json',overrides:{}} : request;
  $('params-path').value = replayRequest.params_path || (request.params && !$('params').value ? run.provenance.params_origin || '' : '');
  selectValue('dataset',request.dataset);
  if ($('dataset').value !== request.dataset) { toast('فایل دادهٔ قبلی پیدا نشد؛ فهرست را تازه کنید.'); return; }
  await selectDataset(false);
  applySaved(replayRequest); setMode(request.mode === 'backtest' ? 'backtest' : 'optimize');
  location.hash = 'new'; invalidate(); toast('تنظیمات وارد شد؛ پیش از اجرا دوباره بررسی کنید.');
}
function applySaved(request) {
  for (const id of ['profile','performance','tests','workers','seed','symbol']) if (request[id] != null) $(id).value = request[id];
  if (request.start) $('start').value = request.start.replace(/Z$|\+00:00$/,'');
  if (request.end) $('end').value = request.end.replace(/Z$|\+00:00$/,'');
  $('excel').checked = request.excel !== false; $('chart').checked = request.chart !== false;
  $('trace').checked = request.trace === true; $('run-label').value = request.label || '';
  $('overrides').value = Object.keys(request.overrides || {}).length ? JSON.stringify(request.overrides,null,2) : '';
  $('params-path').value = request.params_path || $('params-path').value;
  if ($('params-path').value.trim()) $('params').value = CUSTOM_PARAMS;
  if (request.mode && request.mode !== 'backtest') selectValue('method',request.mode);
  $('monthly-evaluation').checked=request.monthly_evaluation===true;
  $('monthly-train-months').value=request.monthly_train_months??12;
  $('monthly-validation-months').value=request.monthly_validation_months??3;
  monthlyOptions();
}
async function boot() {
  try {
    catalog = await api('/api/catalog');
    $('workers').max = String(catalog.cpu_count || 1);
    if (saved.workers == null) $('workers').value = String(Math.min(4,catalog.cpu_count || 1));
    fillStrategies(); fillDatasets();
    selectValue('params',saved.params); applySaved(saved);
    // Preserve a user's explicit worker count, but keep the initial preset modest.
    setMode(saved.mode && saved.mode !== 'backtest' ? 'optimize' : 'backtest');
    await selectDataset(!saved.start || !saved.end); applySaved(saved); invalidate();
    $('downloader').disabled = !catalog.downloader_available;
    navigate(); await refreshRuns();
  } catch(error) { showError('global-error',new Error('اتصال به سرویس برقرار نشد. ' + error.message)); }
}

$('strategy').addEventListener('change',() => { fillParameters(); $('params-path').value = ''; $('params').value = ''; invalidate(); });
$('dataset').addEventListener('change',() => selectDataset(true));
$('params').addEventListener('change',() => {
  if ($('params').value === CUSTOM_PARAMS) { $('advanced').open = true; $('params-path').focus(); }
  else $('params-path').value = '';
  invalidate();
});
$('params-path').addEventListener('input',() => { if ($('params-path').value.trim()) $('params').value = CUSTOM_PARAMS; });
$('run-form').addEventListener('input',invalidate);
$('run-form').addEventListener('change',invalidate);
$('method').addEventListener('change',() => { $('tests').disabled = $('method').value === 'grid'; monthlyOptions(); invalidate(); });
$('monthly-evaluation').addEventListener('change',()=>{monthlyOptions();invalidate();});
$('monthly-year-range').onclick=()=>{
  const data=dataset();if(!data?.end_exclusive)return;
  const end=new Date(data.end_exclusive+'Z');
  // Round down to the start of the containing month: partial months stay out.
  end.setUTCDate(1);end.setUTCHours(0,0,0,0);
  const start=new Date(end);start.setUTCMonth(start.getUTCMonth()-12);
  $('start').value=dateInput(start);$('end').value=dateInput(end);invalidate();
};
document.querySelectorAll('[data-mode]').forEach(button => button.onclick = () => setMode(button.dataset.mode));
document.querySelectorAll('[data-range]').forEach(button => button.onclick = () => setRange(button.dataset.range));
$('start').addEventListener('input',() => document.querySelectorAll('[data-range]').forEach(b => b.classList.remove('active')));
$('end').addEventListener('input',() => document.querySelectorAll('[data-range]').forEach(b => b.classList.remove('active')));
$('run-form').addEventListener('submit',async event => {
  event.preventDefault(); clearError('form-error');
  $('validate').disabled = true; $('validate').setAttribute('aria-busy','true');
  const version = formVersion;
  try {
    const result = await api('/api/plan',formRequest());
    if (version !== formVersion) return;
    plan = result; $('launch').disabled = !!activeRun;
    $('receipt-badge').className = 'badge good'; $('receipt-badge').textContent = 'بررسی شد';
    $('validation-result').innerHTML = `<div class="validated">${icon('check')} تنظیمات معتبر است<p><strong>${number(result.candles)}</strong> کندل در بازهٔ انتخابی</p>${result.grid_size ? `<p>ترکیب دامنهٔ جست‌وجو: <b dir="ltr">${esc(result.grid_size)}</b></p>` : ''}<p>خروجی: <span dir="ltr">${esc(result.output_template)}</span></p><details class="command-details"><summary>دستور موتور</summary><pre>${esc(result.command.map(v => JSON.stringify(v)).join(' '))}\n--output-dir &lt;run directory&gt;\n--params-file &lt;frozen input_params.json&gt;</pre></details></div>`;
    $('validation-result').insertAdjacentHTML('beforeend',renderEffectiveSettings(result.effective_settings));
    if(result.monthly_folds?.length){const first=result.monthly_folds[0],last=result.monthly_folds.at(-1);$('validation-result').insertAdjacentHTML('beforeend',`<p class="field-note"><b>${number(result.monthly_folds.length)} ماه ارزیابی</b> · از ${esc(MonthlyEvaluation.monthName(first.month))} تا ${esc(MonthlyEvaluation.monthName(last.month))}<br>تاریخچهٔ موردنیاز از ${esc(shortDate(first.train[0]))}<br>بودجه در هر ماه: ${number(result.request.tests)} نامزد؛ ارزیابی ماه بعد: فقط یک نامزد ثابت.</p>`);}
    $('validation-result').insertAdjacentHTML('beforeend',`<p class="field-note">بازار داده: <strong>${esc(marketLabel(result.market_identity))}</strong></p>`);
    $('plan-warnings').innerHTML = result.warnings.map(w => `<p class="plan-warning">${esc(w)}</p>`).join('');
    if (activeRun) $('plan-warnings').innerHTML += '<p class="plan-warning">یک اجرا در حال انجام است؛ شروع تست بعدی پس از پایان آن فعال می‌شود.</p>';
    toast('تنظیمات معتبر است؛ اجرا آمادهٔ شروع است.');
  } catch(error) { showError('form-error',error); }
  finally { $('validate').disabled = false; $('validate').removeAttribute('aria-busy'); }
});
$('launch').onclick = async () => {
  if (!plan) return;
  $('launch').disabled = true; clearError('form-error');
  try { const run = await api('/api/runs',plan.request); selectedRun = run.id; activeRun = run.id; invalidate(); location.hash = 'runs/' + run.id; await refreshRuns(); }
  catch(error) { showError('form-error',error); if (plan) $('launch').disabled = false; }
};
$('downloader').onclick = async () => {
  try { const result = await api('/api/downloader',{}); toast(result.already_running ? 'پنجرهٔ دانلودر از قبل باز است.' : 'دانلودر باز شد؛ پس از دانلود فهرست داده‌ها را تازه کنید.'); }
  catch(error) { showError('global-error',error); }
};
$('refresh-inline').onclick = $('refresh-library').onclick = refreshCatalog;
$('data-search').addEventListener('input',renderLibrary);
document.querySelectorAll('[data-source]').forEach(button => button.onclick = () => {
  selectedSource = button.dataset.source;
  document.querySelectorAll('[data-source]').forEach(b => { b.classList.toggle('active',b === button); b.setAttribute('aria-pressed',String(b === button)); }); renderLibrary();
});
$('data-list').addEventListener('click',event => { const button = event.target.closest('[data-use]'); if (!button) return; $('dataset').value = button.dataset.use; selectDataset(true); location.hash = 'new'; });
$('runs-list').addEventListener('click',event => { const button = event.target.closest('[data-run]'); if (!button) return; selectedRun = button.dataset.run; location.hash = 'runs/' + selectedRun; refreshRuns(); });
$('run-search').addEventListener('input',renderRunsList);
$('runs-list').addEventListener('change',event => {
  const input = event.target.closest('[data-compare]'); if (!input) return;
  if (input.checked && comparisonSelection.size < 6) comparisonSelection.add(input.dataset.compare);
  else comparisonSelection.delete(input.dataset.compare);
  renderRunsList();
});
$('compare-runs').onclick = async () => {
  $('compare-runs').disabled = true; clearError('global-error');
  try { renderComparison(await api('/api/compare',{ids:[...comparisonSelection]})); $('comparison-panel').scrollIntoView({behavior:'smooth',block:'start'}); }
  catch(error) { showError('global-error',error); }
  finally { $('compare-runs').disabled = comparisonSelection.size < 2; }
};
$('directory-form').addEventListener('submit',async event => {
  event.preventDefault(); const button = event.target.querySelector('button'); button.disabled = true;
  try { const result = await api('/api/directories',{path:$('directory').value.trim()}); catalog = {...catalog,...result}; fillDatasets(); renderLibrary(); await selectDataset(false); toast('پوشه اضافه شد و فایل‌های آن در دسترس‌اند.'); $('directory').value = ''; }
  catch(error) { showError('global-error',error); }
  finally { button.disabled = false; }
});
$('saved-reports-toggle').parentElement.addEventListener('toggle',async event => {
  if (!event.target.open || $('saved-reports-list').dataset.loaded) return;
  $('saved-reports-list').textContent = 'در حال شناسایی گزارش‌ها…';
  try { const result = await api('/api/reports'); $('saved-reports-list').innerHTML = result.reports.map(r => `<a class="saved-report" href="${fileUrl(r.path)}" target="_blank" rel="noopener">${esc(r.path)}</a>`).join('') || '<p>گزارش HTML قبلی پیدا نشد.</p>'; $('saved-reports-list').dataset.loaded = 'true'; }
  catch(error) { $('saved-reports-list').textContent = error.message; }
});
window.addEventListener('hashchange',navigate);
setInterval(() => { if (catalog) refreshRuns(); },2500);
boot();
