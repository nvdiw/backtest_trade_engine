/* Hour research UI; raw records stay compact until a month/hour is selected. */
(function(){
  'use strict';
  const finite=n=>typeof n==='number'&&Number.isFinite(n);
  const number=(n,d=3)=>finite(n)?n.toLocaleString('en-US',{maximumFractionDigits:d}):'—';
  const safe=text=>String(text??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function meanCandles(rows,labels){
    const valid=rows.filter(row=>finite(row.mean_high_index)&&finite(row.mean_low_index));if(!valid.length)return '<p class="empty-state">نمونهٔ قابل مقایسه موجود نیست.</p>';
    let low=Math.min(100,...valid.map(row=>row.mean_low_index)),high=Math.max(100,...valid.map(row=>row.mean_high_index));
    const pad=Math.max((high-low)*.12,.02);low-=pad;high+=pad;
    const y=n=>205-(n-low)/(high-low)*180,step=1040/rows.length;
    let svg='<svg viewBox="0 0 1100 260" role="img" aria-label="کندل میانگین با Open برابر ۱۰۰">';
    for(let i=0;i<4;i++){const value=low+(high-low)*i/3,yy=y(value);svg+='<line class="axis" x1="48" x2="1090" y1="'+yy+'" y2="'+yy+'"/><text x="42" y="'+(yy+4)+'" text-anchor="end">'+number(value,2)+'</text>';}
    svg+='<line x1="48" x2="1090" y1="'+y(100)+'" y2="'+y(100)+'" stroke="#8293a3" stroke-dasharray="4 4"/>';
    rows.forEach((row,i)=>{const x=48+(i+.5)*step;if(finite(row.mean_high_index)){
      const color=row.candle_direction==='neutral'?'#9ca9b6':row.mean_close_index>=100?'#159b97':'#cb6e68',top=Math.min(y(100),y(row.mean_close_index)),height=Math.max(2,Math.abs(y(100)-y(row.mean_close_index)));
      svg+='<g><title>'+safe(labels[i])+' | Open 100 | High '+number(row.mean_high_index)+' | Low '+number(row.mean_low_index)+' | Close '+number(row.mean_close_index)+'</title><line x1="'+x+'" x2="'+x+'" y1="'+y(row.mean_high_index)+'" y2="'+y(row.mean_low_index)+'" stroke="'+color+'" stroke-width="2"/><rect x="'+(x-step*.22)+'" y="'+top+'" width="'+step*.44+'" height="'+height+'" fill="'+color+'"/></g>';}
      svg+='<text x="'+x+'" y="234" text-anchor="middle">'+safe(labels[i])+'</text>';});return svg+'</svg>';
  }
  function pairedChart(rows,labels){
    const max=Math.max(.001,...rows.flatMap(row=>[row.mean_range_pct||0,row.median_range_pct||0]))*1.12;
    const step=1040/Math.max(1,rows.length);let svg='<svg viewBox="0 0 1100 260" role="img" aria-label="میانگین و میانهٔ دامنه">';
    for(let i=0;i<4;i++){const yy=205-i/3*180;svg+='<line class="axis" x1="48" x2="1090" y1="'+yy+'" y2="'+yy+'"/><text x="42" y="'+(yy+4)+'" text-anchor="end">'+number(max*i/3,2)+'</text>';}
    rows.forEach((row,i)=>{for(const [j,key] of ['mean_range_pct','median_range_pct'].entries()){if(!finite(row[key]))continue;const h=row[key]/max*180;
      svg+='<rect x="'+(48+i*step+step*(.12+j*.38))+'" y="'+(205-h)+'" width="'+Math.max(1,step*.32)+'" height="'+h+'" fill="'+(j?'#87a3bf':'#159b97')+'"><title>'+safe(labels[i])+' | '+(j?'میانه':'میانگین')+' '+number(row[key])+'%</title></rect>';}
      if(i%Math.max(1,Math.ceil(rows.length/24))===0)svg+='<text x="'+(48+(i+.5)*step)+'" y="234" text-anchor="middle">'+safe(labels[i])+'</text>';});
    return svg+'</svg><p class="caption">فیروزه‌ای: میانگین · آبی: میانه · اعداد بر حسب درصد Open همان ساعت</p>';
  }
  function create(api){
    const {$,getData,state,format,N,table,download,csv,days}=api;
    const clock=hour=>String(hour).padStart(2,'0')+':00–'+String(hour+1).padStart(2,'0')+':00';
    const isolate=text=>'\u2066'+text+'\u2069';
    let columns,index,cacheData;
    function rows(){const data=getData();if(cacheData!==data){columns=data.hourly_study.records.columns;index=Object.fromEntries(columns.map((key,i)=>[key,i]));cacheData=data;}return data.hourly_study.records.rows;}
    function decode(row){const result=Object.fromEntries(columns.map((key,i)=>[key,row[i]]));result.date=result.time.slice(0,10);result.hour=Number(result.time.slice(11,13));result.complete=result.candles===4;result.direction=globalThis.CandleDirection.classify(result.return_pct,getData().config.direction_neutral_pct);result.neutral_pct=getData().config.direction_neutral_pct;return result;}
    const sharpRate=profile=>profile?.sample_hours&&profile['hour_events_'+state.hourThreshold]!==null?profile['hour_events_'+state.hourThreshold]/profile.sample_hours*100:null;
    const dayRate=profile=>profile?.sample_days&&profile['sharp_days_'+state.hourThreshold]!==null?profile['sharp_days_'+state.hourThreshold]/profile.sample_days*100:null;
    const metric=profile=>state.hourMetric==='sharp_rate'?sharpRate(profile):profile[state.hourMetric];
    function detail(records){
      $('detail-title').textContent=isolate(records[0].date)+' · '+isolate(clock(records[0].hour))+' · '+getData().config.timezone;
      const fields=[['open','Open ساعت'],['high','High ساعت'],['low','Low ساعت'],['close','Close ساعت'],['range_pct','دامنهٔ ساعت %'],['body_pct','بدنهٔ ساعت %'],['return_pct','تغییر خالص ساعت %'],['body_share_pct','سهم بدنه %'],['upper_wick_pct','سایه بالا %'],['lower_wick_pct','سایه پایین %'],['close_position_pct','موقعیت Close در دامنه %'],['volume','حجم ساعت']];
      $('detail-body').innerHTML=records.map(row=>'<div class="panel"><h3><bdi dir="ltr">'+safe(row.time)+' → '+safe(row.end_time)+'</bdi></h3><p class="caption">'+(row.complete?'۴ کندل کامل':'ساعت ناقص؛ '+row.candles+' کندل مشاهده‌شده')+'</p><dl>'+fields.map(([key,label])=>'<dt>'+label+'</dt><dd>'+format(row[key],3)+'</dd>').join('')+[['high_time','شروع کندل سقف'],['low_time','شروع کندل کف'],['first_time','شروع اولین کندل'],['last_time','شروع آخرین کندل']].map(([key,label])=>'<dt>'+label+'</dt><dd>'+safe(row[key])+'</dd>').join('')+'</dl></div>').join('');$('detail').showModal();
    }
    function history(){
      const data=getData(),study=data.hourly_study,profile=study.profiles[state.hourMode][state.hourFocus];
      const selected=rows().filter(row=>Number(row[index.time].slice(11,13))===state.hourFocus).map(decode);
      const used=selected.filter(row=>state.hourMode==='observed'||row.complete),hits=profile['sharp_days_'+state.hourThreshold],fail=hits===null?null:profile.sample_days-hits;
      $('hour-focus').innerHTML=Array.from({length:24},(_,hour)=>'<option value="'+hour+'">'+isolate(clock(hour))+'</option>').join('');$('hour-focus').value=String(state.hourFocus);
      $('hour-answer').innerHTML='<b><bdi dir="ltr">'+clock(state.hourFocus)+'</bdi> · '+safe(data.config.timezone)+'</b><br>'+N(hits,0)+' روز از '+N(profile.sample_days,0)+' روز، حداقل یک مشاهدهٔ شارپ داشته ('+N(dayRate(profile))+'٪)؛ در '+N(fail,0)+' روز به آستانه نرسیده است. '+N(profile.sample_hours,0)+' مشاهدهٔ ساعت در '+N(profile.sample_months,0)+' ماه بررسی شد.'+(profile.sufficient?'':' <span class="badge limited">نمونه محدود</span>');
      $('hour-focus-stats').innerHTML=[['میانگین دامنه %',profile.mean_range_pct],['میانهٔ دامنه %',profile.median_range_pct],['بدنهٔ متوسط %',profile.mean_body_pct],['نرخ ساعت شارپ %',sharpRate(profile)]].map(([label,value])=>'<div class="kpi"><label>'+label+'</label><strong>'+format(value,3)+'</strong></div>').join('');
      const byDate=new Map();for(const row of used){if(!byDate.has(row.date))byDate.set(row.date,[]);byDate.get(row.date).push(row);}
      let daily=[...byDate].map(([date,records])=>({date,range:records.reduce((sum,row)=>sum+row.range_pct,0)/records.length,body:records.reduce((sum,row)=>sum+row.body_pct,0)/records.length}));
      if(state.hourHistoryLimit!=='all')daily=daily.slice(-Number(state.hourHistoryLimit));
      function trend(key){
        if(!daily.length)return '<p class="empty-state">مشاهده‌ای با پوشش انتخابی موجود نیست.</p>';
        const max=Math.max(.001,...daily.map(row=>row[key]))*1.1,step=1040/Math.max(1,daily.length-1);let svg='<svg viewBox="0 0 1100 260" role="img" aria-label="حرکت ساعت انتخابی در هر روز">',path='';
        for(let i=0;i<4;i++){const y=205-i/3*180;svg+='<line class="axis" x1="48" x2="1090" y1="'+y+'" y2="'+y+'"/><text x="42" y="'+(y+4)+'" text-anchor="end">'+format(max*i/3,2)+'</text>';}
        daily.forEach((row,i)=>{const x=48+i*step,y=205-row[key]/max*180,continuous=i>0&&(Date.parse(row.date)-Date.parse(daily[i-1].date)===86400000);path+=(continuous?'L':'M')+x+','+y;svg+='<circle cx="'+x+'" cy="'+y+'" r="2" fill="#159b97"><title>'+row.date+' | '+format(row[key],3)+'%</title></circle>';if(i%Math.max(1,Math.ceil(daily.length/10))===0)svg+='<text x="'+x+'" y="234" text-anchor="middle">'+row.date+'</text>';});return svg+'<path class="line" d="'+path+'"/></svg>';
      }
      $('hour-daily-trend').innerHTML=trend('range');
      const monthly=study.monthly[state.hourMode].filter(row=>row.hour===state.hourFocus);$('hour-monthly-trend').innerHTML=pairedChart(monthly,monthly.map(row=>row.month));
      const visibleDates=new Set(daily.map(row=>row.date)),visible=selected.filter(row=>visibleDates.has(row.date));
      $('hour-history-note').textContent='خلاصه و میانگین‌ها از تمام بازهٔ Start/End هستند؛ نمودار و جدول روزانه '+daily.length+' روز از ساعت انتخابی را نشان می‌دهند. در روز تکرار ساعت، نمودار روزانه میانگین دو مشاهده و جدول هر دو مشاهده با offset جدا را نشان می‌دهد.';
      $('hour-history-table').innerHTML=table(['شروع ساعت محلی با offset','پوشش','جهت','Open','High','Low','Close','دامنه %','بدنه %','تغییر خالص %','سهم بدنه %','کندل','حجم'],visible.map(row=>['<button data-hour-record="'+safe(row.time)+'"><bdi dir="ltr">'+safe(row.time)+'</bdi></button>',row.complete?'کامل':'ناقص','<span class="dir-'+row.direction+'">'+({up:'صعودی',down:'نزولی',neutral:'خنثی'}[row.direction])+'</span>',N(row.open),N(row.high),N(row.low),N(row.close),N(row.range_pct,3),N(row.body_pct,3),N(row.return_pct,3),N(row.body_share_pct),N(row.candles,0),N(row.volume)]));
      $('hour-history-table').querySelectorAll('[data-hour-record]').forEach(button=>button.onclick=()=>detail([visible.find(row=>row.time===button.dataset.hourRecord)]));
    }
    function heatmap(){
      const data=getData(),study=data.hourly_study;rows();const months=[...new Set(study.calendar.map(day=>day.date.slice(0,7)))];
      if(!months.includes(state.hourMonth))state.hourMonth=[...data.dimensions.month.rows].reverse().find(row=>row.complete)?.key||months.at(-1);
      $('hour-month').innerHTML=months.map(month=>'<option value="'+month+'">'+month+'</option>').join('');$('hour-month').value=state.hourMonth;
      const calendar=study.calendar.filter(day=>day.date.startsWith(state.hourMonth)),selected=rows().filter(row=>row[index.time].startsWith(state.hourMonth)).map(decode),lookup=new Map();
      for(const row of selected){const key=row.date+'|'+row.hour;if(!lookup.has(key))lookup.set(key,[]);lookup.get(key).push(row);}
      const values=selected.map(row=>row.range_pct),cap=Math.max(.001,quantile(values,.95)||.001);
      let html='<span class="hour-grid-head">روز / ساعت</span>'+Array.from({length:24},(_,h)=>'<span class="hour-grid-head">'+String(h).padStart(2,'0')+'</span>').join('');
      for(const day of calendar){html+='<span class="hour-grid-date">'+day.date+'</span>';for(let hour=0;hour<24;hour++){
        const key=day.date+'|'+hour,records=lookup.get(key)||[];
        if(!records.length){html+='<span class="hour-grid-cell empty" title="'+day.date+' '+clock(hour)+'؛ '+(day.expected[hour]?'داده موجود نیست':'این ساعت به علت تغییر ساعت محلی وجود ندارد')+'">'+(day.expected[hour]?'':'—')+'</span>';continue;}
        const value=records.reduce((sum,row)=>sum+row.range_pct,0)/records.length,intensity=Math.min(value/cap,1),complete=records.every(row=>row.complete);
        html+='<button data-hour-cell="'+key+'" class="hour-grid-cell'+(complete?'':' limited')+(hour===state.hourFocus?' focused':'')+'" style="background:hsl(174 47% '+(95-intensity*66)+'%);color:'+(intensity>.68?'#fff':'#143c40')+'" title="'+day.date+' | '+clock(hour)+' | '+format(value,3)+'% | '+records.length+' مشاهده">'+(records.length>1?'×'+records.length:format(value,1))+'</button>';
      }}
      $('date-hour-grid').innerHTML=html;$('hour-heat-note').textContent='دامنهٔ کل ساعت (%). رنگ تا صدک ۹۵ همین ماه ('+format(cap,3)+'٪) اشباع می‌شود؛ اعداد و محاسبه‌ها حفظ می‌شوند. هاشور: ساعت ناقص؛ ×۲: ساعت تکرارشده؛ خط تیره: ساعت حذف‌شده در تغییر ساعت محلی.';
      $('date-hour-grid').querySelectorAll('[data-hour-cell]').forEach(button=>button.onclick=()=>{const records=lookup.get(button.dataset.hourCell);state.hourFocus=records[0].hour;history();detail(records);});
    }
    function refresh(){
      const data=getData(),study=data.hourly_study;if(!study){$('hour-patterns').hidden=true;return;}
      rows();$('hour-patterns').hidden=false;$('hour-zone').textContent=data.config.timezone;
      $('hour-profile-metric').value=state.hourMetric;$('hour-sample').value=state.hourMode;$('hour-threshold').querySelector('[value="p90"]').disabled=study.percentile90_range_pct===null;
      if(state.hourThreshold==='p90'&&study.percentile90_range_pct===null)state.hourThreshold='050';$('hour-threshold').value=state.hourThreshold;$('hour-history-limit').value=state.hourHistoryLimit;
      const profiles=study.profiles[state.hourMode],ranked=[...profiles].sort((a,b)=>{const x=metric(a),y=metric(b);return finite(x)&&finite(y)?y-x||a.hour-b.hour:finite(x)?-1:finite(y)?1:a.hour-b.hour;});
      $('hour-average-chart').innerHTML=pairedChart(profiles,profiles.map(row=>String(row.hour).padStart(2,'0')));
      $('hour-mean-candles').innerHTML=meanCandles(profiles,profiles.map(row=>String(row.hour).padStart(2,'0')));
      $('hour-profile-table').innerHTML=table(['ساعت','مشاهدهٔ ساعت','روز نمونه','ماه','میانگین دامنه %','میانه %','P90 %','بیشترین %','بدنهٔ متوسط %','تغییر خالص متوسط %','Close>Open ساعت %','نرخ ساعت شارپ %','نرخ روز دارای شارپ %','بالاتر از میانهٔ همان روز %','روز مرجع','ساعت ناقص','ساعت مورد انتظار'],ranked.map(row=>['<button data-hour-focus="'+row.hour+'"><bdi dir="ltr">'+clock(row.hour)+'</bdi></button>',N(row.sample_hours,0),N(row.sample_days,0),N(row.sample_months,0),N(row.mean_range_pct,3),N(row.median_range_pct,3),N(row.p90_range_pct,3),N(row.max_range_pct,3),N(row.mean_body_pct,3),N(row.mean_return_pct,3),N(row.up_rate_pct),N(sharpRate(row)),N(dayRate(row)),N(row.above_day_median_rate_pct),N(row.reference_days,0),N(row.incomplete_hours,0),N(row.expected_hours,0)]));
      $('hour-profile-table').querySelectorAll('[data-hour-focus]').forEach(button=>button.onclick=()=>{state.hourFocus=Number(button.dataset.hourFocus);history();heatmap();$('hour-focus-section').scrollIntoView({block:'start',behavior:'smooth'});});
      const threshold=state.hourThreshold==='p90'?study.percentile90_range_pct:study.thresholds.find(row=>row.key===state.hourThreshold).percent;
      const skipped=study.calendar.reduce((sum,day)=>sum+day.expected.filter(n=>n===0).length,0),repeated=study.calendar.reduce((sum,day)=>sum+day.expected.reduce((n,value)=>n+Math.max(0,value-1),0),0);
      $('hour-method-note').textContent='هر مشاهده، OHLC واقعی یک ساعت از ۴ کندل ۱۵ دقیقه‌ای است. ساعت شارپ: دامنهٔ ساعت حداقل '+format(threshold,3)+'٪. '+study.complete_hours+' ساعت کامل و '+study.incomplete_hours+' ساعت ناقص. پیش‌فرض میانگین فقط ساعت‌های کامل است. تقویم محلی این بازه '+skipped+' ساعت حذف‌شده و '+repeated+' ساعت تکرارشده دارد. ساعات بدون داده وارد مخرج نرخ شارپ یا تعداد ساعت آرام نمی‌شوند؛ تعداد مورد انتظار بر مبنای کل روز تقویمی است، حتی روز اول و آخر با پوشش ناقص.';
      let review=$('hour-input-review');if(!review){review=document.createElement('div');review.id='hour-input-review';$('hour-method-note').after(review);}
      review.innerHTML=study.quality_review.length?'<p class="notice">'+study.quality_review.length+' ساعت با دامنهٔ حداقل ۱۰۰٪ برای بازبینی ورودی مشخص شده؛ '+study.quality_review.slice(0,3).map(row=>'<button data-hour-review="'+safe(row.time)+'"><bdi dir="ltr">'+safe(row.time)+'</bdi></button> '+N(row.range_pct)+'٪').join('؛ ')+'. این داده‌ها حفظ شده‌اند و می‌توانند روی میانگین اثر زیادی بگذارند؛ میانه و بیشترین دامنه هم نمایش داده شده‌اند.</p>':'';
      review.querySelectorAll('[data-hour-review]').forEach(button=>button.onclick=()=>detail([decode(rows().find(row=>row[index.time]===button.dataset.hourReview))]));
      const weekday=study.weekday_profiles[state.hourMode],cap=Math.max(.001,...weekday.map(row=>metric(row)||0));
      $('weekday-hour-average').innerHTML=table(['روز هفته',...Array.from({length:24},(_,h)=>String(h).padStart(2,'0'))],days.map((day,w)=>[day,...Array.from({length:24},(_,hour)=>{const row=weekday.find(row=>row.weekday===w&&row.hour===hour),value=row?metric(row):null;return row?'<span title="'+row.sample_hours+' ساعت؛ '+row.sample_days+' روز" style="background:color-mix(in srgb,#159b97 '+Math.round(5+(value||0)/cap*30)+'%,var(--panel));padding:5px">'+N(value,2)+'</span>':'—';})]));
      history();heatmap();
    }
    $('hour-focus').onchange=()=>{state.hourFocus=Number($('hour-focus').value);history();heatmap();};
    $('hour-profile-metric').onchange=()=>{state.hourMetric=$('hour-profile-metric').value;refresh();};
    $('hour-sample').onchange=()=>{state.hourMode=$('hour-sample').value;refresh();};
    $('hour-threshold').onchange=()=>{state.hourThreshold=$('hour-threshold').value;refresh();};
    $('hour-month').onchange=()=>{state.hourMonth=$('hour-month').value;heatmap();};
    $('hour-history-limit').onchange=()=>{state.hourHistoryLimit=$('hour-history-limit').value;history();};
    $('export-hour-profile').onclick=()=>{const records=getData().hourly_study.profiles[state.hourMode].map(row=>({sample_mode:state.hourMode,hour_threshold:state.hourThreshold,sharp_hour_rate_pct:sharpRate(row),sharp_day_rate_pct:dayRate(row),...row}));download('candle_hour_profiles.csv',csv(Object.keys(records[0]),records),'text/csv;charset=utf-8');};
    $('export-hour-history').onclick=()=>{const records=rows().filter(row=>Number(row[index.time].slice(11,13))===state.hourFocus).map(decode);download('hour_'+state.hourFocus+'_history.csv',csv(Object.keys(records[0]||{time:null}),records),'text/csv;charset=utf-8');};
    return {refresh};
  }
  function quantile(values,q){if(!values.length)return null;const sorted=[...values].sort((a,b)=>a-b),at=(sorted.length-1)*q;return sorted[Math.floor(at)]+(sorted[Math.ceil(at)]-sorted[Math.floor(at)])*(at-Math.floor(at));}
  globalThis.CandleHoursView={create,meanCandles,pairedChart};
})();
