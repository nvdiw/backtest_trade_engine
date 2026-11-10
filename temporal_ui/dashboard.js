(async function () {
  'use strict';
  const researchAPI=globalThis.TemporalResearch||(typeof require==='function'?require('./research.js'):null);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  const labelHTML = value => escape(value).replace(/\d{2}:\d{2}–\d{2}:\d{2}/g, text => '<bdi dir="ltr">'+text+'</bdi>');
  const format = (value, digits = 2) => value === 'inf' ? '∞' : finite(value) ? value.toLocaleString('en-US', {maximumFractionDigits: digits, minimumFractionDigits: digits}) : '—';
  const valueOf = (row, metric, basis = 'entry', side = 'all', journal = true) => {
    const trade = row.trades?.[basis]?.[side] || {};
    if(typeof metric==='string'&&metric.startsWith('trade:'))return journal?trade[metric.slice(6)]??null:null;
    if (['profit', 'trades', 'win_rate_pct'].includes(metric)) return journal ? trade[metric === 'profit' ? 'net_profit' : metric] ?? null : null;
    return row.market?.[metric] ?? null;
  };
  function filteredRows(rows, options) {
    let result = rows.filter(row => (!options.sufficient || row.market.sufficient) &&
      (!options.minimumTrades || valueOf(row,'trades',options.basis,options.side,options.journal) >= options.minimumTrades) &&
      row.label.toLowerCase().includes((options.search || '').trim().toLowerCase()));
    if (options.metric !== 'calendar') result = result.map((row, index) => ({row, index})).sort((a,b) => {
      const x = valueOf(a.row, options.metric, options.basis, options.side, options.journal);
      const y = valueOf(b.row, options.metric, options.basis, options.side, options.journal);
      const sx=x==='inf'?Infinity:x,sy=y==='inf'?Infinity:y;
      const nx=typeof sx==='number'&&!Number.isNaN(sx),ny=typeof sy==='number'&&!Number.isNaN(sy);
      return nx&&ny ? (options.ascending?sx-sy:sy-sx)||a.index-b.index : nx ? -1 : ny ? 1 : a.index-b.index;
    }).map(value => value.row);
    return result;
  }
  function csvCell(value) {
    let text = String(value ?? '');
    if (typeof value === 'string' && /^[=+@-]/.test(text)) text = "'" + text;
    return /[",\r\n]/.test(text) ? '"'+text.replace(/"/g,'""')+'"' : text;
  }
  function rowsCSV(rows, basis, side, journal = true, fields = ['label','candles','days','months','mean_range_pct','sharp_rate_pct','relative_sharp_rate_pct','profit','trades','win_rate_pct']) {
    return '\ufeff' + fields.join(',')+'\r\n'+rows.map(row => fields.map(key => csvCell(key === 'label' ? row.label : valueOf(row,key,basis,side,journal))).join(',')).join('\r\n');
  }
  const api = {escape, finite, format, valueOf, filteredRows, rowsCSV};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document === 'undefined') return;
  const $ = id => document.getElementById(id);
  const encoded = $('temporal-data');
  let raw = encoded.textContent;
  if(encoded.dataset.encoding==='gzip-base64'){
    if(typeof DecompressionStream==='undefined')throw new Error('برای بازکردن این گزارش از نسخهٔ جدید Chrome، Edge یا Firefox استفاده کنید؛ CSV و JSON نیز کنار گزارش موجودند.');
    const bytes=Uint8Array.from(atob(raw), c=>c.charCodeAt(0));
    raw=await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
  }
  const data = JSON.parse(raw);
  globalThis.temporalAtlasData=data;
  const meta = data.market_metadata, config = data.config, overall = data.overall.market;
  const journal = data.journal.status !== 'unavailable';
  const state = {dimension:'half', metric:'calendar', basis:'entry', side:'all', page:0, search:'', sufficient:false,ascending:false};
  let researchView=null;
  const pageSize = 60;
  const weekdays = ['شنبه','یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنجشنبه','جمعه'];
  const metricLabels = Object.fromEntries(Object.entries(researchAPI.FIELDS).map(([key,value])=>[key,value[0]]));
  const profitClass = n => !finite(n) ? '' : n > 0 ? 'positive' : n < 0 ? 'negative' : '';
  const signedColumns=new Set(['profit','trade:mean_profit','trade:median_profit','trade:best_trade','trade:worst_trade','trade:profit_before_recorded_fees','trade:cohort_drawdown_cash','trade:mean_margin_return_pct','trade:median_margin_return_pct']);
  const columnColor=(key,value)=>signedColumns.has(key)?profitClass(value):['trade:total_fees','trade:mean_loss','trade:gross_losing_loss'].includes(key)&&finite(value)&&value>0?'negative':'';
  const trade = row => journal ? row.trades[state.basis][state.side] : {};
  const num = (n,d=2) => '<span dir="ltr">'+format(n,d)+'</span>';
  const empty = text => '<div class="empty-state">'+escape(text)+'</div>';
  function download(name, contents, type) {
    const url = URL.createObjectURL(new Blob([contents], {type}));
    const link = document.createElement('a'); link.href=url; link.download=name; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function renderOverview() {
    const context = [data.context.symbol || 'Market', data.context.strategy_name || 'تحلیل مستقل بازار',
      meta.start_local.slice(0,16)+' → '+meta.end_exclusive_local.slice(0,16),
      config.timezone+' · Gregorian', meta.analysis_interval_minutes+' min'];
    context.push(overall.months+' ماه · '+overall.days+' روز');
    if(data.evidence?.backtest_source)context.push('دفتر معاملات ذخیره‌شده');
    $('context').innerHTML=context.map(s=>'<span><bdi dir="auto">'+escape(s)+'</bdi></span>').join('');
    const cards = [
      ['کندل کامل تحلیل',meta.analysis_candles,0,format(meta.native_candles,0)+' کندل ورودی'],
      ['میانگین دامنه',overall.mean_range_pct,3,'درصد قیمت ابتدای کندل'],
      ['صدک ۹۰ دامنه',overall.p90_range_pct,3,'درصد؛ اندازهٔ حرکت‌های بزرگ'],
      ['سهم بدنه از دامنه',overall.mean_efficiency_pct,2,'درصد؛ شکل حرکت داخل کندل'],
      ['نرخ کندل شارپ',overall.sharp_rate_pct,2,'آستانهٔ ثابت: '+format(meta.sharp_threshold_pct,3)+'%'],
      ['شارپ نسبت به ATR',overall.relative_sharp_rate_pct,2,'درصد نمونه‌های دارای مرجع قبلی'],
      ['معاملهٔ بسته',journal?data.journal.valid:null,0,journal?'دفتر معاملات: '+(data.journal.status==='complete'?'تطبیق کامل':'پوشش ناقص'):'دفتر معاملات موجود نیست'],
      ['سود خالص معاملات بسته',journal?data.journal.net_profit:null,2,'واحد پول حساب؛ جدا از سود پوزیشن باز']];
    $('kpis').innerHTML=cards.map(([label,value,digits,note])=>'<div class="kpi"><label>'+label+'</label><strong>'+format(value,digits)+'</strong><small>'+escape(note)+'</small></div>').join('');
    const notices=[];
    if(meta.missing_native_candles) notices.push(format(meta.missing_native_candles,0)+' کندل ورودی در فاصله‌های داده موجود نیست؛ هیچ مقدار گمشده‌ای با قیمت فرضی پر نشده است.');
    if(meta.incomplete_analysis_windows) notices.push(format(meta.incomplete_analysis_windows,0)+' بازهٔ تجمیعی ناقص از تحلیل بازار حذف شد.');
    if(!journal) notices.push('این گزارش فعلاً شدت حرکت بازار را نشان می‌دهد؛ دفتر معاملات برای مقایسهٔ سود استراتژی موجود نیست.');
    if(data.journal.status==='partial') notices.push('دفتر معاملات با تعداد یا سود نتیجه تطبیق کامل ندارد؛ آمار استراتژی فقط از ردیف‌های معتبرِ موجود محاسبه شده است.');
    if(data.journal.entry_outside_market_windows||data.journal.exit_outside_market_windows) notices.push('بعضی زمان‌های ورود یا خروج بیرون از پنجره‌های کامل بازار هستند؛ سود آن‌ها حفظ شده، اما برای آن زمان‌ها آمار بازار استنباط نمی‌شود.');
    if(data.journal.open_positions) notices.push(format(data.journal.open_positions,0)+' معامله هنوز باز است؛ سود تحقق‌نیافته در گروه‌بندی معاملات بسته منظور نمی‌شود.');
    if(!overall.sufficient) notices.push('پوشش کل داده از حداقل نمونهٔ انتخاب‌شده کمتر است؛ رتبه‌ها را با احتیاط تفسیر کنید.');
    $('notices').innerHTML=notices.map(n=>'<p class="notice">'+escape(n)+'</p>').join('');
    const top = key => [...data.dimensions[key].rows].filter(r=>r.market.sufficient).sort((a,b)=>b.market.mean_range_pct-a.market.mean_range_pct)[0];
    const week=top('weekday'),slot=top('slot'),pair=data.paired_halves;
    const findings=[
      [pair.complete_pairs?'مقایسهٔ ماه‌های کامل':'هنوز ماه کاملِ قابل‌مقایسه نداریم',pair.complete_pairs?
        'نیمهٔ اول در '+format(pair.first_sharper_months,0)+' ماه و نیمهٔ دوم در '+format(pair.second_sharper_months,0)+' ماه دامنهٔ متوسط بیشتری داشته؛ از '+format(pair.complete_pairs,0)+' جفت ماه کامل.':'هر دو نیمه باید کامل باشند تا یک ماه در شمارش پایداری وارد شود.'],
      [week?'بیشترین دامنه در '+week.label:'روز هفته: نمونهٔ کافی نیست',week?'میانگین '+format(week.market.mean_range_pct,3)+'%؛ '+format(week.market.days,0)+' روز مشاهده. این رتبه‌بندی تاریخی است.':'حداقل نمونه در بخش روش محاسبه نوشته شده است.'],
      [slot?'بازهٔ برجسته: '+slot.label:'بازهٔ زمانی: نمونهٔ کافی نیست',slot?'میانگین '+format(slot.market.mean_range_pct,3)+'%؛ '+format(slot.market.candles,0)+' پنجرهٔ کامل. تمام بازه‌ها در کاوش قابل‌مقایسه‌اند.':'پس از پوشش روزها و ماه‌های بیشتر، مقایسهٔ بازه‌ها معنادارتر می‌شود.']];
    $('findings').innerHTML=findings.map(([a,b])=>'<div class="finding"><strong>'+labelHTML(a)+'</strong><p>'+escape(b)+'</p></div>').join('');
  }
  function renderHalves() {
    $('half-cards').innerHTML=data.dimensions.half.rows.map(row=>{
      const t=trade(row),m=row.market;
      return '<article class="panel half"><h3>'+escape(row.label)+'</h3><div class="big">'+format(m.mean_range_pct,3)+'<small>%</small></div><div class="sub">میانگین دامنهٔ کندل · '+format(m.candles,0)+' نمونه در '+format(m.days,0)+' روز</div><div class="stat-grid"><div><label>نرخ شارپ</label><strong><bdi dir="ltr">'+format(m.sharp_rate_pct)+'%</bdi></strong></div><div><label>سود خالص '+(state.basis==='entry'?'بر مبنای ورود':'بر مبنای خروج')+'</label><strong class="'+profitClass(t.net_profit)+'">'+num(t.net_profit)+'</strong></div><div><label>درصد برد / تعداد معامله</label><strong><bdi dir="ltr">'+format(t.win_rate_pct)+'% / '+format(t.trades,0)+'</bdi></strong></div></div></article>';
    }).join('');
    const p=data.paired_halves;
    $('paired-summary').textContent=p.complete_pairs+' ماه کامل · اول: '+p.first_sharper_months+' / دوم: '+p.second_sharper_months+' / برابر: '+p.tied_months;
    const rows=data.dimensions.month_half.rows, months=[...new Set(rows.map(r=>r.values.month))];
    const w=1100,h=235,left=48,bottom=190,top=15,max=Math.max(...rows.map(r=>r.market.mean_range_pct||0),.001)*1.12;
    const step=(w-left-15)/Math.max(months.length,1),bw=Math.min(13,step*.34),stride=Math.ceil(months.length/10);
    let svg='<svg viewBox="0 0 '+w+' '+h+'" role="img" aria-label="دامنهٔ متوسط در نیمه‌های ماه"><line class="axis" x1="'+left+'" y1="'+bottom+'" x2="'+w+'" y2="'+bottom+'"/>';
    for(let j=0;j<4;j++){const y=bottom-(bottom-top)*j/3;svg+='<line class="axis" x1="'+left+'" x2="'+w+'" y1="'+y+'" y2="'+y+'"/><text x="'+(left-5)+'" y="'+(y+4)+'" text-anchor="end">'+format(max*j/3,2)+'</text>';}
    rows.forEach(row=>{const i=months.indexOf(row.values.month),x=left+i*step+step*.18+(row.values.half-1)*(bw+1),height=(row.market.mean_range_pct||0)/max*(bottom-top);svg+='<rect x="'+x+'" y="'+(bottom-height)+'" width="'+bw+'" height="'+height+'" fill="'+(row.values.half===1?'#229e99':'#91b1c6')+'" opacity="'+(row.complete?1:.45)+'"><title>'+escape(row.label)+' | '+format(row.market.mean_range_pct,3)+'% | '+(row.complete?'کامل':'ناقص')+'</title></rect>';});
    months.forEach((month,i)=>{if(i%stride===0)svg+='<text x="'+(left+i*step+step/2)+'" y="214" text-anchor="middle">'+escape(month)+'</text>';});
    $('monthly-chart').innerHTML=svg+'</svg><p class="caption">فیروزه‌ای: نیمهٔ اول · آبی: نیمهٔ دوم · کم‌رنگ: پوشش ناقص</p>';
    $('monthly-table').innerHTML='<thead><tr><th>ماه / نیمه</th><th>پوشش</th><th>کندل</th><th>دامنه %</th><th>شارپ %</th><th>معامله</th><th>سود خالص</th><th>درصد برد</th></tr></thead><tbody>'+rows.map((r,i)=>{const t=trade(r);return '<tr><td><button data-month="'+i+'">'+escape(r.label)+'</button></td><td>'+num(r.coverage_pct,1)+'% <span class="badge">'+(r.complete?'کامل':'ناقص')+'</span></td><td>'+num(r.market.candles,0)+'</td><td>'+num(r.market.mean_range_pct,3)+'</td><td>'+num(r.market.sharp_rate_pct)+'</td><td>'+num(t.trades,0)+'</td><td class="'+profitClass(t.net_profit)+'">'+num(t.net_profit)+'</td><td>'+num(t.win_rate_pct)+'</td></tr>';}).join('')+'</tbody>';
    $('monthly-table').querySelectorAll('[data-month]').forEach(el=>el.onclick=()=>showDetail(rows[Number(el.dataset.month)]));
  }
  function renderWeekdays() {
    const rows=data.dimensions.weekday.rows,max=Math.max(...rows.map(r=>r.market.mean_range_pct||0),.001);
    $('weekday-bars').innerHTML=rows.map((r,i)=>'<button class="weekday" data-weekday="'+i+'"><strong>'+format(r.market.mean_range_pct,3)+'%</strong><div class="bar-zone"><div class="bar" style="height:'+Math.max(1,(r.market.mean_range_pct||0)/max*100)+'%"></div></div><span>'+escape(r.label)+'</span><small>'+format(r.market.candles,0)+' کندل · شارپ '+format(r.market.sharp_rate_pct,1)+'%</small></button>').join('');
    $('weekday-bars').querySelectorAll('[data-weekday]').forEach(el=>el.onclick=()=>showDetail(rows[Number(el.dataset.weekday)]));
  }
  function renderHeatmap() {
    const metric=$('heat-metric').value,rows=data.dimensions.weekday_slot.rows;
    const values=rows.map(r=>valueOf(r,metric,state.basis,state.side,journal)).filter(finite);
    const lo=Math.min(0,...values),hi=Math.max(...values,0.00001),signed=lo<0;
    const minutes=meta.analysis_interval_minutes,count=1440/minutes;
    const byKey=new Map(rows.map(r=>[r.values.weekday+'|'+r.values.slot,r]));
    $('heat-grid').style.gridTemplateColumns='80px repeat('+count+',minmax(8px,1fr))';
    let html='<div></div>';
    for(let slot=0;slot<1440;slot+=minutes)html+='<div class="heat-hour">'+(slot%60===0?String(slot/60).padStart(2,'0'):'')+'</div>';
    for(let day=0;day<7;day++){
      html+='<div class="heat-day">'+weekdays[day]+'</div>';
      for(let slot=0;slot<1440;slot+=minutes){
        const row=byKey.get(day+'|'+slot),value=row?valueOf(row,metric,state.basis,state.side,journal):null;
        const ratio=finite(value)?Math.min(1,Math.abs(value)/(value<0?Math.abs(lo):hi)):0;
        const color=!finite(value)?'var(--bg)':value<0?'hsl(354 48% '+(94-ratio*49)+'%)':'hsl(174 48% '+(95-ratio*65)+'%)';
        const financial=['profit','trades','win_rate_pct'].includes(metric);
        const limited=row&&(!row.market.sufficient||(financial&&valueOf(row,'trades',state.basis,state.side,journal)<config.minimum_trades));
        const cls='heat-cell'+(!finite(value)?' empty':'')+(limited?' limited':'');
        const title=row?row.label+' | '+(metricLabels[metric]||metric)+': '+format(value,3)+' | '+format(row.market.candles,0)+' کندل، '+format(row.market.days,0)+' روز، '+format(valueOf(row,'trades',state.basis,state.side,journal),0)+' معامله':'داده موجود نیست';
        html+='<button class="'+cls+'" data-cell="'+day+'|'+slot+'" style="background-color:'+color+'" title="'+escape(title)+'" aria-label="'+escape(title)+'"'+(!row?' disabled':'')+'></button>';
      }
    }
    $('heat-grid').innerHTML=html;
    $('heat-grid').querySelectorAll('[data-cell]').forEach(el=>el.onclick=()=>showDetail(byKey.get(el.dataset.cell)));
    $('heat-status').textContent=metricLabels[metric]+' · '+config.timezone+' · پنجرهٔ '+minutes+' دقیقه'+(signed?' · قرمز: سود منفی':'');
  }
  let currentRows=[];
  function renderExplorer() {
    const dimension=data.dimensions[state.dimension];
    currentRows=filteredRows(dimension.rows,{...state,journal});
    const pages=Math.max(1,Math.ceil(currentRows.length/pageSize));state.page=Math.min(state.page,pages-1);
    const rows=currentRows.slice(state.page*pageSize,(state.page+1)*pageSize);
    const fields=researchAPI.PROFILES[$('column-profile').value];
    $('explorer-table').innerHTML='<thead><tr><th>گروه زمانی / نمونه</th>'+fields.map(key=>'<th><button data-sort="'+key+'">'+escape(researchAPI.FIELDS[key][0])+(state.metric===key?(state.ascending?' ↑':' ↓'):'')+'</button></th>').join('')+'</tr></thead><tbody>'+rows.map((r,i)=>'<tr><td><button data-detail="'+i+'">'+labelHTML(r.label)+'</button><small class="'+(!r.market.sufficient?'limited':'')+'">'+(r.market.sufficient?'پوشش بازار':'بازار محدود')+'</small></td>'+fields.map(key=>{const v=valueOf(r,key,state.basis,state.side,journal);return '<td class="number '+columnColor(key,v)+'">'+num(v,researchAPI.FIELDS[key][1])+'</td>';}).join('')+'</tr>').join('')+'</tbody>';
    if(!rows.length)$('explorer-table').innerHTML='<tbody><tr><td>'+empty('هیچ گروهی با این فیلتر پیدا نشد.')+'</td></tr></tbody>';
    $('explorer-table').querySelectorAll('[data-detail]').forEach(el=>el.onclick=()=>showDetail(rows[Number(el.dataset.detail)]));
    $('explorer-table').querySelectorAll('[data-sort]').forEach(el=>el.onclick=()=>{const key=el.dataset.sort;state.ascending=state.metric===key?!state.ascending:false;state.metric=key;$('sort-metric').value=key;state.page=0;renderExplorer();});
    $('row-count').textContent=format(currentRows.length,0)+' گروه · '+dimension.title;
    $('page-label').textContent=(state.page+1)+' / '+pages;
    $('previous').disabled=state.page===0;$('next').disabled=state.page>=pages-1;
    $('table-description').textContent='سود و برد: '+(state.basis==='entry'?'گروه زمان ورود':'گروه زمان خروج')+' · '+(state.side==='all'?'هر دو جهت':state.side.toUpperCase())+' | حداقل معامله: '+config.minimum_trades+'. نوع اطلاعات را تغییر بدهید؛ هر ستون با کلیک مرتب می‌شود. «افت سود گروه» از تجمع معاملات همین گروه محاسبه شده و افت حساب یا نتیجهٔ بازپخش فیلتر نیست.';
    researchView?.setOptions(currentRows,state.dimension);
  }
  function renderRelationship() {
    const rows=journal?data.daily.filter(r=>r.complete&&r.market.candles&&trade(r).trades>0):[];
    const association=data.associations[state.basis][state.side];
    const width=600,height=270,left=58,right=20,top=20,bottom=218;
    if(!rows.length)$('scatter').innerHTML=empty('روز کاملِ دارای معامله برای این انتخاب موجود نیست.');
    else {
      const xmax=Math.max(...rows.map(r=>r.market.mean_range_pct),.001)*1.05;
      const ymin=Math.min(...rows.map(r=>trade(r).net_profit),0),ymax=Math.max(...rows.map(r=>trade(r).net_profit),0);
      const span=ymax-ymin||1,x=v=>left+v/xmax*(width-left-right),y=v=>bottom-(v-ymin)/span*(bottom-top);
      let svg='<svg viewBox="0 0 '+width+' '+height+'" role="img" aria-label="رابطهٔ دامنهٔ روزانه و سود معاملات">';
      for(let i=0;i<4;i++){const value=ymin+span*i/3,yy=y(value);svg+='<line class="axis" x1="'+left+'" x2="'+(width-right)+'" y1="'+yy+'" y2="'+yy+'"/><text x="'+(left-6)+'" y="'+(yy+4)+'" text-anchor="end">'+format(value,0)+'</text>';}
      svg+='<line class="axis" x1="'+left+'" x2="'+(width-right)+'" y1="'+y(0)+'" y2="'+y(0)+'"/>';
      rows.forEach(r=>{const t=trade(r);svg+='<circle cx="'+x(r.market.mean_range_pct)+'" cy="'+y(t.net_profit)+'" r="3.5" fill="'+(t.net_profit<0?'#c44e5b':'#159b8d')+'" opacity=".65"><title>'+escape(r.label)+' | دامنه '+format(r.market.mean_range_pct,3)+'% | سود '+format(t.net_profit)+' | '+t.trades+' معامله</title></circle>';});
      for(let i=0;i<4;i++)svg+='<text x="'+x(xmax*i/3)+'" y="240" text-anchor="middle">'+format(xmax*i/3,2)+'%</text>';
      $('scatter').innerHTML=svg+'<text x="330" y="263" text-anchor="middle">میانگین دامنهٔ کندل در روز (%)</text></svg>';
    }
    $('correlation').textContent='روزهای کاملِ فعال: '+rows.length+' · همبستگی خطی: '+format(association.pearson,3)+' · رتبه‌ای: '+format(association.rank_correlation,3)+'. این رابطه توصیفی است؛ اندازهٔ سرمایه، تعداد و جهت معاملات اثر دارند و رابطهٔ علّی یا سود فیلتر زمانی را ثابت نمی‌کند.';
    const daily=data.daily.filter(r=>r.market.candles),max=Math.max(...daily.map(r=>r.market.mean_range_pct),.001)*1.08;
    if(!daily.length){$('daily-chart').innerHTML=empty('دادهٔ روزانه موجود نیست.');return;}
    const times=daily.map(r=>Date.parse(r.key+'T00:00:00Z')),first=times[0],span=times[times.length-1]-first||1;
    let path='';daily.forEach((r,i)=>{const xx=left+(times[i]-first)/span*(width-left-right),yy=bottom-r.market.mean_range_pct/max*(bottom-top);path+=(i===0||times[i]-times[i-1]>86400000?'M':'L')+xx.toFixed(2)+','+yy.toFixed(2);});
    let svg='<svg viewBox="0 0 '+width+' '+height+'" role="img" aria-label="میانگین دامنهٔ بازار در روزها">';
    for(let i=0;i<4;i++){const yy=bottom-(bottom-top)*i/3;svg+='<line class="axis" x1="'+left+'" x2="'+(width-right)+'" y1="'+yy+'" y2="'+yy+'"/><text x="'+(left-5)+'" y="'+(yy+4)+'" text-anchor="end">'+format(max*i/3,2)+'</text>';}
    svg+='<path class="series" d="'+path+'"/>';
    for(let i=0;i<5;i++){const index=Math.round((daily.length-1)*i/4),xx=left+(times[index]-first)/span*(width-left-right);svg+='<text x="'+xx+'" y="242" text-anchor="middle">'+daily[index].key.slice(0,7)+'</text>';}
    $('daily-chart').innerHTML=svg+'</svg>';
  }
  const marketNames={candles:'تعداد کندل کامل',days:'روز مشاهده',months:'ماه مشاهده',mean_range_pct:'میانگین دامنه %',median_range_pct:'میانهٔ دامنه %',p90_range_pct:'صدک ۹۰ دامنه %',p95_range_pct:'صدک ۹۵ دامنه %',max_range_pct:'بیشترین دامنه %',mean_body_pct:'میانگین بدنه %',mean_true_range_pct:'میانگین True Range %',mean_return_pct:'میانگین حرکت جهت‌دار %',mean_efficiency_pct:'میانگین سهم بدنه از دامنه %',sharp_count:'تعداد کندل شارپ',sharp_rate_pct:'نرخ شارپ %',sharp_wilson_low_pct:'پایین بازهٔ Wilson %',sharp_wilson_high_pct:'بالای بازهٔ Wilson %',relative_samples:'نمونهٔ دارای ATR قبلی',mean_relative_range:'میانگین نسبت به ATR قبلی',relative_sharp_rate_pct:'نرخ شارپ نسبت به ATR %',up_rate_pct:'سهم کندل صعودی %',down_rate_pct:'سهم کندل نزولی %',mean_volume:'میانگین حجم',total_volume:'مجموع حجم',daily_balanced_range_pct:'دامنه با وزن برابر روزها %',months_above_baseline:'ماه بالاتر از مبنای همان ماه',months_compared:'ماه مقایسه‌شده',median_monthly_lift_pct:'میانهٔ برتری نسبی ماهانه %',range_lift_pct:'برتری نسبی به کل بازه %'};
  function showDetail(row) {
    if(!row)return;$('detail-title').innerHTML=labelHTML(row.label);
    const list=Object.entries(marketNames).filter(([key])=>key in row.market).map(([key,label])=>'<dt>'+label+'</dt><dd>'+format(row.market[key],['candles','days','months','sharp_count','relative_samples','months_above_baseline','months_compared'].includes(key)?0:3)+'</dd>').join('');
    let html='<p class="caption">'+(row.market.sufficient?'از حداقل نمونهٔ انتخاب‌شده عبور کرده است.':'نمونهٔ بازار محدود است.')+(row.complete!==undefined?' پوشش '+format(row.coverage_pct,1)+'%؛ '+(row.complete?'کامل.':'ناقص.'):'')+'</p><dl class="quality-list">'+list+'</dl>';
    for(const basis of ['entry','exit']){
      html+='<h3 style="margin-top:24px">معاملات بر مبنای '+(basis==='entry'?'ورود':'خروج')+'</h3>';
      if(!journal){html+=empty('دفتر معاملات موجود نیست.');continue;}
      html+='<div class="table-scroll"><table><thead><tr><th>جهت</th><th>معامله</th><th>برد / باخت / صفر</th><th>سود خالص</th><th>درصد برد</th><th>میانگین سود</th><th>عامل سود</th><th>هزینه</th><th>میانگین بازده مارجین %</th><th>ماه مثبت / فعال</th></tr></thead><tbody>';
      for(const side of ['all','long','short']){const t=row.trades[basis][side];html+='<tr><td>'+(side==='all'?'کل':side.toUpperCase())+'</td><td>'+num(t.trades,0)+'</td><td>'+num(t.wins,0)+' / '+num(t.losses,0)+' / '+num(t.breakeven,0)+'</td><td class="'+profitClass(t.net_profit)+'">'+num(t.net_profit)+'</td><td>'+num(t.win_rate_pct)+'</td><td>'+num(t.mean_profit)+'</td><td>'+num(t.profit_factor)+'</td><td>'+num(t.total_fees)+'</td><td>'+num(t.mean_margin_return_pct)+'</td><td>'+num(t.profitable_months,0)+' / '+num(t.active_months,0)+'</td></tr>';}
      html+='</tbody></table></div>';
    }
    $('detail-content').innerHTML=html;
    const dimension=Object.entries(data.dimensions).find(([,d])=>d.rows.includes(row))?.[0]||'date';
    researchView?.setGroup(row,dimension);
    $('detail').showModal();
  }
  function renderMethods() {
    const items=[
      ['دامنهٔ درصدی','(High − Low) / Open × 100','شدت نوسان داخل یک پنجره، مستقل از سطح اسمی قیمت.'],
      ['کندل شارپ','Range % ≥ P'+config.sharp_percentile,'آستانهٔ کل بازه: '+format(meta.sharp_threshold_pct,5)+'%. کندل کاملاً تخت شارپ نیست. تساوی در آستانه وارد شمارش می‌شود، بنابراین نرخ واقعی می‌تواند از '+(100-config.sharp_percentile)+'% بیشتر باشد.'],
      ['شارپ نسبت به شرایط قبلی','True Range / Previous ATR ≥ '+config.relative_multiple,'ATR وایلدر با دورهٔ '+config.atr_period+'، فقط از کندل‌های قبل. پس از گپ دوباره گرم می‌شود؛ نمونهٔ بدون مرجع از مخرج این نرخ حذف می‌شود.'],
      ['بدنه و کارایی','|Close − Open| / Open × 100','سهم بدنه از دامنه هم ثبت می‌شود؛ دامنهٔ زیاد با سایه‌های بلند الزاماً حرکت جهت‌دار نیست.'],
      ['حداقل نمونه',config.minimum_candles+' candles / '+config.minimum_days+' days / '+config.minimum_months+' months','عبور از هر سه حد فقط پوشش توصیفی را نشان می‌دهد، تضمین آماری یا پیش‌بینی نیست.'],
      ['نمونهٔ معاملات',config.minimum_trades+' trades','در نقشهٔ سود، گروه دارای کمتر از این تعداد معامله خط‌خورده است. تعداد کافیِ کندل بازار به معنی کافی‌بودن نمونهٔ معاملات نیست.'],
      ['مقایسهٔ منصفانه','Mean / Rate / Paired complete months','میانگین و نرخ به‌جای تعداد خام؛ مقایسهٔ دو نیمه فقط با ماه‌های دارای هر دو نیمهٔ کامل. روز ۳۱ جزو نیمهٔ دوم است.'],
      ['زمان و پنجره','Gregorian · '+config.timezone,'انتساب بازار به زمان شروع پنجره است؛ ساعت پایان انحصاری است. دادهٔ ریزتر به پنجرهٔ '+meta.analysis_interval_minutes+' دقیقه تجمیع و پنجرهٔ ناقص حذف می‌شود. ساعت تابستانی طبق منطقهٔ زمانی اعمال می‌شود.'],
      ['انتساب سود','Entry cohort / Exit realization cohort','سود خالص ثبت‌شدهٔ معامله، پس از هزینه‌ها. هزینه دوباره از سود کم نمی‌شود. بازده مارجین میانگینِ profit/amount است، نه بازده حساب.'],
      ['حدود برداشت','Descriptive / Exploratory','صدک کل بازه یک معیار پس‌نگر برای توصیف است و ورودی سیگنال نیست. بازهٔ Wilson تقریبی و در سطح کندل است؛ وابستگی زمانی را مدل نمی‌کند. آزمون معناداری یا تضمین تکرار الگو ارائه نمی‌شود.']];
    items.push(['ادامهٔ حرکت','Forward close-to-close / Direction aligned','بازده پس از پایان رویداد در چهار افق، تنها با فاصلهٔ زمانی پیوسته محاسبه می‌شود. ادامهٔ جهت یعنی بازده آینده هم‌علامت با بدنهٔ رویداد باشد؛ این دادهٔ پس‌نگر ورودی موتور نیست.'],
      ['شرایط ورود','Last completed analysis window','شرایط از پنجرهٔ کاملِ بلافاصله پیش از ورود خوانده می‌شود؛ پنجرهٔ در حال شکل‌گیری یا مرجع قدیمی‌تر از یک بازه استفاده نمی‌شود.'],
      ['افت و تمرکز سود گروه','Cohort P/L / No replay','افت، توالی برد/باخت و تمرکز سود از معاملات همان گروه به ترتیب خروج استخراج می‌شود؛ اندازهٔ پوزیشن و مسیر حساب در صورت فیلترکردن معاملات بازسازی نشده است.']);
    $('methods').innerHTML='<ul class="definitions">'+items.map(([a,b,c])=>'<li><b>'+escape(a)+'</b><br><code>'+escape(b)+'</code><br>'+escape(c)+'</li>').join('')+'</ul>';
    const q=[['تقویم و ساعت','Gregorian / '+config.timezone],['فاصلهٔ ورودی / تحلیل',meta.native_interval_minutes+' / '+meta.analysis_interval_minutes+' min'],['کندل ورودی / تحلیل',format(meta.native_candles,0)+' / '+format(meta.analysis_candles,0)],['کندل گمشده',format(meta.missing_native_candles,0)],['پنجرهٔ ناقصِ حذف‌شده',format(meta.incomplete_analysis_windows,0)],['روز کامل / روز دارای داده',data.daily.filter(r=>r.complete).length+' / '+overall.days],['وضعیت دفتر معاملات',data.journal.status],['ردیف معتبر / ردشده',data.journal.valid+' / '+data.journal.rejected],['تعداد مورد انتظار',format(data.journal.expected_closed_trades,0)],['سود دفتر / سود نتیجه',format(journal?data.journal.net_profit:null)+' / '+format(data.journal.expected_realized_profit)],['پوزیشن باز / سود تحقق‌نیافته',format(data.journal.open_positions,0)+' / '+format(data.journal.unrealized_profit)],['هش SHA-256 فایل ورودی',data.source?.sha256||'In-memory source']];
    if(data.evidence?.backtest_source)q.push(['مسیر گزارش مالی مبنا',data.evidence.backtest_source]);
    if(data.evidence?.journal_rows_sha256)q.push(['اثر انگشت ردیف‌های دفتر',data.evidence.journal_rows_sha256]);
    $('quality').innerHTML='<dl class="quality-list">'+q.map(([a,b])=>'<dt>'+escape(a)+'</dt><dd>'+escape(b)+'</dd>').join('')+'</dl><p class="caption">تمام ردیف‌های روزانه و نیمه‌های ناقص در خروجی حفظ می‌شوند. هیچ تنظیم معاملاتی، انتخاب پارامتر یا امتیاز بهینه‌ساز با این تحلیل تغییر نمی‌کند.</p>';
    $('footer-meta').textContent=(data.context.data_file||'In-memory window')+' | schema '+data.schema_version;
  }
  $('dimension').innerHTML=Object.entries(data.dimensions).map(([key,d])=>'<option value="'+escape(key)+'">'+escape(d.title)+'</option>').join('');
  $('sort-metric').innerHTML='<option value="calendar">ترتیب تقویمی</option>'+Object.entries(researchAPI.FIELDS).map(([key,value])=>'<option value="'+key+'">'+escape(value[0])+'</option>').join('');
  function refresh(){renderHalves();renderHeatmap();renderExplorer();renderRelationship();researchView?.render();}
  for(const [id,key] of [['dimension','dimension'],['sort-metric','metric'],['basis','basis'],['side','side']])$(id).addEventListener('change',()=>{state[key]=$(id).value;state.page=0;state.ascending=false;refresh();});
  $('column-profile').addEventListener('change',renderExplorer);
  $('sample').addEventListener('change',()=>{state.sufficient=$('sample').value==='sufficient';state.minimumTrades=$('sample').value==='trades'?config.minimum_trades:0;state.page=0;renderExplorer();});
  $('search').addEventListener('input',()=>{state.search=$('search').value;state.page=0;renderExplorer();});
  $('heat-metric').addEventListener('change',renderHeatmap);
  $('previous').addEventListener('click',()=>{state.page--;renderExplorer();});
  $('next').addEventListener('click',()=>{state.page++;renderExplorer();});
  $('export-csv').addEventListener('click',()=>download('temporal_'+state.dimension+'_'+state.basis+'_'+state.side+'.csv',rowsCSV(currentRows,state.basis,state.side,journal,['label',...researchAPI.PROFILES[$('column-profile').value]]),'text/csv;charset=utf-8'));
  $('download-json').addEventListener('click',()=>download('temporal_analysis.json',JSON.stringify(data,null,2),'application/json'));
  $('close-detail').addEventListener('click',()=>$('detail').close());
  $('theme').addEventListener('click',()=>{const dark=document.documentElement.dataset.theme!=='dark';document.documentElement.dataset.theme=dark?'dark':'light';$('theme').textContent=dark?'حالت روشن':'حالت تیره';});
  Object.assign(marketNames,Object.fromEntries(Object.entries(researchAPI.FIELDS).filter(([key])=>!key.startsWith('trade:')).map(([key,values])=>[key,values[0]])));
  if(data.research)researchView=researchAPI.create({data,getState:()=>state,escape,format,num,valueOf,labelHTML,download,onInspect:showDetail});
  renderOverview();renderWeekdays();renderMethods();refresh();
})().catch(error=>{
  if(typeof document!=='undefined'){
    const notice=document.createElement('p');notice.className='notice';notice.id='temporal-load-error';
    notice.textContent=String(error.message);document.querySelector('main')?.prepend(notice);
  }
  throw error;
});
