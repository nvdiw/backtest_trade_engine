(function(){
  'use strict';
  const FIELDS={
    candles:['کندل',0],days:['روز',0],months:['ماه',0],mean_range_pct:['دامنهٔ متوسط %',3],
    median_range_pct:['میانهٔ دامنه %',3],p10_range_pct:['P10 %',3],p25_range_pct:['P25 %',3],
    p75_range_pct:['P75 %',3],p90_range_pct:['P90 %',3],p95_range_pct:['P95 %',3],p99_range_pct:['P99 %',3],
    max_range_pct:['بیشترین دامنه %',3],std_range_pct:['انحراف دامنه %',3],std_return_pct:['انحراف بازده %',3],
    mean_body_pct:['بدنهٔ متوسط %',3],mean_abs_return_pct:['حرکت مطلق متوسط %',3],
    mean_true_range_pct:['True Range متوسط %',3],
    mean_return_pct:['حرکت جهت‌دار متوسط %',3],mean_efficiency_pct:['سهم بدنه %',2],
    mean_upper_wick_pct:['سایهٔ بالا %',3],mean_lower_wick_pct:['سایهٔ پایین %',3],
    mean_close_location_pct:['محل بسته‌شدن در دامنه %',2],up_rate_pct:['صعودی %',2],down_rate_pct:['نزولی %',2],
    flat_rate_pct:['بدون تغییر %',2],sharp_rate_pct:['شارپ %',2],sharp_count:['تعداد شارپ',0],
    sharp_up_rate_pct:['شارپ صعودی %',2],sharp_down_rate_pct:['شارپ نزولی %',2],
    sharp_up_count:['تعداد شارپ صعودی',0],sharp_down_count:['تعداد شارپ نزولی',0],
    sharp_wilson_low_pct:['حد پایین Wilson تقریبی %',2],sharp_wilson_high_pct:['حد بالای Wilson تقریبی %',2],
    directional_sharp_rate_pct:['شارپ با بدنهٔ قوی %',2],mean_sharp_range_pct:['دامنهٔ شارپ‌ها %',3],
    mean_sharp_efficiency_pct:['سهم بدنهٔ شارپ‌ها %',2],mean_relative_range:['TR / ATR قبلی',2],
    relative_sharp_rate_pct:['شارپ نسبی %',2],relative_samples:['نمونهٔ ATR',0],
    daily_balanced_range_pct:['دامنه با وزن برابر روزها %',3],range_lift_pct:['برتری به کل %',2],
    mean_volume:['حجم متوسط پنجره',2],total_volume:['مجموع حجم ورودی',2],
    period_open:['Open دوره',2],period_high:['High مشاهده‌شدهٔ دوره',2],period_low:['Low مشاهده‌شدهٔ دوره',2],
    period_close:['Close دوره',2],period_range_pct:['دامنهٔ کل دوره %',3],
    period_return_pct:['حرکت خالص کل دوره %',3],period_efficiency_pct:['سهم بدنهٔ کل دوره %',2],
    median_monthly_lift_pct:['میانهٔ برتری ماهانه %',2],months_above_baseline:['ماه بالاتر از مبنا',0],months_compared:['ماه مقایسه',0],
    profit:['سود خالص',2],trades:['معامله',0],win_rate_pct:['برد %',2],
    'trade:wins':['برد',0],'trade:losses':['باخت',0],'trade:breakeven':['سربه‌سر',0],
    'trade:mean_fee':['میانگین هزینه',2],
    'trade:gross_winning_profit':['مجموع سودها',2],'trade:gross_losing_loss':['مجموع زیان‌ها',2],
    'trade:profit_before_recorded_fees':['سود پیش از هزینهٔ ثبت‌شده',2],'trade:total_fees':['کل هزینه',2],
    'trade:profit_factor':['عامل سود',2],'trade:mean_profit':['میانگین سود',2],
    'trade:median_profit':['میانهٔ سود',2],'trade:mean_win':['میانگین برد',2],'trade:mean_loss':['میانگین باخت',2],
    'trade:payoff_ratio':['نسبت برد/باخت',2],'trade:best_trade':['بهترین معامله',2],'trade:worst_trade':['بدترین معامله',2],
    'trade:std_profit':['انحراف سود',2],'trade:mean_margin_return_pct':['میانگین بازده مارجین %',2],
    'trade:median_margin_return_pct':['میانهٔ بازده مارجین %',2],'trade:mean_duration_hours':['میانگین مدت؛ ساعت',2],
    'trade:median_duration_hours':['میانهٔ مدت؛ ساعت',2],'trade:max_duration_hours':['بیشترین مدت؛ ساعت',2],
    'trade:max_win_streak':['توالی برد',0],'trade:max_loss_streak':['توالی باخت',0],
    'trade:cohort_drawdown_cash':['افت تجمع سود این گروه',2],'trade:top3_wins_share_pct':['سهم سه برد بزرگ %',2],
    'trade:profitable_months':['ماه مثبت',0],'trade:active_months':['ماه فعال',0]
  };
  for(const horizon of [15,30,60,240]){
    FIELDS['sharp_forward_'+horizon+'m_samples']=['نمونهٔ بعد '+horizon+'دقیقه',0];
    FIELDS['sharp_forward_'+horizon+'m_aligned_pct']=['حرکت هم‌جهت بعد '+horizon+'دقیقه %',3];
    FIELDS['sharp_forward_'+horizon+'m_continuation_pct']=['ادامهٔ جهت بعد '+horizon+'دقیقه %',2];
  }
  const PROFILES={
    market:['candles','days','months','mean_range_pct','median_range_pct','p90_range_pct','max_range_pct','std_range_pct','mean_true_range_pct','sharp_rate_pct','relative_sharp_rate_pct','relative_samples','mean_relative_range','mean_body_pct','mean_volume','total_volume','profit','trades'],
    direction:['candles','mean_return_pct','mean_abs_return_pct','up_rate_pct','down_rate_pct','flat_rate_pct','mean_efficiency_pct','mean_upper_wick_pct','mean_lower_wick_pct','mean_close_location_pct','sharp_up_rate_pct','sharp_down_rate_pct','sharp_up_count','sharp_down_count','directional_sharp_rate_pct'],
    tails:['candles','p10_range_pct','p25_range_pct','median_range_pct','p75_range_pct','p90_range_pct','p95_range_pct','p99_range_pct','max_range_pct','std_range_pct','mean_sharp_range_pct','mean_sharp_efficiency_pct','sharp_count','sharp_wilson_low_pct','sharp_wilson_high_pct'],
    strategy:['trades','trade:wins','trade:losses','trade:breakeven','profit','trade:profit_before_recorded_fees','trade:gross_winning_profit','trade:gross_losing_loss','trade:total_fees','trade:mean_fee','win_rate_pct','trade:profit_factor','trade:mean_profit','trade:median_profit','trade:mean_win','trade:mean_loss','trade:payoff_ratio','trade:best_trade','trade:worst_trade','trade:mean_margin_return_pct'],
    risk:['trades','profit','trade:cohort_drawdown_cash','trade:max_win_streak','trade:max_loss_streak','trade:top3_wins_share_pct','trade:std_profit','trade:mean_duration_hours','trade:median_duration_hours','trade:max_duration_hours','trade:median_margin_return_pct','trade:profitable_months','trade:active_months'],
    follow:['candles','sharp_count',...[15,30,60,240].flatMap(h=>['sharp_forward_'+h+'m_samples','sharp_forward_'+h+'m_aligned_pct','sharp_forward_'+h+'m_continuation_pct'])],
    stability:['candles','days','months','mean_range_pct','daily_balanced_range_pct','range_lift_pct','median_monthly_lift_pct','months_above_baseline','months_compared','trades','profit','trade:profitable_months','trade:active_months']
  };
  function profileRows(data,dimension,key){
    const profile=data.research?.period_profiles;
    if(!profile)return [];
    return (profile.dimensions[dimension]?.[key]||[]).map(values=>Object.fromEntries(profile.columns.map((name,i)=>[name,values[i]])));
  }
  function eventMatches(event,options){
    if(options.side!=='all'&&event.side!==options.side)return false;
    if(options.outcome==='win'&&!(event.profit>0))return false;
    if(options.outcome==='loss'&&!(event.profit<0))return false;
    if(options.outcome==='flat'&&event.profit!==0)return false;
    const query=(options.query||'').trim().toLowerCase();
    if(query&&!['trade_id','reason','open_time','close_time'].some(key=>String(event[key]||'').toLowerCase().includes(query)))return false;
    if(options.group){
      const calendar=event[options.basis+'_calendar']||{};
      if(!options.columns.every(key=>calendar[key]===options.group.values[key]))return false;
    }
    return true;
  }
  const api={FIELDS,PROFILES,profileRows,eventMatches};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  globalThis.TemporalResearch=api;
  api.create=function(options){
    const {data,getState,escape:E,format:F,num:N,valueOf:V,labelHTML:L,download,onInspect}=options;
    const $=id=>document.getElementById(id),research=data.research,journal=data.journal.status!=='unavailable';
    let selected=null,selectedDimension='half',journalPage=0,journalRows=[],availableGroups=[];
    const signed=n=>typeof n==='number'?(n>0?'positive':n<0?'negative':''):'';
    const t=row=>journal?row.trades[getState().basis][getState().side]:{};
    const table=(headers,rows)=>'<thead><tr>'+headers.map(h=>'<th>'+E(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(cells=>'<tr>'+cells.map(value=>'<td>'+value+'</td>').join('')+'</tr>').join('')+'</tbody>';
    const noData=text=>'<div class="empty-state">'+E(text)+'</div>';
    function halfMatrix(){
      const halves=data.dimensions.half.rows;
      const fields=['candles','days','mean_range_pct','median_range_pct','p90_range_pct','p99_range_pct','mean_body_pct','mean_efficiency_pct','sharp_rate_pct','sharp_up_rate_pct','sharp_down_rate_pct','relative_sharp_rate_pct','std_return_pct','trades','profit','trade:total_fees','win_rate_pct','trade:profit_factor','trade:mean_profit','trade:mean_duration_hours','trade:profitable_months','trade:active_months'];
      const state=getState();
      $('half-matrix').innerHTML=table(['شاخص',...halves.map(r=>r.label),'اختلاف اول − دوم'],fields.map(key=>{
        const values=halves.map(row=>V(row,key,state.basis,state.side,journal));
        return [E(FIELDS[key][0]),...values.map(n=>N(n,FIELDS[key][1])),N(values.length===2&&values.every(v=>typeof v==='number')?values[0]-values[1]:null,FIELDS[key][1])];
      }));
    }
    function movement(){
      const rows=research.distribution,max=Math.max(...rows.map(r=>r.share_pct),1),width=650,height=240;
      let svg='<svg viewBox="0 0 '+width+' '+height+'" role="img" aria-label="توزیع دامنهٔ کندل"><line class="axis" x1="38" x2="640" y1="195" y2="195"/>';
      rows.forEach((r,i)=>{const x=40+i*39,h=r.share_pct/max*160;svg+='<rect x="'+x+'" y="'+(195-h)+'" width="28" height="'+h+'" fill="#229e99"><title>'+E(r.label)+' | '+F(r.share_pct)+'% | '+r.candles+' کندل</title></rect><text x="'+(x+14)+'" y="212" text-anchor="middle">'+F(r.lower,2)+'</text>';});
      $('range-histogram').innerHTML=svg+'<text x="330" y="237" text-anchor="middle">کران پایین دامنه (%)؛ ارتفاع: سهم از کل کندل‌ها</text></svg>';
      $('distribution-table').innerHTML=table(['بازهٔ دامنه','کندل','سهم %','صعودی','نزولی','بدنهٔ متوسط %'],rows.map(r=>['<bdi dir="ltr">'+E(r.label)+'</bdi>',N(r.candles,0),N(r.share_pct),N(r.up,0),N(r.down,0),N(r.mean_body_pct,3)]));
      const m=data.overall.market,keys=['mean_range_pct','median_range_pct','p10_range_pct','p25_range_pct','p75_range_pct','p90_range_pct','p95_range_pct','p99_range_pct','std_range_pct','std_return_pct','mean_body_pct','mean_efficiency_pct','mean_upper_wick_pct','mean_lower_wick_pct','up_rate_pct','down_rate_pct','flat_rate_pct','directional_sharp_rate_pct'];
      $('movement-summary').innerHTML='<div class="metric-mosaic">'+keys.map(key=>'<div><label>'+E(FIELDS[key][0])+'</label><strong>'+N(m[key],FIELDS[key][1])+'</strong></div>').join('')+'</div>';
      $('follow-table').innerHTML=table(['افق بعد از پایان کندل','نمونهٔ معتبر','میانگین حرکت هم‌جهت %','ادامهٔ جهت %'],[15,30,60,240].map(h=>[h+' دقیقه',N(m['sharp_forward_'+h+'m_samples'],0),N(m['sharp_forward_'+h+'m_aligned_pct'],3),N(m['sharp_forward_'+h+'m_continuation_pct'])]));
      $('threshold-table').innerHTML=table(['تعریف رویداد','آستانه','نمونهٔ واجد شرایط','رویداد','نرخ %','صعودی','نزولی','دامنه %','بدنه %','سهم بدنه %','نمونهٔ ۱ساعت','ادامه در ۱ساعت %','حرکت هم‌جهت ۱ساعت %','نمونهٔ ۴ساعت','ادامه در ۴ساعت %'],research.thresholds.map(r=>[E(r.label),N(r.threshold,3),N(r.eligible_candles,0),N(r.events,0),N(r.rate_pct),N(r.up,0),N(r.down,0),N(r.mean_range_pct,3),N(r.mean_body_pct,3),N(r.mean_efficiency_pct),N(r.forward_60m.samples,0),N(r.forward_60m.continuation_pct),N(r.forward_60m.aligned_mean_pct,3),N(r.forward_240m.samples,0),N(r.forward_240m.continuation_pct)]));
      $('extreme-table').innerHTML=table(['زمان محلی','Open','High','Low','Close','دامنه %','حرکت جهت‌دار %','سهم بدنه %','TR / ATR','حجم','بازدهٔ بعد ۱ساعت %','بازدهٔ بعد ۴ساعت %'],research.extremes.map(r=>[E(r.time),N(r.open),N(r.high),N(r.low),N(r.close),N(r.range_pct,3),N(r.return_pct,3),N(r.efficiency_pct),N(r.relative_range),N(r.volume),N(r.forward_60m_pct,3),N(r.forward_240m_pct,3)]));
    }
    function weeklyCalendar(){
      const state=getState(),metric=$('calendar-metric').value,limit=$('calendar-limit').value;
      let weeks=[...data.dimensions.week.rows].reverse();if(limit!=='all')weeks=weeks.slice(0,Number(limit));
      const lookup=new Map(data.daily.map(row=>[row.values.week+'|'+row.values.weekday,row]));
      const current=data.daily.filter(row=>weeks.some(w=>w.key===row.values.week));
      const values=current.map(row=>metric==='profit'?(journal?t(row).net_profit:null):row.market[metric]).filter(n=>typeof n==='number');
      const max=Math.max(...values.map(Math.abs),.00001);
      const dayNames=['شنبه','یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنجشنبه','جمعه'];
      $('weekly-calendar').innerHTML=table(['شروع هفته',...dayNames,'جمع هفته'],weeks.map(week=>{
        const cells=['<bdi dir="ltr">'+E(week.key)+'</bdi><br><span class="badge">'+(week.complete?'کامل':'ناقص')+'</span>'];
        for(let day=0;day<7;day++){
          const row=lookup.get(week.key+'|'+day);
          if(!row){cells.push('<span class="muted">داده ندارد</span>');continue;}
          const value=metric==='profit'?(journal?t(row).net_profit:null):row.market[metric];
          const ratio=typeof value==='number'?Math.min(1,Math.abs(value)/max):0;
          const color=value<0?'#b23540':'#087e83';
          cells.push('<button class="calendar-day" data-day="'+E(row.key)+'" style="border-bottom:3px solid '+color+';background:color-mix(in srgb,'+color+' '+Math.round(4+ratio*24)+'%,var(--panel))"><small>'+E(row.key.slice(5))+(row.complete?'':' · ناقص')+'</small><strong>'+N(value,metric==='profit'?2:3)+'</strong><small>'+N(journal?t(row).trades:null,0)+' معامله · <span class="'+signed(t(row).net_profit)+'">'+N(t(row).net_profit)+'</span></small></button>');
        }
        const wt=t(week);cells.push('<b>'+N(week.market.mean_range_pct,3)+'% دامنهٔ متوسط</b><br><span class="'+signed(wt.net_profit)+'">'+N(wt.net_profit)+'</span> · '+N(wt.trades,0)+' معامله<br><small>حرکت کل: '+N(week.market.period_return_pct)+'%</small>');return cells;
      }));
      $('weekly-calendar').querySelectorAll('[data-day]').forEach(button=>button.onclick=()=>onInspect(data.daily.find(r=>r.key===button.dataset.day)));
    }
    function conditions(){
      if(!journal){$('condition-panels').innerHTML=noData('برای بررسی شرایط سود و زیان، دفتر معاملات لازم است.');return;}
      const side=getState().side;
      $('condition-panels').innerHTML=research.trade_conditions.map(factor=>'<div class="panel"><h3>'+E(factor.title)+'</h3><div class="table-scroll"><table>'+table(['شرط','معامله','سود خالص','برد %','عامل سود','میانگین سود','هزینه','میانگین مدت؛ ساعت'],factor.rows.map(row=>{const m=row.trades[side];return[factor.key==='duration_group'?'<bdi dir="ltr">'+E(row.label)+'</bdi>':E(row.label),N(m.trades,0),'<span class="'+signed(m.net_profit)+'">'+N(m.net_profit)+'</span>',N(m.win_rate_pct),N(m.profit_factor),N(m.mean_profit),N(m.total_fees),N(m.mean_duration_hours)];}))+'</table></div></div>').join('');
    }
    function history(){
      if(!selected){$('history-title').textContent='گروهی انتخاب نشده است';$('history-table').innerHTML='';return;}
      const state=getState(),rows=profileRows(data,selectedDimension,selected.key);
      $('history-title').innerHTML=L(selected.label)+' <span class="badge">'+E(state.basis==='entry'?'انتساب سود به ورود':'انتساب سود به خروج')+' · '+E(state.side.toUpperCase())+'</span>';
      const prefix=state.basis+'_'+state.side+'_',active=rows.filter(r=>r[prefix+'trades']>0),positive=active.filter(r=>r[prefix+'net_profit']>0).length;
      const observed=rows.filter(r=>r.candles>0),half=Math.floor(observed.length/2),mean=list=>list.length?list.reduce((s,r)=>s+r.mean_range_pct,0)/list.length:null;
      const earlier=mean(observed.slice(0,half)),later=mean(observed.slice(half));
      const stats=[['ماه دارای داده',observed.length],['ماه سودده / فعال',journal?positive+' / '+active.length:'—'],['دامنهٔ نیمهٔ قدیمی‌تر؛ %',F(earlier,3)],['دامنهٔ نیمهٔ اخیر؛ %',F(half?later:null,3)]];
      $('history-kpis').innerHTML=stats.map(([label,value])=>'<div><label>'+E(label)+'</label><strong>'+E(value)+'</strong></div>').join('');
      if(!rows.length){$('history-chart').innerHTML=noData('برای این بُعد، جزئیات در جدول اصلی یا تقویم هفتگی است. سابقهٔ ماهانه برای گروه‌های تکرارشوندهٔ نیمه، روز هفته، ساعت و بازه محاسبه می‌شود.');$('history-table').innerHTML='';$('history-note').textContent='';renderJournal();return;}
      const hasTrades=journal&&active.length>0;
      const max=Math.max(...rows.map(r=>r.mean_range_pct||0),.001)*1.1,profitMax=Math.max(...rows.map(r=>Math.abs(r[prefix+'net_profit']||0)),1),w=1100,left=60,bottom=210,top=20,step=(w-left-45)/rows.length;
      let svg='<svg viewBox="0 0 1100 270" role="img" aria-label="سابقهٔ ماهانهٔ گروه"><line class="axis" x1="60" x2="1055" y1="210" y2="210"/>';
      for(let i=0;i<4;i++){const y=bottom-(bottom-top)*i/3;svg+='<line class="axis" x1="60" x2="1055" y1="'+y+'" y2="'+y+'"/><text x="52" y="'+(y+4)+'" text-anchor="end">'+F(max*i/3,2)+'%</text>';}
      let path='';rows.forEach((r,i)=>{const x=left+(i+.5)*step,y=bottom-(r.mean_range_pct||0)/max*(bottom-top),profit=r[prefix+'net_profit']||0,bh=profit/profitMax*75;
        if(hasTrades)svg+='<rect x="'+(x-step*.3)+'" y="'+(135-Math.max(0,bh))+'" width="'+Math.max(1,step*.6)+'" height="'+Math.abs(bh)+'" fill="'+(profit<0?'#b23540':'#459f75')+'" opacity=".35"><title>'+E(r.month)+' | سود '+F(profit)+'</title></rect>';
        if(r.candles>0){let consecutive=i>0&&rows[i-1].candles>0&&(Number(r.month.slice(0,4))*12+Number(r.month.slice(5))) - (Number(rows[i-1].month.slice(0,4))*12+Number(rows[i-1].month.slice(5)))===1;path+=(i===0||!consecutive?'M':'L')+x.toFixed(2)+','+y.toFixed(2);svg+='<circle cx="'+x+'" cy="'+y+'" r="2.5" fill="#229e99"><title>'+E(r.month)+' | '+F(r.mean_range_pct,3)+'%</title></circle>';}
        if(i%Math.max(1,Math.ceil(rows.length/12))===0)svg+='<text x="'+x+'" y="239" text-anchor="middle">'+E(r.month)+'</text>';
      });
      svg+='<path class="series" d="'+path+'"/>';
      if(hasTrades)svg+='<line class="axis" stroke-dasharray="4 4" x1="60" x2="1055" y1="135" y2="135"/><text x="1060" y="62">'+F(profitMax,0)+'</text><text x="1060" y="138">0</text><text x="1060" y="212">'+F(-profitMax,0)+'</text>';
      svg+='</svg>';
      $('history-chart').innerHTML=svg;
      const completeMonths=new Map();for(const row of data.dimensions.month_half.rows){const m=row.values.month;completeMonths.set(m,(completeMonths.get(m)??true)&&row.complete);}
      $('history-table').innerHTML=table(['ماه','پوشش ماه در منبع','کندل / روز','دامنه %','بدنه %','شارپ %','شارپ نسبی %','صعودی %','معامله','سود خالص','برد %','هزینه','سود Long','سود Short'],rows.map(r=>[E(r.month),'<span class="badge">'+(completeMonths.get(r.month)?'ماه کامل':'ماه ناقص')+'</span>',N(r.candles,0)+' / '+N(r.days,0),N(r.mean_range_pct,3),N(r.mean_body_pct,3),N(r.sharp_rate_pct),N(r.relative_sharp_rate_pct),N(r.up_rate_pct),N(journal?r[prefix+'trades']:null,0),'<span class="'+signed(r[prefix+'net_profit'])+'">'+N(journal?r[prefix+'net_profit']:null)+'</span>',N(journal&&r[prefix+'trades']?r[prefix+'wins']/r[prefix+'trades']*100:null),N(journal?r[prefix+'total_fees']:null),N(journal?r[state.basis+'_long_net_profit']:null),N(journal?r[state.basis+'_short_net_profit']:null)]));
      $('history-note').textContent='خط فیروزه‌ای و محور چپ: دامنهٔ متوسط (%). '+(hasTrades?'ستون و محور راست: سود خالص در واحد پول حساب؛ صفر سود در خط میانیِ خط‌چین است. ':'برای این انتخاب معاملهٔ ثبت‌شده‌ای وجود ندارد؛ محور سود نمایش داده نمی‌شود. ')+'مقایسهٔ قدیم/اخیر، میانگینِ ماه‌ها با وزن برابر است. پایداری به معنای تضمین تکرار الگو نیست. ماه‌های بدون داده به هم وصل نمی‌شوند.';
      renderJournal();
    }
    function setOptions(rows,dimension){
      availableGroups=rows;selectedDimension=dimension;
      if(!rows.includes(selected))selected=rows[0]||null;
      $('research-group').innerHTML=rows.map((row,i)=>'<option value="'+i+'">'+E(row.label).replace(/\d{2}:\d{2}–\d{2}:\d{2}/g,value=>'\u2066'+value+'\u2069')+'</option>').join('');
      if(selected)$('research-group').value=String(rows.indexOf(selected));history();
    }
    function setGroup(row,dimension){selected=row;selectedDimension=dimension;history();}
    function renderJournal(){
      const state=getState(),scope=$('journal-scope').value;
      journalRows=journal?research.trade_events.filter(event=>eventMatches(event,{side:state.side,basis:state.basis,
        query:$('journal-search').value,outcome:$('journal-outcome').value,
        group:scope==='selected'?selected:null,columns:data.dimensions[selectedDimension]?.columns||['date']})):[];
      journalRows.sort((a,b)=>b.close_time.localeCompare(a.close_time));
      const pages=Math.max(1,Math.ceil(journalRows.length/40));journalPage=Math.max(0,Math.min(journalPage,pages-1));
      const rows=journalRows.slice(journalPage*40,(journalPage+1)*40),profit=journalRows.reduce((sum,r)=>sum+r.profit,0),fees=journalRows.every(r=>typeof r.fee_paid==='number')?journalRows.reduce((sum,r)=>sum+r.fee_paid,0):null;
      $('journal-summary').textContent=(scope==='selected'&&selected?'گروه '+selected.label+' · ':'')+'سود خالص ردیف‌های فعلی: '+F(journal?profit:null)+' · هزینهٔ ثبت‌شده: '+F(journal?fees:null)+' · زمان‌ها محلی؛ مبنای گروه‌بندی '+(state.basis==='entry'?'ورود':'خروج');
      $('journal-table').innerHTML=journal?table(['شناسه / ردیف منبع','جهت','ورود محلی','خروج محلی','قیمت ورود','قیمت خروج','مارجین','اهرم','سود خالص','هزینه','بازده مارجین %','مدت؛ ساعت','وضعیت کندل قبل','دلیل خروج'],rows.map(r=>[E(r.trade_id||'—')+'<br><small>'+E(r.source_row)+'</small>',E(r.side.toUpperCase()),E(r.open_local),E(r.close_local),N(r.entry_price),N(r.close_price),N(r.amount),N(r.leverage),'<span class="'+signed(r.profit)+'">'+N(r.profit)+'</span>',N(r.fee_paid),N(r.margin_return_pct),N(r.duration_hours),E(r.prior_sharp==='sharp'?'شارپ':r.prior_sharp==='ordinary'?'عادی':'ناموجود'),E(r.reason||'—')])):'<tbody><tr><td>'+noData('دفتر معاملات برای این مطالعه موجود نیست.')+'</td></tr></tbody>';
      $('journal-count').textContent=F(journalRows.length,0)+' معامله';$('journal-page').textContent=(journalPage+1)+' / '+pages;
      $('journal-prev').disabled=journalPage===0;$('journal-next').disabled=journalPage===pages-1;
    }
    $('calendar-metric').onchange=weeklyCalendar;$('calendar-limit').onchange=weeklyCalendar;
    $('research-group').onchange=()=>{selected=availableGroups[Number($('research-group').value)]||null;history();};
    for(const id of ['journal-scope','journal-outcome'])$(id).onchange=()=>{journalPage=0;renderJournal();};
    $('journal-search').oninput=()=>{journalPage=0;renderJournal();};
    $('journal-prev').onclick=()=>{journalPage--;renderJournal();};$('journal-next').onclick=()=>{journalPage++;renderJournal();};
    $('export-journal').onclick=()=>{
      const fields=['trade_id','side','open_time','close_time','entry_price','close_price','amount','leverage','profit','fee_paid','margin_return_pct','duration_hours','prior_sharp','prior_relative','prior_shape','reason','source_row'];
      const quote=value=>{let s=String(value??'');if(typeof value==='string'&&/^[=+@-]/.test(s))s="'"+s;return /[",\r\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;};
      download('temporal_filtered_trades.csv','\ufeff'+fields.join(',')+'\r\n'+journalRows.map(r=>fields.map(key=>quote(r[key])).join(',')).join('\r\n'),'text/csv;charset=utf-8');
    };
    movement();
    return {setOptions,setGroup,render(){halfMatrix();weeklyCalendar();conditions();history();}};
  };
})();
