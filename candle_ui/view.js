(function(){
  'use strict';
  const finite=n=>typeof n==='number'&&Number.isFinite(n);
  const rate=(row,rule)=>row&&row.candles>0?row['events_'+rule]/row.candles*100:null;
  const count=(row,rule)=>row?row['events_'+rule]??null:null;
  const metric=(row,key,rule)=>key==='rate'?rate(row,rule):key==='events'?count(row,rule):row?.[key]??null;
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const normalize=value=>String(value??'').replace(/[۰-۹٠-٩]/g,c=>String('۰۱۲۳۴۵۶۷۸۹'.includes(c)?'۰۱۲۳۴۵۶۷۸۹'.indexOf(c):'٠١٢٣٤٥٦٧٨٩'.indexOf(c))).toLowerCase().trim();
  function orderRows(rows,key,rule,ascending=false){
    if(key==='calendar')return [...rows];
    return rows.map((row,index)=>({row,index})).sort((a,b)=>{
      const x=metric(a.row,key,rule),y=metric(b.row,key,rule);
      return finite(x)&&finite(y)?(ascending?x-y:y-x)||a.index-b.index:finite(x)?-1:finite(y)?1:a.index-b.index;
    }).map(item=>item.row);
  }
  function wilson(events,total){
    if(!total)return [null,null];
    const z=1.959963984540054,z2=z*z,p=events/total,den=1+z2/total;
    const center=(p+z2/(2*total))/den,radius=z*Math.sqrt(p*(1-p)/total+z2/(4*total*total))/den;
    return [Math.max(0,center-radius)*100,Math.min(1,center+radius)*100];
  }
  const api={rate,count,metric,escape,normalize,orderRows,wilson};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  if(typeof document==='undefined')return;
  (async()=>{
    const $=id=>document.getElementById(id);
    const encoded=$('candle-data').textContent;
    if(typeof DecompressionStream==='undefined')throw new Error('برای بازکردن دادهٔ فشرده از مرورگر جدید استفاده کنید؛ JSON و CSVها کنار این فایل موجودند.');
    const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
    const raw=await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
    const original=JSON.parse(raw);let data=original,source=data.source;globalThis.candleStudyData=data;
    const config=data.config;
    const state={rule:config.primary_rule,dimension:'half',sort:'calendar',ascending:false,page:0,
      search:'',covered:false,historyDimension:'slot',historyKey:'720',monthYear:'all',legacyHourMode:'quarter',heatMetric:'rate',calendarLimit:'13',dailyMetric:'median_day_range_pct',
      dailyMode:'complete',dayThreshold:'2',dayHistory:1,dailyMonth:null,dailyPage:0,
      dayHeatMetric:'day_range_pct',hourFocus:17,hourMetric:'median_range_pct',hourMode:'complete',
      hourThreshold:'050',hourMonth:null,hourHistoryLimit:'90',...original.view_state};
    Object.assign(state,{directionScope:'hour',directionSample:'complete',directionMode:'all',directionMetric:'median_range_pct',
      directionHourThreshold:'050',directionDayThreshold:'2',directionFocus:{hour:'17',weekday_hour:'0|17',day:'3',weekday:'0'},directionCovered:false,...original.view_state});
    Object.assign(state,{probScope:'slot',probModel:'raw',probTarget:'up',probSample:'observed',probMinP:0,probSort:'lower',probSearch:'',probProofLimit:'90',
      probMinN:{slot:100,weekday_slot:30,hour:100,day:30,weekday:30,annual_day:1},
      probFocus:{slot:'960',weekday_slot:'0|960',hour:'17',day:'15',weekday:'0',annual_day:'06-15'},...original.view_state});
    Object.assign(state,{trendUnit:'native',trendAxis:'hour',trendModel:'raw',trendSample:'observed',trendSharp:'impulse',trendSort:'calendar',trendMinN:1,trendSearch:'',trendFocus:'17',
      trendCalendarUnit:'day',trendCalendarDate:null,trendCalendarFocus:null,trendLedgerUnit:'month',trendLedgerYear:'all',...original.view_state});
    const days=['شنبه','یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنجشنبه','جمعه'];
    const format=(value,digits=2)=>finite(value)?value.toLocaleString('en-US',{minimumFractionDigits:digits,maximumFractionDigits:digits}):'—';
    const isolate=value=>'\u2066'+value+'\u2069';
    const N=(value,digits=2)=>'<bdi dir="ltr">'+format(value,digits)+'</bdi>';
    const L=value=>escape(value).replace(/\d{2}:\d{2}–\d{2}:\d{2}/g,match=>'<bdi dir="ltr">'+match+'</bdi>');
    const optionLabel=value=>escape(value).replace(/\d{2}:\d{2}–\d{2}:\d{2}/g,match=>'\u2066'+match+'\u2069');
    const badge=row=>row?.complete!==undefined?'<span class="badge">'+(row.complete?'کامل':'ناقص')+'</span>':row&&!row.sufficient?'<span class="badge limited">پوشش محدود</span>':'';
    const table=(headers,rows)=>'<thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead><tbody>'+rows.map(cells=>'<tr>'+cells.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')+'</tbody>';
    const findRule=()=>data.rules.find(rule=>rule.key===state.rule);
    let visibleRows=[];
    const download=(name,text,type)=>{const url=URL.createObjectURL(new Blob([text],{type}));const anchor=document.createElement('a');anchor.href=url;anchor.download=name;anchor.hidden=true;document.body.append(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);};
    const csvCell=value=>{let text=String(value??'');if(typeof value==='string'&&/^[=+@-]/.test(text))text="'"+text;return /[",\r\n]/.test(text)?'"'+text.replace(/"/g,'""')+'"':text;};
    const csv=(headers,rows)=>'\ufeff'+headers.join(',')+'\r\n'+rows.map(row=>headers.map(key=>csvCell(row[key])).join(',')).join('\r\n');
    const exportData=()=>({...data,config:{...data.config,primary_rule:state.rule},view_state:{
      dimension:state.dimension,sort:state.sort,ascending:state.ascending,search:state.search,covered:state.covered,
      historyDimension:state.historyDimension,historyKey:state.historyKey,monthYear:state.monthYear,
      legacyHourMode:state.legacyHourMode,heatMetric:state.heatMetric,calendarLimit:state.calendarLimit,
      dailyMetric:state.dailyMetric,dailyMode:state.dailyMode,dayThreshold:state.dayThreshold,
      dayHistory:state.dayHistory,dailyMonth:state.dailyMonth,dayHeatMetric:state.dayHeatMetric,
      hourFocus:state.hourFocus,hourMetric:state.hourMetric,hourMode:state.hourMode,hourThreshold:state.hourThreshold,
      hourMonth:state.hourMonth,hourHistoryLimit:state.hourHistoryLimit,
      directionScope:state.directionScope,directionSample:state.directionSample,directionMode:state.directionMode,directionMetric:state.directionMetric,
      directionHourThreshold:state.directionHourThreshold,directionDayThreshold:state.directionDayThreshold,directionFocus:{...state.directionFocus},directionCovered:state.directionCovered,
      probScope:state.probScope,probModel:state.probModel,probTarget:state.probTarget,probSample:state.probSample,probMinP:state.probMinP,probMinN:{...state.probMinN},
      probSort:state.probSort,probSearch:state.probSearch,probFocus:{...state.probFocus},probProofLimit:state.probProofLimit,
      ...Object.fromEntries(Object.entries(state).filter(([key])=>key.startsWith('trend'))),screen:JSON.parse(JSON.stringify(state.screen)),seasonality:JSON.parse(JSON.stringify(state.seasonality)),priorities:JSON.parse(JSON.stringify(state.priorities)),workspace:JSON.parse(JSON.stringify(state.workspace))}});
    const activeDates=()=>[data.selection?.start_date||data.raw_candles.rows[0][0].slice(0,10),
      data.selection?.end_date||data.raw_candles.rows.at(-1)[0].slice(0,10)];
    const flat=(dimension,row)=>({dimension,...row.values,...Object.fromEntries(Object.entries(row).filter(([key])=>key!=='values')),
      ...('day_return_pct' in row?{direction:globalThis.CandleDirection.classify(row.day_return_pct,data.config.direction_neutral_pct),neutral_pct:data.config.direction_neutral_pct}:{})});
    function artifact(name){
      if(name==='candle_analysis.json')return download(name,JSON.stringify(exportData(),null,2),'application/json');
      let rows;
      if(name==='candle_groups.csv')rows=Object.entries(data.dimensions).flatMap(([key,dimension])=>dimension.rows.map(row=>flat(key,row)));
      else if(name==='candle_month_halves.csv')rows=data.dimensions.month_half.rows.map(row=>flat('month_half',row));
      else if(name==='candle_daily.csv')rows=data.daily.map(row=>flat('date',row));
      else if(name==='candle_hourly_ohlc.csv')rows=data.hourly_candles.rows.map(row=>flat('hour',row));
      else if(name==='candle_extremes.csv')rows=data.extremes;
      else if(name==='candle_day_of_month.csv')rows=Object.entries(data.daily_study.profiles).flatMap(([sample_mode,profiles])=>profiles.map(row=>({sample_mode,...row})));
      else if(name==='candle_hourly.csv')rows=data.hourly_study.records.rows.map(row=>Object.fromEntries(data.hourly_study.records.columns.map((key,i)=>[key,row[i]])));
      else if(name==='candle_hour_profiles.csv')rows=[['hour',data.hourly_study.profiles],['weekday_hour',data.hourly_study.weekday_profiles]].flatMap(([dimension,groups])=>Object.entries(groups).flatMap(([sample_mode,profiles])=>profiles.map(row=>({sample_mode,dimension,...row}))));
      else if(name==='candle_hour_monthly.csv')rows=Object.entries(data.hourly_study.monthly).flatMap(([sample_mode,profiles])=>profiles.map(row=>({sample_mode,...row})));
      else if(name==='candle_direction_profiles.csv')rows=Object.entries(data.direction_study.units).flatMap(([unit,study])=>Object.entries(study.profiles).flatMap(([sample_mode,profiles])=>profiles.map(row=>({unit,sample_mode,neutral_pct:data.direction_study.neutral_pct,body_min_share:data.direction_study.body_min_share,...globalThis.CandleDirection.flatten(row)}))));
      else if(name==='candle_paired_months.csv')rows=Object.entries(data.paired_halves).flatMap(([rule,result])=>result.observations.map(row=>({rule,...row})));
      else if(name==='candle_monthly_history.csv')rows=Object.entries(data.monthly_history.dimensions).flatMap(([dimension,groups])=>Object.entries(groups).flatMap(([group,values])=>values.map(row=>({dimension,group,...Object.fromEntries(data.monthly_history.columns.map((key,i)=>[key,row[i]]))}))));
      if(rows){const headers=[...new Set(rows.flatMap(row=>Object.keys(row)))];
        if(!headers.length)headers.push(...(name==='candle_paired_months.csv'?['rule','month','first_rate_pct','second_rate_pct','difference_pp']:['dimension','key']));
        download(name,csv(headers,rows),'text/csv;charset=utf-8');}
    }
    let worker,requestId=0;
    function calculateRange(start,end,directionSettings){
      if(!worker){const url=URL.createObjectURL(new Blob([$('candle-compute').textContent],{type:'text/javascript'}));
        worker=new Worker(url);URL.revokeObjectURL(url);worker.postMessage({type:'init',base:original});}
      const id=++requestId;
      return new Promise((resolve,reject)=>{
        worker.onmessage=event=>{if(event.data.id!==id)return;event.data.error?reject(new Error(event.data.error)):resolve(event.data.data);};
        worker.onerror=event=>{event.preventDefault();worker.terminate();worker=null;reject(new Error('محاسبهٔ بازه کامل نشد؛ بازهٔ کوتاه‌تری انتخاب کنید.'));};
        worker.postMessage({type:'analyze',id,start,end,directionSettings:directionSettings||{
          direction_neutral_pct:data.config.direction_neutral_pct,direction_body_min_share:data.config.direction_body_min_share,
          direction_wick_max_share:data.config.direction_wick_max_share}});
      });
    }
    function rangeBusy(busy){
      $('range-form').closest('section').setAttribute('aria-busy',String(busy));
      $('range-form').querySelectorAll('input,button').forEach(el=>el.disabled=busy);
      for(const id of ['direction-neutral','direction-body-min','apply-direction-definition'])$(id).disabled=busy;
    }
    function useData(next){
      data=next;source=data.source;globalThis.candleStudyData=data;
      if(data.selection){$('start-date').value=data.selection.start_date;$('end-date').value=data.selection.end_date;}
      $('month-year').innerHTML='<option value="all">همهٔ سال‌ها</option>'+data.dimensions.year.rows.map(row=>'<option value="'+row.key+'">'+row.key+'</option>').join('');
      state.page=0;state.dailyPage=0;historyOptions();methodology();refresh();
      if($('detail').open)$('detail').close();
      $('range-error').hidden=true;
      $('range-status').textContent='بازهٔ اعمال‌شده: '+isolate($('start-date').value)+' تا '+isolate($('end-date').value)+' (پایان شامل تمام روز) · '+format(data.overall.candles,0)+' کندل بررسی شد.';
    }
    async function applyRange(event){
      event.preventDefault();$('range-error').hidden=true;rangeBusy(true);
      $('range-status').textContent='در حال محاسبهٔ تمام آمار از کندل‌های بازهٔ انتخابی…';
      try{useData(await calculateRange($('start-date').value,$('end-date').value));}
      catch(error){$('range-error').textContent=error.message;$('range-error').hidden=false;
        $('range-status').textContent='بازه اعمال نشد؛ آمار زیر مربوط به آخرین بازهٔ موفق از '+activeDates().map(isolate).join(' تا ')+' است.';}
      finally{rangeBusy(false);}
    }
    async function applyDirectionDefinition(settings){
      rangeBusy(true);$('direction-settings-status').textContent='در حال محاسبهٔ جهت و ساختار از داده‌های بازهٔ اعمال‌شده…';
      try{useData(await calculateRange(...activeDates(),settings));$('direction-settings-status').textContent='تعریف جدید اعمال شد؛ تمام سهم‌ها، مقایسه‌ها و CSVها به‌روزرسانی شدند.';}
      catch(error){$('direction-settings-status').textContent=error.message;}
      finally{rangeBusy(false);}
    }
    function rangeSetup(){
      const rows=original.raw_candles?.rows;
      if(!rows?.length){$('range-form').hidden=true;$('range-note').textContent='برای انتخاب بازه، گزارش را با نسخهٔ جدید candle_study.py بسازید.';return;}
      const start=rows[0][0].slice(0,10),end=rows.at(-1)[0].slice(0,10);
      for(const id of ['start-date','end-date']){$(id).min=start;$(id).max=end;}
      $('start-date').value=original.selection?.start_date||start;$('end-date').value=original.selection?.end_date||end;
      $('range-note').textContent='تاریخ میلادی · '+isolate(config.timezone)+' · تاریخ پایان شامل تمام همان روز است. دادهٔ قابل انتخاب: '+isolate(start)+' تا '+isolate(end)+'؛ همهٔ جدول‌ها و خروجی‌ها از کندل‌های همین بازه محاسبه می‌شوند.';
      $('range-error').hidden=true;$('range-status').textContent='بازهٔ فعلی: '+activeDates().map(isolate).join(' تا ')+' · '+format(data.overall.candles,0)+' کندل بررسی شد.';
      $('range-form').onsubmit=applyRange;
      $('reset-range').onclick=()=>{$('start-date').value=start;$('end-date').value=end;
        const same=['direction_neutral_pct','direction_body_min_share','direction_wick_max_share'].every(key=>data.config[key]===original.config[key]);
        if(same)useData(original);else applyRange({preventDefault(){}});};
      $('save-report').onclick=async()=>{
        const snapshot=exportData(),dates=activeDates();rangeBusy(true);
        try{
          const compressed=new Uint8Array(await new Response(new Blob([JSON.stringify(snapshot)]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer());
          const chunks=[];for(let at=0;at<compressed.length;at+=32768)chunks.push(String.fromCharCode(...compressed.subarray(at,at+32768)));
          const documentCopy=document.documentElement.cloneNode(true);
          documentCopy.querySelector('#candle-data').textContent=btoa(chunks.join(''));
          documentCopy.querySelector('#detail').removeAttribute('open');
          documentCopy.querySelector('.range-panel').removeAttribute('aria-busy');
          documentCopy.querySelectorAll('#range-form input,#range-form button,#direction-neutral,#direction-body-min,#apply-direction-definition').forEach(el=>el.removeAttribute('disabled'));
          download('candle_report_'+dates.join('_')+'.html','<!doctype html>\n'+documentCopy.outerHTML,'text/html;charset=utf-8');
        }catch(error){$('range-error').textContent='ذخیرهٔ گزارش انجام نشد: '+error.message;$('range-error').hidden=false;}
        finally{rangeBusy(false);}
      };
    }
    const columns=[['candles','کندل',0],['days','روز',0],['months','ماه',0],['events','شارپ',0],['rate','نرخ شارپ %',2],
      ['mean_range_pct','دامنهٔ متوسط %',3],['median_range_pct','میانهٔ دامنه %',3],['p90_range_pct','P90 دامنه %',3],
      ['p99_range_pct','P99 دامنه %',3],['max_range_pct','بیشترین دامنه %',3],['mean_body_pct','بدنهٔ متوسط %',3],
      ['mean_body_share_pct','سهم بدنه %',2],['up_candles','صعودی',0],['down_candles','نزولی',0],
      ['mean_upper_wick_pct','سایهٔ بالا %',3],['mean_lower_wick_pct','سایهٔ پایین %',3],['mean_volume','حجم متوسط',2]];
    function groupTable(rows,extra=false){
      const keys=extra?columns:columns.slice(0,12);
      return table(['گروه زمانی',...keys.map(([,label])=>label)],rows.map(row=>[
        '<button data-group="'+escape(row.key)+'">'+L(row.label)+'</button> '+badge(row),
        ...keys.map(([key,,digits])=>N(metric(row,key,state.rule),digits))]));
    }
    function bindGroups(id,rows,dimension){
      $(id).querySelectorAll('[data-group]').forEach(button=>button.onclick=()=>{
        const row=rows.find(r=>r.key===button.dataset.group);showDetail(row,dimension==='full_hour'?60:15);
        if(data.monthly_history.dimensions[dimension])selectHistory(dimension,row.key);
      });
    }
    function barChart(rows,key='rate',titleForRow){
      if(!rows.length)return '<div class="empty-state">دادهٔ کامل برای این مقایسه موجود نیست.</div>';
      const width=1100,height=260,left=48,bottom=198,top=18,max=Math.max(...rows.map(row=>metric(row,key,state.rule)||0),.001)*1.12;
      const step=(width-left-12)/rows.length,bw=Math.min(70,step*.62);
      let svg='<svg viewBox="0 0 '+width+' '+height+'" role="img" aria-label="مقایسهٔ گروه‌های زمانی">';
      for(let i=0;i<4;i++){const y=bottom-(bottom-top)*i/3;svg+='<line class="axis" x1="'+left+'" x2="1090" y1="'+y+'" y2="'+y+'"/><text x="41" y="'+(y+4)+'" text-anchor="end">'+format(max*i/3,1)+'</text>';}
      rows.forEach((row,i)=>{const value=metric(row,key,state.rule),x=left+(i+.5)*step,h=(value||0)/max*(bottom-top);
        svg+='<rect x="'+(x-bw/2)+'" y="'+(bottom-h)+'" width="'+bw+'" height="'+h+'" fill="#209d97"><title>'+(titleForRow?escape(titleForRow(row)):escape(row.label)+' | '+format(value)+'% | '+count(row,state.rule)+' / '+row.candles)+'</title></rect>';
        const label=row.values.weekday!==undefined?days[row.values.weekday]:row.values.hour!==undefined?String(row.values.hour).padStart(2,'0'):row.label;
        svg+='<text x="'+x+'" y="222" text-anchor="middle">'+escape(label)+'</text>';
        if(rows.length<=24)svg+='<text x="'+x+'" y="'+Math.max(12,bottom-h-8)+'" text-anchor="middle">'+format(value,1)+'</text>';
      });return svg+'</svg>';
    }
    function overview(){
      const rule=findRule(),m=data.overall;
      $('context').innerHTML=[source.start_local.slice(0,16)+' → '+source.end_exclusive_local.slice(0,16),
        'تقویم میلادی · '+config.timezone,'کندل ۱۵ دقیقه‌ای',format(m.months,0)+' ماه · '+format(m.days,0)+' روز'].map(text=>'<span><bdi dir="auto">'+escape(text)+'</bdi></span>').join('');
      $('rule-note').textContent=rule.key==='range_p90'?'آستانهٔ همین بازه: '+format(rule.threshold,5)+'٪؛ آستانه در تمام گروه‌ها یکسان است.':rule.label+'؛ همین تعریف در تمام ماه‌ها، روزها و ساعت‌ها اعمال می‌شود.';
      const cards=[['کندل مشاهده‌شده',m.candles,0,'هر کندل = ۱۵ دقیقه'],['حرکت شارپ',count(m,state.rule),0,rule.label],
        ['نرخ شارپ',rate(m,state.rule),2,'درصد کندل‌های مشاهده‌شده'],['دامنهٔ متوسط',m.mean_range_pct,3,'درصد قیمت ابتدای کندل'],
        ['بدنهٔ متوسط',m.mean_body_pct,3,'درصد قیمت ابتدای کندل'],['ماه دارای داده',m.months,0,format(m.days,0)+' روز مشاهده']];
      $('kpis').innerHTML=cards.map(([label,value,digits,note])=>'<div class="kpi"><label>'+label+'</label><strong>'+format(value,digits)+'</strong><small>'+escape(note)+'</small></div>').join('');
      const best=dimension=>orderRows(data.dimensions[dimension].rows,'rate',state.rule)[0];
      const half=best('half'),weekday=best('weekday'),hour=best('hour'),slot=best('slot');
      const answer=(title,row,dimension)=>'<article class="answer"><h3>'+title+'</h3><strong>'+ (row?L(row.label):'داده موجود نیست')+'</strong><p>'+(row?N(rate(row,state.rule))+'٪ شارپ · '+N(count(row,state.rule),0)+' از '+N(row.candles,0)+' کندل<br>دامنهٔ متوسط: '+N(row.mean_range_pct,3)+'٪ '+badge(row)+(data.dimensions[dimension].rows.length===1?'<br>فقط همین گروه در بازه مشاهده شده است.':''):'')+'</p></article>';
      $('answers-grid').innerHTML=answer('نیمهٔ دارای نرخ شارپ بیشتر',half,'half')+answer('روز هفته با نرخ بالاتر',weekday,'weekday')+answer('ساعتِ شروع با نرخ بالاتر',hour,'hour')+answer('بازهٔ دقیق با نرخ بالاتر',slot,'slot');
      const notes=[];
      if(source.missing_candles)notes.push(format(source.missing_candles,0)+' کندل در فاصله‌های ورودی موجود نیست؛ هیچ کندلی با قیمت فرضی پر نشده است.');
      if(source.early_close_timestamps)notes.push(format(source.early_close_timestamps,0)+' زمان پایان غیرمعمول در CSV ثبت شده است؛ قیمت و زمان شروع ردیف‌ها همان دادهٔ ورودی‌اند.');
      $('quality-notice').innerHTML=notes.map(text=>'<p class="notice">'+escape(text)+'</p>').join('');
      $('footer-context').textContent='Gregorian / '+config.timezone+' · '+source.path;
      const summary=data.period_summary;
      if(summary){$('period-summary').hidden=false;$('period-summary').textContent='در این بازه، قیمت از '+format(summary.open)+' به '+format(summary.close)+' رسید؛ تغییر خالص '+format(summary.change_pct)+'٪. بالاترین قیمت '+format(summary.high)+' و پایین‌ترین قیمت '+format(summary.low)+' بود. '+format(m.up_candles,0)+' کندل صعودی، '+format(m.down_candles,0)+' کندل نزولی و '+format(m.flat_candles,0)+' کندل بدون تغییر ثبت شد.';}
      else $('period-summary').hidden=true;
    }
    function months(){
      if(![...$('month-year').options].some(option=>option.value===state.monthYear))state.monthYear='all';$('month-year').value=state.monthYear;
      const halves=data.dimensions.half.rows;
      $('half-cards').innerHTML=halves.map(row=>'<article class="panel half"><h3>'+L(row.label)+'</h3><div class="big">'+format(rate(row,state.rule))+'%</div><div class="muted">نرخ کندل‌های شارپ</div><div class="stats">'+[['تعداد شارپ',count(row,state.rule),0],['کل کندل',row.candles,0],['دامنهٔ متوسط %',row.mean_range_pct,3],['روز مشاهده',row.days,0]].map(([label,value,digits])=>'<div><label>'+label+'</label><strong>'+N(value,digits)+'</strong></div>').join('')+'</div></article>').join('');
      const paired=data.paired_halves[state.rule];
      $('paired-summary').textContent='از '+paired.months+' ماهِ دارای هر دو نیمهٔ کامل: نیمهٔ اول در '+paired.first_higher+' ماه، نیمهٔ دوم در '+paired.second_higher+' ماه و نرخ برابر در '+paired.ties+' ماه. معیار: نرخ حرکت شارپ.';
      const year=$('month-year').value,byMonth=new Map();
      for(const row of data.dimensions.month_half.rows){const month=row.values.month;if(year!=='all'&&!month.startsWith(year))continue;if(!byMonth.has(month))byMonth.set(month,{});byMonth.get(month)[row.values.half]=row;}
      const rows=[...byMonth].map(([month,items])=>({month,a:items[1],b:items[2]}));
      $('month-table').innerHTML=table(['ماه','پوشش هر دو نیمه','اول: شارپ از کل','اول: نرخ %','اول: دامنه %','اول: بدنه %','دوم: شارپ از کل','دوم: نرخ %','دوم: دامنه %','دوم: بدنه %','اختلاف نرخ؛ واحد درصد','نرخ بالاتر'],rows.map(({month,a,b})=>{
        const delta=finite(rate(a,state.rule))&&finite(rate(b,state.rule))?rate(a,state.rule)-rate(b,state.rule):null;
        return [escape(month),'<span class="badge">'+(a?.complete&&b?.complete?'کامل':'ناقص')+'</span>',N(count(a,state.rule),0)+' از '+N(a?.candles,0),N(rate(a,state.rule)),N(a?.mean_range_pct,3),N(a?.mean_body_pct,3),N(count(b,state.rule),0)+' از '+N(b?.candles,0),N(rate(b,state.rule)),N(b?.mean_range_pct,3),N(b?.mean_body_pct,3),N(delta),!finite(delta)?'—':Math.abs(delta)<=1e-12?'برابر':delta>0?'نیمهٔ اول':'نیمهٔ دوم'];
      }));
      const w=1100,left=48,bottom=205,top=18,step=(w-left-10)/Math.max(1,rows.length),max=Math.max(...rows.flatMap(r=>[rate(r.a,state.rule)||0,rate(r.b,state.rule)||0]),.001)*1.1;
      let svg='<svg viewBox="0 0 1100 260" role="img" aria-label="نرخ شارپ در دو نیمهٔ هر ماه">';
      for(let i=0;i<4;i++){const y=bottom-(bottom-top)*i/3;svg+='<line class="axis" x1="48" x2="1090" y1="'+y+'" y2="'+y+'"/><text x="40" y="'+(y+4)+'" text-anchor="end">'+format(max*i/3,1)+'</text>';}
      rows.forEach((r,i)=>{for(const [j,row] of [r.a,r.b].entries())if(row){const value=rate(row,state.rule)||0,h=value/max*(bottom-top);svg+='<rect x="'+(left+i*step+step*(.12+j*.36))+'" y="'+(bottom-h)+'" width="'+Math.max(1,step*.31)+'" height="'+h+'" fill="'+(j===0?'#209d97':'#85a7bb')+'" opacity="'+(row.complete?1:.4)+'"><title>'+escape(r.month)+' | '+(j+1)+' | '+format(value)+'%</title></rect>';}
        if(i%Math.max(1,Math.ceil(rows.length/12))===0)svg+='<text x="'+(left+(i+.5)*step)+'" y="233" text-anchor="middle">'+escape(r.month)+'</text>';});
      $('month-chart').innerHTML=svg+'</svg><p class="caption">فیروزه‌ای: نیمهٔ اول · آبی: نیمهٔ دوم · کم‌رنگ: پوشش ناقص</p>';
    }
    const dailyRate=profile=>profile.sample_days>0&&profile['daily_events_'+state.dayThreshold]!==null?profile['daily_events_'+state.dayThreshold]/profile.sample_days*100:null;
    const dailyScore=profile=>state.dailyMetric==='daily_rate'?dailyRate(profile):state.dailyMetric==='intraday_rate'?rate(profile,state.rule):profile[state.dailyMetric];
    const directionBadge=change=>{const key=globalThis.CandleDirection.classify(change,data.config.direction_neutral_pct);return '<span class="dir-'+key+'">'+({up:'صعودی',down:'نزولی',neutral:'خنثی'}[key])+'</span>';};
    const dailyHeaders=['تاریخ','روز ماه','روز هفته','پوشش','جهت','Open روز','High روز','Low روز','Close روز','دامنهٔ روز %','بدنهٔ روز %','تغییر خالص روز %','سهم بدنه %','شارپ ۱۵ دقیقه‌ای %','کندل مشاهده‌شده','حجم روز','رتبهٔ دامنه در ماه کامل'];
    function dailyCells(row){return ['<button data-date="'+escape(row.key)+'">'+escape(row.key)+'</button>',N(row.values.day,0),days[row.values.weekday],badge(row),directionBadge(row.day_return_pct),
      N(row.daily_open),N(row.daily_high),N(row.daily_low),N(row.daily_close),N(row.day_range_pct,3),N(row.day_body_pct,3),N(row.day_return_pct,3),
      N(row.day_body_share_pct),N(rate(row,state.rule)),N(row.candles,0)+' از '+N(row.expected_candles,0),N(row.daily_volume),
      row.month_reference_complete?N(row.month_day_rank,0)+' از '+N(row.month_reference_days,0):'—'];}
    function bindDates(id){$(id).querySelectorAll('[data-date]').forEach(button=>button.onclick=()=>showDetail(data.daily.find(row=>row.key===button.dataset.date)));}
    function dayHistory(){
      const rows=data.daily.filter(row=>row.values.day===state.dayHistory),selected=rows.filter(row=>state.dailyMode==='observed'||row.complete);
      const profile=data.daily_study.profiles[state.dailyMode].find(row=>row.day===state.dayHistory);
      $('day-history-note').textContent='روز '+state.dayHistory+' ماه: '+rows.length+' مشاهده؛ '+rows.filter(row=>row.complete).length+' روز کامل. خط روند بر اساس '+(state.dailyMode==='complete'?'روزهای کامل':'همهٔ روزهای مشاهده‌شده')+' است. جدول، تمام مشاهدات همین شمارهٔ روز را با OHLC واقعی نشان می‌دهد.'+(profile?.sample_days?' میانگین دامنه: '+format(profile.mean_day_range_pct,3)+'٪.':'');
      const chartRows=selected.map(row=>({month:row.values.month,range:row.day_range_pct,body:row.day_body_pct}));
      $('day-history-range').innerHTML=chartRows.length?lineChart(chartRows,'range'):'<p class="empty-state">نمونه‌ای با پوشش انتخابی موجود نیست.</p>';
      $('day-history-body').innerHTML=chartRows.length?lineChart(chartRows,'body'):'';
      $('day-history-table').innerHTML=table(dailyHeaders,rows.map(dailyCells));bindDates('day-history-table');
    }
    function dailyTable(){
      const months=data.dimensions.month.rows.map(row=>row.key);
      if(state.dailyMonth!=='all'&&!months.includes(state.dailyMonth))state.dailyMonth=months.at(-1);
      $('daily-month').innerHTML='<option value="all">همهٔ ماه‌ها</option>'+months.map(month=>'<option value="'+month+'">'+month+'</option>').join('');$('daily-month').value=state.dailyMonth;
      const rows=data.daily.filter(row=>state.dailyMonth==='all'||row.values.month===state.dailyMonth),pages=Math.max(1,Math.ceil(rows.length/60));
      state.dailyPage=Math.min(state.dailyPage,pages-1);
      $('daily-ohlc-table').innerHTML=table(dailyHeaders,rows.slice(state.dailyPage*60,(state.dailyPage+1)*60).map(dailyCells));bindDates('daily-ohlc-table');
      $('daily-row-count').textContent=format(rows.length,0)+' روز';$('daily-page-label').textContent=(state.dailyPage+1)+' / '+pages;
      $('daily-prev').disabled=state.dailyPage===0;$('daily-next').disabled=state.dailyPage===pages-1;
    }
    function monthdayHeatmap(){
      const lookup=new Map(data.daily.map(row=>[row.key,row])),heatMetric=state.dayHeatMetric;
      const score=row=>heatMetric==='intraday_rate'?rate(row,state.rule):row[heatMetric];
      const values=data.daily.map(row=>score(row)).filter(finite).sort((a,b)=>a-b),at=(values.length-1)*.95;
      const maximum=Math.max(values.length?values[Math.floor(at)]+(values[Math.ceil(at)]-values[Math.floor(at)])*(at-Math.floor(at)):.001,.001);
      let html='<span class="monthday-header">ماه / روز</span>'+Array.from({length:31},(_,i)=>'<span class="monthday-header">'+(i+1)+'</span>').join('');
      for(const month of [...data.dimensions.month.rows].reverse()){
        html+='<span class="monthday-month">'+escape(month.key)+'</span>';
        const [year,number]=month.key.split('-').map(Number),last=new Date(Date.UTC(year,number,0)).getUTCDate();
        for(let day=1;day<=31;day++){
          const date=month.key+'-'+String(day).padStart(2,'0'),row=lookup.get(date);
          if(day>last){html+='<span class="monthday-cell nonexistent" title="این روز در این ماه وجود ندارد">—</span>';continue;}
          if(!row){html+='<span class="monthday-cell empty" title="'+date+'؛ داده‌ای در بازهٔ انتخابی نیست"></span>';continue;}
          const value=score(row),intensity=Math.min((value||0)/maximum,1),title=date+' | دامنهٔ روز '+format(row.day_range_pct,3)+'٪ | بدنه '+format(row.day_body_pct,3)+'٪ | '+(row.complete?'روز کامل':'روز ناقص');
          html+='<button class="monthday-cell'+(row.complete?'':' limited')+'" data-daily="'+date+'" style="background:hsl(174 47% '+(95-intensity*66)+'%);color:'+(intensity>.68?'#fff':'#143c40')+'" title="'+escape(title)+'" aria-label="'+escape(title)+'">'+format(value,1)+'</button>';
        }
      }
      $('monthday-grid').innerHTML=html;
      let scaleNote=$('day-heat-note');if(!scaleNote){scaleNote=document.createElement('p');scaleNote.id='day-heat-note';scaleNote.className='caption';$('monthday-grid').parentElement.after(scaleNote);}
      scaleNote.textContent='طیف رنگ از صفر تا صدک ۹۵ همین معیار ('+format(maximum,3)+'٪) است؛ مقادیر بزرگ‌تر با پررنگ‌ترین رنگ نمایش داده می‌شوند. اعداد، OHLC و رتبه‌بندی بدون برش یا تغییر حفظ می‌شوند.';
      $('monthday-grid').querySelectorAll('[data-daily]').forEach(button=>button.onclick=()=>{
        const row=lookup.get(button.dataset.daily);state.dayHistory=row.values.day;state.dailyMonth=row.values.month;state.dailyPage=0;
        $('day-history-select').value=String(state.dayHistory);dayHistory();dailyTable();showDetail(row);
      });
    }
    function dailyStudy(){
      const study=data.daily_study;if(!study){$('monthdays').hidden=true;$('daily-ohlc').hidden=true;return;}
      $('monthdays').hidden=false;$('daily-ohlc').hidden=false;
      $('day-metric').value=state.dailyMetric;$('day-sample').value=state.dailyMode;
      $('day-threshold').querySelector('[value="p90"]').disabled=study.percentile90_range_pct===null;
      if(state.dayThreshold==='p90'&&study.percentile90_range_pct===null)state.dayThreshold='2';
      $('day-threshold').value=state.dayThreshold;$('day-heat-metric').value=state.dayHeatMetric;
      const profiles=study.profiles[state.dailyMode],ordered=orderRows(profiles.map(row=>({...row,_score:dailyScore(row)})),'_score',state.rule);
      let previousScore=null,previousRank=0;
      ordered.forEach((row,i)=>{row._rank=finite(row._score)?(previousScore!==null&&Math.abs(row._score-previousScore)<=1e-12?previousRank:i+1):null;previousScore=row._score;previousRank=row._rank;});
      const ranked=ordered.filter(row=>row.sample_days>0&&finite(row._score));
      const metricName=$('day-metric').selectedOptions[0].textContent;
      $('day-insight').textContent=ranked.length?'در این بازه، بالاترین مقدار «'+metricName+'» مربوط به '+ranked.slice(0,3).map(row=>'روز '+row.day+' ('+format(row._score,3)+'٪؛ '+row.sample_days+' نمونه)').join('، ')+' است. این رتبه‌بندی فقط مربوط به همین بازه و معیار انتخابی است.':'برای این معیار، روز قابل مقایسه‌ای در بازه وجود ندارد؛ پوشش نمونه را بررسی کنید.';
      if(ranked.length>1&&Math.abs(ranked[0]._score-ranked.at(-1)._score)<=1e-12)$('day-insight').textContent='تمام شماره‌روزهای دارای نمونه، در معیار «'+metricName+'» برابرند: '+format(ranked[0]._score,3)+'٪. در این معیار روز برتری وجود ندارد.';
      let review=$('day-data-review');if(!review){review=document.createElement('div');review.id='day-data-review';$('day-insight').after(review);}
      const flagged=study.quality_review.days;
      review.innerHTML=flagged.length?'<p class="notice">'+flagged.length+' روز با دامنهٔ حداقل '+study.quality_review.range_threshold_pct+'٪ برای بازبینی ورودی مشخص شده است. '+flagged.slice(0,3).map(row=>'<button data-review="'+escape(row.date)+'"><bdi dir="ltr">'+escape(row.date)+'</bdi></button>: دامنه '+N(row.range_pct,2)+'٪، Open '+N(row.open)+' و High '+N(row.high)).join('؛ ')+' . این مقادیر در آمار حفظ شده‌اند؛ میانه برای دیدن رفتار معمول، تأثیر کمتری از یک مقدار بسیار بزرگ می‌گیرد.</p>':'';
      review.querySelectorAll('[data-review]').forEach(button=>button.onclick=()=>showDetail(data.daily.find(row=>row.key===button.dataset.review)));
      $('day-sample-note').textContent=study.complete_days+' روز کامل و '+study.incomplete_days+' روز ناقص در بازه وجود دارد. روزهای ۲۹ تا ۳۱ فقط در ماه‌هایی که وجود دارند نمونه دارند. «روز شارپ» از OHLC کل روز سنجیده می‌شود؛ تعریف فعلی '+(state.dayThreshold==='p90'?'صدک ۹۰ روزهای کامل با آستانهٔ '+format(study.percentile90_range_pct,3)+'٪': 'دامنه حداقل '+state.dayThreshold+'٪')+' است. «شارپ ۱۵ دقیقه‌ای» از تعریف بالای گزارش پیروی می‌کند. مقایسه با میانهٔ همان ماه فقط در '+study.complete_reference_months+' ماه با دادهٔ کامل انجام می‌شود.';
      $('day-chart').innerHTML=barChart([...profiles].filter(row=>row.sample_days>0&&finite(dailyScore(row))).sort((a,b)=>a.day-b.day).map(row=>({...row,label:String(row.day),values:{day:row.day},_score:dailyScore(row)})),'_score',row=>'روز '+row.day+' | '+format(row._score,3)+'٪ | '+row.sample_days+' روز');
      let averages=$('day-mean-shapes');if(!averages){averages=document.createElement('div');averages.id='day-mean-shapes';$('day-chart').after(averages);}
      averages.innerHTML='<h3>کندل میانگین هر شمارهٔ روز؛ Open = 100</h3><p class="caption">قیمت‌های هر روز نسبت به Open همان روز با مبنای ۱۰۰ میانگین گرفته شده‌اند؛ این نمودار شکل متوسط بدنه و سایه‌ها را نشان می‌دهد.</p><div class="chart">'+globalThis.CandleHoursView.meanCandles(profiles,profiles.map(row=>String(row.day)))+'</div>';
      $('day-profile-table').innerHTML=table(['رتبه','روز ماه','نمونه / مشاهده','روز ناقص','ماه نمونه','میانگین دامنهٔ روز %','میانه %','P90 دامنه %','بیشترین دامنه %','بدنهٔ متوسط روز %','سهم بدنه %','نرخ روز شارپ %','Close>Open روز %','تغییر خالص متوسط %','شارپ ۱۵ دقیقه‌ای %','بالاتر از میانهٔ همان ماه %','ماه‌های مرجع','بزرگ‌ترین دامنهٔ ماه %'],ordered.map((row,i)=>[
        N(row._rank,0),'<button data-day="'+row.day+'">روز '+row.day+'</button> '+(row.sufficient?'':'<span class="badge limited">نمونه محدود</span>'),
        N(row.sample_days,0)+' از '+N(row.observed_days,0),N(row.incomplete_days,0),N(row.sample_months,0),N(row.mean_day_range_pct,3),N(row.median_day_range_pct,3),N(row.p90_day_range_pct,3),N(row.max_day_range_pct,3),N(row.mean_day_body_pct,3),N(row.mean_day_body_share_pct),N(dailyRate(row)),N(row.up_rate_pct),N(row.mean_day_return_pct,3),N(rate(row,state.rule)),N(row.above_month_median_rate_pct),N(row.reference_months,0),N(row.month_win_rate_pct)]));
      const dayNumbers=[...new Set(data.daily.map(row=>row.values.day))].sort((a,b)=>a-b);
      if(!dayNumbers.includes(state.dayHistory))state.dayHistory=dayNumbers[0];
      $('day-history-select').innerHTML=dayNumbers.map(day=>'<option value="'+day+'">روز '+day+' ماه</option>').join('');$('day-history-select').value=String(state.dayHistory);
      $('day-profile-table').querySelectorAll('[data-day]').forEach(button=>button.onclick=()=>{state.dayHistory=Number(button.dataset.day);$('day-history-select').value=String(state.dayHistory);dayHistory();$('day-occurrences').scrollIntoView({behavior:'smooth',block:'start'});});
      monthdayHeatmap();dayHistory();dailyTable();
    }
    function weekdays(){const rows=data.dimensions.weekday.rows;$('weekday-chart').innerHTML=barChart(rows);$('weekday-table').innerHTML=groupTable(rows);bindGroups('weekday-table',rows,'weekday');}
    function hours(){
      $('hour-mode').value=state.legacyHourMode;
      const full=$('hour-mode').value==='full',rows=full?data.hourly_candles.rows:data.dimensions.hour.rows;
      $('hour-note').textContent=full?'هر مشاهده یک ساعت کامل است: Open اولین کندل، High بیشینه، Low کمینه و Close آخرین کندل از ۴ کندل ۱۵ دقیقه‌ای. تعداد ساعت کامل: '+format(data.hourly_candles.candles,0)+'؛ ساعت ناقص حذف‌شده: '+data.hourly_candles.incomplete_hours+(state.rule==='range_p90'?'؛ آستانهٔ صدک۹۰ ساعت‌ها: '+format(data.hourly_candles.percentile90_range_pct,5)+'٪.':'؛ آستانهٔ درصدی انتخاب‌شده روی دامنه/بدنهٔ خود ساعت اعمال می‌شود.'):
        'ساعت 01 شامل کندل‌های 01:00، 01:15، 01:30 و 01:45 در همهٔ روزهاست. هر مشاهده همچنان یک کندل ۱۵ دقیقه‌ای است.';
      $('hour-chart').innerHTML=barChart(rows);$('hour-table').innerHTML=groupTable(rows);bindGroups('hour-table',rows,full?'full_hour':'hour');
    }
    function slots(){
      $('heat-metric').value=state.heatMetric;
      const rows=orderRows(data.dimensions.slot.rows,'rate',state.rule);
      $('slot-table').innerHTML=groupTable(rows);bindGroups('slot-table',rows,'slot');
      const heatKey=$('heat-metric').value,lookup=new Map(data.dimensions.weekday_slot.rows.map(row=>[row.key,row]));
      const max=Math.max(...[...lookup.values()].map(row=>metric(row,heatKey,state.rule)||0),.001);
      let html='<span></span>';
      for(let slot=0;slot<1440;slot+=15)html+='<span class="heat-label">'+(slot%60===0?String(slot/60).padStart(2,'0'):'')+'</span>';
      for(let day=0;day<7;day++){html+='<span class="heat-label heat-day">'+days[day]+'</span>';for(let slot=0;slot<1440;slot+=15){
        const row=lookup.get(day+'|'+slot),value=row?metric(row,heatKey,state.rule):null;
        const title=row?row.label+' | '+format(value,3)+'% | '+count(row,state.rule)+' شارپ / '+row.candles+' کندل':'داده موجود نیست';
        html+='<button class="heat-cell'+(!row?' empty':'')+(row&&!row.sufficient?' limited':'')+'" data-cell="'+day+'|'+slot+'" style="background:hsl(174 47% '+(95-(value||0)/max*66)+'%)" title="'+escape(title)+'" aria-label="'+escape(title)+'"'+(!row?' disabled':'')+'></button>';
      }}
      $('heatmap').innerHTML=html;$('heat-note').textContent=config.timezone+' · '+findRule().label;
      $('heatmap').querySelectorAll('[data-cell]').forEach(button=>button.onclick=()=>{selectHistory('weekday_slot',button.dataset.cell);$('history').scrollIntoView({behavior:'smooth',block:'start'});});
    }
    function calendar(){
      $('calendar-limit').value=state.calendarLimit;
      let weeks=[...data.dimensions.week.rows].reverse();const limit=$('calendar-limit').value;if(limit!=='all')weeks=weeks.slice(0,Number(limit));
      const lookup=new Map(data.daily.map(row=>[row.values.week+'|'+row.values.weekday,row]));
      const selectedDays=data.daily.filter(row=>weeks.some(w=>w.key===row.values.week));const max=Math.max(...selectedDays.map(row=>rate(row,state.rule)||0),.001);
      $('calendar-table').innerHTML=table(['شروع هفته',...days,'کل هفته'],weeks.map(week=>{
        const cells=[escape(week.key)+'<br>'+badge(week)];
        for(let day=0;day<7;day++){const row=lookup.get(week.key+'|'+day);cells.push(row?'<button class="calendar-day" data-date="'+escape(row.key)+'" style="background:color-mix(in srgb,#159b96 '+Math.round(5+(rate(row,state.rule)||0)/max*25)+'%,var(--panel))"><small>'+escape(row.key.slice(5))+(row.complete?'':' · ناقص')+'</small><strong>'+N(rate(row,state.rule))+'%</strong><small>'+N(count(row,state.rule),0)+' شارپ / '+N(row.candles,0)+' کندل</small></button>':'<span class="muted">داده ندارد</span>');}
        cells.push('<b>'+N(rate(week,state.rule))+'%</b><br>'+N(count(week,state.rule),0)+' از '+N(week.candles,0));return cells;
      }));
      $('calendar-table').querySelectorAll('[data-date]').forEach(button=>button.onclick=()=>showDetail(data.daily.find(row=>row.key===button.dataset.date)));
    }
    function explorer(){
      $('dimension').value=state.dimension;$('sort').value=state.sort;$('sample').value=state.covered?'covered':'all';$('search').value=state.search;
      visibleRows=data.dimensions[state.dimension].rows.filter(row=>(!state.covered||row.sufficient)&&normalize(row.label).includes(normalize(state.search)));
      visibleRows=orderRows(visibleRows,state.sort,state.rule,state.ascending);
      const pages=Math.max(1,Math.ceil(visibleRows.length/60));state.page=Math.min(state.page,pages-1);
      const rows=visibleRows.slice(state.page*60,(state.page+1)*60);
      $('explorer-table').innerHTML=table(['گروه زمانی',...columns.map(([key,label])=>'<button data-sort="'+key+'">'+label+(state.sort===key?(state.ascending?' ↑':' ↓'):'')+'</button>')],rows.map(row=>['<button data-group="'+escape(row.key)+'">'+L(row.label)+'</button> '+badge(row),...columns.map(([key,,digits])=>N(metric(row,key,state.rule),digits))]));
      if(!rows.length)$('explorer-table').innerHTML='<tbody><tr><td class="empty-state">گروهی با این فیلتر پیدا نشد.</td></tr></tbody>';
      bindGroups('explorer-table',rows,state.dimension);
      $('explorer-table').querySelectorAll('[data-sort]').forEach(button=>button.onclick=()=>{const key=button.dataset.sort;state.ascending=state.sort===key?!state.ascending:false;state.sort=key;state.page=0;explorer();});
      $('row-count').textContent=format(visibleRows.length,0)+' گروه';$('page-label').textContent=(state.page+1)+' / '+pages;
      $('prev').disabled=state.page===0;$('next').disabled=state.page===pages-1;
    }
    function selectHistory(dimension,key){
      state.historyDimension=dimension;state.historyKey=key;$('history-dimension').value=dimension;historyOptions();history();
    }
    function historyOptions(){
      const rows=data.dimensions[state.historyDimension].rows;
      if(!rows.some(row=>row.key===state.historyKey))state.historyKey=rows[0]?.key;
      $('history-group').innerHTML=rows.map(row=>'<option value="'+escape(row.key)+'">'+optionLabel(row.label)+'</option>').join('');$('history-group').value=state.historyKey;
    }
    function lineChart(rows,key){
      const width=650,left=48,bottom=200,top=18,max=Math.max(...rows.map(row=>row[key]||0),.001)*1.1;
      let svg='<svg viewBox="0 0 650 255" role="img" aria-label="سابقهٔ ماهانه">';
      for(let i=0;i<4;i++){const y=bottom-(bottom-top)*i/3;svg+='<line class="axis" x1="48" x2="640" y1="'+y+'" y2="'+y+'"/><text x="40" y="'+(y+4)+'" text-anchor="end">'+format(max*i/3,2)+'</text>';}
      let path='';const step=(width-left-15)/Math.max(1,rows.length-1);
      rows.forEach((row,i)=>{const x=left+i*step,y=bottom-(row[key]||0)/max*(bottom-top),previous=rows[i-1];
        const monthCode=s=>Number(s.slice(0,4))*12+Number(s.slice(5));const contiguous=i>0&&monthCode(row.month)-monthCode(previous.month)===1;
        path+=(contiguous?'L':'M')+x.toFixed(2)+','+y.toFixed(2);
        svg+='<circle cx="'+x+'" cy="'+y+'" r="2.5" fill="#159b97"><title>'+escape(row.month)+' | '+format(row[key],3)+'%</title></circle>';
        if(i%Math.max(1,Math.ceil(rows.length/7))===0)svg+='<text x="'+x+'" y="230" text-anchor="middle">'+escape(row.month)+'</text>';
      });return svg+'<path class="line" d="'+path+'"/></svg>';
    }
    function history(){
      const profiles=data.monthly_history,sourceRows=profiles.dimensions[state.historyDimension]?.[state.historyKey]||[];
      const rows=sourceRows.map(values=>{const row=Object.fromEntries(profiles.columns.map((key,i)=>[key,values[i]]));row.rate=rate(row,state.rule);return row;});
      const group=data.dimensions[state.historyDimension].rows.find(row=>row.key===state.historyKey);
      $('history-title').innerHTML=L(group?.label||'—')+' <span class="badge">'+escape(findRule().label)+'</span>';
      const total=rows.reduce((sum,row)=>sum+row.candles,0),events=rows.reduce((sum,row)=>sum+count(row,state.rule),0);
      const rates=rows.map(row=>row.rate),lower=rates.length?Math.min(...rates):null,upper=rates.length?Math.max(...rates):null;
      $('history-kpis').innerHTML=[['ماه مشاهده',rows.length,0],['نرخ کلِ گروه %',total?events/total*100:null,2],['کمترین نرخ ماهانه %',lower,2],['بیشترین نرخ ماهانه %',upper,2]].map(([label,value,digits])=>'<div class="kpi"><label>'+label+'</label><strong>'+format(value,digits)+'</strong></div>').join('');
      $('history-rate').innerHTML=lineChart(rows,'rate');$('history-range').innerHTML=lineChart(rows,'mean_range_pct');
      const coverage=new Map(data.dimensions.month.rows.map(row=>[row.key,row.complete]));
      $('history-table').innerHTML=table(['ماه','پوشش ماه','کندل و روز','تعداد شارپ','نرخ شارپ %','دامنهٔ متوسط %','بدنهٔ متوسط %','سهم بدنه %','جهت کندل‌ها'],rows.map(row=>[escape(row.month),'<span class="badge">'+(coverage.get(row.month)?'کامل':'ناقص')+'</span>',N(row.candles,0)+' کندل · '+N(row.days,0)+' روز',N(count(row,state.rule),0),N(row.rate),N(row.mean_range_pct,3),N(row.mean_body_pct,3),N(row.mean_body_share_pct),N(row.up_candles,0)+' صعودی · '+N(row.down_candles,0)+' نزولی']));
    }
    function methodology(){
      $('definitions').innerHTML='<ul class="definitions"><li><b>دامنهٔ درصدی کندل</b><br><code>(High − Low) / Open × 100</code><br>شدت حرکت داخل همان کندل، مستقل از سطح اسمی قیمت.</li><li><b>بدنهٔ درصدی کندل</b><br><code>|Close − Open| / Open × 100</code><br>بزرگی حرکت بین شروع و پایان؛ سهم بدنه از دامنه و سایه‌ها هم ثبت شده‌اند.</li><li><b>نرخ شارپ</b><br><code>Sharp candles / Observed candles × 100</code><br>تعریف انتخابی در تمام گروه‌های ۱۵ دقیقه‌ای یکسان است. کندل گمشده در مخرج قرار نمی‌گیرد.</li><li><b>مرز دو نیمه</b><br>۱ تا ۱۵؛ سپس ۱۶ تا آخر همان ماه. روز ۱۵ فقط یک‌بار حساب می‌شود و روز ۳۱ در نیمهٔ دوم است.</li><li><b>صدک ۹۰</b><br>از دامنهٔ کل بازه محاسبه می‌شود؛ در تساوی، کندل وارد شمارش می‌شود. کندل کاملاً تخت شارپ نیست. این نرخ به علت تساوی ممکن است دقیقاً ده درصد نباشد.</li><li><b>مرجع ساعت و تقویم</b><br>'+escape(config.timezone)+' · میلادی. انتساب بر اساس زمان شروع کندل است؛ انتهای بازه انحصاری است.</li><li><b>پوشش نمونه</b><br>برای گروه‌های تکرارشونده: '+config.minimum_candles+' کندل، '+config.minimum_days+' روز و '+config.minimum_months+' ماه. برای یک دورهٔ مشخص، پوشش همان دوره ملاک است. برچسب پوشش، تضمین تکرار الگو نیست.</li><li><b>حدود برداشت</b><br>رتبهٔ بالاتر یعنی فراوانی یا اندازهٔ حرکت در دادهٔ گذشته بیشتر بوده است. طول دوره، تغییر رفتار بازار و وابستگی زمانی کندل‌ها باید در تفسیر لحاظ شوند.</li></ul>';
      const quality=[['فایل ورودی',source.path],['تقویم / ساعت','Gregorian / '+config.timezone],['کل ردیف CSV',format(source.csv_rows,0)],['کندل بازهٔ مطالعه',format(source.candles,0)],['کندل گمشده در فاصله‌ها',format(source.missing_candles,0)],['روز کامل / روز دارای داده',data.daily.filter(row=>row.complete).length+' / '+data.overall.days],['ساعت کامل از ۴ کندل',format(data.hourly_candles.candles,0)],['زمان پایان غیرمعمول',format(source.early_close_timestamps,0)],['آغاز محلی',source.start_local],['پایان انحصاری محلی',source.end_exclusive_local],['SHA-256 ورودی',source.sha256]];
      $('quality').innerHTML=quality.map(([label,value])=>'<dt>'+escape(label)+'</dt><dd>'+escape(value)+'</dd>').join('');
      $('rules-table').innerHTML=table(['تعریف','آستانه %','تعداد کندل شارپ','نرخ %'],data.rules.map(rule=>[escape(rule.label),N(rule.threshold,5),N(count(data.overall,rule.key),0),N(rate(data.overall,rule.key))]));
      const bins=data.distribution,max=Math.max(...bins.map(row=>row.candles),1),width=650;
      let svg='<svg viewBox="0 0 650 240" role="img" aria-label="توزیع دامنه">';
      bins.forEach((row,i)=>{const x=40+i*42,h=row.candles/max*170;svg+='<rect x="'+x+'" y="'+(190-h)+'" width="30" height="'+h+'" fill="#209d97"><title>'+row.lower+'% | '+row.candles+' کندل</title></rect><text x="'+(x+15)+'" y="214" text-anchor="middle">'+format(row.lower,2)+'</text>';});
      $('distribution-chart').innerHTML=svg+'<text x="330" y="237" text-anchor="middle">کران پایین دامنه (%)؛ ارتفاع: تعداد کندل</text></svg>';
      $('extremes-table').innerHTML=table(['زمان محلی','Open','High','Low','Close','دامنه %','بدنه %','حرکت جهت‌دار %','سهم بدنه %','حجم'],data.extremes.map(row=>[escape(row.time),N(row.open),N(row.high),N(row.low),N(row.close),N(row.range_pct,3),N(row.body_pct,3),N(row.return_pct,3),N(row.body_share_pct),N(row.volume)]));
    }
    function distribution(){
      $('distribution-table').innerHTML=table(['بازهٔ دامنه %','کندل','سهم کل %','شارپ با تعریف فعلی','جهت کندل‌ها'],data.distribution.map(row=>['<bdi dir="ltr">'+row.lower+'–'+(row.upper??'∞')+'</bdi>',N(row.candles,0),N(row.candles/data.overall.candles*100),N(count(row,state.rule),0),N(row.up,0)+' صعودی · '+N(row.down,0)+' نزولی']));
    }
    function showDetail(row,minutes=15){
      if(!row)return;$('detail-title').innerHTML=L(row.label);
      const interval=wilson(count(row,state.rule),row.candles);
      const candleUnit=minutes===60?'یک‌ساعته':'۱۵ دقیقه‌ای';
      const nativeFields=columns.map(([key,label,digits])=>[key,['days','months'].includes(key)?label:label+' · '+candleUnit,digits]);
      const fields=[['daily_open','Open روز',2],['daily_high','High روز',2],['daily_low','Low روز',2],['daily_close','Close روز',2],['day_range_pct','دامنهٔ کل روز %',3],['day_body_pct','بدنهٔ کل روز %',3],['day_return_pct','حرکت خالص کل روز %',3],['day_body_share_pct','سهم بدنهٔ روز از دامنه %',2],['day_upper_wick_pct','سایهٔ بالای روز %',3],['day_lower_wick_pct','سایهٔ پایین روز %',3],['day_up_excursion_pct','بیشترین رشد از Open روز %',3],['day_down_excursion_pct','بیشترین افت از Open روز %',3],['day_close_position_pct','موقعیت Close بین Low و High %',2],['daily_volume','حجم کل روز',2],...nativeFields,['p95_range_pct','P95 دامنهٔ '+candleUnit+' %',3],['std_range_pct','انحراف نمونهٔ دامنهٔ '+candleUnit+' %',3],['mean_return_pct','حرکت جهت‌دار متوسط '+candleUnit+' %',3]];
      const timestamps=[['day_high_time','زمان شروع کندل سقف'],['day_low_time','زمان شروع کندل کف'],['day_first_candle_time','شروع اولین کندل مشاهده‌شده'],['day_last_candle_time','شروع آخرین کندل مشاهده‌شده']];
      $('detail-body').innerHTML=badge(row)+'<dl>'+fields.filter(([key])=>key==='rate'||key==='events'||key in row).map(([key,label,digits])=>'<dt>'+label+'</dt><dd>'+format(metric(row,key,state.rule),digits)+'</dd>').join('')+timestamps.filter(([key])=>key in row).map(([key,label])=>'<dt>'+label+'</dt><dd>'+escape(row[key])+'</dd>').join('')+'<dt>بازهٔ تقریبی Wilson نرخ '+candleUnit+' (%)</dt><dd>'+format(interval[0])+' – '+format(interval[1])+'</dd></dl><p class="caption">'+('daily_open' in row?'زمان سقف و کف، شروع کندل ۱۵ دقیقه‌ای ثبت‌کنندهٔ آن قیمت است. ':'')+'بازهٔ Wilson فقط یک تقریب در سطح کندل است و وابستگی زمانی را مدل نمی‌کند.</p>';$('detail').showModal();
    }
    function refresh(){overview();priorityUI.refresh();screenUI.refresh();seasonalityUI.refresh();trendUI.refresh();probabilityUI.refresh();directionUI.refresh();hoursUI.refresh();dailyStudy();months();weekdays();hours();slots();calendar();explorer();history();distribution();}
    $('rule').innerHTML=data.rules.map(rule=>'<option value="'+rule.key+'">'+escape(rule.label)+'</option>').join('');$('rule').value=state.rule;
    $('dimension').innerHTML=Object.entries(data.dimensions).map(([key,d])=>'<option value="'+key+'">'+escape(d.title)+'</option>').join('');
    for(const [key,label] of columns)if(![...$('sort').options].some(option=>option.value===key))$('sort').append(new Option(label,key));
    $('month-year').innerHTML='<option value="all">همهٔ سال‌ها</option>'+data.dimensions.year.rows.map(row=>'<option value="'+row.key+'">'+row.key+'</option>').join('');
    $('history-dimension').innerHTML=Object.keys(data.monthly_history.dimensions).map(key=>'<option value="'+key+'">'+escape(data.dimensions[key].title)+'</option>').join('');
    $('history-dimension').value=state.historyDimension;historyOptions();
    $('rule').onchange=()=>{state.rule=$('rule').value;refresh();};
    for(const [id,key,render] of [['month-year','monthYear',months],['hour-mode','legacyHourMode',hours],['heat-metric','heatMetric',slots],['calendar-limit','calendarLimit',calendar]])$(id).onchange=()=>{state[key]=$(id).value;render();};
    $('dimension').onchange=()=>{state.dimension=$('dimension').value;state.page=0;explorer();};$('sort').onchange=()=>{state.sort=$('sort').value;state.ascending=false;state.page=0;explorer();};
    $('sample').onchange=()=>{state.covered=$('sample').value==='covered';state.page=0;explorer();};$('search').oninput=()=>{state.search=$('search').value;state.page=0;explorer();};
    $('prev').onclick=()=>{state.page--;explorer();};$('next').onclick=()=>{state.page++;explorer();};
    $('day-metric').onchange=()=>{state.dailyMetric=$('day-metric').value;dailyStudy();};
    $('day-sample').onchange=()=>{state.dailyMode=$('day-sample').value;dailyStudy();};
    $('day-threshold').onchange=()=>{state.dayThreshold=$('day-threshold').value;dailyStudy();};
    $('day-heat-metric').onchange=()=>{state.dayHeatMetric=$('day-heat-metric').value;monthdayHeatmap();};
    $('day-history-select').onchange=()=>{state.dayHistory=Number($('day-history-select').value);dayHistory();};
    $('daily-month').onchange=()=>{state.dailyMonth=$('daily-month').value;state.dailyPage=0;dailyTable();};
    $('daily-prev').onclick=()=>{state.dailyPage--;dailyTable();};$('daily-next').onclick=()=>{state.dailyPage++;dailyTable();};
    $('export-dayprofile').onclick=()=>{const rows=data.daily_study.profiles[state.dailyMode].map(row=>({sample_mode:state.dailyMode,daily_threshold:state.dayThreshold,daily_sharp_rate_pct:dailyRate(row),intraday_sharp_rule:state.rule,intraday_sharp_rate_pct:rate(row,state.rule),...row}));download('candle_day_of_month.csv',csv(Object.keys(rows[0]),rows),'text/csv;charset=utf-8');};
    $('export-daily').onclick=()=>{const rows=data.daily.filter(row=>state.dailyMonth==='all'||row.values.month===state.dailyMonth).map(row=>flat('date',row));download('candle_daily.csv',csv(Object.keys(rows[0]),rows),'text/csv;charset=utf-8');};
    $('history-dimension').onchange=()=>{state.historyDimension=$('history-dimension').value;historyOptions();history();};$('history-group').onchange=()=>{state.historyKey=$('history-group').value;history();};
    $('close-detail').onclick=()=>$('detail').close();
    function setTheme(dark){document.documentElement.dataset.theme=dark?'dark':'light';$('theme').textContent=dark?'حالت روشن':'حالت تیره';$('theme').setAttribute('aria-pressed',String(dark));}
    setTheme(document.documentElement.dataset.theme==='dark');$('theme').onclick=()=>setTheme(document.documentElement.dataset.theme!=='dark');
    $('download-json').onclick=()=>artifact('candle_analysis.json');
    document.querySelectorAll('.downloads a[download]').forEach(anchor=>anchor.onclick=event=>{event.preventDefault();artifact(anchor.getAttribute('href'));});
    $('export-table').onclick=()=>download('candles_'+state.dimension+'_'+state.rule+'.csv',csv(['label',...columns.map(c=>c[0])],visibleRows.map(row=>Object.fromEntries([['label',row.label],...columns.map(([key])=>[key,metric(row,key,state.rule)])]))),'text/csv;charset=utf-8');
    const hoursUI=globalThis.CandleHoursView.create({$,getData:()=>data,state,format,N,table,download,csv,days});
    const directionUI=globalThis.CandleDirectionView.create({$,getData:()=>data,state,format,N,table,download,csv,days,applyDefinition:applyDirectionDefinition});
    const probabilityUI=globalThis.CandleProbabilityView.create({$,getData:()=>data,state,format,N,table,download,csv,days});
    const trendUI=globalThis.CandleTrendView.create({$,getData:()=>data,state,format,N,table,download,csv,days});
    const screenUI=globalThis.CandleScreenView.create({$,getData:()=>data,state,format,N,table,download,csv,days});
    const seasonalityUI=globalThis.CandleSeasonalityView.create({$,getData:()=>data,state,format,N,table,download,csv,days});
    let workspaceUI;
    const priorityUI=globalThis.CandlePriorityView.create({$,getData:()=>data,state,format,N,table,download,csv,days,onChange:()=>workspaceUI?.refresh(),openDetail:selection=>workspaceUI?.openDetail(selection),inspect:(query,key)=>{workspaceUI.show('research',{scroll:false});return seasonalityUI.show(query,key);}});
    if(!$('seasonality-nav')){const nav=document.createElement('a');nav.id='seasonality-nav';nav.href='#recurring-calendar';nav.textContent='تقویم میانگین‌ها';document.querySelector('nav .wrap').prepend(nav);}
    if(!$('screen-nav')){const nav=document.createElement('a');nav.id='screen-nav';nav.href='#time-screen';nav.textContent='احتمال‌سنج و فیلتر';document.querySelector('nav .wrap').prepend(nav);}
    if(!$('trend-nav')){const nav=document.createElement('a');nav.id='trend-nav';nav.href='#trend-atlas';nav.textContent='اطلس صعود و نزول';document.querySelector('nav .wrap').prepend(nav);}
    if(!$('probability-nav')){const nav=document.createElement('a');nav.id='probability-nav';nav.href='#probability-research';nav.textContent='احتمال تکرار رنگ';document.querySelector('nav .wrap').prepend(nav);}
    if(!$('direction-nav')){const nav=document.createElement('a');nav.id='direction-nav';nav.href='#direction-research';nav.textContent='جهت و ساختار حرکت';document.querySelector('nav .wrap').prepend(nav);}
    if(!$('hour-nav')){const hourNav=document.createElement('a');hourNav.id='hour-nav';hourNav.href='#hour-patterns';hourNav.textContent='میانگین ساعت‌ها';document.querySelector('nav .wrap').prepend(hourNav);}
    if(!$('priority-nav')){const nav=document.createElement('a');nav.id='priority-nav';nav.href='#time-conclusions';nav.textContent='جمع‌بندی لانگ و شورت';document.querySelector('nav .wrap').prepend(nav);}
    workspaceUI=globalThis.CandleWorkspace.create({$,state,N,getResult:()=>globalThis.candlePriorityResult,getSelection:()=>priorityUI.selection(),select:(selection,open)=>priorityUI.select(selection,open),describe:(scope,row)=>priorityUI.describe(scope,row)});
    rangeSetup();methodology();refresh();
  })().catch(error=>{const notice=document.createElement('p');notice.className='notice';notice.id='load-error';notice.textContent=error.message;document.querySelector('main').prepend(notice);throw error;});
})();
