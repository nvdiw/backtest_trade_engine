'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon = name => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const number = value => new Intl.NumberFormat('fa-IR', {maximumFractionDigits:2}).format(value);
const count = value => number(BigInt(value));
const activeStates = new Set(['starting','running','stopping']);
const statusLabels = {starting:'در حال شروع',running:'در حال اجرا',stopping:'در حال توقف',completed:'پایان‌یافته',failed:'ناموفق',cancelled:'متوقف‌شده',interrupted:'ناتمام'};
const sourceLabels = {project:'دادهٔ پروژه',downloader:'Candle Desk',custom:'پوشهٔ انتخابی'};
const marketLabel = data => data?.market_label || 'بازار تأییدنشده';
const modeLabel = mode => ({backtest:'تست استراتژی',smart:'بهینه‌سازی Smart',auto:'بهینه‌سازی Auto',grid:'بهینه‌سازی Grid','walk-forward':'Walk-forward · حرکت رو به جلو'}[mode] || mode);
const CUSTOM_PARAMS = '__custom__';
const badge = status => `<span class="badge ${status === 'completed' ? 'good' : ['failed','interrupted'].includes(status) ? 'bad' : activeStates.has(status) ? 'live' : 'warn'}">${esc(statusLabels[status] || status)}</span>`;
let catalog = null, mode = 'backtest', plan = null, selectedRun = null, currentView = 'new';
let datasetVersion = 0, formVersion = 0, runsBusy = false, currentRuns = [], activeRun = null, toastTimer;
let loadingData = false, validating = false, launching = false, connected = false;
let coverage = null, gapPage = 0;
const GAPS_PER_PAGE = 8;
const comparisonSelection = new Set();
let runsListSignature = '', runDetailSignature = '', comparisonResult = null;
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
function dateInput(value) { return DeskTime.dateInput(typeof value === 'number' ? new Date(value) : value); }
function shortDate(value) { return DeskTime.shortDate(value); }
function durationLabel(start, end) {
  const duration = DeskTime.durationUTC(start, end);
  if (!duration) return '';
  const {years, months, days, hours, minutes} = duration;
  const units = years || months || days ? [[years, 'سال'], [months, 'ماه'], [days, 'روز']]
    : [[hours, 'ساعت'], [minutes, 'دقیقه']];
  return units.filter(([value]) => value).map(([value, unit]) => `${number(value)} ${unit}`).join(' و ') || 'کمتر از ۱ دقیقه';
}
function fileUrl(path) { return '/outputs/' + path.split('/').map(encodeURIComponent).join('/'); }
function sizeLabel(size) { return `${number(size / 1024 / 1024)} MB`; }
function selectValue(id, value) { if ([...$(id).options].some(o => o.value === value && !o.disabled)) $(id).value = value; }
function quality(data) {
  if (!data.supported) return '<span class="badge bad">تایم‌فریم پشتیبانی‌نشده</span>';
  if (data.timeline) return data.timeline.gaps.length
    ? `<span class="badge warn">${number(data.timeline.missing_candles)} کندل گمشده</span>`
    : '<span class="badge good">بدون شکاف زمانی</span>';
  if (['complete', 'complete_with_warnings'].includes(data.quality)) return '<span class="badge good">پوشش کامل دانلودر</span>';
  if (data.missing_candles) return `<span class="badge warn">${number(data.missing_candles)} کندل گمشده</span>`;
  return '<span class="badge">بررسی کامل هنگام اجرا</span>';
}
function formValues() {
  return {strategy:$('strategy').value, dataset:$('dataset').value, mode:mode === 'backtest' ? 'backtest' : $('method').value,
    params:$('params').value, params_path:$('params-path').value.trim(), start:$('start').value, end:$('end').value,
    profile:$('profile').value, performance:$('performance').value, symbol:$('symbol').value.trim(),
    tests:Number($('tests').value), workers:Number($('workers').value), seed:Number($('seed').value),
    resistance_mode:$('resistance-mode').value, resistance_room:$('resistance-room').value,
    excel:$('excel').checked, chart:$('chart').checked, trace:$('trace').checked,
    label:$('run-label').value.trim(), output_campaign:$('output-campaign').value.trim(), overrides_text:$('overrides').value,
    monthly_evaluation:mode === 'optimize' && $('method').value !== 'grid' && $('monthly-evaluation').checked,
    monthly_train_months:Number($('monthly-train-months').value),
    monthly_validation_months:Number($('monthly-validation-months').value)};
}
function formRequest() {
  const {params, start, end, overrides_text, resistance_mode, resistance_room, ...values} = formValues();
  if (values.mode === 'grid' || values.mode === 'backtest') values.tests = 100;
  if (params === CUSTOM_PARAMS && !values.params_path) throw new Error('مسیر فایل پارامتر دلخواه را وارد کنید.');
  let overrides = {};
  if (overrides_text.trim()) {
    try { overrides = JSON.parse(overrides_text); } catch (_) { throw new Error('JSON تغییر پارامترها معتبر نیست.'); }
    if (!overrides || Array.isArray(overrides) || typeof overrides !== 'object') throw new Error('تغییر پارامترها باید یک شیء JSON باشد.');
  }
  if (values.strategy === 'pressure' && resistance_mode) {
    overrides.resistance_filter_enabled = resistance_mode !== 'off';
    if (resistance_mode !== 'off') {
      overrides.resistance_action = resistance_mode;
      overrides.resistance_min_room_r = Number(resistance_room);
    }
  }
  return {...values, params:params === CUSTOM_PARAMS ? '' : params, start:start ? start + 'Z' : '', end:end ? end + 'Z' : '', overrides};
}
function persist() {
  try { localStorage.setItem('magnal-desk-form', JSON.stringify(formValues())); } catch (_) {}
}
function updateRunActions() {
  const ready = connected && !loadingData && Boolean(coverage);
  $('validate').disabled = !ready || validating || launching;
  $('validate').className = `button ${plan ? 'secondary' : 'primary'}`;
  $('validate').querySelector('span').textContent = validating ? 'در حال بررسی…' : plan ? 'بررسی دوباره' : 'بررسی تنظیمات';
  $('launch').hidden = !plan;
  $('launch').disabled = !ready || !plan || Boolean(activeRun) || launching || validating;
  $('launch').querySelector('span').textContent = launching ? 'در حال شروع…' : mode === 'backtest' ? 'شروع تست' : 'شروع بهینه‌سازی';
  $('validation-result').setAttribute('aria-busy', String(validating));
  $('active-run-link').hidden = !activeRun;
  if (activeRun) $('active-run-link').href = `#runs/${encodeURIComponent(activeRun)}`;
  $('active-run-note').hidden = !plan || !activeRun;
  for (const button of document.querySelectorAll('[data-range], #monthly-year-range')) button.disabled = !coverage;
}
function invalidate() {
  formVersion++; plan = null;
  $('receipt-badge').className = 'badge'; $('receipt-badge').textContent = 'نیاز به بررسی';
  $('validation-result').replaceChildren();
  $('plan-warnings').textContent = ''; clearError('form-error'); renderReceipt(); persist();
  renderTestEstimate(); renderOutputLocation();
  updateRangeWarning();
  $('custom-params').hidden = $('params').value !== CUSTOM_PARAMS;
  updateRunActions();
}
function renderTestEstimate() {
  const method = $('method').value;
  const monthly = $('monthly-evaluation').checked && method !== 'grid';
  $('test-budget').hidden = method === 'grid';
  $('test-budget-label').textContent = monthly ? 'چند تست در هر ماه؟' : 'چند تست انجام شود؟';
  const estimate = $('test-estimate');
  if (method === 'grid') {
    estimate.textContent = plan ? `حداکثر ${count(plan.test_counts.search_total)} ترکیب برای بررسی. ترکیب‌های نامعتبر یا تکراری ممکن است حذف شوند.`
      : 'Grid همهٔ ترکیب‌ها را بررسی می‌کند. «بررسی تنظیمات» سقف تعداد تست‌ها را نشان می‌دهد.';
    return;
  }
  const budget = $('tests').valueAsNumber;
  if (!$('tests').validity.valid) {
    estimate.textContent = 'تعداد تست را بین ۱ تا ۱۰٬۰۰۰٬۰۰۰ وارد کنید.';
    return;
  }
  if (!plan) {
    const [start, end] = ['start','end'].map(id => DeskTime.parseUTC($(id).value));
    const atMonthStart = date => Number.isFinite(+date) && date.getUTCDate() === 1 && +date % 86400000 === 0;
    const months = atMonthStart(start) && atMonthStart(end) && end > start
      ? (end.getUTCFullYear() - start.getUTCFullYear()) * 12 + end.getUTCMonth() - start.getUTCMonth() : 0;
    estimate.textContent = monthly && months ? `بودجهٔ ${number(budget)} در ماه × ${number(months)} ماه = ${number(budget * months)} تست. شمار جست‌وجو در «بررسی تنظیمات» مشخص می‌شود.`
      : '«بررسی تنظیمات» تعداد برنامه‌ریزی‌شده را با توجه به پروفایل و روش جست‌وجو نشان می‌دهد.';
    return;
  }
  const {search_per_round, search_total, monthly_rounds, replay_per_round, evaluation_limit} = plan.test_counts;
  const parts = monthly_rounds
    ? [`تا ${count(search_per_round)} تست جست‌وجو در ماه × ${number(monthly_rounds)} ماه = ${count(search_total)}`]
    : [`تا ${count(search_total)} تست جست‌وجو`];
  if (replay_per_round) parts.push(`تا ${number(replay_per_round)} بازآزمایی در هر ماه`);
  if (monthly && method === 'smart' && plan.request.monthly_validation_months > 0) parts.push('اعتبارسنجی جداگانه');
  if (method === 'auto') parts.push('به‌علاوهٔ مراحل داخلی اعتبارسنجی و بازآزمایی Auto');
  if (evaluation_limit) parts.push(`تا ${number(evaluation_limit)} ارزیابی خارج از نمونه`);
  estimate.textContent = parts.join(' · ');
}
function renderOutputLocation() {
  const label = $('run-label').value.trim();
  const campaign = $('output-campaign').value.trim();
  const folder = label.replace(/[^\p{L}\p{N}_-]+/gu, '-').replace(/^[-_]+|[-_]+$/g, '');
  const prefix = [...folder].slice(0, 36).join('').replace(/[-_]+$/g, '');
  const preview = ['outputs', $('strategy').value || '…', 'ui', campaign, prefix ? `${prefix}_<شناسهٔ اجرا>` : '<شناسهٔ اجرا>'].filter(Boolean).join('/');
  $('output-location-label').textContent = plan ? 'مسیر کامل ذخیرهٔ این اجرا' : 'مسیر پیشنهادی داخل پروژه';
  $('output-path').textContent = plan?.output_directory || preview;
  const monthly = mode === 'optimize' && $('method').value !== 'grid' && $('monthly-evaluation').checked;
  const files = mode === 'backtest' ? ['report_index.html', 'result.json']
    : monthly ? ['monthly_evaluation.html', 'monthly_evaluation.json'] : ['optimization_results.csv', 'optimization_summary.json'];
  if ($('excel').checked) {
    if (mode === 'backtest') files.push('run_report.xlsx');
    else if (monthly) files.push('monthly_evaluation.xlsx');
    else files.push('optimization_results.xlsx', 'optimization_report.xlsx');
  }
  if (mode === 'backtest' && $('chart').checked) files.push('chart.html');
  $('expected-files').innerHTML = `فایل‌های اصلی <bdi dir="ltr">${files.join(' · ')}</bdi>`
    + (mode === 'optimize' && !monthly ? ' · در صورت انتخاب پارامتر، <bdi>best_params.json</bdi>' : '');
}
async function copyPath(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('مسیر کپی شد.');
  } catch (_) {
    toast('کپی خودکار ممکن نشد. مسیر را انتخاب و کپی کنید.');
  }
}
function renderReceipt() {
  const data = dataset(), params = catalog?.params.find(p => p.id === $('params').value);
  const parameterFile = params?.label || $('params-path').value.trim();
  const rows = [['نوع اجرا',modeLabel(mode === 'backtest' ? 'backtest' : $('method').value)], ['استراتژی',strategy()?.title || '—'],
    ['گزارش Excel', $('excel').checked ? 'روشن' : 'خاموش']];
  if (mode === 'optimize') rows.push(['پروفایل', $('profile').value || '—']);
  if ($('run-label').value.trim()) rows.push(['نام اجرا', $('run-label').value.trim()]);
  const start = $('start').value.replace('T', ' '), end = $('end').value.replace('T', ' ');
  const duration = durationLabel(start, end);
  $('range-duration').hidden = !duration;
  if ($('test-duration').textContent !== duration) $('test-duration').textContent = duration;
  $('receipt-content').innerHTML = `
    <div class="receipt-market"><bdi>${esc(data?.symbol || '—')} <small>${esc(data?.timeframe || '')}</small></bdi>${data ? marketBadge(data) : ''}</div>
    ${rows.map(([key,value]) => `<div class="receipt-row"><span>${esc(key)}</span><b>${esc(value)}</b></div>`).join('')}
    <div class="receipt-row"><span>پارامتر</span><b>${params ? 'فایل ذخیره‌شده' : $('params').value === CUSTOM_PARAMS ? 'فایل دلخواه' : 'پیش‌فرض استراتژی'}</b></div>
    ${parameterFile ? `<small class="receipt-file" title="${esc(parameterFile)}">${esc(parameterFile)}</small>` : ''}
    <div class="receipt-period"><div class="receipt-period-heading"><span>بازهٔ UTC</span>${duration ? `<strong>${esc(duration)}</strong>` : ''}</div><bdi dir="ltr">${esc(start || '—')}<span>→</span>${esc(end || '—')}</bdi></div>`;
}
function marketBadge(data) {
  const appearance = data?.market === 'spot' ? 'spot' : data?.market === 'futures_um' ? 'futures' : 'other';
  return `<span class="market-pill ${appearance}">${esc(marketLabel(data))}</span>`;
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
  syncResistanceControls();
}
function syncResistanceControls() {
  const pressure = $('strategy').value === 'pressure';
  const enabled = pressure && ['reject','wait'].includes($('resistance-mode').value);
  $('resistance-fields').hidden = !pressure;
  $('resistance-room-field').hidden = $('resistance-room').disabled = !enabled;
}
function fillDatasets() {
  const previous = $('dataset').value || saved.dataset;
  $('dataset').replaceChildren(...catalog.datasets.map(d => { const node = option(d.id,`\u2066${d.symbol || '—'} · ${d.timeframe || '—'}\u2069 · ${marketLabel(d)} · \u2066${d.name}\u2069`); node.disabled = !d.supported; return node;}));
  if (!catalog.datasets.length) $('dataset').append(option('','فایلی پیدا نشد؛ پوشهٔ داده اضافه کنید.'));
  const preferred = catalog.datasets.find(d => d.supported && d.market === 'futures_um') || catalog.datasets.find(d => d.supported && d.market_status === 'verified') || catalog.datasets.find(d => d.supported);
  if (preferred) selectValue('dataset',preferred.id);
  else $('dataset').selectedIndex = -1;
  selectValue('dataset',previous);
  $('data-nav-count').textContent = number(catalog.datasets.length);
}
function updateRangeWarning() {
  $('range-warning').hidden = !['start', 'end'].some(id => {
    const {rangeUnderflow, rangeOverflow} = $(id).validity;
    return rangeUnderflow || rangeOverflow;
  });
  renderCoverageSelection();
}
function renderCoverage(data) {
  const timeline = data.timeline;
  coverage = {
    start: +DeskTime.parseUTC(timeline.start), end: +DeskTime.parseUTC(timeline.end_exclusive),
    first: +DeskTime.parseUTC(data.first_candle), last: +DeskTime.parseUTC(data.end_exclusive),
    gaps: timeline.gaps.map(gap => ({start: +DeskTime.parseUTC(gap.start), end: +DeskTime.parseUTC(gap.end_exclusive), candles: gap.candles})),
  };
  const canvas = $('coverage-gaps'), context = canvas.getContext('2d');
  context.clearRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = '#447c71';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = '#ffc074';
  for (const gap of coverage.gaps) {
    const start = Math.floor(coveragePosition(gap.start) * canvas.width);
    const end = Math.ceil(coveragePosition(gap.end) * canvas.width);
    context.fillRect(start, 0, end - start, canvas.height);
  }
  $('coverage-dates').innerHTML = [timeline.start, timeline.end_exclusive].map(date => `<span title="${esc(dateInput(date).replace('T', ' ') + ' UTC')}">${esc(shortDate(date))}</span>`).join('');
  $('file-duration').textContent = durationLabel(timeline.start, timeline.end_exclusive);
  $('file-timeframe').textContent = data.timeframe;
  const hasGaps = coverage.gaps.length > 0;
  $('coverage-score').className = `badge ${hasGaps ? 'warn' : 'good'}`;
  const percent = hasGaps && timeline.coverage_percent >= 99.995 ? 'بیش از ۹۹٫۹۹٪' : `${number(timeline.coverage_percent)}٪`;
  $('coverage-score').textContent = `${percent} پوشش زمانی`;
  $('coverage-summary').textContent = hasGaps
    ? `${number(timeline.missing_candles)} کندل موجود نیست · ${number(coverage.gaps.length)} شکاف`
    : 'در بازهٔ نمایش‌داده‌شده شکاف زمانی پیدا نشد.';
  $('gap-legend').hidden = $('gap-details').hidden = !hasGaps;
  $('data-coverage').hidden = false;
}
function coveragePosition(time) {
  return Math.max(0, Math.min(1, (time - coverage.start) / (coverage.end - coverage.start)));
}
function renderCoverageSelection() {
  const selected = $('coverage-selection'), warning = $('range-gaps'), continuous = $('use-continuous-range');
  selected.hidden = warning.hidden = continuous.hidden = true;
  if (!coverage) return;
  const start = +DeskTime.parseUTC($('start').value), end = +DeskTime.parseUTC($('end').value);
  const left = coveragePosition(start), right = coveragePosition(end);
  if (right > left) {
    selected.style.left = `${100 * left}%`;
    selected.style.width = `${100 * (right - left)}%`;
    selected.hidden = false;
  }
  const overlapping = start < end ? coverage.gaps.filter(gap => gap.start < end && gap.end > start) : [];
  if (overlapping.length && $('range-warning').hidden) {
    warning.textContent = `بازهٔ تست با ${number(overlapping.length)} شکاف داده هم‌پوشانی دارد.`;
    warning.hidden = false;
  }
  continuous.hidden = !coverage.gaps.length || (warning.hidden && $('range-warning').hidden);
  if ($('gap-details').open) renderGapPage(overlapping);
}
function renderGapPage(overlapping) {
  const gaps = $('gaps-in-range').checked ? overlapping : coverage.gaps;
  const pages = Math.ceil(gaps.length / GAPS_PER_PAGE);
  gapPage = Math.max(0, Math.min(gapPage, pages - 1));
  $('gap-list').innerHTML = gaps.slice(gapPage * GAPS_PER_PAGE, (gapPage + 1) * GAPS_PER_PAGE).map(gap => {
    const dates = [gap.start, gap.end].map(time => dateInput(time).replace('T', ' '));
    return `<li><bdi dir="ltr">${dates[0]} → ${dates[1]}</bdi><span>${number(gap.candles)} کندل</span></li>`;
  }).join('');
  $('gap-empty').hidden = gaps.length > 0;
  $('gap-pages').hidden = pages <= 1;
  $('gap-page').textContent = `${number(gapPage + 1)} از ${number(pages)}`;
  $('gap-prev').disabled = gapPage === 0;
  $('gap-next').disabled = gapPage + 1 >= pages;
}
function useContinuousRange() {
  if (!coverage) return;
  let start = coverage.first, longest = {start, end: start};
  for (const gap of [...coverage.gaps, {start: coverage.last, end: coverage.last}]) {
    if (gap.start - start >= longest.end - longest.start) longest = {start, end: gap.start};
    start = gap.end;
  }
  $('start').value = dateInput(longest.start);
  $('end').value = dateInput(longest.end);
  clearRangePreset();
  invalidate();
}
async function selectDataset({updateSymbol = false} = {}) {
  const version = ++datasetVersion, data = dataset();
  loadingData = Boolean(data?.supported);
  coverage = null;
  gapPage = 0;
  $('data-coverage').hidden = true;
  $('gap-details').open = $('gaps-in-range').checked = false;
  clearError('coverage-error');
  $('range-note').textContent = '';
  for (const id of ['start', 'end']) $(id).min = $(id).max = '';
  if (!data?.supported) {
    $('data-preview').textContent = 'یک فایل قابل اجرا از کتابخانهٔ داده انتخاب کنید.';
    invalidate();
    return;
  }
  $('data-preview').innerHTML = `<div class="dataset-meta">${marketBadge(data)}${quality(data)}</div><details class="dataset-path"><summary>مسیر فایل کندل</summary><code dir="ltr">${esc(data.path)}</code></details>`;
  $('range-note').textContent = 'در حال خواندن پوشش فایل…';
  if (updateSymbol) {
    $('symbol').value = data.symbol;
    clearRangePreset();
  }
  invalidate();
  try {
    const actual = await api('/api/data/' + data.id);
    if (version !== datasetVersion) return;
    Object.assign(data, actual);
    $('start').min = $('end').min = dateInput(actual.first_candle + 'Z');
    $('start').max = $('end').max = dateInput(actual.end_exclusive + 'Z');
    $('range-note').textContent = '';
    renderCoverage(actual);
    $('data-preview').querySelector('.dataset-meta').innerHTML = marketBadge(data);
    $('data-preview').querySelector('.dataset-path').insertAdjacentHTML('beforeend', `<small>${number(actual.candles)} کندل موجود</small>`);
    if (!$('start').value && !$('end').value) setRange(30);
    updateRangeWarning();
    renderReceipt();
  } catch(error) {
    if (version === datasetVersion) {
      coverage = null;
      $('data-coverage').hidden = true;
      updateRangeWarning();
      $('range-note').textContent = 'پوشش فایل خوانده نشد. فهرست را تازه‌سازی کنید یا فایل دیگری انتخاب کنید.';
      showError('coverage-error', error);
    }
  } finally {
    if (version === datasetVersion) { loadingData = false; updateRunActions(); }
  }
}
function setRange(days) {
  if (!coverage) return;
  const {first, last: end} = coverage;
  const start = days === 'all' ? first : Math.max(first, end - Number(days) * 86400000);
  $('start').value = dateInput(start); $('end').value = dateInput(end);
  document.querySelectorAll('[data-range]').forEach(b => {
    const active = b.dataset.range === String(days);
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
  });
  invalidate();
}
function setMode(next) {
  mode = next;
  document.querySelectorAll('[data-mode]').forEach(b => { b.classList.toggle('active',b.dataset.mode === mode); b.setAttribute('aria-pressed',String(b.dataset.mode === mode)); });
  $('optimization-options').hidden = $('budget-fields').hidden = mode !== 'optimize';
  $('chart-field').hidden = $('trace-field').hidden = mode !== 'backtest';
  $('tests').disabled = mode !== 'optimize' || $('method').value === 'grid';
  $('workers').disabled = $('seed').disabled = mode !== 'optimize';
  monthlyOptions();
  invalidate();
}
function monthlyOptions() {
  const auto=$('method').value==='auto', grid=$('method').value==='grid', forward=$('method').value==='walk-forward';
  $('method-note').textContent = grid ? '' : forward ? 'بخشی از بودجهٔ هر ماه صرف بازآزمایی فینالیست‌ها روی دادهٔ گذشته می‌شود. هر اجرا تا ۱۲ ماه ارزیابی دارد.' : auto ? 'بودجه برای جست‌وجوی اولیهٔ هر ماه است. Auto بعد از آن مراحل جداگانهٔ ارزیابی دارد.' : 'Smart از ترکیب‌های پروفایل برای جست‌وجوی تطبیقی استفاده می‌کند.';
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
    const previousDataset = $('dataset').value;
    fillStrategies(); fillDatasets();
    await selectDataset({updateSymbol: $('dataset').value !== previousDataset});
    renderLibrary();
    toast(`فهرست به‌روز شد؛ ${number(catalog.datasets.length)} فایل داده در دسترس است.`);
  } catch (error) { showError('global-error',error); }
  finally { buttons.forEach(b => b.disabled = false); }
}
function renderLibrary() {
  const query = $('data-search').value.trim().toLowerCase();
  const source = $('source-filter').value, market = $('market-filter').value;
  const shown = catalog.datasets.filter(data => {
    const type = ['spot', 'futures_um'].includes(data.market) ? data.market : 'other';
    return (source === 'all' || data.source === source) && (market === 'all' || type === market) &&
      `${data.name} ${data.symbol} ${data.timeframe} ${data.path} ${marketLabel(data)}`.toLowerCase().includes(query);
  });
  $('library-summary').textContent = `${number(shown.length)} فایل از ${number(catalog.datasets.length)}`;
  $('data-list').innerHTML = shown.map(data => `<article class="data-card">
    <div class="data-card-head"><div><strong><bdi>${esc(data.symbol || '—')} · ${esc(data.timeframe || '—')}</bdi></strong><div class="source-label">${esc(sourceLabels[data.source])}</div></div>${marketBadge(data)}</div>
    <span class="filename" title="${esc(data.path)}" dir="ltr">${esc(data.name)}</span>
    <div class="dataset-meta"><bdi dir="ltr" class="date-span">${shortDate(data.start)} → ${shortDate(data.end)} UTC</bdi>${quality(data)}</div>
    <div class="data-card-footer"><small>${sizeLabel(data.size)}</small><button class="button secondary" data-use="${esc(data.id)}" ${data.supported ? '' : 'disabled'}>${data.supported ? 'انتخاب برای اجرا' : 'غیرقابل اجرا'}</button></div>
  </article>`).join('') || `<div class="empty-state">${icon('data')}<h2>داده‌ای پیدا نشد</h2><p>فیلتر را تغییر دهید یا پوشهٔ داده اضافه کنید.</p></div>`;
  $('directory-list').innerHTML = catalog.directories.map(d => `<code>${esc(d.path)}</code>`).join('');
}
function navigate() {
  if (location.hash === '#main') return;
  const hash = location.hash.slice(1).split('/'), view = ['new','data','runs'].includes(hash[0]) ? hash[0] : 'new';
  const changedView = view !== currentView;
  currentView = view;
  if (view === 'runs' && hash[1]) selectedRun = hash[1];
  document.querySelectorAll('[data-view]').forEach(node => node.hidden = node.dataset.view !== view);
  document.querySelectorAll('[data-nav]').forEach(node => { node.classList.toggle('active',node.dataset.nav === view); if(node.dataset.nav === view) node.setAttribute('aria-current','page'); else node.removeAttribute('aria-current'); });
  $('page-label').textContent = {new:'اجرای جدید',data:'کتابخانهٔ داده',runs:'اجراها و نتایج'}[view];
  if (changedView) { $('main').focus({preventScroll:true}); window.scrollTo(0, 0); }
  if (catalog && view === 'data') renderLibrary();
  if (catalog && view === 'runs') refreshRuns();
}
function renderEffectiveSettings(settings = {}) {
  const rows = [];
  if (settings.indicator_precision) rows.push(['دقت محاسبات', settings.indicator_precision === 'full' ? 'کامل' : 'آرشیوی · گرد‌شده']);
  if (settings.balance != null) rows.push(['سرمایهٔ اولیه',number(settings.balance) + ' USDT']);
  if (settings.long_leverage != null || settings.leverage != null) rows.push(['اهرم لانگ / شورت',`${settings.long_leverage ?? settings.leverage}× / ${settings.short_leverage ?? settings.leverage}×`]);
  if (settings.position_notional != null) rows.push(['ارزش ثابت پوزیشن',number(settings.position_notional) + ' USDT']);
  else if (settings.trade_amount_percent != null) rows.push(['سهم مارجین',number(settings.trade_amount_percent * 100) + '٪']);
  for (const [key,title] of [['enable_long','معاملهٔ لانگ'],['enable_short','معاملهٔ شورت'],
    ['monthly_profit_close_filter','توقف سود ماهانه'],['monthly_loss_close_filter','توقف زیان ماهانه']]) {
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
  const filter = $('run-filter').value;
  const shown = currentRuns.filter(run => {
    const state = activeStates.has(run.status) ? 'active' : run.status === 'completed' ? 'completed' : 'issues';
    return (filter === 'all' || filter === state) &&
      `${run.request?.label || ''} ${run.strategy} ${run.request?.symbol || ''} ${run.id} ${marketLabel(run.provenance?.market_identity)}`.toLowerCase().includes(query);
  });
  const signature = JSON.stringify([shown,selectedRun,[...comparisonSelection]]);
  const summary = `<span><b>${number(currentRuns.length)}</b> اجرا</span><span><b>${number(shown.length)}</b> در فهرست</span>`;
  if ($('run-summary').innerHTML !== summary) $('run-summary').innerHTML = summary;
  $('compare-count').textContent = `${number(comparisonSelection.size)} از ۶ اجرا انتخاب شده`;
  $('compare-runs').disabled = comparisonSelection.size < 2;
  if (signature === runsListSignature) return;
  runsListSignature = signature;
  const focused = document.activeElement?.dataset;
  $('runs-list').innerHTML = shown.map(run => {
    const label = run.request?.label || `${run.strategy.toUpperCase()} · ${run.request?.symbol || modeLabel(run.mode)}`;
    const eligible = run.status === 'completed' && run.mode === 'backtest';
    return `<article class="run-card ${selectedRun === run.id ? 'selected' : ''}">
      <button class="run-open" data-run="${esc(run.id)}" aria-pressed="${selectedRun === run.id}">
        <span class="row"><b>${esc(label)}</b>${badge(run.status)}</span>
        <span class="run-card-market">${marketBadge(run.provenance?.market_identity)}<span>${esc(modeLabel(run.mode))}</span></span>
        <small dir="ltr">${esc(shortDate(run.request?.start))} → ${esc(shortDate(run.request?.end))}</small>
      </button>
      ${eligible ? `<label class="compare-toggle"><input type="checkbox" data-compare="${esc(run.id)}" ${comparisonSelection.has(run.id) ? 'checked' : ''} ${comparisonSelection.size >= 6 && !comparisonSelection.has(run.id) ? 'disabled' : ''}>انتخاب برای مقایسه</label>` : ''}
    </article>`;
  }).join('') || `<div class="panel empty-state">${icon('search')}<h2>${currentRuns.length ? 'اجرایی پیدا نشد' : 'هنوز اجرایی ثبت نشده'}</h2><p>${currentRuns.length ? 'جست‌وجو یا فیلتر وضعیت را تغییر دهید.' : 'برای شروع، یک بک‌تست بسازید.'}</p></div>`;
  if (focused?.run || focused?.compare) {
    [...$('runs-list').querySelectorAll('[data-run], [data-compare]')].find(node =>
      (focused.run && node.dataset.run === focused.run) || (focused.compare && node.dataset.compare === focused.compare))?.focus({preventScroll:true});
  }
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
    const response = await api('/api/runs'); currentRuns = response.runs; activeRun = response.active; connected = true;
    if ($('global-error').dataset.connection) clearError('global-error');
    $('running-dot').hidden = !activeRun;
    $('engine-status').dataset.state = activeRun ? 'running' : 'ready';
    $('engine-status').innerHTML = `<i></i>${activeRun ? 'موتور در حال اجرا' : 'موتور آماده'}`;
    updateRunActions();
    if (currentView !== 'runs') return;
    if (!selectedRun && currentRuns.length) selectedRun = currentRuns[0].id;
    renderRunsList();
    if (selectedRun) {
      const identity = selectedRun;
      const run = await api('/api/runs/' + encodeURIComponent(identity));
      if (currentView === 'runs' && selectedRun === identity) {
        const signature = JSON.stringify(run);
        if (signature !== runDetailSignature) { renderRun(run); runDetailSignature = signature; }
      }
    }
  } catch(error) {
    if (error.connection) {
      connected = false;
      updateRunActions();
      $('engine-status').dataset.state = 'offline';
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
  const metrics = Object.entries(titles).filter(([key]) => Number.isFinite(run.metrics?.[key])).map(([key,title]) => {
    const value = run.metrics[key];
    const tone = key === 'total_profit_percent' ? value >= 0 ? 'positive' : 'negative' : '';
    return `<div class="metric"><small>${title}</small><strong class="${tone}">${number(value)}${key !== 'closed_trades' ? '٪' : ''}</strong></div>`;
  }).join('');
  const report = run.files.find(f => f.name === 'monthly_evaluation.html') || run.files.find(f => f.name === 'report_index.html') || run.files.find(f => /report.*\.html$/.test(f.name));
  const chart = run.files.find(f => f.name === 'chart.html');
  const workbook = run.files.find(f => ['run_report.xlsx', 'monthly_evaluation.xlsx', 'optimization_results.xlsx', 'auto_report.xlsx'].includes(f.name));
  const analysisWorkbook = run.files.find(f => f.name === 'trades/data_orders.xlsx')
    || run.files.findLast(f => /^analytics_runs\/.+\/report\/optimization_report\.xlsx$/.test(f.name));
  const links = run.files.filter(f => ['.html','.xlsx','.csv','.png'].some(ext => f.name.endsWith(ext)) || f.name === 'best_params.json' || f.name === 'console.log');
  const actionable = !activeStates.has(run.status);
  detail.dataset.run = run.id;
  detail.innerHTML = `
    <div class="detail-top"><h2>${esc(run.request.label || modeLabel(run.mode))} · <bdi>${esc(run.request.symbol || run.strategy.toUpperCase())}</bdi></h2>${badge(run.status)}</div>
    <div class="run-context">${marketBadge(run.provenance?.market_identity)}<bdi dir="ltr">${esc(shortDate(run.request.start))} → ${esc(shortDate(run.request.end))} UTC</bdi></div>
    ${run.error ? `<div class="notice error">${esc(run.error)}</div>` : run.status === 'failed' ? '<div class="notice error">اجرا ناموفق بود. لاگ موتور را بررسی کنید.</div>' : ''}
    ${metrics ? `<div class="metric-grid">${metrics}</div>` : ''}
    <div class="run-actions">
      ${report ? `<a id="open-run-report" class="button primary" href="${fileUrl(report.path)}" target="_blank" rel="noopener">${icon('file')} باز کردن گزارش</a>` : ''}
      ${workbook ? `<a class="button secondary" href="${fileUrl(workbook.path)}" download>گزارش Excel</a>` : ''}
      ${analysisWorkbook ? `<a class="button secondary" href="${fileUrl(analysisWorkbook.path)}" download>${run.mode === 'backtest' ? 'معاملات Excel' : 'تحلیل Excel'}</a>` : ''}
      ${chart ? `<a id="open-run-chart" class="button secondary" href="${fileUrl(chart.path)}" target="_blank" rel="noopener">نمودار معاملات ↗</a>` : ''}
      ${actionable ? '<button id="reuse-run" class="button secondary">تست دوباره با همین پارامترها</button>' : `<button id="cancel-run" class="button danger" ${run.status === 'stopping' ? 'disabled' : ''}>${run.status === 'stopping' ? 'در حال توقف…' : 'توقف اجرا'}</button>`}
    </div>
    <div class="output-location run-output-location"><p>پوشهٔ خروجی</p><code dir="ltr">${esc(run.directory)}</code><button type="button" class="text-button" id="copy-run-path" aria-label="کپی مسیر خروجی">کپی مسیر</button></div>
    ${run.completed_search_tests != null ? `<p class="field-note">تست‌های جست‌وجوی انجام‌شده <b>${number(run.completed_search_tests)}</b>${run.test_counts ? ` از سقف ${count(run.test_counts.search_total)}` : ''}</p>` : ''}
    ${renderMonthly(run.monthly)}
    <details id="run-settings" class="run-specs"><summary>تنظیمات و ورودی‌ها</summary>${renderEffectiveSettings(run.effective_settings)}<dl>
      <dt>فایل داده</dt><dd dir="ltr">${esc(run.provenance?.data_path)}</dd>
      <dt>فایل پارامتر مبدأ</dt><dd dir="ltr">${esc(run.provenance?.params_origin || 'پیش‌فرض استراتژی')}</dd>
      <dt>بازهٔ UTC</dt><dd dir="ltr">${esc(run.request.start)} → ${esc(run.request.end)}</dd>
    </dl>${Object.keys(run.request.overrides || {}).length ? `<pre>${esc(JSON.stringify(run.request.overrides,null,2))}</pre>` : ''}</details>
    ${(run.warnings || []).map(w => `<p class="plan-warning">${esc(w)}</p>`).join('')}
    <details id="run-log" class="run-specs" ${oldRun !== run.id && run.status !== 'completed' ? 'open' : ''}>
      <summary>لاگ موتور <small>${actionable ? esc(statusLabels[run.status]) : 'زنده'}</small></summary>
      <pre id="console-log" class="log" tabindex="0" aria-label="لاگ اجرای موتور">${esc(run.log || 'در انتظار پیام موتور…')}</pre>
    </details>
    <details id="run-files" class="run-specs"><summary>فایل‌های خروجی (${number(links.length)})</summary><div class="output-files">${links.map(f => `<a href="${fileUrl(f.path)}" target="_blank" rel="noopener">${esc(f.name)}</a>`).join('') || 'فایل خروجی هنوز ساخته نشده است.'}</div></details>`;
  openDetails.forEach(id => { if ($(id)) $(id).open = true; });
  $('console-log').scrollTop = follow ? $('console-log').scrollHeight : scrollTop;
  if (oldFocus && $(oldFocus)) $(oldFocus).focus({preventScroll:true});
  $('copy-run-path').onclick = () => copyPath(run.directory);
  if ($('cancel-run')) $('cancel-run').onclick = async () => {
    $('cancel-run').disabled = true;
    try { await api('/api/cancel/' + run.id,{}); await refreshRuns(); toast('درخواست توقف ارسال شد.'); }
    catch(error) { showError('global-error',error); if ($('cancel-run')) $('cancel-run').disabled = false; }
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
  if (!catalog.datasets.some(data => data.id === request.dataset && data.supported)) {
    toast('فایل دادهٔ قبلی در دسترس نیست؛ فهرست را تازه‌سازی کنید.');
    return;
  }
  selectValue('strategy', request.strategy); fillParameters(); selectValue('params',request.params);
  // Completed backtests record the effective defaults in params.json. Sparse inputs can age as defaults change.
  const files = run.files || [];
  const effective = run.status === 'completed' && run.mode === 'backtest' && files.some(file => file.name === 'params.json');
  const snapshot = effective ? 'params.json' : 'input_params.json';
  const frozen = useFrozen && files.some(file => file.name === snapshot);
  const replayRequest = frozen ? {...request,params:'',params_path:run.directory + '/' + snapshot,overrides:{}} : request;
  const paramsPath = replayRequest.params_path || (request.params && !$('params').value ? run.provenance.params_origin || '' : '');
  selectValue('dataset',request.dataset);
  applySaved({...replayRequest, params_path:paramsPath}); setMode(request.mode === 'backtest' ? 'backtest' : 'optimize');
  clearRangePreset();
  await selectDataset();
  location.hash = 'new'; invalidate(); toast('تنظیمات وارد شد؛ پیش از اجرا دوباره بررسی کنید.');
}
function applySaved(request) {
  for (const id of ['profile','performance','tests','workers','seed','symbol']) if (request[id] != null) $(id).value = request[id];
  if (request.start) $('start').value = request.start.replace(/Z$|\+00:00$/,'');
  if (request.end) $('end').value = request.end.replace(/Z$|\+00:00$/,'');
  $('excel').checked = request.excel !== false; $('chart').checked = request.chart !== false;
  $('trace').checked = request.trace === true; $('run-label').value = request.label || '';
  $('output-campaign').value = request.output_campaign || '';
  const {resistance_filter_enabled, resistance_action, resistance_min_room_r, ...otherOverrides} = request.overrides || {};
  $('resistance-mode').value = request.resistance_mode ??
    (resistance_filter_enabled === true ? resistance_action || 'reject' : resistance_filter_enabled === false ? 'off' : '');
  $('resistance-room').value = request.resistance_room ?? resistance_min_room_r ?? .25;
  // Keep a threshold-only override when the mode comes from the chosen file.
  const remaining = resistance_filter_enabled == null ? request.overrides || {} : otherOverrides;
  $('overrides').value = request.overrides_text ?? (Object.keys(remaining).length ? JSON.stringify(remaining,null,2) : '');
  syncResistanceControls();
  $('params-path').value = request.params_path || '';
  if ($('params-path').value) $('params').value = CUSTOM_PARAMS;
  if (request.mode && request.mode !== 'backtest') selectValue('method',request.mode);
  $('monthly-evaluation').checked=request.monthly_evaluation===true;
  $('monthly-train-months').value=request.monthly_train_months??12;
  $('monthly-validation-months').value=request.monthly_validation_months??3;
  monthlyOptions();
}
async function boot() {
  try {
    catalog = await api('/api/catalog');
    connected = true;
    $('workers').max = String(catalog.cpu_count || 1);
    if (saved.workers == null) $('workers').value = String(Math.min(4,catalog.cpu_count || 1));
    fillStrategies(); fillDatasets();
    selectValue('params',saved.params); applySaved(saved);
    // Preserve a user's explicit worker count, but keep the initial preset modest.
    setMode(saved.mode && saved.mode !== 'backtest' ? 'optimize' : 'backtest');
    await selectDataset({updateSymbol: saved.dataset !== $('dataset').value || saved.symbol == null});
    invalidate();
    $('downloader').disabled = !catalog.downloader_available;
    navigate(); await refreshRuns();
  } catch(error) {
    connected = false;
    updateRunActions();
    $('engine-status').dataset.state = 'offline';
    $('engine-status').textContent = 'اتصال برقرار نشد';
    showError('global-error',error);
  }
}

$('strategy').addEventListener('change',() => { fillParameters(); $('params-path').value = ''; $('params').value = ''; invalidate(); });
$('dataset').addEventListener('change',() => selectDataset({updateSymbol: true}));
$('params').addEventListener('change',() => {
  if ($('params').value !== CUSTOM_PARAMS) $('params-path').value = '';
  invalidate();
  if ($('params').value === CUSTOM_PARAMS) $('params-path').focus();
});
$('params-path').addEventListener('input',() => { if ($('params-path').value.trim()) $('params').value = CUSTOM_PARAMS; });
for (const event of ['input', 'change']) $('run-form').addEventListener(event, change => {
  if (!change.target.closest('#data-coverage')) invalidate();
});
$('run-form').addEventListener('invalid', event => {
  const section = event.target.closest('details');
  if (section) section.open = true;
}, true);
$('method').addEventListener('change',() => { $('tests').disabled = $('method').value === 'grid'; monthlyOptions(); invalidate(); });
$('resistance-mode').addEventListener('change',syncResistanceControls);
$('monthly-evaluation').addEventListener('change',()=>{monthlyOptions();invalidate();});
$('monthly-year-range').onclick=()=>{
  if (!coverage) return;
  const end = new Date(coverage.last);
  // Round down to the start of the containing month: partial months stay out.
  end.setUTCDate(1);end.setUTCHours(0,0,0,0);
  const start=new Date(end);start.setUTCMonth(start.getUTCMonth()-12);
  $('start').value=dateInput(start);$('end').value=dateInput(end);clearRangePreset();invalidate();
};
document.querySelectorAll('[data-mode]').forEach(button => button.onclick = () => setMode(button.dataset.mode));
document.querySelectorAll('[data-range]').forEach(button => button.onclick = () => setRange(button.dataset.range));
function clearRangePreset() {
  document.querySelectorAll('[data-range]').forEach(button => {
    button.classList.remove('active');
    button.setAttribute('aria-pressed', 'false');
  });
}
for (const id of ['start', 'end']) $(id).addEventListener('input', clearRangePreset);
$('gaps-in-range').onchange = () => { gapPage = 0; renderCoverageSelection(); };
$('gap-details').addEventListener('toggle', () => { if ($('gap-details').open) renderCoverageSelection(); });
$('gap-prev').onclick = () => { gapPage--; renderCoverageSelection(); };
$('gap-next').onclick = () => { gapPage++; renderCoverageSelection(); };
$('use-continuous-range').onclick = useContinuousRange;
$('run-form').addEventListener('submit',async event => {
  event.preventDefault(); clearError('form-error');
  if (validating || launching || !coverage || !connected) return;
  validating = true;
  updateRunActions();
  const version = formVersion;
  try {
    const result = await api('/api/plan',formRequest());
    if (version !== formVersion) return;
    plan = result;
    $('receipt-badge').className = 'badge good'; $('receipt-badge').textContent = 'بررسی شد';
    const command = [...result.command, '--output-dir', result.output_directory, '--params-file', result.output_directory + '/input_params.json'];
    const countLabel = result.request.mode === 'backtest' ? '' : `<p><strong>${count(result.test_counts.search_total)}</strong> سقف تست‌های ${result.request.mode === 'grid' ? 'Grid' : 'جست‌وجو'}</p>`;
    $('validation-result').innerHTML = `<div class="validated">${icon('check')} تنظیمات معتبر است${countLabel}<details class="command-details"><summary>جزئیات فنی و دستور موتور</summary><p>${number(result.candles)} کندل در بازهٔ انتخابی</p><pre>${esc(command.map(v => JSON.stringify(v)).join(' '))}</pre></details></div>`;
    renderTestEstimate(); renderOutputLocation();
    $('validation-result').insertAdjacentHTML('beforeend',renderEffectiveSettings(result.effective_settings));
    if(result.monthly_folds?.length){const first=result.monthly_folds[0],last=result.monthly_folds.at(-1);$('validation-result').insertAdjacentHTML('beforeend',`<p class="field-note"><b>${number(result.monthly_folds.length)} ماه ارزیابی</b> · از ${esc(MonthlyEvaluation.monthName(first.month))} تا ${esc(MonthlyEvaluation.monthName(last.month))}<br>تاریخچهٔ موردنیاز از ${esc(shortDate(first.train[0]))}</p>`);}
    $('plan-warnings').innerHTML = result.warnings.map(w => `<p class="plan-warning">${esc(w)}</p>`).join('');
  } catch(error) {
    if (version === formVersion) {
      invalidate();
      showError('form-error',error);
    }
  } finally { validating = false; updateRunActions(); }
});
$('launch').onclick = async () => {
  if (!plan || launching || validating || activeRun || !connected) return;
  launching = true; updateRunActions(); clearError('form-error');
  try { const run = await api('/api/runs',{...plan.request,run_id:plan.run_id}); selectedRun = run.id; activeRun = run.id; invalidate(); location.hash = 'runs/' + run.id; await refreshRuns(); }
  catch(error) { showError('form-error',error); }
  finally { launching = false; updateRunActions(); }
};
$('copy-output-path').onclick = () => copyPath($('output-path').textContent);
$('downloader').onclick = async () => {
  try { const result = await api('/api/downloader',{}); toast(result.already_running ? 'پنجرهٔ دانلودر از قبل باز است.' : 'دانلودر باز شد؛ پس از دانلود فهرست داده‌ها را تازه کنید.'); }
  catch(error) { showError('global-error',error); }
};
$('refresh-inline').onclick = $('refresh-library').onclick = refreshCatalog;
$('data-search').addEventListener('input',renderLibrary);
for (const id of ['market-filter', 'source-filter']) $(id).addEventListener('change',renderLibrary);
$('data-list').addEventListener('click',event => { const button = event.target.closest('[data-use]'); if (!button) return; $('dataset').value = button.dataset.use; selectDataset({updateSymbol: true}); location.hash = 'new'; });
$('runs-list').addEventListener('click',event => {
  const button = event.target.closest('[data-run]');
  if (!button) return;
  selectedRun = button.dataset.run;
  location.hash = 'runs/' + selectedRun;
  refreshRuns();
  if (matchMedia('(max-width: 760px)').matches) $('run-detail').scrollIntoView({block:'start'});
});
$('run-search').addEventListener('input',renderRunsList);
$('run-filter').addEventListener('change',renderRunsList);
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
  try { const result = await api('/api/directories',{path:$('directory').value.trim()}); catalog = {...catalog,...result}; const previousDataset = $('dataset').value; fillDatasets(); renderLibrary(); await selectDataset({updateSymbol: $('dataset').value !== previousDataset}); toast('پوشه اضافه شد و فایل‌های آن در دسترس‌اند.'); $('directory').value = ''; }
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
