/* Empirical colour frequencies, with visible denominators and pointwise intervals. */
(function(){
  'use strict';
  const SIDES=['up','down','neutral'],COUNTERS=['raw_up','raw_down','raw_neutral','band_up','band_down','band_neutral'];
  const YEAR_COLUMNS=['year','n',...COUNTERS,'mean_return_pct','median_range_pct'];
  function wilson(success,total){if(!total)return [null,null];const z=1.959963984540054,z2=z*z,p=success/total,den=1+z2/total;
    const center=(p+z2/(2*total))/den,radius=z*Math.sqrt(p*(1-p)/total+z2/(4*total*total))/den;return [Math.max(0,center-radius)*100,Math.min(1,center+radius)*100];}
  function models(stats){return Object.fromEntries(['raw','band'].map(model=>{const counts=Object.fromEntries(SIDES.map(side=>[side,stats[model+'_'+side]||0]));return [model,{counts,
    rates_pct:Object.fromEntries(SIDES.map(side=>[side,stats.n?counts[side]/stats.n*100:null])),wilson95_pct:Object.fromEntries(SIDES.map(side=>[side,wilson(counts[side],stats.n)]))}];}));}
  const empty=()=>({n:0,...Object.fromEntries(COUNTERS.map(key=>[key,0]))});
  const summary=stats=>({n:stats?.n||0,models:models(stats||empty())});
  const quantile=(values,q)=>{if(!values.length)return null;const sorted=[...values].sort((a,b)=>a-b),at=(sorted.length-1)*q;return sorted[Math.floor(at)]+(sorted[Math.ceil(at)]-sorted[Math.floor(at)])*(at-Math.floor(at));};
  function accumulator(){return {...empty(),dates:new Set(),years:new Set(),returns:[],ranges:[],sumReturn:0,sumRange:0,sumBody:0,older:empty(),newer:empty(),yearly:new Map()};}
  function addCounter(stats,values){stats.n++;for(let i=0;i<COUNTERS.length;i++)stats[COUNTERS[i]]+=values[i];}
  function add(stats,row,counters,split){
    addCounter(stats,counters);stats.dates.add(row.date);stats.years.add(row.year);stats.returns.push(row.change);stats.ranges.push(row.range);
    stats.sumReturn+=row.change;stats.sumRange+=row.range;stats.sumBody+=row.body;
    if(split)addCounter(row.date<split?stats.older:stats.newer,counters);
    if(!stats.yearly.has(row.year))stats.yearly.set(row.year,{...empty(),sumReturn:0,ranges:[]});
    const year=stats.yearly.get(row.year);addCounter(year,counters);year.sumReturn+=row.change;year.ranges.push(row.range);
  }
  function build(items,hourly,daily,config,split){
    const units={},specs=[['slot','پنجرهٔ ۱۵ دقیقه‌ای',['slot'],'15min'],['weekday_slot','روز هفته × ۱۵ دقیقه',['weekday','slot'],'15min'],
      ['hour','ساعت روز',['hour'],'hour'],['day','شمارهٔ روز ماه',['day'],'day'],['weekday','روز هفته؛ OHLC روزانه',['weekday'],'day'],
      ['annual_day','تاریخ تکرارشوندهٔ سال؛ میلادی',['month_day'],'day']];
    for(const [name,title,keys,observation] of specs){const modes=observation==='15min'?['observed']:['complete','observed'];
      units[name]={title,observation,default_sample:observation==='15min'?'observed':'complete',keys,opportunities:new Map(),groups:Object.fromEntries(modes.map(mode=>[mode,new Map()])),base:Object.fromEntries(modes.map(mode=>[mode,empty()])),baseYears:Object.fromEntries(modes.map(mode=>[mode,new Map()]))};}
    function opportunity(name,values,count){const u=units[name],key=u.keys.map(col=>values[col]).join('|');if(!u.opportunities.has(key))u.opportunities.set(key,{key,values,expected:0});u.opportunities.get(key).expected+=count;}
    const calendar=hourly.calendar.filter(day=>day.date>=items[0].date&&day.date<=items.at(-1).date);
    for(const entry of calendar){const date=entry.date,weekday=(new Date(date+'T00:00:00Z').getUTCDay()+1)%7,day=Number(date.slice(8));
      for(let hour=0;hour<24;hour++){opportunity('hour',{hour},entry.expected[hour]);for(let quarter=0;quarter<4;quarter++){const slot=hour*60+quarter*15;opportunity('slot',{slot},entry.expected[hour]);opportunity('weekday_slot',{weekday,slot},entry.expected[hour]);}}
      opportunity('day',{day},1);opportunity('weekday',{weekday},1);opportunity('annual_day',{month_day:date.slice(5)},1);}
    function feed(names,row){const rawUp=row.close>row.open,rawDown=row.close<row.open,bandUp=row.change>config.direction_neutral_pct,bandDown=row.change< -config.direction_neutral_pct;
      const counters=[rawUp,rawDown,!rawUp&&!rawDown,bandUp,bandDown,!bandUp&&!bandDown].map(Number);
      for(const name of names){const u=units[name],key=u.keys.map(col=>row[col]).join('|');for(const mode of Object.keys(u.groups)){if(mode==='complete'&&!row.complete)continue;
        const groups=u.groups[mode];if(!groups.has(key))groups.set(key,accumulator());add(groups.get(key),row,counters,split);addCounter(u.base[mode],counters);
        if(!u.baseYears[mode].has(row.year))u.baseYears[mode].set(row.year,empty());addCounter(u.baseYears[mode].get(row.year),counters);}}
    }
    for(const item of items)feed(['slot','weekday_slot'],item);
    const cols=Object.fromEntries(hourly.records.columns.map((key,i)=>[key,i]));
    for(const values of hourly.records.rows){const time=values[cols.time],date=time.slice(0,10);feed(['hour'],{date,year:Number(date.slice(0,4)),hour:Number(time.slice(11,13)),
      open:values[cols.open],close:values[cols.close],change:values[cols.return_pct],range:values[cols.range_pct],body:values[cols.body_pct],complete:values[cols.candles]===4});}
    for(const value of daily){const date=value.key;feed(['day','weekday','annual_day'],{date,year:Number(date.slice(0,4)),day:value.values.day,weekday:value.values.weekday,month_day:date.slice(5),
      open:value.daily_open,close:value.daily_close,change:value.day_return_pct,range:value.day_range_pct,body:value.day_body_pct,complete:value.complete});}
    const result={};
    for(const [name,u] of Object.entries(units)){const opportunities=[...u.opportunities.values()].sort((a,b)=>{for(const col of u.keys){if(a.values[col]!==b.values[col])return a.values[col]<b.values[col]?-1:1;}return 0;}),profiles={},baselines={},yearBaselines={};
      for(const [mode,groups] of Object.entries(u.groups)){baselines[mode]=summary(u.base[mode]);yearBaselines[mode]=Object.fromEntries([...u.baseYears[mode]].sort((a,b)=>a[0]-b[0]).map(([year,value])=>[String(year),summary(value)]));profiles[mode]=opportunities.map(entry=>{
        const s=groups.get(entry.key),n=s?.n||0;return {key:entry.key,values:entry.values,n,days:s?.dates.size||0,years:s?.years.size||0,
          expected_occurrences:entry.expected,unrepresented_occurrences:Math.max(0,entry.expected-n),low_sample:n<30,single_year:(s?.years.size||0)<2,
          models:models(s||empty()),mean_return_pct:n?s.sumReturn/n:null,median_return_pct:quantile(s?.returns||[],.5),
          mean_range_pct:n?s.sumRange/n:null,median_range_pct:quantile(s?.ranges||[],.5),mean_body_pct:n?s.sumBody/n:null,
          older:summary(s?.older),newer:summary(s?.newer),yearly:s?[...s.yearly].sort((a,b)=>a[0]-b[0]).map(([year,v])=>[year,v.n,...COUNTERS.map(col=>v[col]),v.sumReturn/v.n,quantile(v.ranges,.5)]):[]};
      });}
      result[name]={title:u.title,observation:u.observation,default_sample:u.default_sample,profiles,baselines,baselines_by_year:yearBaselines};
    }
    return {calendar:'gregorian',timezone:config.timezone,neutral_pct:config.direction_neutral_pct,split_date:split,low_sample_threshold:30,default_scope:'slot',default_slot:960,default_annual_day:'06-15',
      confidence_method:'Wilson 95%, pointwise; independent Bernoulli approximation; not multiple-testing adjusted',year_columns:YEAR_COLUMNS,units:result};
  }
  function selected(row,model,target){const result=row.models[model];return {n:row.n,events:result.counts[target],rate:result.rates_pct[target],lower:result.wilson95_pct[target][0],upper:result.wilson95_pct[target][1]};}
  const api={build,wilson,selected};if(typeof module!=='undefined'&&module.exports)module.exports=api;else globalThis.CandleProbability=api;
})();
