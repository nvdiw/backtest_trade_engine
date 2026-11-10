/* Offline range calculation. Kept free of DOM and tested against the Python study. */
(function(){
  'use strict';
  const Hourly=typeof module!=='undefined'&&module.exports?require('./hourly.js'):self.CandleHourly;
  const Direction=typeof module!=='undefined'&&module.exports?require('./direction.js'):self.CandleDirection;
  const Probability=typeof module!=='undefined'&&module.exports?require('./probability.js'):self.CandleProbability;
  const Trend=typeof module!=='undefined'&&module.exports?require('./trend.js'):self.CandleTrend;
  const Screen=typeof module!=='undefined'&&module.exports?require('./screen.js'):self.CandleScreen;
  const Path=typeof module!=='undefined'&&module.exports?require('./path.js'):self.CandlePath;
  const Seasonality=typeof module!=='undefined'&&module.exports?require('./seasonality.js'):self.CandleSeasonality;
  const Priorities=typeof module!=='undefined'&&module.exports?require('./priorities.js'):self.CandlePriorities;
  const STEP=15*60*1000;
  const DAYS=['شنبه','یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنجشنبه','جمعه'];
  const RULES=['range_025','range_050','range_100','range_200','body_030','range_p90','directional'];
  const HISTORY=['half','weekday','hour','slot','half_weekday','half_hour','weekday_hour','weekday_slot'];
  const HISTORY_FIELDS=['candles','days','mean_range_pct','mean_body_pct','mean_body_share_pct',
    'up_candles','down_candles',...RULES.map(key=>'events_'+key)];
  const finite=n=>typeof n==='number'&&Number.isFinite(n);
  const mean=values=>values.length?values.reduce((sum,n)=>sum+n,0)/values.length:null;
  function quantile(sorted,q){
    if(!sorted.length)return null;
    const at=(sorted.length-1)*q,low=Math.floor(at),high=Math.ceil(at);
    return sorted[low]+(sorted[high]-sorted[low])*(at-low);
  }
  function validDate(date){
    if(!/^\d{4}-\d{2}-\d{2}$/.test(date))return false;
    const stamp=Date.parse(date+'T00:00:00Z');
    return Number.isFinite(stamp)&&new Date(stamp).toISOString().slice(0,10)===date;
  }
  const shiftDate=(date,days)=>new Date(Date.parse(date+'T00:00:00Z')+days*86400000).toISOString().slice(0,10);
  function localClock(timezone){
    const formatter=new Intl.DateTimeFormat('en-CA',{timeZone:timezone,year:'numeric',month:'2-digit',
      day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
    function stamp(ms){
      const parts=Object.fromEntries(formatter.formatToParts(new Date(ms)).map(p=>[p.type,p.value]));
      const day=parts.year.padStart(4,'0')+'-'+parts.month+'-'+parts.day;
      const local=day+'T'+parts.hour+':'+parts.minute+':'+parts.second;
      const offset=Math.round((Date.parse(local+'Z')-ms)/60000),absolute=Math.abs(offset);
      return local+(offset<0?'-':'+')+String(Math.floor(absolute/60)).padStart(2,'0')+':'+String(absolute%60).padStart(2,'0');
    }
    function boundary(date){
      // First 15-minute instant of the local calendar day, including midnight DST changes.
      const utc=Date.parse(date+'T00:00:00Z');
      let low=Math.floor((utc-2*86400000)/STEP),high=Math.ceil((utc+2*86400000)/STEP);
      while(low<high){const middle=Math.floor((low+high)/2);
        if(stamp(middle*STEP).slice(0,10)<date)low=middle+1;else high=middle;
      }
      return low*STEP;
    }
    return {stamp,boundary};
  }
  function itemsFrom(rows){
    return rows.map(raw=>{
      const [time,open,high,low,close,volume,early]=raw,date=time.slice(0,10),month=date.slice(0,7);
      const day=Number(date.slice(8)),hour=Number(time.slice(11,13)),minute=Number(time.slice(14,16));
      const weekday=(new Date(date+'T00:00:00Z').getUTCDay()+1)%7;
      const range=(high-low)/open*100,body=Math.abs(close-open)/open*100,change=(close/open-1)*100;
      return {time,epoch:Date.parse(time),open,high,low,close,volume,early,date,month,day,hour,
        slot:hour*60+minute,weekday,week:shiftDate(date,-weekday),half:day<=15?1:2,
        year:Number(date.slice(0,4)),month_of_year:Number(date.slice(5,7)),
        range,body,change,bodyShare:high===low?null:Math.abs(close-open)/(high-low)*100,
        upper:(high-Math.max(open,close))/open*100,lower:(Math.min(open,close)-low)/open*100};
    });
  }
  function markEvents(items){
    const p90=quantile(items.map(item=>item.range).sort((a,b)=>a-b),.9);
    for(const item of items)item.events=[item.range>=.25,item.range>=.5,item.range>=1,item.range>=2,
      item.body>=.3,item.range>0&&item.range>=p90,item.range>=.5&&item.bodyShare>=60].map(Number);
    return p90;
  }
  function statistics(items){
    const ranges=items.map(item=>item.range).sort((a,b)=>a-b),bodies=items.map(item=>item.body).sort((a,b)=>a-b);
    const average=mean(ranges),n=items.length;
    const result={candles:n,days:new Set(items.map(item=>item.date)).size,months:new Set(items.map(item=>item.month)).size,
      mean_range_pct:average,median_range_pct:quantile(ranges,.5),p90_range_pct:quantile(ranges,.9),
      p95_range_pct:quantile(ranges,.95),p99_range_pct:quantile(ranges,.99),max_range_pct:ranges.at(-1),
      std_range_pct:n>1?Math.sqrt(ranges.reduce((sum,x)=>sum+(x-average)**2,0)/(n-1)):null,
      mean_body_pct:mean(bodies),median_body_pct:quantile(bodies,.5),
      mean_return_pct:mean(items.map(item=>item.change)),mean_abs_return_pct:mean(items.map(item=>Math.abs(item.change))),
      up_candles:items.filter(item=>item.change>0).length,down_candles:items.filter(item=>item.change<0).length,
      flat_candles:items.filter(item=>item.change===0).length,
      mean_body_share_pct:mean(items.map(item=>item.bodyShare).filter(finite)),
      mean_upper_wick_pct:mean(items.map(item=>item.upper)),mean_lower_wick_pct:mean(items.map(item=>item.lower)),
      mean_volume:mean(items.map(item=>item.volume).filter(finite))};
    RULES.forEach((key,i)=>result['events_'+key]=items.reduce((sum,item)=>sum+item.events[i],0));
    return result;
  }
  const groupKey=(item,columns)=>columns.map(key=>item[key]).join('|');
  function groupItems(items,columns){
    const groups=new Map();
    for(const item of items){const key=groupKey(item,columns);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(item);}
    return [...groups].sort((a,b)=>{
      for(const column of columns){const x=a[1][0][column],y=b[1][0][column];if(x!==y)return x<y?-1:1;}return 0;
    });
  }
  const timeLabel=minutes=>String(Math.floor(minutes/60)).padStart(2,'0')+':'+String(minutes%60).padStart(2,'0');
  function label(columns,values){
    return columns.map(key=>key==='half'?(values[key]===1?'روز ۱ تا ۱۵':'روز ۱۶ تا پایان ماه'):
      key==='weekday'?DAYS[values[key]]:key==='hour'?timeLabel(values[key]*60)+'–'+timeLabel((values[key]+1)*60):
      key==='slot'?timeLabel(values[key])+'–'+timeLabel(values[key]+15):String(values[key])).join(' · ');
  }
  function makeRows(items,columns,config){
    return groupItems(items,columns).map(([key,group])=>{
      const values=Object.fromEntries(columns.map(column=>[column,group[0][column]])),stats=statistics(group);
      const period=columns.some(key=>['date','week','month'].includes(key));
      return {key,label:label(columns,values),values,...stats,
        sufficient:stats.candles>=config.minimum_candles&&stats.days>=(columns.includes('date')?1:config.minimum_days)
          &&(period||stats.months>=config.minimum_months)};
    });
  }
  function coverage(rows,reference){
    const lookup=new Map(reference.map(row=>[row.key,row]));
    for(const row of rows){const original=lookup.get(row.key);if(!original)throw new Error('مرز تقویمی گروه موجود نیست.');
      Object.assign(row,{expected_candles:original.expected_candles,coverage_pct:row.candles/original.expected_candles*100,
        complete:row.candles===original.expected_candles,start_utc:original.start_utc,end_exclusive_utc:original.end_exclusive_utc});
    }
  }
  function histories(items,dimensions){
    const result={};
    for(const dimension of HISTORY){const columns=dimensions[dimension].columns,groups={};
      for(const [,group] of groupItems(items,['month',...columns])){
        const counts=RULES.map((key,i)=>group.reduce((sum,item)=>sum+item.events[i],0));
        const row=[group[0].month,group.length,new Set(group.map(item=>item.date)).size,
          mean(group.map(item=>item.range)),mean(group.map(item=>item.body)),
          mean(group.map(item=>item.bodyShare).filter(finite)),group.filter(item=>item.change>0).length,
          group.filter(item=>item.change<0).length,...counts];
        const key=groupKey(group[0],columns);(groups[key]??=[]).push(row);
      }
      result[dimension]=groups;
    }
    return {columns:['month',...HISTORY_FIELDS],dimensions:result};
  }
  function pairedHalves(rows){
    const months=new Map();for(const row of rows){const key=row.values.month;if(!months.has(key))months.set(key,{});months.get(key)[row.values.half]=row;}
    return Object.fromEntries(RULES.map(rule=>{
      const observations=[];for(const [month,halves] of months){const a=halves[1],b=halves[2];if(!a?.complete||!b?.complete)continue;
        const first=a['events_'+rule]/a.candles*100,second=b['events_'+rule]/b.candles*100;
        observations.push({month,first_rate_pct:first,second_rate_pct:second,difference_pp:first-second,
          first_events:a['events_'+rule],second_events:b['events_'+rule],
          first_mean_range_pct:a.mean_range_pct,second_mean_range_pct:b.mean_range_pct});
      }
      return [rule,{months:observations.length,first_higher:observations.filter(row=>row.difference_pp>1e-12).length,
        second_higher:observations.filter(row=>row.difference_pp< -1e-12).length,
        ties:observations.filter(row=>Math.abs(row.difference_pp)<=1e-12).length,observations}];
    }));
  }
  function dailyProfiles(daily,monthRows,config){
    const thresholds=[1,2,3,5],completeMonths=new Set(monthRows.filter(row=>row.complete).map(row=>row.key));
    const byMonth=new Map(),byDay=new Map();
    for(const row of daily){const month=row.values.month,day=row.values.day;
      if(!byDay.has(day))byDay.set(day,[]);byDay.get(day).push(row);
      if(!byMonth.has(month))byMonth.set(month,[]);if(row.complete)byMonth.get(month).push(row);}
    for(const row of daily){const reference=byMonth.get(row.values.month),ranges=reference.map(row=>row.day_range_pct).sort((a,b)=>a-b);
      const comparable=row.complete&&completeMonths.has(row.values.month);
      Object.assign(row,{month_reference_complete:comparable,
        month_day_rank:comparable?1+ranges.filter(value=>value>row.day_range_pct+1e-12).length:null,
        month_reference_days:comparable?reference.length:null,
        above_month_median:comparable?row.day_range_pct>quantile(ranges,.5)+1e-12:null});}
    const completeRanges=daily.filter(row=>row.complete).map(row=>row.day_range_pct).sort((a,b)=>a-b),p90=quantile(completeRanges,.9),profiles={};
    const percentage=(count,total)=>total?count/total*100:null;
    for(const mode of ['complete','observed'])profiles[mode]=[...byDay].sort((a,b)=>a[0]-b[0]).map(([day,observed])=>{
      const selected=observed.filter(row=>mode==='observed'||row.complete),n=selected.length;
      const months=new Set(selected.map(row=>row.values.month)).size,ranges=selected.map(row=>row.day_range_pct).sort((a,b)=>a-b);
      const references=selected.filter(row=>row.month_reference_complete),above=references.filter(row=>row.above_month_median).length,
        wins=references.filter(row=>row.month_day_rank===1).length,up=selected.filter(row=>row.day_return_pct>0).length,down=selected.filter(row=>row.day_return_pct<0).length;
      const average=key=>mean(selected.map(row=>row[key]).filter(finite));
      return {day,label:'روز '+day+' ماه',observed_days:observed.length,complete_days:observed.filter(row=>row.complete).length,
        incomplete_days:observed.filter(row=>!row.complete).length,sample_days:n,sample_months:months,
        sufficient:n>=config.minimum_days&&months>=config.minimum_months,
        mean_day_range_pct:mean(ranges),median_day_range_pct:quantile(ranges,.5),p90_day_range_pct:quantile(ranges,.9),max_day_range_pct:ranges.at(-1)??null,
        mean_day_body_pct:average('day_body_pct'),mean_day_return_pct:average('day_return_pct'),mean_day_body_share_pct:average('day_body_share_pct'),
        mean_open_index:n?100:null,mean_high_index:mean(selected.map(row=>row.daily_high/row.daily_open*100)),
        mean_low_index:mean(selected.map(row=>row.daily_low/row.daily_open*100)),mean_close_index:mean(selected.map(row=>row.daily_close/row.daily_open*100)),
        mean_day_upper_wick_pct:average('day_upper_wick_pct'),mean_day_lower_wick_pct:average('day_lower_wick_pct'),
        up_days:up,down_days:down,flat_days:n-up-down,up_rate_pct:percentage(up,n),candles:selected.reduce((sum,row)=>sum+row.candles,0),
        reference_months:references.length,above_month_median_days:above,above_month_median_rate_pct:percentage(above,references.length),
        month_wins:wins,month_win_rate_pct:percentage(wins,references.length),
        ...Object.fromEntries(RULES.map(key=>['events_'+key,selected.reduce((sum,row)=>sum+row['events_'+key],0)])),
        ...Object.fromEntries(thresholds.map(threshold=>['daily_events_'+threshold,ranges.filter(value=>value>=threshold).length])),
        daily_events_p90:p90===null?null:ranges.filter(value=>value>0&&value>=p90).length};
    });
    return {unit:'calendar_day_ohlc',default_sample:'complete',thresholds,percentile90_range_pct:p90,
      complete_days:completeRanges.length,incomplete_days:daily.length-completeRanges.length,
      complete_reference_months:completeMonths.size,profiles,
      quality_review:{range_threshold_pct:100,days:daily.filter(row=>row.day_range_pct>=100).map(row=>({date:row.key,
        range_pct:row.day_range_pct,open:row.daily_open,high:row.daily_high,low:row.daily_low,close:row.daily_close}))}};
  }
  function analyzeRange(base,start,end,settings={}){
    const config={...base.config};
    for(const key of ['direction_neutral_pct','direction_body_min_share','direction_wick_max_share'])if(key in settings){const value=settings[key];if(!finite(value)||value<0||value>100)throw new Error('حد جهت و سهم بدنه باید عددی بین صفر و صد باشد.');config[key]=value;}
    if(config.direction_wick_max_share>=config.direction_body_min_share)throw new Error('حد سهم بدنه باید از حد سهم بدنه در حالت سایه‌غالب بزرگ‌تر باشد.');
    base={...base,config};
    if(!validDate(start)||!validDate(end))throw new Error('تاریخ شروع و پایان معتبر را با قالب YYYY-MM-DD وارد کنید.');
    if(start>end)throw new Error('تاریخ شروع باید قبل از تاریخ پایان یا برابر آن باشد.');
    if(!base.raw_candles?.rows?.length)throw new Error('برای انتخاب بازه، گزارش را با نسخهٔ جدید candle_study.py دوباره بسازید.');
    const all=base.raw_candles.rows,min=all[0][0].slice(0,10),max=all.at(-1)[0].slice(0,10);
    if(start<min||end>max)throw new Error('بازه باید داخل دادهٔ موجود از '+min+' تا '+max+' باشد.');
    const rows=all.filter(row=>row[0].slice(0,10)>=start&&row[0].slice(0,10)<=end);
    if(!rows.length)throw new Error('در بازهٔ انتخابی هیچ کندل مشاهده‌شده‌ای وجود ندارد.');
    const items=itemsFrom(rows),p90=markEvents(items),clock=localClock(base.config.timezone),dimensions={};
    for(const [key,dimension] of Object.entries(base.dimensions))dimensions[key]={title:dimension.title,
      columns:dimension.columns,rows:makeRows(items,dimension.columns,base.config)};
    for(const key of ['month','month_half','week'])coverage(dimensions[key].rows,base.dimensions[key].rows);
    const daily=makeRows(items,['date'],base.config);coverage(daily,base.daily);
    const byDay=new Map(groupItems(items,['date']));
    for(const row of daily){const group=byDay.get(row.key),first=group[0],last=group.at(-1);
      Object.assign(row.values,{day:first.day,weekday:first.weekday,month:first.month,week:first.week});
      const high=group.reduce((m,item)=>item.high>m.high?item:m,first),low=group.reduce((m,item)=>item.low<m.low?item:m,first),span=high.high-low.low;
      Object.assign(row,{daily_open:first.open,daily_high:high.high,daily_low:low.low,daily_close:last.close,
        day_range_pct:span/first.open*100,day_return_pct:(last.close/first.open-1)*100,day_body_pct:Math.abs(last.close-first.open)/first.open*100,
        day_body_share_pct:span?Math.abs(last.close-first.open)/span*100:null,
        day_upper_wick_pct:(high.high-Math.max(first.open,last.close))/first.open*100,
        day_lower_wick_pct:(Math.min(first.open,last.close)-low.low)/first.open*100,
        day_up_excursion_pct:(high.high/first.open-1)*100,day_down_excursion_pct:(1-low.low/first.open)*100,
        day_close_position_pct:span?(last.close-low.low)/span*100:null,
        daily_volume:base.source.volume_available?group.reduce((sum,item)=>sum+item.volume,0):null,
        day_high_time:high.time,day_low_time:low.time,day_first_candle_time:first.time,day_last_candle_time:last.time});
    }
    const dailyStudy=dailyProfiles(daily,dimensions.month.rows,base.config);
    const hourlyStudy=Hourly.analyzeHours(items,daily,base.hourly_study.calendar,base.config,clock.stamp);
    const directionStudy=Direction.build(hourlyStudy,daily,base.config);
    const probabilityStudy=Probability.build(items,hourlyStudy,daily,base.config,directionStudy.split_date);
    const trendStudy=Trend.build(items,base.config,directionStudy.split_date,clock);
    const bins=new Map();for(const item of items){const key=item.epoch-(item.slot%60)*60000;if(!bins.has(key))bins.set(key,[]);bins.get(key).push(item);}
    const hourRows=[];let incomplete=0;
    for(const [time,group] of bins){if(group.length!==4){incomplete++;continue;}
      hourRows.push([clock.stamp(time),group[0].open,group.reduce((m,item)=>Math.max(m,item.high),-Infinity),
        group.reduce((m,item)=>Math.min(m,item.low),Infinity),group.at(-1).close,
        base.source.volume_available?group.reduce((sum,item)=>sum+item.volume,0):null,0]);
    }
    const hourly=itemsFrom(hourRows),hourP90=hourly.length?markEvents(hourly):null;
    const first=items[0],last=items.at(-1),overall=makeRows(items.map(item=>({...item,all:'all'})),['all'],base.config)[0];
    const source={...base.source,candles:items.length,missing_candles:Math.round((last.epoch-first.epoch)/STEP)+1-items.length,
      early_close_timestamps:items.reduce((sum,item)=>sum+(item.early?1:0),0),
      requested_start_utc:new Date(clock.boundary(start)).toISOString(),requested_end_exclusive_utc:new Date(clock.boundary(shiftDate(end,1))).toISOString(),
      start_utc:new Date(first.epoch).toISOString(),end_exclusive_utc:new Date(last.epoch+STEP).toISOString(),
      start_local:first.time,end_exclusive_local:clock.stamp(last.epoch+STEP)};
    const edges=[0,.05,.1,.15,.2,.3,.5,.75,1,1.5,2,3,5,10,Infinity];
    const distribution=edges.slice(0,-1).map((lower,i)=>{
      const selected=items.filter(item=>item.range>=lower&&item.range<edges[i+1]);
      return {lower,upper:finite(edges[i+1])?edges[i+1]:null,candles:selected.length,
        up:selected.filter(item=>item.change>0).length,down:selected.filter(item=>item.change<0).length,
        ...Object.fromEntries(RULES.map((key,j)=>['events_'+key,selected.reduce((sum,item)=>sum+item.events[j],0)]))};
    });
    const extremes=[...items].sort((a,b)=>b.range-a.range).slice(0,100).map(item=>({time:item.time,open:item.open,
      high:item.high,low:item.low,close:item.close,range_pct:item.range,body_pct:item.body,return_pct:item.change,
      body_share_pct:item.bodyShare,volume:item.volume}));
    const payload={schema_version:11,kind:base.kind,calendar:base.calendar,config:base.config,source,
      rules:base.rules.map(rule=>rule.key==='range_p90'?{...rule,threshold:p90}:rule),overall,dimensions,daily,daily_study:dailyStudy,hourly_study:hourlyStudy,direction_study:directionStudy,probability_study:probabilityStudy,trend_study:trendStudy,
      hourly_candles:{candles:hourly.length,incomplete_hours:incomplete,percentile90_range_pct:hourP90,
        rows:hourly.length?makeRows(hourly,['hour'],base.config):[]},
      monthly_history:histories(items,base.dimensions),paired_halves:pairedHalves(dimensions.month_half.rows),
      extremes,distribution,period_summary:{open:first.open,close:last.close,
        high:items.reduce((m,item)=>Math.max(m,item.high),-Infinity),low:items.reduce((m,item)=>Math.min(m,item.low),Infinity),
        change_pct:(last.close/first.open-1)*100},raw_candles:{columns:base.raw_candles.columns,rows},
      selection:{start_date:start,end_date:end,end_inclusive:true,timezone:base.config.timezone}};
    const screenContext=new Screen.Context(payload);payload.screen_study={default_query:Screen.DEFAULT,views:Object.fromEntries(['weekday','day','month_of_year','month_weekday','month','date'].map(axis=>[axis,screenContext.query({axis})]))};
    payload.path_study={default_query:Screen.DEFAULT,default_group:'0',default_options:Path.DEFAULT,result:new Path.Context(payload).analyze(screenContext.query({axis:'weekday'},'0').evidence,'day','raw')};
    payload.seasonality_study=Seasonality.build(payload,screenContext);
    payload.priorities_study=Priorities.build(payload,screenContext);
    return payload;
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={analyzeRange,quantile,validDate};
  else{let base;self.onmessage=event=>{
    const message=event.data;
    try{if(message.type==='init'){base=message.base;return;}
      self.postMessage({id:message.id,data:analyzeRange(base,message.start,message.end,message.directionSettings)});
    }catch(error){self.postMessage({id:message.id,error:error.message});}
  };}
})();
