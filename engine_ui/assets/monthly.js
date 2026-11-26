/* Shared, read-only monthly report. No selection or optimizer requests here. */
(function (root) {
  'use strict';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const numeric = value => typeof value === 'number' && Number.isFinite(value);
  const num = value => numeric(value) ? new Intl.NumberFormat('fa-IR', {maximumFractionDigits:2}).format(value) : '—';
  const percent = value => numeric(value) ? `<bdi>${value > 0 ? '+' : ''}${num(value)}٪</bdi>` : '—';
  const tone = value => !numeric(value) || value === 0 ? 'neutral' : value > 0 ? 'gain' : 'loss';
  const parsed = value => new Date(String(value).replace(' ', 'T').replace(/(?:Z|\+00:00)$/, '') + 'Z');
  const monthName = value => new Intl.DateTimeFormat('fa-IR-u-ca-gregory', {month:'long',year:'numeric',timeZone:'UTC'}).format(parsed(value.length === 7 ? value + '-01' : value));
  const monthKey = value => String(value).slice(0,7);
  const keyAt = (first, offset) => { const d = parsed(first + '-01'); d.setUTCMonth(d.getUTCMonth()+offset); return d.toISOString().slice(0,7); };
  const lastObserved = data => data.folds.reduce((last,f,i) => ['completed','no_candidate'].includes(f.status) ? i : last, -1);
  const labels = {planned:'در انتظار',searching:'جست‌وجو و اعتبارسنجی',testing:'ارزیابی با پارامتر ثابت',completed:'ارزیابی شد',no_candidate:'بدون نامزد؛ بدون معامله',error:'نیازمند بررسی'};
  function windowLabel(bounds) {
    if(bounds[0]===bounds[1])return 'جداگانه انجام نشده';
    const end = parsed(bounds[1]); end.setUTCDate(end.getUTCDate()-1);
    return `${monthName(bounds[0])} تا ${monthName(end.toISOString().slice(0,7))}`;
  }
  function timeline(data, fold) {
    const first = monthKey(data.folds[0].train[0]), last = monthKey(data.folds.at(-1).test[0]);
    const months = [];
    for (let i=0; i<372; i++) { const key=keyAt(first,i); if(key>last)break; months.push(key); }
    const role = key => key >= monthKey(fold.train[0]) && key < monthKey(fold.train[1]) ? 'train' : key >= monthKey(fold.validation[0]) && key < monthKey(fold.validation[1]) ? 'validation' : key === fold.month ? 'evaluation' : '';
    return `<div class="me-legend"><span><i class="me-train"></i>جست‌وجوی پارامتر</span><span><i class="me-validation"></i>انتخاب با اعتبارسنجی</span><span><i class="me-evaluation"></i>ماه بعد · فقط ارزیابی</span></div><div class="me-timeline-scroll" tabindex="0" aria-label="تقویم ثابت؛ پنجره‌ها با انتخاب دور حرکت می‌کنند"><div class="me-timeline" style="--months:${months.length}" dir="ltr">${months.map(key=>`<div class="me-calendar-month ${role(key) ? 'me-'+role(key) : ''}" title="${escape(monthName(key))}${role(key) ? ' · '+({train:'جست‌وجو',validation:'اعتبارسنجی',evaluation:'ارزیابی'}[role(key)]) : ''}"><small>${key.slice(5)}</small><span>${key.slice(0,4)}</span>${key===fold.month?'<b>↓</b>':''}</div>`).join('')}</div></div><div class="me-window-cards"><div class="me-window-train"><small>۱ · جست‌وجو</small><b>${escape(windowLabel(fold.train))}</b></div><div class="me-window-validation"><small>۲ · اعتبارسنجی و انتخاب</small><b>${escape(windowLabel(fold.validation))}</b></div><div class="me-window-evaluation"><small>۳ · ارزیابی با پارامتر ثابت</small><b>${escape(monthName(fold.month))}</b></div></div>`;
  }
  function monthlyBars(data, selected) {
    const observed=data.folds.filter(f=>['completed','no_candidate'].includes(f.status));
    const scale=Math.max(1,...observed.map(f=>Math.abs(f.result?.total_profit_percent || 0)));
    return `<div class="me-bars" dir="ltr">${data.folds.map((fold,index)=>{
      const value=['completed','no_candidate'].includes(fold.status)?fold.result?.total_profit_percent:null;
      return `<button type="button" class="me-bar-button ${index===selected?'selected':''}" data-month-index="${index}" aria-pressed="${index===selected}" title="${escape(monthName(fold.month))} · ${numeric(value)?num(value)+'٪':labels[fold.status]}"><span class="me-bar-value ${tone(value)}">${percent(value)}</span><span class="me-bar-track"><i class="${tone(value)}" style="height:${numeric(value)?Math.max(2,Math.abs(value)/scale*62):0}px;${value>=0?'bottom':'top'}:50%"></i>${!numeric(value)?'<span class="me-pending">···</span>':''}</span><small>${escape(monthName(fold.month))}</small><span class="me-bar-status">${escape(labels[fold.status]||fold.status)}</span></button>`;
    }).join('')}</div>`;
  }
  function yearPath(data) {
    const s=data.summary, values=[s.initial_balance,...s.year.map(r=>r.normalized_equity).filter(numeric)];
    const min=Math.min(...values), max=Math.max(...values), span=Math.max(max-min,s.initial_balance*.05,1);
    const y=v=>164-(v-min)/span*130, x=i=>56+i/12*654;
    let path='';
    for(let i=0;i<values.length;i++) path+=`${i?' L':'M'}${x(i)},${y(values[i])}`;
    const guides=[min,(min+max)/2,max].map(v=>`<line x1="56" x2="710" y1="${y(v)}" y2="${y(v)}"/><text x="48" y="${y(v)+4}" text-anchor="end">${num(v)}</text>`).join('');
    return `<section class="me-year"><div class="me-section-title"><div><h3>مسیر ۱۲ ماه اول ارزیابی</h3><p>اگر بازده هر ماه با سرمایهٔ ماه قبل ترکیب شود</p></div><span class="me-tag">${s.year_complete?'۱۲ ماه کامل':`${num(values.length-1)} از ۱۲ ماه موجود`}</span></div><div class="me-year-totals"><div><small>سرمایهٔ مبنا</small><b><bdi>${num(s.initial_balance)} USDT</bdi></b></div><span>←</span><div><small>پایان ۱۲ ماه</small><b>${s.year_complete?`<bdi>${num(s.year_end_equity)} USDT</bdi>`:'هنوز قابل محاسبه نیست'}</b></div><div class="${tone(s.year_return_percent)}">${s.year_complete?percent(s.year_return_percent):''}</div></div><svg class="me-year-chart" viewBox="0 0 750 210" dir="ltr" role="img" aria-label="مسیر نرمال‌شدهٔ سرمایه؛ فقط ماه‌های تکمیل‌شده رسم شده‌اند"><g class="me-grid">${guides}</g><line x1="56" x2="710" y1="${y(s.initial_balance)}" y2="${y(s.initial_balance)}" class="me-zero"/><path d="${path}" class="me-equity-path"/>${values.map((v,i)=>`<circle cx="${x(i)}" cy="${y(v)}" r="3" class="me-equity-dot"/>`).join('')}${Array.from({length:13},(_,i)=>`<text x="${x(i)}" y="197" text-anchor="middle" class="me-axis">${num(i)}</text>`).join('')}</svg><p class="me-note">این مسیر، ترکیب محاسباتیِ بازده حساب‌های ماهانهٔ مستقل است؛ معاملات باز بین ماه‌ها منتقل نشده‌اند. افت سرمایهٔ حساب پیوسته یا پیش‌بینی ۱۲ ماه آینده محسوب نمی‌شود. ماه‌های ناموجود رسم نمی‌شوند.</p></section>`;
  }
  function selectionDetails(fold) {
    const s = fold.selection_evidence;
    if (!s) return '';
    if (s.status === 'budget_too_small') return `<p class="me-note">بودجه برای مقایسهٔ دو فینالیست در همهٔ ماه‌های گذشته کافی نبود. انتخاب از جست‌وجوی Smart انجام شد.${numeric(s.score) ? ` امتیاز پایداری جست‌وجو ${num(s.score)} از ۱۰۰.` : ''}</p>`;
    const decision = s.status === 'frozen_base_fallback' ? 'شواهد کافی برای جایگزینی مبنا پیدا نشد. مبنای چرخه انتخاب شد.' : 'انتخاب با امتیاز بازآزمایی ماهانه';
    const withoutBest = numeric(s.return_without_best_month_percent) ? ` · بازده بدون بهترین ماه ${percent(s.return_without_best_month_percent)}` : '';
    return `<p class="me-note">${decision} · امتیاز ${num(s.score)} از ۱۰۰ · ${num(s.positive_months)} ماه مثبت از ${num(s.calendar_months)} · میانگین ماه‌های ضعیف ${percent(s.weak_months_mean_percent)} · بازده ترکیبی ${percent(s.total_profit_percent)}${withoutBest}</p><p class="me-note">${num(s.search_tests)} اجرای جست‌وجو + ${num(s.replay_tests)} اجرای بازآزمایی روی ماه‌های گذشته</p>`;
  }
  function body(data, selected, follow) {
    const f=data.folds[selected], s=data.summary, latest=lastObserved(data), r=f.result || {};
    const known=['completed','no_candidate'].includes(f.status);
    const value=known?r.total_profit_percent:null;
    const metric=(title,value,kind='')=>`<div class="me-metric"><small>${title}</small><strong class="${kind}">${value}</strong></div>`;
    return `<section class="me-dashboard" aria-label="عملکرد ماه بعد">${data.protocol.demo?'<p class="me-demo">پیش‌نمایش رابط با داده‌های ساختگی · نتیجهٔ معاملاتی واقعی نیست</p>':''}<div class="me-heading"><div><span class="me-eyebrow">MONTH BY MONTH</span><h2>عملکرد ماه بعد</h2><p>هر انتخاب با گذشته؛ هر ماه یک ارزیابی ثبت‌شده.</p></div><span class="me-tag">${escape((data.protocol.algorithm||'').toUpperCase())} · ${num(s.completed_months)} / ${num(s.planned_months)} ماه</span></div><div class="me-safety"><span>✓</span><p><b>نتیجهٔ ارزیابی وارد انتخاب نمی‌شود.</b> کندل‌های گذشته فقط طبق برنامهٔ ثابت وارد دور بعد می‌شوند؛ هر دور از ورودی و بودجهٔ ثابت شروع می‌شود.</p></div><div class="me-metrics">${metric('ماه‌های مثبت',`${num(s.positive_months)} مثبت · ${num(s.loss_months)} منفی`)}${metric('میانهٔ بازده ماه ارزیابی',percent(s.median_month_return),tone(s.median_month_return))}${metric('بدترین ماه ارزیابی',percent(s.worst_month_return),tone(s.worst_month_return))}${metric('بیشترین افت در یک ماه',numeric(s.worst_month_drawdown)?num(s.worst_month_drawdown)+'٪':'—')}</div><section class="me-overview"><div class="me-section-title"><h3>سابقهٔ ماه‌های ارزیابی</h3><small>برای دیدن هر دور، ماه را انتخاب کنید.</small></div>${monthlyBars(data,selected)}</section><section class="me-selected"><div class="me-selector"><button type="button" data-step="-1" ${selected===0?'disabled':''}>ماه قبل</button><div><small>دور ${num(f.fold)} از ${num(data.folds.length)}</small><h3>${escape(monthName(f.month))}</h3><span class="me-tag ${known?tone(value):''}">${selected===latest?'آخرین ماه ارزیابی‌شده · ':''}${escape(labels[f.status]||f.status)}</span></div><button type="button" data-step="1" ${selected===data.folds.length-1?'disabled':''}>ماه بعد</button></div><div class="me-follow"><button type="button" data-follow="true" aria-pressed="${follow}">${follow?'● دنبال‌کردن آخرین وضعیت':'رفتن به آخرین وضعیت'}</button><span>با ورق‌زدن، فقط نمای گزارش عوض می‌شود؛ تست دوباره اجرا نمی‌شود.</span></div>${timeline(data,f)}<div class="me-selected-result"><div><small>نتیجهٔ ${escape(monthName(f.month))}</small><strong class="${tone(value)}">${percent(value)}</strong></div><div><small>افت همین ماه</small><b>${known&&numeric(r.maximum_drawdown)?num(Math.abs(r.maximum_drawdown))+'٪':'—'}</b></div><div><small>معاملات بسته</small><b>${known?num(r.closed_trades):'—'}</b></div><div><small>پارامتر پیش از ارزیابی</small><b>${f.sealed_at?'ثابت و ثبت شد':f.status==='no_candidate'?'نامزدی انتخاب نشد':'هنوز انتخاب نشده'}</b></div></div>${f.error?`<p class="me-error">${escape(f.error)}</p>`:''}<details class="me-details"><summary>جزئیات انتخاب این ماه</summary>${selectionDetails(f)}<div class="me-selection-comparison"><span>بازده دورهٔ جست‌وجو <b>${percent(f.training_result?.total_profit_percent)}</b></span><span>بازده اعتبارسنجی <b>${percent(f.validation_result?.total_profit_percent)}</b></span></div><p class="me-note">این دو دوره برای انتخاب استفاده شده‌اند؛ شاهد مستقل عملکرد آینده نیستند.</p>${f.params_sha256?`<p class="me-note">شناسهٔ پارامتر: <code>${escape(f.params_sha256.slice(0,16))}</code></p>`:''}</details></section>${yearPath(data)}<details class="me-details"><summary>جدول همهٔ ماه‌ها و مرز دوره‌ها</summary><div class="me-table-scroll"><table><thead><tr><th>ماه ارزیابی</th><th>جست‌وجو</th><th>اعتبارسنجی</th><th>بازده ماه بعد</th><th>افت ماه</th><th>معاملات</th><th>وضعیت</th></tr></thead><tbody>${data.folds.map((row,index)=>{const result=['completed','no_candidate'].includes(row.status)?row.result:{};return `<tr class="${index===selected?'selected':''}"><th><button type="button" data-month-index="${index}">${escape(monthName(row.month))}</button></th><td>${escape(windowLabel(row.train))}</td><td>${escape(windowLabel(row.validation))}</td><td class="${tone(result?.total_profit_percent)}">${percent(result?.total_profit_percent)}</td><td>${numeric(result?.maximum_drawdown)?num(Math.abs(result.maximum_drawdown))+'٪':'—'}</td><td>${num(result?.closed_trades)}</td><td>${escape(labels[row.status]||row.status)}</td></tr>`;}).join('')}</tbody></table></div></details><p class="me-note">${s.cash_months?`${num(s.cash_months)} ماه بدون نامزد، با بازده صفر و بدون معامله ثبت شده است. `:''}تغییر برنامه پس از دیدن نتایج، یک مطالعهٔ جدید محسوب می‌شود. ${data.protocol.historical_base_warning?'پارامتر مبنا از تنظیمات سفارشی یا مطالعهٔ قبلی آمده است؛ استقلال تاریخیِ آن تأیید نشده.':''}</p>${data.error?`<p class="me-error">اجرا نیازمند بررسی است: ${escape(data.error)}</p>`:''}</section>`;
  }
  function mount(host,data) {
    if(!host || !data?.folds?.length) return;
    const key=data.protocol.sha256 || data.protocol.evaluation_start;
    if(host._monthlyKey!==key) {host._monthlyKey=key;host._monthlyFollow=true;host._monthlySelected=null;}
    host._monthlyData=data;
    const draw=()=>{
      const latest=lastObserved(host._monthlyData), current=host._monthlyData.current_fold;
      const currentIndex=Number.isInteger(current)?Math.max(0,current-1):Math.max(0,latest);
      const selected=host._monthlyFollow?currentIndex:Math.min(host._monthlySelected??0,host._monthlyData.folds.length-1);
      const scroll=host.querySelector('.me-timeline-scroll')?.scrollLeft;
      const barsScroll=host.querySelector('.me-bars')?.scrollLeft;
      const previousSelected=host._monthlyRenderedIndex;
      host.innerHTML=body(host._monthlyData,selected,host._monthlyFollow);
      if(host._monthlyData.protocol.legacy_single_month)host.insertAdjacentHTML('afterbegin','<p class="me-demo">بازنمایش گزارش آرشیوی: این اجرا یک دورهٔ جست‌وجوی ۱۸ماهه و یک ماه نهایی داشت؛ اعتبارسنجی جداگانه یا اجرای ۱۲ماهه انجام نشده است.</p>');
      if(scroll!=null)host.querySelector('.me-timeline-scroll').scrollLeft=scroll;
      const bars=host.querySelector('.me-bars'), activeBar=bars.querySelector('.selected');
      if(previousSelected===selected&&barsScroll!=null)bars.scrollLeft=barsScroll;
      else if(activeBar)bars.scrollLeft=activeBar.getBoundingClientRect().left-bars.getBoundingClientRect().left+bars.scrollLeft-(bars.clientWidth-activeBar.clientWidth)/2;
      host._monthlyRenderedIndex=selected;
      host.onclick=event=>{
        const button=event.target.closest('button'); if(!button||button.disabled)return;
        if(button.hasAttribute('data-month-index')){host._monthlySelected=Number(button.dataset.monthIndex);host._monthlyFollow=false;}
        else if(button.hasAttribute('data-step')){host._monthlySelected=Math.max(0,Math.min(host._monthlyData.folds.length-1,selected+Number(button.dataset.step)));host._monthlyFollow=false;}
        else if(button.hasAttribute('data-follow'))host._monthlyFollow=true;
        else return;
        const opened=[...host.querySelectorAll('details')].map(n=>n.open);
        draw();host.querySelectorAll('details').forEach((n,i)=>n.open=opened[i]);
      };
    };
    if(host._monthlySignature===JSON.stringify(data))return;
    const opened=[...host.querySelectorAll('details')].map(n=>n.open);
    host._monthlySignature=JSON.stringify(data);draw();
    host.querySelectorAll('details').forEach((n,i)=>n.open=opened[i]);
  }
  const exported={mount,monthName,windowLabel,body};
  if(typeof module!=='undefined'&&module.exports)module.exports=exported;
  root.MonthlyEvaluation=exported;
})(typeof globalThis!=='undefined'?globalThis:this);
