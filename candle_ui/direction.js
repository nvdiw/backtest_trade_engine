/* Direction describes the completed observation; it is not a future signal. */
(function(){
  'use strict';
  const DIRS=['up','down','neutral'];
  const MONTH_COLUMNS=['month','n','up_pct','down_pct','neutral_pct','body_dominant_pct','median_return_pct','baseline_up_pct','baseline_down_pct','up_lift_pp','down_lift_pp','eligible'];
  const classify=(change,band)=>change>band?'up':change< -band?'down':'neutral';
  const mean=values=>{const valid=values.filter(value=>value!==null);return valid.length?valid.reduce((sum,n)=>sum+n,0)/valid.length:null;};
  function quantile(values,q){if(!values.length)return null;const sorted=[...values].sort((a,b)=>a-b),at=(sorted.length-1)*q;return sorted[Math.floor(at)]+(sorted[Math.ceil(at)]-sorted[Math.floor(at)])*(at-Math.floor(at));}
  function basic(rows,config){
    const n=rows.length,counts={up:0,down:0,neutral:0};let clean=0,wick=0,flat=0;
    for(const row of rows){const dir=classify(row.return_pct,config.direction_neutral_pct),share=row.body_share_pct;counts[dir]++;
      clean+=Number(dir!=='neutral'&&share!==null&&share>=config.direction_body_min_share);
      wick+=Number(row.range_pct>0&&share!==null&&share<=config.direction_wick_max_share);flat+=Number(row.range_pct===0);}
    const largest=Math.max(...Object.values(counts)),leaders=DIRS.filter(key=>counts[key]===largest);
    return {n,counts,rates:Object.fromEntries(DIRS.map(key=>[key,n?counts[key]/n*100:null])),dominant:n&&leaders.length===1?leaders[0]:'tie',
      balance_pp:n?(counts.up-counts.down)/n*100:null,body_dominant_count:clean,body_dominant_pct:n?clean/n*100:null,
      wick_dominant_count:wick,wick_dominant_pct:n?wick/n*100:null,flat_count:flat,
      median_return_pct:quantile(rows.map(row=>row.return_pct),.5),mean_return_pct:mean(rows.map(row=>row.return_pct))};
  }
  function view(rows,config,thresholds){
    const n=rows.length,dates=new Set(rows.map(row=>row.date)),months=new Set(rows.map(row=>row.month));
    const ranges=rows.map(row=>row.range_pct),changes=rows.map(row=>row.return_pct),average=key=>mean(rows.map(row=>row[key]));
    const shape=basic(rows,config),result={n,days:dates.size,months:months.size,sufficient:dates.size>=config.minimum_days&&months.size>=config.minimum_months,
      mean_range_pct:mean(ranges),median_range_pct:quantile(ranges,.5),p90_range_pct:quantile(ranges,.9),max_range_pct:n?Math.max(...ranges):null,
      mean_body_pct:average('body_pct'),median_body_pct:quantile(rows.map(row=>row.body_pct),.5),mean_return_pct:mean(changes),median_return_pct:quantile(changes,.5),
      p10_return_pct:quantile(changes,.1),p90_return_pct:quantile(changes,.9),mean_body_share_pct:average('body_share_pct'),
      mean_upper_wick_pct:average('upper_wick_pct'),mean_lower_wick_pct:average('lower_wick_pct'),mean_close_position_pct:average('close_position_pct'),
      mean_open_index:n?100:null,mean_high_index:mean(rows.map(row=>row.high/row.open*100)),mean_low_index:mean(rows.map(row=>row.low/row.open*100)),
      mean_close_index:mean(rows.map(row=>row.close/row.open*100)),body_dominant_pct:shape.body_dominant_pct,wick_dominant_pct:shape.wick_dominant_pct};
    const sharp={},clean={};for(const [key,threshold] of Object.entries(thresholds)){
      const hits=rows.filter(row=>threshold!==null&&row.range_pct>0&&row.range_pct>=threshold);sharp[key]=threshold===null?null:hits.length;
      clean[key]=threshold===null?null:hits.filter(row=>classify(row.return_pct,config.direction_neutral_pct)!=='neutral'&&row.body_share_pct!==null&&row.body_share_pct>=config.direction_body_min_share).length;}
    return {...result,sharp_counts:sharp,body_sharp_counts:clean};
  }
  function group(rows,key){const groups=new Map();for(const row of rows){if(!groups.has(row[key]))groups.set(row[key],[]);groups.get(row[key]).push(row);}return groups;}
  function describe(rows,config,thresholds,split,baseline,monthlyBaseline,minimum){
    const stats=basic(rows,config),buckets=Object.fromEntries(DIRS.map(key=>[key,[]]));for(const row of rows)buckets[classify(row.return_pct,config.direction_neutral_pct)].push(row);
    stats.views={all:view(rows,config,thresholds),...Object.fromEntries(DIRS.map(key=>[key,view(buckets[key],config,thresholds)]))};
    stats.baseline_lift_pp=Object.fromEntries(DIRS.map(key=>[key,stats.n&&baseline.n?stats.rates[key]-baseline.rates[key]:null]));
    stats.periods={older:basic(rows.filter(row=>split&&row.date<split),config),newer:basic(rows.filter(row=>split&&row.date>=split),config)};
    const monthly=[],upLifts=[],downLifts=[];
    for(const [month,values] of [...group(rows,'month')].sort((a,b)=>a[0].localeCompare(b[0]))){const m=basic(values,config),b=monthlyBaseline.get(month),eligible=m.n>=minimum;
      const up=m.rates.up-b.rates.up,down=m.rates.down-b.rates.down;
      monthly.push([month,m.n,m.rates.up,m.rates.down,m.rates.neutral,m.body_dominant_pct,m.median_return_pct,b.rates.up,b.rates.down,up,down,eligible]);
      if(eligible){upLifts.push(up);downLifts.push(down);}}
    return {...stats,monthly,stability:{minimum_month_samples:minimum,eligible_months:upLifts.length,mean_up_lift_pp:mean(upLifts),mean_down_lift_pp:mean(downLifts),
      up_lift_positive_months:upLifts.filter(value=>value>1e-12).length,down_lift_positive_months:downLifts.filter(value=>value>1e-12).length}};
  }
  function build(hourly,daily,config){
    const columns=hourly.records.columns,hours=hourly.records.rows.map(values=>{
      const row=Object.fromEntries(columns.map((key,i)=>[key,values[i]])),stamp=row.time,date=stamp.slice(0,10);
      return {...row,date,month:stamp.slice(0,7),hour:Number(stamp.slice(11,13)),weekday:(new Date(date+'T00:00:00Z').getUTCDay()+1)%7,complete:row.candles===4};});
    const days=daily.map(row=>({date:row.key,month:row.values.month,day:row.values.day,weekday:row.values.weekday,complete:row.complete,
      open:row.daily_open,high:row.daily_high,low:row.daily_low,close:row.daily_close,
      ...Object.fromEntries(['range_pct','body_pct','return_pct','body_share_pct','upper_wick_pct','lower_wick_pct','close_position_pct'].map(key=>[key,row['day_'+key]]))}));
    const first=Date.parse(daily[0].key+'T00:00:00Z'),last=Date.parse(daily.at(-1).key+'T00:00:00Z'),span=(last-first)/86400000+1;
    const split=span>=2?new Date(first+Math.floor(span/2)*86400000).toISOString().slice(0,10):null,units={};
    for(const [name,title,source,cols,minimum] of [['hour','ساعت روز',hours,['hour'],5],['weekday_hour','روز هفته × ساعت',hours,['weekday','hour'],3],
      ['day','شمارهٔ روز ماه',days,['day'],1],['weekday','روز هفته؛ OHLC روزانه',days,['weekday'],3]]){
      const isHour=source===hours,thresholds=isHour?Object.fromEntries(hourly.thresholds.map(row=>[row.key,row.percent])):{'1':1,'2':2,'3':3,'5':5};
      thresholds.p90=isHour?hourly.percentile90_range_pct:quantile(days.filter(row=>row.complete).map(row=>row.range_pct),.9);
      const profiles={},baselines={};
      for(const mode of ['complete','observed']){const selected=source.filter(row=>mode==='observed'||row.complete),base=basic(selected,config);
        const monthlyBase=new Map([...group(selected,'month')].map(([month,values])=>[month,basic(values,config)])),groups=new Map();baselines[mode]=base;
        for(const row of selected){const key=cols.map(col=>row[col]).join('|');if(!groups.has(key))groups.set(key,[]);groups.get(key).push(row);}
        profiles[mode]=[...groups].sort((a,b)=>{for(const col of cols){const x=a[1][0][col],y=b[1][0][col];if(x!==y)return x<y?-1:1;}return 0;}).map(([key,values])=>({key,values:Object.fromEntries(cols.map(col=>[col,values[0][col]])),...describe(values,config,thresholds,split,base,monthlyBase,minimum)}));
      }
      units[name]={title,observation:isHour?'hour':'day',thresholds,profiles,baselines};
    }
    return {neutral_pct:config.direction_neutral_pct,body_min_share:config.direction_body_min_share,wick_max_share:config.direction_wick_max_share,
      split_date:split,month_columns:MONTH_COLUMNS,units};
  }
  function flatten(object,prefix='',result={}){for(const [key,value] of Object.entries(object)){const name=prefix?prefix+'__'+key:key;if(Array.isArray(value))continue;if(value&&typeof value==='object')flatten(value,name,result);else result[name]=value;}return result;}
  const api={classify,basic,build,flatten};if(typeof module!=='undefined'&&module.exports)module.exports=api;else globalThis.CandleDirection=api;
})();
