/* Clock-native OHLC and recurring direction statistics, with no DOM dependencies. */
(function(){
  'use strict';
  const P=typeof module!=='undefined'&&module.exports?require('./probability.js'):globalThis.CandleProbability;
  const SIDES=['up','down','neutral'],SHAPES=['range','p90','impulse'],LIMITS={native:[.5,.3],hour:[.5,.3],day:[2,1],week:[5,2],month:[10,3]};
  const AXES={native:['hour','weekday','day','half','month_of_year','slot','weekday_hour','weekday_slot','week','month'],hour:['hour','weekday_hour','weekday','day','half','month_of_year'],
    day:['weekday','day','half','month_of_year','annual_day'],week:['week_of_year','month_of_year'],month:['month_of_year']};
  const KEYS=Object.fromEntries(Object.values(AXES).flat().map(axis=>[axis,['weekday_hour','weekday_slot'].includes(axis)?axis.split('_'):[axis]]));KEYS.annual_day=['month_day'];
  const COLUMNS=['key','time','end_time','open','high','low','close','candles','expected_candles','complete','return_pct','range_pct','body_pct','body_share_pct','close_position_pct','native_up','native_down','native_neutral'];
  const COUNTERS=['raw_up','raw_down','raw_neutral','band_up','band_down','band_neutral'];
  const HITS=SHAPES.flatMap(shape=>COUNTERS.map(c=>shape+'_'+c));const ALL=[...COUNTERS,...HITS],YEAR_COLUMNS=['year','n',...COUNTERS];
  const quantile=(values,q)=>{if(!values.length)return null;const s=[...values].sort((a,b)=>a-b),at=(s.length-1)*q;return s[Math.floor(at)]+(s[Math.ceil(at)]-s[Math.floor(at)])*(at-Math.floor(at));};
  const shift=(date,n)=>new Date(Date.parse(date+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
  function attributes(row){const date=row.date||row.time.slice(0,10),year=Number(date.slice(0,4)),day=Number(date.slice(8)),weekday=(new Date(date+'T00:00:00Z').getUTCDay()+1)%7;
    return {...row,date,year,day,weekday,half:day<=15?1:2,month_of_year:Number(date.slice(5,7)),month:date.slice(0,7),month_day:date.slice(5),week:shift(date,-weekday),week_of_year:Math.floor((Date.parse(date+'T00:00:00Z')-Date.parse(year+'-01-01T00:00:00Z'))/86400000/7)+1};}
  function metrics(row){const span=row.high-row.low;return {...row,return_pct:(row.close/row.open-1)*100,range_pct:span/row.open*100,body_pct:Math.abs(row.close-row.open)/row.open*100,
    body_share_pct:span?Math.abs(row.close-row.open)/span*100:null,close_position_pct:span?(row.close-row.low)/span*100:null};}
  function outcome(row,model,config){return model==='raw'?(row.close>row.open?'up':row.close<row.open?'down':'neutral'):row.return_pct>config.direction_neutral_pct?'up':row.return_pct< -config.direction_neutral_pct?'down':'neutral';}
  function shape(row,unit,config,p90){const [range,body]=LIMITS[unit];return {range:row.range_pct>0&&row.range_pct>=range,p90:p90!==null&&row.range_pct>0&&row.range_pct>=p90,
    impulse:row.range_pct>0&&row.range_pct>=range&&row.body_pct>=body&&row.body_share_pct!==null&&row.body_share_pct>=config.direction_body_min_share&&
      (row.return_pct>0&&row.close_position_pct>=80||row.return_pct<0&&row.close_position_pct<=20)};}
  const empty=()=>({n:0,...Object.fromEntries(ALL.map(c=>[c,0]))});
  function summary(row,full=true){row=row||empty();const n=row.n,models={};for(const model of ['raw','band']){const counts=Object.fromEntries(SIDES.map(s=>[s,row[model+'_'+s]])),rates=Object.fromEntries(SIDES.map(s=>[s,n?counts[s]/n*100:null])),max=Math.max(...Object.values(counts)),leaders=SIDES.filter(s=>counts[s]===max);
      models[model]={counts,rates_pct:rates,balance_pp:n?(counts.up-counts.down)/n*100:null,dominant:n&&leaders.length===1?leaders[0]:'tie'};
      if(full){models[model].wilson95_pct=Object.fromEntries(SIDES.map(s=>[s,P.wilson(counts[s],n)]));models[model].sharp=Object.fromEntries(SHAPES.map(sh=>[sh,{counts:Object.fromEntries(SIDES.map(s=>[s,row[sh+'_'+model+'_'+s]])),rates_pct:Object.fromEntries(SIDES.map(s=>[s,n?row[sh+'_'+model+'_'+s]/n*100:null]))}]));}}
    return {n,models};}
  function build(items,config,split,clock){
    const groups=Object.fromEntries(['hour','day','week','month'].map(unit=>[unit,new Map()]));
    for(const item of items){const keys={hour:item.time.slice(0,13)+':00:00'+item.time.slice(19),day:item.date,week:item.week,month:item.month};
      for(const unit of Object.keys(groups)){const key=keys[unit],map=groups[unit];if(!map.has(key))map.set(key,{key,open:item.open,high:item.high,low:item.low,close:item.close,candles:0,native_up:0,native_down:0,native_neutral:0});
        const row=map.get(key);row.high=Math.max(row.high,item.high);row.low=Math.min(row.low,item.low);row.close=item.close;row.candles++;row[item.close>item.open?'native_up':item.close<item.open?'native_down':'native_neutral']++;}}
    const periods={},sources={native:items.map(i=>({...i,key:i.time,return_pct:i.change,range_pct:i.range,body_pct:i.body,body_share_pct:i.bodyShare,close_position_pct:i.high===i.low?null:(i.close-i.low)/(i.high-i.low)*100,complete:true}))};
    for(const unit of Object.keys(groups)){sources[unit]=[...groups[unit].values()].sort((a,b)=>a.key.localeCompare(b.key)).map(row=>{let begin,end;
        if(unit==='hour'){begin=Date.parse(row.key);end=begin+3600000;}else{const date=unit==='month'?row.key+'-01':row.key;
          const next=unit==='month'?new Date(Date.UTC(Number(date.slice(0,4)),Number(date.slice(5,7)),1)).toISOString().slice(0,10):shift(date,unit==='week'?7:1);
          begin=clock.boundary(date);end=clock.boundary(next);}
        const time=clock.stamp(begin),end_time=clock.stamp(end),expected_candles=(end-begin)/900000;
        return attributes(metrics({...row,time,end_time,date:time.slice(0,10),hour:Number(time.slice(11,13)),expected_candles,complete:row.candles===expected_candles}));});
      periods[unit]={columns:COLUMNS,rows:sources[unit].map(row=>COLUMNS.map(c=>row[c]))};}
    const units={};
    for(const [unit,source] of Object.entries(sources)){const reference=unit==='native'?source:source.filter(row=>row.complete),p90=quantile(reference.map(row=>row.range_pct),.9),modes={};
      const caches=Object.fromEntries((unit==='native'?['observed']:['complete','observed']).map(mode=>[mode,Object.fromEntries(AXES[unit].map(axis=>[axis,new Map()]))]));
      for(const original of source){const row=unit==='native'?attributes(original):original,flags=shape(row,unit,config,p90),counts=empty();
        for(const model of ['raw','band']){const side=outcome(row,model,config);counts[model+'_'+side]=1;for(const sh of SHAPES)if(flags[sh])counts[sh+'_'+model+'_'+side]=1;}
        for(const [mode,axes] of Object.entries(caches)){if(mode==='complete'&&!row.complete)continue;for(const [axis,map] of Object.entries(axes)){const values=Object.fromEntries(KEYS[axis].map(c=>[c,row[c]])),key=Object.values(values).join('|');
            if(!map.has(key))map.set(key,{...empty(),key,values,dates:new Set(),years:new Set(),returns:[],ranges:[],sumReturn:0,sumShare:0,nShare:0,older:empty(),newer:empty(),yearly:new Map()});
            const s=map.get(key);s.n++;for(const c of ALL)s[c]+=counts[c];s.dates.add(row.date);s.years.add(row.year);s.returns.push(row.return_pct);s.ranges.push(row.range_pct);s.sumReturn+=row.return_pct;
            if(row.body_share_pct!==null){s.sumShare+=row.body_share_pct;s.nShare++;}if(split){const p=row.date<split?s.older:s.newer;p.n++;for(const c of COUNTERS)p[c]+=counts[c];}
            if(!s.yearly.has(row.year))s.yearly.set(row.year,empty());const y=s.yearly.get(row.year);y.n++;for(const c of COUNTERS)y[c]+=counts[c];}}
      }
      for(const [mode,axes] of Object.entries(caches)){const profiles={};for(const [axis,map] of Object.entries(axes)){profiles[axis]=[...map.values()].sort((a,b)=>{for(const col of KEYS[axis])if(a.values[col]!==b.values[col])return a.values[col]<b.values[col]?-1:1;return 0;}).map(s=>({key:s.key,values:s.values,...summary(s),days:s.dates.size,years:s.years.size,low_sample:s.n<30,older:summary(s.older,false),newer:summary(s.newer,false),yearly:[...s.yearly].sort((a,b)=>a[0]-b[0]).map(([y,v])=>[y,v.n,...COUNTERS.map(c=>v[c])]),
            mean_return_pct:s.sumReturn/s.n,median_return_pct:quantile(s.returns,.5),median_range_pct:quantile(s.ranges,.5),mean_body_share_pct:s.nShare?s.sumShare/s.nShare:null}));}
        modes[mode]={n:mode==='observed'?source.length:reference.length,profiles};}
      units[unit]={range_min_pct:LIMITS[unit][0],body_min_pct:LIMITS[unit][1],p90_range_pct:p90,modes,observed:source.length,complete:source.filter(row=>row.complete).length,default_sample:unit==='native'?'observed':'complete'};
    }
    return {calendar:'gregorian',timezone:config.timezone,week_start:'Saturday',split_date:split,neutral_pct:config.direction_neutral_pct,body_min_share:config.direction_body_min_share,close_edge_pct:20,year_columns:YEAR_COLUMNS,periods,units};
  }
  const api={build,attributes,metrics,outcome,shape,AXES,KEYS};if(typeof module!=='undefined'&&module.exports)module.exports=api;else globalThis.CandleTrend=api;
})();
