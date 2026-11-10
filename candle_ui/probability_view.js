/* Recurring candle outcomes; every frequency can be traced to its source OHLC. */
(function(){
  'use strict';
  function create(api){
    const {$,getData,state,N,format,table,download,csv,days}=api,P=globalThis.CandleProbability;
    const names={up:'سبز / صعودی',down:'قرمز / نزولی',neutral:'بدون تغییر / خنثی'};
    const safe=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const text=v=>'<bdi dir="ltr">'+safe(v)+'</bdi>';
    const normalize=v=>String(v).replace(/[۰-۹٠-٩]/g,c=>String('۰۱۲۳۴۵۶۷۸۹'.includes(c)?'۰۱۲۳۴۵۶۷۸۹'.indexOf(c):'٠١٢٣٤٥٦٧٨٩'.indexOf(c))).toLowerCase().trim();
    const clock=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
    const label=row=>[row.values.weekday!==undefined?days[row.values.weekday]:null,row.values.slot!==undefined?clock(row.values.slot)+'–'+clock(row.values.slot+15):null,
      row.values.hour!==undefined?clock(row.values.hour*60)+'–'+clock((row.values.hour+1)*60):null,row.values.day!==undefined?'روز '+row.values.day+' ماه':null,
      row.values.month_day?row.values.month_day.slice(3)+'/'+row.values.month_day.slice(0,2)+' میلادی':null].filter(Boolean).join(' · ');
    const L=row=>safe(label(row)).replace(/\d{2}:\d{2}–\d{2}:\d{2}|\d{2}\/\d{2}/g,v=>text(v));
    const study=()=>getData().probability_study,unit=()=>study().units[state.probScope];
    const profiles=()=>unit().profiles[state.probSample],selected=row=>P.selected(row,state.probModel,state.probTarget);
    const interval=v=>text(format(v.lower)+' – '+format(v.upper));
    const color=(side,v)=>'<span class="dir-'+side+'">'+N(v)+'</span>';
    const score=row=>{const s=selected(row);return state.probSort==='rate'?s.rate:state.probSort==='stable'?(row.older.n&&row.newer.n?Math.min(selected(row.older).rate,selected(row.newer).rate):null):s.lower;};
    let shown=[],page=0,proof=[],yearRows=[];
    function flat(row){const v=selected(row);return {scope:state.probScope,sample_mode:state.probSample,model:state.probModel,target:state.probTarget,calendar:study().calendar,timezone:study().timezone,
      neutral_pct:study().neutral_pct,key:row.key,...row.values,n:v.n,events:v.events,not_events:v.n-v.events,rate_pct:v.rate,lower_95_pct:v.lower,upper_95_pct:v.upper,
      days:row.days,years:row.years,expected_occurrences:row.expected_occurrences,unrepresented_occurrences:row.unrepresented_occurrences,
      up_pct:row.models[state.probModel].rates_pct.up,down_pct:row.models[state.probModel].rates_pct.down,neutral_pct_observed:row.models[state.probModel].rates_pct.neutral,
      older_n:row.older.n,older_rate_pct:selected(row.older).rate,newer_n:row.newer.n,newer_rate_pct:selected(row.newer).rate,mean_return_pct:row.mean_return_pct,median_range_pct:row.median_range_pct};}
    function exportRows(filename,rows){download(filename,csv([...new Set(rows.flatMap(row=>Object.keys(row)))],rows),'text/csv;charset=utf-8');}
    function renderTable(){
      const pages=Math.max(1,Math.ceil(shown.length/60));page=Math.max(0,Math.min(page,pages-1));const base=selected(unit().baselines[state.probSample]);
      $('prob-table').innerHTML=table(['گروه','نمونه','رخداد انتخابی','رخ نداد','فراوانی %','بازهٔ ۹۵٪','سبز %','قرمز %','خنثی %','قدیمی‌تر % / نمونه','جدیدتر % / نمونه','تعداد سال','اختلاف با مبنا؛ واحد درصد','میانهٔ تغییر %','میانهٔ دامنه %','فرصت تقویمی','بدون نماینده'],shown.slice(page*60,(page+1)*60).map(row=>{
        const s=selected(row),r=row.models[state.probModel].rates_pct;return ['<button data-prob-focus="'+safe(row.key)+'">'+L(row)+'</button> '+(row.low_sample?'<span class="badge limited">نمونه کم</span>':'')+(row.single_year?'<span class="badge limited">یک سال</span>':''),N(row.n,0),N(s.events,0),N(row.n-s.events,0),color(state.probTarget,s.rate),interval(s),color('up',r.up),color('down',r.down),N(r.neutral),N(selected(row.older).rate)+' / '+N(row.older.n,0),N(selected(row.newer).rate)+' / '+N(row.newer.n,0),N(row.years,0),N(s.rate===null||base.rate===null?null:s.rate-base.rate),N(row.median_return_pct,3),N(row.median_range_pct,3),N(row.expected_occurrences,0),N(row.unrepresented_occurrences,0)];}));
      if(!shown.length)$('prob-table').innerHTML='<tbody><tr><td class="empty-state">گروهی با این حداقل احتمال، تعداد نمونه و جست‌وجو پیدا نشد. فیلترها را تغییر دهید.</td></tr></tbody>';
      $('prob-count').textContent=shown.length+' گروه از '+profiles().length+' گروه تقویمی';$('prob-page').textContent=(page+1)+' / '+pages;
      $('prob-prev').disabled=page===0;$('prob-next').disabled=page>=pages-1;$('export-probability-table').disabled=!shown.length;bind($('prob-table'));
    }
    function bars(rows,labels){
      const width=Math.max(900,rows.length*25),step=(width-70)/Math.max(1,rows.length);let s='<svg viewBox="0 0 '+width+' 265" role="img" aria-label="فراوانی رخداد و بازهٔ Wilson ۹۵ درصد">';
      for(let p=0;p<=100;p+=25){const y=210-p*1.8;s+='<line class="axis" x1="45" x2="'+(width-10)+'" y1="'+y+'" y2="'+y+'"/><text x="39" y="'+(y+3)+'" text-anchor="end">'+p+'</text>';}
      rows.forEach((row,i)=>{const v=selected(row),x=50+(i+.5)*step;if(v.rate!==null)s+='<g'+(row.key?' data-prob-focus="'+safe(row.key)+'" tabindex="0" role="button"':'')+'><title>'+safe(labels[i])+' | '+format(v.rate)+'% | '+v.events+'/'+v.n+' | Wilson95 '+format(v.lower)+'–'+format(v.upper)+'</title><rect x="'+(x-step*.28)+'" y="'+(210-v.rate*1.8)+'" width="'+step*.56+'" height="'+v.rate*1.8+'" fill="'+(state.probTarget==='down'?'#cc6f72':state.probTarget==='up'?'#159b97':'#9ca9b6')+'"/><path d="M'+x+','+(210-v.upper*1.8)+'V'+(210-v.lower*1.8)+'M'+(x-4)+','+(210-v.upper*1.8)+'h8M'+(x-4)+','+(210-v.lower*1.8)+'h8" stroke="currentColor" opacity=".65"/></g>';
        if(rows.length<=40||i%4===0)s+='<text x="'+x+'" y="238" text-anchor="middle">'+safe(labels[i])+'</text>';});return s+'</svg>';
    }
    function heat(rows){
      const annual=state.probScope==='annual_day',cols=annual?31:96,rowNames=annual?Array.from({length:12},(_,i)=>String(i+1).padStart(2,'0')):days;
      const lookup=new Map(rows.map(row=>[row.key,row]));let s='<div class="prob-heat" style="--prob-cols:'+cols+'"><div></div>';
      for(let c=0;c<cols;c++)s+='<div class="prob-heat-head">'+(annual?c+1:c%4===0?clock(c*15):'')+'</div>';
      rowNames.forEach((name,r)=>{s+='<div class="prob-heat-head">'+safe(annual?'ماه '+name:name)+'</div>';for(let c=0;c<cols;c++){
        const key=annual?name+'-'+String(c+1).padStart(2,'0'):r+'|'+c*15,row=lookup.get(key),v=row?selected(row):null;
        if(!v?.n){s+='<div class="prob-heat-empty" title="'+(row?'بدون نمونه در بازه':'تاریخ خارج از بازه یا ناموجود')+'">—</div>';continue;}
        const bg=state.probTarget==='down'?'230,112,121':state.probTarget==='up'?'20,155,145':'125,143,162';
        s+='<button data-prob-focus="'+safe(key)+'" class="prob-heat-cell '+(row.low_sample?'limited':'')+'" style="background:rgba('+bg+','+(.10+v.rate/100*.60)+')" title="'+safe(label(row))+' | '+format(v.rate)+'% | '+v.events+'/'+v.n+' | Wilson95 '+format(v.lower)+'–'+format(v.upper)+'">'+(annual?format(v.rate,0):'')+'</button>';}});return s+'</div>';
    }
    function focusKey(key,scroll=true){state.probFocus[state.probScope]=key;$('prob-focus').value=key;focus();if(scroll)$('prob-focus-section').scrollIntoView({behavior:'smooth',block:'start'});}
    function bind(root){root.querySelectorAll('[data-prob-focus]').forEach(el=>{el.onclick=()=>focusKey(el.dataset.probFocus);if(el.tagName.toLowerCase()==='g')el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();focusKey(el.dataset.probFocus);}};});}
    function weekday(date){return (new Date(date+'T00:00:00Z').getUTCDay()+1)%7;}
    function matches(record,values){return (values.slot===undefined||record.slot===values.slot)&&(values.hour===undefined||record.hour===values.hour)&&
      (values.weekday===undefined||weekday(record.date)===values.weekday)&&(values.day===undefined||Number(record.date.slice(8))===values.day)&&(!values.month_day||record.date.slice(5)===values.month_day);}
    function evidence(row){
      const data=getData(),records=[];
      if(unit().observation==='15min'){
        for(const raw of data.raw_candles.rows){const stamp=raw[0],date=stamp.slice(0,10),hour=Number(stamp.slice(11,13)),slot=hour*60+Number(stamp.slice(14,16));
          if(matches({date,hour,slot},row.values))records.push({time:stamp,date,open:raw[1],high:raw[2],low:raw[3],close:raw[4],candles:1,complete:true});}
      }else if(unit().observation==='hour'){
        const cols=data.hourly_study.records.columns;for(const raw of data.hourly_study.records.rows){const stamp=raw[cols.indexOf('time')],date=stamp.slice(0,10),hour=Number(stamp.slice(11,13));if(matches({date,hour},row.values)){
          const record=Object.fromEntries(cols.map((key,i)=>[key,raw[i]]));records.push({time:stamp,date,open:record.open,high:record.high,low:record.low,close:record.close,candles:record.candles,complete:record.candles===4});}}
      }else{
        const lookup=new Map(data.daily.map(d=>[d.key,d]));for(const entry of data.hourly_study.calendar){const date=entry.date;if(!matches({date},row.values))continue;const d=lookup.get(date);
          records.push(d?{time:date,date,open:d.daily_open,high:d.daily_high,low:d.daily_low,close:d.daily_close,candles:d.candles,complete:d.complete}:{time:date,date,missing:true,candles:0,complete:false});}
      }
      return records.map(record=>{const included=!record.missing&&(state.probSample==='observed'||record.complete),change=record.missing?null:(record.close/record.open-1)*100,
        raw=record.missing?null:record.close>record.open?'up':record.close<record.open?'down':'neutral',band=change===null?null:change>study().neutral_pct?'up':change< -study().neutral_pct?'down':'neutral';
        return {...record,timezone:study().timezone,model:state.probModel,target:state.probTarget,return_pct:change,range_pct:record.missing?null:(record.high-record.low)/record.open*100,raw_colour:raw,classified_direction:band,included,
          outcome:included?(state.probModel==='raw'?raw:band)===state.probTarget:null};});
    }
    function proofTable(){const shownProof=state.probProofLimit==='all'?proof:proof.slice(-Number(state.probProofLimit));
      $('prob-proof-table').innerHTML=table(['زمان محلی / اختلاف UTC','Open','High','Low','Close','تغییر %','دامنه %','رنگ واقعی','جهت با محدوده','تعداد کندل','وضعیت نمونه','رخداد انتخابی'],shownProof.map(r=>[
        text(r.time),N(r.open,2),N(r.high,2),N(r.low,2),N(r.close,2),N(r.return_pct,3),N(r.range_pct,3),r.raw_colour?'<span class="dir-'+r.raw_colour+'">'+names[r.raw_colour]+'</span>':'—',r.classified_direction?names[r.classified_direction]:'—',N(r.candles,0),r.missing?'بدون داده':r.included?'وارد آمار'+(!r.complete?'؛ ناقص':''):'ناقص؛ خارج از آمار',r.outcome===null?'—':r.outcome?'رخ داد':'رخ نداد']));
      const included=proof.filter(r=>r.included),events=included.filter(r=>r.outcome).length;
      $('prob-proof-note').innerHTML='نمایش '+N(shownProof.length,0)+' از '+N(proof.length,0)+' رخداد تقویمی / مشاهده‌شده. جمع شواهد واردشده: '+N(included.length,0)+' نمونه؛ رخ داد '+N(events,0)+'؛ رخ نداد '+N(included.length-events,0)+'. '+(state.probScope==='annual_day'?'تاریخ‌ها میلادی و OHLC مربوط به کل روز محلی‌اند.':'ساعت شروع مشاهده است؛ تاریخ / ساعت در منطقهٔ زمانی '+text(study().timezone)+' نمایش داده شده.');
    }
    function focus(){
      const row=profiles().find(row=>row.key===state.probFocus[state.probScope]);if(!row)return;
      const v=selected(row),base=selected(unit().baselines[state.probSample]);
      $('prob-focus-summary').innerHTML='<b>'+L(row)+'</b> · '+names[state.probTarget]+' در '+N(v.events,0)+' از '+N(v.n,0)+' مشاهده: <b>'+N(v.rate)+'٪</b>؛ '+N(v.n-v.events,0)+' بار رخ نداده است.<br>بازهٔ Wilson ۹۵٪: '+interval(v)+'٪؛ '+N(row.years,0)+' سال با داده. نرخ مبنا در همهٔ '+(unit().observation==='15min'?'کندل‌های ۱۵ دقیقه‌ای':unit().observation==='hour'?'ساعت‌ها':'روزها')+' همین بازه '+N(base.rate)+'٪ است.'+(row.low_sample?'<p class="limited">نمونه کم است؛ درصد بالا به‌تنهایی شواهد محکمی برای تکرار آینده نیست.</p>':'')+(row.single_year?'<p class="limited">نمونه‌ها فقط از یک سال‌اند؛ تکرار بین سال‌ها هنوز قابل ارزیابی نیست.</p>':'');
      $('prob-period-note').textContent=study().split_date?'مرز دو نیمهٔ زمانیِ کل بازه: \u2066'+study().split_date+'\u2069؛ قدیمی‌تر قبل از این روز و جدیدتر از این روز به بعد. هر نرخ فقط مخرج همان نیمه را دارد.':'بازه تک‌روزه است؛ دو نیمهٔ زمانی تعریف نشده.';
      $('prob-period-table').innerHTML=table(['بخش بازه','نمونه','رخ داد','رخ نداد','فراوانی %','بازهٔ ۹۵٪'],[['کل بازه',row],['قدیمی‌تر',row.older],['جدیدتر',row.newer]].map(([name,r])=>{const s=selected(r);return [name,N(s.n,0),N(s.events,0),N(s.n-s.events,0),N(s.rate),interval(s)];}));
      yearRows=row.yearly.map(values=>{const y=Object.fromEntries(study().year_columns.map((key,i)=>[key,values[i]])),events=y[state.probModel+'_'+state.probTarget],bounds=P.wilson(events,y.n),baseline=unit().baselines_by_year[state.probSample][String(y.year)],baseRate=baseline?selected(baseline).rate:null;
        return {scope:state.probScope,key:row.key,model:state.probModel,target:state.probTarget,sample_mode:state.probSample,year:y.year,n:y.n,events,not_events:y.n-events,rate_pct:events/y.n*100,lower_95_pct:bounds[0],upper_95_pct:bounds[1],
          up_pct:y[state.probModel+'_up']/y.n*100,down_pct:y[state.probModel+'_down']/y.n*100,neutral_pct:y[state.probModel+'_neutral']/y.n*100,baseline_rate_pct:baseRate,lift_pp:baseRate===null?null:events/y.n*100-baseRate,mean_return_pct:y.mean_return_pct,median_range_pct:y.median_range_pct};});
      $('prob-year-table').innerHTML=table(['سال میلادی','نمونه','رخ داد','رخ نداد','فراوانی %','بازهٔ ۹۵٪','سبز %','قرمز %','خنثی %','مبنای همان سال %','اختلاف با مبنا؛ واحد درصد','میانگین تغییر %','میانهٔ دامنه %'],yearRows.map(y=>[text(y.year),N(y.n,0),N(y.events,0),N(y.not_events,0),N(y.rate_pct),interval({lower:y.lower_95_pct,upper:y.upper_95_pct}),color('up',y.up_pct),color('down',y.down_pct),N(y.neutral_pct),N(y.baseline_rate_pct),N(y.lift_pp),N(y.mean_return_pct,3),N(y.median_range_pct,3)]));
      const asRows=yearRows.map(y=>({n:y.n,models:{[state.probModel]:{counts:{[state.probTarget]:y.events},rates_pct:{[state.probTarget]:y.rate_pct},wilson95_pct:{[state.probTarget]:[y.lower_95_pct,y.upper_95_pct]}}}}));
      $('prob-year-chart').innerHTML=bars(asRows,yearRows.map(y=>String(y.year)));proof=evidence(row);proofTable();
    }
    function refresh(){
      if(!study()){$('probability-research').hidden=true;return;}$('probability-research').hidden=false;
      if(!unit().profiles[state.probSample])state.probSample=unit().default_sample;
      for(const [id,key] of [['prob-unit','probScope'],['prob-model','probModel'],['prob-target','probTarget'],['prob-sample','probSample'],['prob-sort','probSort'],['prob-search','probSearch'],['prob-min-p','probMinP'],['prob-proof-limit','probProofLimit']])$(id).value=state[key];
      $('prob-sample').disabled=unit().observation==='15min';$('prob-min-n').value=state.probMinN[state.probScope];
      const all=profiles(),query=normalize(state.probSearch);
      shown=all.filter(row=>row.n>=state.probMinN[state.probScope]&&selected(row).rate>=state.probMinP&&(!query||normalize(label(row)+' '+row.key).includes(query)));
      if(state.probSort!=='calendar')shown.sort((a,b)=>{const x=score(a),y=score(b);return x===null?(y===null?0:1):y===null?-1:y-x;});
      $('prob-definition').textContent=(state.probModel==='raw'?'سبز: Close > Open؛ قرمز: Close < Open؛ بدون تغییر: Close = Open.':'صعود: تغییر بیشتر از '+study().neutral_pct+'٪؛ نزول: کمتر از منفی '+study().neutral_pct+'٪؛ بین این دو خنثی.')+' هر نمونه '+(unit().observation==='15min'?'یک کندل واقعی ۱۵ دقیقه‌ای':unit().observation==='hour'?'OHLC یک ساعت محلی':'OHLC کل یک روز محلی')+' است. '+(state.probScope==='annual_day'?'تقویم میلادی؛ 15/06 یعنی ۱۵ ژوئن.':'')+' زمان‌ها: '+study().timezone+'.';
      const base=selected(unit().baselines[state.probSample]);$('prob-summary').innerHTML=N(shown.length,0)+' گروه از '+N(all.length,0)+' گروه با فیلتر فعلی. رخداد انتخابی: '+names[state.probTarget]+'؛ نرخ مبنای کل بازه '+N(base.rate)+'٪ در '+N(base.n,0)+' نمونه. '+(state.probScope==='annual_day'?'هر تاریخ سالانه معمولاً فقط یک نمونه در هر سال دارد؛ به تعداد سال و بازهٔ عدم قطعیت توجه کنید.':'برای پیدا کردن گروه‌های بالای ۹۰٪، حداقل فراوانی را 90 بگذارید؛ نبود نتیجه هم یک یافته است.');
      renderTable();$('prob-chart').innerHTML=['weekday_slot','annual_day'].includes(state.probScope)?heat(all):bars(all,all.map(row=>row.values.slot!==undefined?clock(row.values.slot):row.values.hour!==undefined?String(row.values.hour):row.values.day!==undefined?String(row.values.day):days[row.values.weekday]));bind($('prob-chart'));
      if(!all.some(row=>row.key===state.probFocus[state.probScope]))state.probFocus[state.probScope]=all[0]?.key;
      $('prob-focus').innerHTML=all.map(row=>'<option value="'+safe(row.key)+'">'+safe(label(row))+'</option>').join('');$('prob-focus').value=state.probFocus[state.probScope];focus();
    }
    for(const [id,key] of [['prob-model','probModel'],['prob-target','probTarget'],['prob-sample','probSample'],['prob-sort','probSort']])$(id).onchange=()=>{state[key]=$(id).value;page=0;refresh();};
    $('prob-unit').onchange=()=>{state.probScope=$('prob-unit').value;state.probSample=unit().default_sample;page=0;refresh();};
    for(const [id,key] of [['prob-min-p','probMinP'],['prob-min-n',null]])$(id).onchange=()=>{if(!$(id).reportValidity())return;if(key)state[key]=Number($(id).value);else state.probMinN[state.probScope]=Number($(id).value);page=0;refresh();};
    $('prob-search').oninput=()=>{state.probSearch=$('prob-search').value;page=0;refresh();};
    $('prob-prev').onclick=()=>{page--;renderTable();};$('prob-next').onclick=()=>{page++;renderTable();};
    $('prob-focus').onchange=()=>focusKey($('prob-focus').value,false);$('prob-proof-limit').onchange=()=>{state.probProofLimit=$('prob-proof-limit').value;proofTable();};
    $('export-probability-table').onclick=()=>exportRows('candle_probability_filtered.csv',shown.map(flat));
    $('export-probability-years').onclick=()=>exportRows('candle_probability_yearly.csv',yearRows);
    $('export-probability-proof').onclick=()=>exportRows('candle_probability_evidence.csv',proof);
    return {refresh};
  }
  globalThis.CandleProbabilityView={create};
})();
