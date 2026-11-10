/* Tables keep overall direction proportions separate from conditional movement size. */
(function(){
  'use strict';
  function create(api){
    const {$,getData,state,N,format,table,download,csv,days,applyDefinition}=api;
    const D=globalThis.CandleDirection,names={all:'همهٔ جهت‌ها',up:'صعودی',down:'نزولی',neutral:'خنثی',tie:'برابر'};
    $('direction-composition').before($('direction-table').parentElement);
    const safe=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const clock=h=>String(h).padStart(2,'0')+':00–'+String(h+1).padStart(2,'0')+':00';
    const label=row=>[row.values.weekday!==undefined?days[row.values.weekday]:null,row.values.hour!==undefined?clock(row.values.hour):null,row.values.day!==undefined?'روز '+row.values.day+' ماه':null].filter(Boolean).join(' · ');
    const L=text=>safe(text).replace(/\d{2}:\d{2}–\d{2}:\d{2}/g,value=>'<bdi dir="ltr">'+value+'</bdi>');
    const pct=(count,total)=>total&&count!==null?count/total*100:null;
    const key=()=>state.directionScope==='hour'||state.directionScope==='weekday_hour'?state.directionHourThreshold:state.directionDayThreshold;
    const unit=()=>getData().direction_study.units[state.directionScope];
    const profiles=()=>unit().profiles[state.directionSample];
    const view=row=>row.views[state.directionMode];
    const score=row=>state.directionMetric==='sharp_rate'?pct(view(row).sharp_counts[key()],view(row).n):state.directionMetric==='body_sharp_rate'?pct(view(row).body_sharp_counts[key()],view(row).n):view(row)[state.directionMetric];
    const colored=(direction,value)=>'<span class="dir-'+direction+'">'+N(value)+'</span>';
    let shown=[],previousData;
    function composition(rows){
      if(state.directionScope==='weekday_hour')return '<div class="scroll"><table>'+table(['روز / ساعت',...Array.from({length:24},(_,h)=>String(h).padStart(2,'0'))],days.map((day,w)=>[day,...Array.from({length:24},(_,h)=>{const row=rows.find(row=>row.values.weekday===w&&row.values.hour===h);return row?'<button data-dir-focus="'+row.key+'" class="'+(row.balance_pp>0?'dir-up':row.balance_pp<0?'dir-down':'dir-neutral')+'">'+N(row.balance_pp)+'</button>':'—';})]))+'</table></div>';
      const step=1040/Math.max(1,rows.length);let svg='<svg viewBox="0 0 1100 260" role="img" aria-label="سهم صعود، نزول و خنثی در کل نمونه">';
      for(let i=0;i<5;i++){const y=205-i*45;svg+='<line class="axis" x1="48" x2="1090" y1="'+y+'" y2="'+y+'"/><text x="42" y="'+(y+4)+'" text-anchor="end">'+i*25+'</text>';}
      rows.forEach((row,i)=>{let bottom=205;for(const [dir,color] of [['up','#159b97'],['down','#cc6f72'],['neutral','#9ca9b6']]){const height=row.rates[dir]/100*180;svg+='<rect x="'+(48+i*step+step*.14)+'" y="'+(bottom-height)+'" width="'+step*.72+'" height="'+height+'" fill="'+color+'"><title>'+safe(label(row))+' | '+names[dir]+' '+format(row.rates[dir])+'% | '+row.counts[dir]+' / '+row.n+'</title></rect>';bottom-=height;}
        const short=row.values.hour!==undefined?String(row.values.hour).padStart(2,'0'):row.values.day!==undefined?String(row.values.day):days[row.values.weekday];svg+='<text x="'+(48+(i+.5)*step)+'" y="235" text-anchor="middle">'+safe(short)+'</text>';});
      return svg+'</svg>';
    }
    function focus(){
      const row=profiles().find(row=>row.key===state.directionFocus[state.directionScope]);
      if(!row){$('direction-focus-note').textContent='نمونه‌ای با پوشش انتخابی موجود نیست.';$('direction-period-note').textContent='';$('direction-month-note').textContent='';$('direction-period-table').innerHTML='';$('direction-month-table').innerHTML='';$('direction-detail-table').innerHTML='';return;}
      const selected=view(row),stability=row.stability,base=unit().baselines[state.directionSample];
      $('direction-focus-note').innerHTML='<b>'+L(label(row))+'</b> · '+names[state.directionMode]+'<br>کل نمونه '+N(row.n,0)+'؛ نمونهٔ جهت انتخابی '+N(selected.n,0)+' در '+N(selected.days,0)+' روز. بیشترین فراوانی: <span class="dir-'+row.dominant+'">'+names[row.dominant]+'</span>؛ فاصلهٔ سهم صعود و نزول '+N(row.balance_pp)+' واحد درصد.<br>در کل بازه، سهم صعود/نزول این گروه نسبت به '+(unit().observation==='hour'?'تمام ساعت‌ها':'تمام روزها')+' به‌ترتیب '+N(row.baseline_lift_pp.up)+' و '+N(row.baseline_lift_pp.down)+' واحد درصد اختلاف دارد. مبنا: '+N(base.rates.up)+'٪ صعود و '+N(base.rates.down)+'٪ نزول.';
      const sharp=key(),detail=[['میانگین دامنه %',selected.mean_range_pct],['میانهٔ دامنه %',selected.median_range_pct],['بیشترین دامنه %',selected.max_range_pct],['میانگین اندازهٔ بدنه %',selected.mean_body_pct],['میانهٔ اندازهٔ بدنه %',selected.median_body_pct],['میانهٔ تغییر خالص %',selected.median_return_pct],['P10 تغییر خالص %',selected.p10_return_pct],['P90 تغییر خالص %',selected.p90_return_pct],['سهم بدنه از دامنه %',selected.mean_body_share_pct],['میانگین سایهٔ بالا %',selected.mean_upper_wick_pct],['میانگین سایهٔ پایین %',selected.mean_lower_wick_pct],['موقعیت متوسط Close در دامنه %',selected.mean_close_position_pct],['نرخ شارپ در جهت انتخابی %',pct(selected.sharp_counts[sharp],selected.n)],['شارپِ بدنه‌غالب در جهت انتخابی %',pct(selected.body_sharp_counts[sharp],selected.n)],['بدنه‌غالب در جهت انتخابی %',selected.body_dominant_pct],['سایه‌غالب در جهت انتخابی %',selected.wick_dominant_pct]];
      $('direction-detail-table').innerHTML=table(['ویژگی؛ فقط جهت انتخابی','مقدار'],detail.map(([name,value])=>[name,N(value,3)]));
      $('direction-period-note').textContent=getData().direction_study.split_date?'مرز دو نیمهٔ زمانی: \u2066'+getData().direction_study.split_date+'\u2069؛ قدیمی‌تر یعنی قبل از این تاریخ و جدیدتر از این تاریخ به بعد. سهم جهت‌ها در این مقایسه از کل نمونهٔ هر نیمه است.':'برای بازهٔ تک‌روزه دو نیمهٔ زمانی تعریف نمی‌شود.';
      $('direction-period-table').innerHTML=table(['بخش بازه','نمونه','صعود %','نزول %','خنثی %','صعود منهای نزول؛ واحد درصد','میانهٔ تغییر %','بدنه‌غالب %'],[['older','قدیمی‌تر'],['newer','جدیدتر']].map(([key,name])=>{const p=row.periods[key];return [name,N(p.n,0),colored('up',p.rates.up),colored('down',p.rates.down),colored('neutral',p.rates.neutral),N(p.balance_pp),N(p.median_return_pct,3),N(p.body_dominant_pct)];}));
      $('direction-month-note').textContent='در '+stability.eligible_months+' ماه با حداقل '+stability.minimum_month_samples+' نمونه، میانگین اختلاف سهم صعود نسبت به همهٔ '+(unit().observation==='hour'?'ساعت‌های':'روزهای')+' همان ماه '+format(stability.mean_up_lift_pp)+' و اختلاف سهم نزول '+format(stability.mean_down_lift_pp)+' واحد درصد است. اختلاف صعود در '+stability.up_lift_positive_months+' ماه و اختلاف نزول در '+stability.down_lift_positive_months+' ماه مثبت بوده. ماه‌ها وزن یکسان دارند؛ ماه کم‌نمونه در خلاصهٔ ثبات وارد نمی‌شود.';
      const columns=getData().direction_study.month_columns;
      $('direction-month-table').innerHTML=table(['ماه','نمونه','صعود %','نزول %','خنثی %','بدنه‌غالب %','میانهٔ تغییر %','صعودِ مبنا %','نزولِ مبنا %','اختلاف صعود؛ واحد درصد','اختلاف نزول؛ واحد درصد','حداقل نمونه'],row.monthly.map(values=>{const m=Object.fromEntries(columns.map((name,i)=>[name,values[i]]));return [m.month,N(m.n,0),colored('up',m.up_pct),colored('down',m.down_pct),colored('neutral',m.neutral_pct),N(m.body_dominant_pct),N(m.median_return_pct,3),N(m.baseline_up_pct),N(m.baseline_down_pct),N(m.up_lift_pp),N(m.down_lift_pp),m.eligible?'کافی':'محدود'];}));
    }
    function refresh(){
      const data=getData(),study=data.direction_study;if(!study){$('direction-research').hidden=true;return;}$('direction-research').hidden=false;
      if(previousData!==data){$('direction-neutral').value=study.neutral_pct;
        if(![...$('direction-body-min').options].some(option=>option.value===String(study.body_min_share))){const option=document.createElement('option');option.value=String(study.body_min_share);option.textContent=format(study.body_min_share)+'٪';$('direction-body-min').append(option);}
        $('direction-body-min').value=String(study.body_min_share);previousData=data;}
      $('direction-unit').value=state.directionScope;$('direction-sample').value=state.directionSample;$('direction-mode').value=state.directionMode;$('direction-sort').value=state.directionMetric;
      $('direction-min-sample').checked=state.directionCovered;
      const thresholds=unit().thresholds;
      if(!(key() in thresholds)||thresholds[key()]===null){if(unit().observation==='hour')state.directionHourThreshold='050';else state.directionDayThreshold='2';}
      $('direction-sharp').innerHTML=Object.entries(thresholds).filter(([,value])=>value!==null).sort((a,b)=>a[0]==='p90'?1:b[0]==='p90'?-1:a[1]-b[1]).map(([key,value])=>'<option value="'+key+'">'+(key==='p90'?'صدک ۹۰؛ ':'دامنه حداقل ')+format(value,3)+'٪</option>').join('');$('direction-sharp').value=key();
      const all=profiles(),filtered=all.filter(row=>!state.directionCovered||view(row).sufficient);
      shown=[...filtered].sort((a,b)=>{const x=score(a),y=score(b);return typeof x==='number'&&typeof y==='number'?y-x:typeof x==='number'?-1:typeof y==='number'?1:0;});
      $('direction-definition').textContent='جهت از Close در برابر Open همان مشاهده مشخص می‌شود: صعود بیشتر از '+study.neutral_pct+'٪؛ نزول کمتر از منفی '+study.neutral_pct+'٪؛ فاصلهٔ بین این دو خنثی است. بدنه‌غالب: جهت غیرخنثی و سهم بدنه حداقل '+study.body_min_share+'٪ دامنه. سایه‌غالب: سهم بدنه حداکثر '+study.wick_max_share+'٪ با دامنهٔ غیرصفر. این دسته‌بندی پس از بسته‌شدن همان ساعت/روز معلوم می‌شود؛ نمایش جهت، بررسی شرطی گذشته است. نمودار رنگی و ستون‌های سهم جهت از کل نمونه‌اند؛ اندازهٔ حرکت و نرخ شارپِ جهت، فقط از نمونهٔ فیلترشده‌اند.';
      let review=$('direction-data-note');if(!review){review=document.createElement('p');review.id='direction-data-note';review.className='notice';$('direction-definition').after(review);}
      const flagged=data.hourly_study.quality_review.length;review.hidden=!flagged;
      review.innerHTML=flagged?flagged+' ساعت با دامنهٔ بسیار بزرگ در ورودی برای بازبینی علامت‌گذاری شده؛ این داده‌ها در آمار حفظ شده‌اند. میانه، بیشترین دامنه و OHLC خام کنار میانگین قابل بررسی‌اند. <a href="#hour-input-review">مشاهدهٔ موارد بازبینی</a>':'';
      $('direction-composition').innerHTML=composition(all);
      const sharp=key();
      $('direction-table').innerHTML=table(['گروه','کل نمونه','نمونهٔ جهت','صعود از کل %','نزول از کل %','خنثی از کل %','شارپ صعودی از کل %','شارپ نزولی از کل %','شارپ خنثی از کل %','میانهٔ دامنهٔ جهت %','بدنهٔ متوسط جهت %','سهم بدنهٔ جهت %','شارپ در جهت %','شارپ بدنه‌غالب در جهت %','سایه‌غالب در جهت %','اختلاف ماهانهٔ صعود؛ واحد درصد','اختلاف ماهانهٔ نزول؛ واحد درصد'],shown.map(row=>{const v=view(row);return ['<button data-dir-focus="'+safe(row.key)+'">'+L(label(row))+'</button> '+(v.sufficient?'':'<span class="badge limited">نمونه محدود</span>'),N(row.n,0),N(v.n,0),colored('up',row.rates.up),colored('down',row.rates.down),colored('neutral',row.rates.neutral),N(pct(row.views.up.sharp_counts[sharp],row.n)),N(pct(row.views.down.sharp_counts[sharp],row.n)),N(pct(row.views.neutral.sharp_counts[sharp],row.n)),N(v.median_range_pct,3),N(v.mean_body_pct,3),N(v.mean_body_share_pct),N(pct(v.sharp_counts[sharp],v.n)),N(pct(v.body_sharp_counts[sharp],v.n)),N(v.wick_dominant_pct),N(row.stability.mean_up_lift_pp),N(row.stability.mean_down_lift_pp)];}));
      if(!shown.length)$('direction-table').innerHTML='<tbody><tr><td class="empty-state">نمونه‌ای با این فیلتر موجود نیست.</td></tr></tbody>';
      $('export-direction-table').disabled=!shown.length;
      if(!all.some(row=>row.key===state.directionFocus[state.directionScope]))state.directionFocus[state.directionScope]=all[0]?.key;
      $('direction-focus').innerHTML=all.map(row=>'<option value="'+safe(row.key)+'">'+safe(label(row)).replace(/\d{2}:\d{2}–\d{2}:\d{2}/g,value=>'\u2066'+value+'\u2069')+'</option>').join('');$('direction-focus').value=state.directionFocus[state.directionScope]||'';
      const bind=root=>root.querySelectorAll('[data-dir-focus]').forEach(button=>button.onclick=()=>{state.directionFocus[state.directionScope]=button.dataset.dirFocus;$('direction-focus').value=button.dataset.dirFocus;focus();$('direction-focus-section').scrollIntoView({block:'start',behavior:'smooth'});});bind($('direction-table'));bind($('direction-composition'));
      $('direction-mean-candles').innerHTML=state.directionScope==='weekday_hour'?'':globalThis.CandleHoursView.meanCandles(all.map(row=>({...view(row),candle_direction:D.classify(view(row).mean_return_pct,study.neutral_pct)})),all.map(row=>row.values.hour!==undefined?String(row.values.hour).padStart(2,'0'):row.values.day!==undefined?String(row.values.day):days[row.values.weekday]));
      focus();
    }
    for(const [id,keyName] of [['direction-unit','directionScope'],['direction-sample','directionSample'],['direction-mode','directionMode'],['direction-sort','directionMetric']])$(id).onchange=()=>{state[keyName]=$(id).value;refresh();};
    $('direction-sharp').onchange=()=>{if(unit().observation==='hour')state.directionHourThreshold=$('direction-sharp').value;else state.directionDayThreshold=$('direction-sharp').value;refresh();};
    $('direction-min-sample').onchange=()=>{state.directionCovered=$('direction-min-sample').checked;refresh();};
    $('direction-focus').onchange=()=>{state.directionFocus[state.directionScope]=$('direction-focus').value;focus();};
    $('apply-direction-definition').onclick=()=>{if(!$('direction-neutral').reportValidity())return;applyDefinition({direction_neutral_pct:Number($('direction-neutral').value),direction_body_min_share:Number($('direction-body-min').value)});};
    $('export-direction-table').onclick=()=>{const rows=shown.map(row=>({scope:state.directionScope,sample_mode:state.directionSample,direction_filter:state.directionMode,threshold:key(),neutral_pct:getData().direction_study.neutral_pct,...D.flatten(row)}));download('candle_direction_profiles.csv',csv([...new Set(rows.flatMap(row=>Object.keys(row)))],rows),'text/csv;charset=utf-8');};
    $('export-direction-months').onclick=()=>{const row=profiles().find(row=>row.key===state.directionFocus[state.directionScope]);if(!row)return;const cols=getData().direction_study.month_columns,rows=row.monthly.map(values=>({group:label(row),...Object.fromEntries(cols.map((key,i)=>[key,values[i]]))}));download('direction_monthly.csv',csv(['group',...cols],rows),'text/csv;charset=utf-8');};
    return {refresh};
  }
  globalThis.CandleDirectionView={create};
})();
