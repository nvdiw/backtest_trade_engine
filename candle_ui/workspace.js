/* Presentation shell: summary -> one group -> extensible research tools. */
(function(root){
 'use strict';
 const SCALES=[['month','ماه‌های سال'],['day','روزهای ماه'],['weekday','روزهای هفته'],['hour','ساعت‌های روز']];
 function normalize(value={}){
  const q=value&&typeof value==='object'?value:{};
  const selection=q.selection&&['month','day','weekday','hour','slot'].includes(q.selection.scope)&&['up','down'].includes(q.selection.side)&&typeof q.selection.key==='string'?{scope:q.selection.scope,side:q.selection.side,key:q.selection.key}:null;
  return {view:['summary','details','research'].includes(q.view)?q.view:'summary',direction:['both','up','down'].includes(q.direction)?q.direction:'both',evidence:['aligned','eligible'].includes(q.evidence)?q.evidence:'aligned',selection};
 }
 function summaryRows(result,evidence='aligned'){
  return SCALES.map(([scope,title])=>({scope,title,cells:['up','down'].map(side=>{
   const study=result?.scopes?.[scope],row=study?.rows?.[side]?.find(r=>r.key===study.best[side]&&r.eligible)||null;
   return {side,row,accepted:!!row&&(evidence==='eligible'||row.validation_status==='aligned')};
  })}));
 }
 function create(api){
  const {$,state,getResult,getSelection,select,describe,N}=api;
  state.workspace=normalize(state.workspace);const st=state.workspace;
  const safe=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const label=(scope,row)=>safe(describe(scope,row)).replace(/\d{2}:\d{2}–\d{2}:\d{2}/g,s=>'<bdi dir="ltr">'+s+'</bdi>');
  const status={aligned:'همسو در جدیدتر',not_aligned:'در جدیدتر همسو نبود',insufficient:'نمونهٔ جدیدتر کافی نیست'};
  const same=(a,b)=>!!a&&!!b&&a.scope===b.scope&&a.side===b.side&&a.key===b.key;
  let detailPending=false;
  function mount(){
   if(!$('study-nav')){
    const old=document.querySelector('body>nav'),nav=document.createElement('nav');nav.id='study-nav';nav.className='study-nav';
    nav.innerHTML='<div class="wrap"><div role="tablist" aria-label="بخش‌های گزارش">'+[['summary','خلاصه'],['details','جزئیات انتخاب‌شده'],['research','پژوهش پیشرفته']].map(([key,title])=>'<button type="button" role="tab" id="study-tab-'+key+'" data-study-view="'+key+'" aria-controls="study-'+key+'">'+title+'</button>').join('')+'</div></div>';
    nav.firstElementChild.append($('theme'));old.replaceWith(nav);old.id='research-nav';old.className='research-subnav';$('study-research-content').before(old);
    const main=document.querySelector('main'),range=document.querySelector('.range-panel');main.prepend(range);
    range.append($('study-controls'));
    const context=document.createElement('details');context.id='study-data-context';context.innerHTML='<summary>داده، پوشش و تغییر کل بازه</summary>';for(const id of ['context','range-note','period-summary'])context.append($(id));context.append(range.querySelector('.section-help'));range.append(context);
    $('study-detail-content').append($('priority-focus-section'));
    for(const child of [...main.children])if(!child.matches('.range-panel,[data-study-pane],noscript,footer'))$('study-research-content').append(child);
    for(const [id,title]of [['priority-fold-table','جدول کامل قدیمی‌تر، جدیدتر و کل بازه'],['priority-year-table','جدول عددی سال‌ها']]){const content=$(id).parentElement,d=document.createElement('details');d.className='study-more';d.innerHTML='<summary>'+title+'</summary>';content.before(d);d.append(content);}
    const note=document.createElement('p');note.className='caption';note.textContent='خط، فاصلهٔ صدک ۱۰ تا ۹۰ و نقطه، میانهٔ حرکت همسو را نشان می‌دهد؛ سمت چپ صفر، حرکت مخالف است.';$('priority-distribution').before(note);
   }
   document.body.classList.add('study-workspace');
   for(const pane of document.querySelectorAll('[data-study-pane]'))pane.setAttribute('aria-labelledby','study-tab-'+pane.dataset.studyPane);
  }
  function currentRow(){const s=st.selection,r=getResult();return s&&r?.scopes?.[s.scope]?.rows?.[s.side]?.find(row=>row.key===s.key);}
  function details(){
   const row=currentRow(),valid=!!row&&same(st.selection,getSelection());
   $('study-detail-empty').hidden=valid;$('study-detail-overview').hidden=!valid;$('study-detail-sample-note').hidden=!valid;$('priority-focus-section').hidden=!valid;$('study-detail-caution').hidden=true;
   if(!valid){$('study-detail-overview').innerHTML='';$('study-details-title').textContent='جزئیات زمان انتخاب‌شده';$('study-detail-empty').querySelector('p').textContent=st.selection?'برای این انتخاب در نتیجه یا فیلتر فعلی داده‌ای نمایش داده نمی‌شود؛ از خلاصه یا پژوهش دوباره انتخاب کنید.':'از خلاصه یا جدول پژوهش، یک زمان را انتخاب کنید.';return;}
   const q=getResult().options,v=row.validation,t=row.train;
   $('study-details-title').textContent=(row.side==='up'?'لانگ':'شورت')+' · '+describe(st.selection.scope,row);
   $('study-detail-sample-note').innerHTML='هر نمونه: OHLC یک '+({day:'روز',hour:'ساعت',native:'کندل ۱۵ دقیقه‌ای',month:'ماه'}[row.unit])+'. انتخاب از پیش از <bdi dir="ltr">'+safe(getResult().split_date)+'</bdi>؛ جدیدتر پس از آن. ساعت‌ها: <bdi dir="ltr">'+safe(getResult().timezone)+'</bdi>.';
   const tile=(title,body)=>'<article class="panel"><h3>'+title+'</h3>'+body+'</article>';
   $('study-detail-overview').innerHTML=tile('سهم جهت انتخابی','<p>قدیمی‌تر: '+N(t.rate_pct)+'٪ · '+N(t.n,0)+' نمونه</p><p>جدیدتر: '+N(v.rate_pct)+'٪ · '+N(v.n,0)+' نمونه</p>')+
    tile('اندازهٔ حرکت همسو در جدیدتر','<p>میانگین: '+N(v.mean_favorable_pct,3)+'٪</p><p>میانه: '+N(v.median_favorable_pct,3)+'٪</p>')+
    tile('حرکت قوی در جدیدتر','<p>شارپ و همسو: '+N(v.sharp_same_pct)+'٪</p><p>حرکت همسو بیش از '+N(q.move_threshold_pct)+'٪: '+N(v.strong_pct)+'٪</p>');
   if(v.n&&v.mean_favorable_pct<0&&v.rate_pct>50){$('study-detail-caution').textContent='در بخش جدیدتر، با وجود اکثریتِ جهت همسو، میانگین اندازهٔ حرکت همسو منفی بوده است. فراوانی جهت و اندازهٔ حرکت را کنار هم بخوانید.';$('study-detail-caution').hidden=false;}
  }
  function refresh(){
   const result=getResult();$('study-direction').value=st.direction;$('study-evidence').value=st.evidence;
   if(!result){$('study-summary-table').innerHTML='';$('study-summary-status').textContent='جمع‌بندی این بازه هنوز آماده نیست. وضعیت محاسبه را بررسی کنید.';$('study-summary-empty').hidden=true;details();return;}
   const sides=st.direction==='both'?['up','down']:[st.direction],rows=summaryRows(result,st.evidence);let accepted=0;
   function cell(scope,c){const row=c.row,action=' data-summary-select="'+scope+'|'+c.side+'|'+safe(row?.key||'')+'"';
    if(!row)return '<div class="study-no-pick">هیچ گزینه‌ای تمام معیارهای قدیمی‌تر را نگذراند.</div><button data-summary-research="'+scope+'|'+c.side+'">بررسی دلیل‌ها</button>';
    const button='<button'+action+' class="study-candidate-name">'+label(scope,row)+'</button>';
    if(!c.accepted)return '<div class="study-no-pick">رتبهٔ اول با سطح شواهد انتخاب‌شده همخوان نیست.</div>'+button+' <span class="priority-badge priority-'+row.validation_status+'">'+status[row.validation_status]+'</span><small>مشاهدهٔ جزئیات این نتیجه</small>';
    accepted++;
    return button+' <span class="priority-badge priority-'+row.validation_status+'">'+status[row.validation_status]+'</span><p>جهت همسو: قدیمی‌تر '+N(row.train.rate_pct)+'٪ · جدیدتر '+N(row.validation.rate_pct)+'٪</p><small>نمونه: '+N(row.train.n,0)+' قدیمی‌تر · '+N(row.validation.n,0)+' جدیدتر · '+row.train.positive_years+' از '+row.train.eligible_years+' سال دارای برتری</small>'+(row.validation.mean_favorable_pct<0?'<small class="dir-down">میانگین حرکت همسو در جدیدتر منفی بوده؛ جزئیات را بخوانید.</small>':'');
   }
   $('study-summary-table').innerHTML='<thead><tr><th scope="col">مقیاس زمانی</th>'+sides.map(side=>'<th scope="col" data-summary-side="'+side+'">'+(side==='up'?'لانگ؛ حرکت مثبت':'شورت؛ حرکت منفی')+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr data-summary-scope="'+r.scope+'"><th scope="row">'+r.title+(r.scope==='month'?'<small style="display:block">'+(result.scopes.month.unit==='day'?'روزهای داخل هر ماه':'تغییر کل هر ماه')+'</small>':'')+'</th>'+r.cells.filter(c=>sides.includes(c.side)).map(c=>'<td data-summary-side="'+c.side+'" data-summary-accepted="'+c.accepted+'">'+cell(r.scope,c)+'</td>').join('')+'</tr>').join('')+'</tbody>';
   $('study-summary-status').innerHTML=accepted+' گزینهٔ رتبه‌اول با سطح شواهد فعلی همخوان است. انتخاب از پیش از <bdi dir="ltr">'+safe(result.split_date)+'</bdi>؛ کنترل زمانی پس از آن · <bdi dir="ltr">'+safe(result.timezone)+'</bdi> · تقویم میلادی.';
   $('study-summary-empty').hidden=accepted>0;$('study-summary-empty').textContent='با این جهت و سطح شواهد، گزینه‌ای تأیید نشد. دلیل‌ها را بررسی کنید یا سطح شواهد خلاصه را تغییر دهید.';
   $('study-summary-table').querySelectorAll('[data-summary-select]').forEach(e=>e.onclick=()=>{const [scope,side,key]=e.dataset.summarySelect.split('|');select({scope,side,key},true);});
   $('study-summary-table').querySelectorAll('[data-summary-research]').forEach(e=>e.onclick=()=>{const [scope,side]=e.dataset.summaryResearch.split('|');select({scope,side,key:null},false);show('research');$('time-conclusions').scrollIntoView({block:'start'});});
   details();
  }
  function show(view,{scroll=true,updateHash=true}={}){
   if(!['summary','details','research'].includes(view))return;
   st.view=view;
   if(view==='details'&&st.selection&&!same(st.selection,getSelection())&&!detailPending){detailPending=true;try{select(st.selection,false);}finally{detailPending=false;}}
   for(const pane of document.querySelectorAll('[data-study-pane]'))pane.hidden=pane.dataset.studyPane!==view;
   for(const button of document.querySelectorAll('[data-study-view]')){const active=button.dataset.studyView===view;button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;}
   details();
   if(updateHash&&location.hash!=='#study-'+view)history.pushState(null,'','#study-'+view);
   if(scroll){$('study-'+view).scrollIntoView({block:'start'});$('study-'+view).focus({preventScroll:true});}
  }
  function reveal(target,{scroll=true}={}){const node=typeof target==='string'?$(target):target,pane=node?.closest('[data-study-pane]');if(pane)show(pane.dataset.studyPane,{scroll:false,updateHash:false});for(let parent=node?.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;if(scroll&&node)node.scrollIntoView({block:'start'});}
  function openDetail(selection){st.selection={...selection};show('details');refresh();}
  function hash(){let id;try{id=decodeURIComponent(location.hash.slice(1));}catch{return;}const node=$(id);if(node)reveal(node);}
  mount();
  document.querySelectorAll('[data-study-go]').forEach(e=>e.onclick=()=>show(e.dataset.studyGo));
  document.querySelectorAll('[data-study-view]').forEach(e=>{e.onclick=()=>show(e.dataset.studyView);e.onkeydown=event=>{const keys=['ArrowLeft','ArrowRight','Home','End'];if(!keys.includes(event.key))return;event.preventDefault();const tabs=[...document.querySelectorAll('[data-study-view]')],i=tabs.indexOf(e),index=event.key==='Home'?0:event.key==='End'?tabs.length-1:(i+(event.key==='ArrowLeft'?1:-1)+tabs.length)%tabs.length;tabs[index].click();tabs[index].focus();};});
  for(const [id,key]of [['study-direction','direction'],['study-evidence','evidence']])$(id).onchange=()=>{st[key]=$(id).value;refresh();show('summary',{scroll:false});};
  $('study-quarter-hours').onclick=()=>{select({scope:'slot',side:st.direction==='down'?'down':'up',key:null},false);show('research');$('time-conclusions').scrollIntoView({block:'start'});};
  $('study-method-link').onclick=()=>{show('research');document.querySelector('.priority-settings').open=true;$('time-conclusions').scrollIntoView({block:'start'});};
  document.addEventListener('click',event=>{const a=event.target.closest('a[href^="#"]');if(a)try{reveal(decodeURIComponent(a.getAttribute('href').slice(1)),{scroll:false});}catch{}});
  window.addEventListener('hashchange',hash);window.addEventListener('popstate',hash);
  show(st.view,{scroll:false,updateHash:false});if(location.hash)hash();
  return {refresh,show,reveal,openDetail};
 }
 const api={SCALES,normalize,summaryRows,create};if(typeof module!=='undefined'&&module.exports)module.exports=api;root.CandleWorkspace=api;
})(globalThis);
