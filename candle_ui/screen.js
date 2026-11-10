/* Cohort filtering happens before grouping; result filtering happens afterwards. */
(function(){
  'use strict';
  const T=typeof module!=='undefined'&&module.exports?require('./trend.js'):globalThis.CandleTrend;
  const P=typeof module!=='undefined'&&module.exports?require('./probability.js'):globalThis.CandleProbability;
  const Path=typeof module!=='undefined'&&module.exports?require('./path.js'):globalThis.CandlePath;
  const DEFAULT={unit:'day',axis:'weekday',sample:'complete',model:'raw',shape:'range',event:'period',year:'all',months:Array.from({length:12},(_,i)=>i+1),weekdays:[0,1,2,3,4,5,6],day_min:1,day_max:31,hour_min:0,hour_max:23,quarter:'all'};
  const KEYS={all:[],weekday:['weekday'],day:['day'],month_of_year:['month_of_year'],month:['month'],date:['date'],week:['week'],year:['year'],annual_day:['month_day'],hour:['hour'],slot:['slot'],weekday_hour:['weekday','hour'],weekday_slot:['weekday','slot'],month_weekday:['month_of_year','weekday'],dated_month_weekday:['month','weekday'],week_of_year:['week_of_year']};
  const AXES={native:['weekday','day','month_of_year','month_weekday','dated_month_weekday','month','date','week','hour','slot','weekday_hour','weekday_slot','year','all'],hour:['hour','weekday','day','month_of_year','month_weekday','dated_month_weekday','month','date','week','weekday_hour','year','all'],day:['weekday','day','month_of_year','month_weekday','dated_month_weekday','month','date','annual_day','year','all'],week:['week_of_year','month_of_year','month','year','all'],month:['month_of_year','year','all']};
  const METRICS=['sharp','up','down','neutral','sharp_up','sharp_down','sharp_neutral'];
  const quantile=(values,q)=>{if(!values.length)return null;const s=[...values].sort((a,b)=>a-b),p=(s.length-1)*q;return s[Math.floor(p)]+(s[Math.ceil(p)]-s[Math.floor(p)])*(p-Math.floor(p));};
  function validate(query){const q={...DEFAULT,...query};if(!AXES[q.unit]?.includes(q.axis))throw Error('واحد و گروه‌بندی سازگار نیستند.');for(const [k,values] of [['sample',['complete','observed']],['model',['raw','band']],['shape',['range','p90','impulse']],['event',['period','native_any']]])if(!values.includes(q[k]))throw Error('مقدار نامعتبر: '+k);
    for(const [key,low,high] of [['day_min',1,31],['day_max',1,31],['hour_min',0,23],['hour_max',0,23]])if(!Number.isInteger(q[key])||q[key]<low||q[key]>high)throw Error('محدودهٔ روز / ساعت معتبر نیست.');
    if(q.day_min>q.day_max||q.hour_min>q.hour_max)throw Error('شروع روز / ساعت باید قبل از پایان باشد.');
    for(const [key,low,high] of [['months',1,12],['weekdays',0,6]]){if(!Array.isArray(q[key])||q[key].some(v=>!Number.isInteger(v)||v<low||v>high))throw Error('فهرست نامعتبر: '+key);q[key]=[...new Set(q[key])].sort((a,b)=>a-b);}
    if(!['all',0,15,30,45].includes(q.quarter))throw Error('دقیقه معتبر نیست.');if(q.year!=='all'&&(typeof q.year!=='string'||!/^\d{4}$/.test(q.year)))throw Error('سال معتبر نیست.');return q;}
  class Context{
    constructor(data){this.data=data;this.cache={};this.hits={};}
    source(unit){if(this.cache[unit])return this.cache[unit];const d=this.data;let rows;
      if(unit==='native')rows=d.raw_candles.rows.map(r=>({key:r[0],time:r[0],open:r[1],high:r[2],low:r[3],close:r[4],candles:1,complete:true,hour:Number(r[0].slice(11,13)),slot:Number(r[0].slice(11,13))*60+Number(r[0].slice(14,16))}));
      else{const table=d.trend_study.periods[unit];rows=table.rows.map(values=>Object.fromEntries(table.columns.map((c,i)=>[c,values[i]])));}
      this.cache[unit]=rows.map(row=>{const r=T.attributes(T.metrics({...row,hour:row.hour??Number(row.time.slice(11,13))}));r.flags=T.shape(r,unit,d.config,d.trend_study.units[unit].p90_range_pct);r.raw=T.outcome(r,'raw',d.config);r.band=T.outcome(r,'band',d.config);return r;});return this.cache[unit];}
    hitMap(unit,shape){const key=unit+'|'+shape;if(!this.hits[key]){const map=new Map();for(const r of this.source('native')){if(!r.flags[shape])continue;const group=unit==='hour'?r.time.slice(0,13)+':00:00'+r.time.slice(19):unit==='day'?r.date:unit==='week'?r.week:unit==='month'?r.month:r.key;map.set(group,(map.get(group)||0)+1);}this.hits[key]=map;}return this.hits[key];}
    query(query,evidenceKey){const q=validate(query),keys=KEYS[q.axis],groups=new Map(),observed=new Map(),data=this.data;
      if(q.shape==='p90'&&data.trend_study.units[q.event==='period'?q.unit:'native'].p90_range_pct===null)throw Error('برای صدک ۹۰ این واحد، مشاهدهٔ مرجع کامل وجود ندارد؛ معیار آستانهٔ ثابت را انتخاب کنید.');
      let cohort=0,n=0;const hitMap=q.event==='native_any'&&q.unit!=='native'?this.hitMap(q.unit,q.shape):null,evidence=[];
      const groupOf=r=>({key:keys.length?keys.map(c=>r[c]).join('|'):'all',values:Object.fromEntries(keys.map(c=>[c,r[c]]))});
      for(const r of this.source(q.unit)){if(!q.months.includes(r.month_of_year)||q.year!=='all'&&r.year!==Number(q.year))continue;
        if(['native','hour','day'].includes(q.unit)&&(!q.weekdays.includes(r.weekday)||r.day<q.day_min||r.day>q.day_max))continue;
        if(['native','hour'].includes(q.unit)&&(r.hour<q.hour_min||r.hour>q.hour_max))continue;if(q.unit==='native'&&q.quarter!=='all'&&r.slot%60!==q.quarter)continue;
        const group=groupOf(r);cohort++;observed.set(group.key,(observed.get(group.key)||0)+1);const included=q.unit==='native'||q.sample==='observed'||r.complete,side=r[q.model],sharp=hitMap?(hitMap.get(r.key)||0)>0:r.flags[q.shape];
        if(evidenceKey!==undefined&&group.key===evidenceKey)evidence.push({key:r.key,time:r.time,end_time:r.end_time??null,open:r.open,high:r.high,low:r.low,close:r.close,candles:r.candles,complete:r.complete,included,direction:side,sharp,return_pct:r.return_pct,range_pct:r.range_pct,native_sharp_count:hitMap?hitMap.get(r.key)||0:null});
        if(!included)continue;n++;if(!groups.has(group.key))groups.set(group.key,{...group,n:0,dates:new Set(),years:new Set(),counts:Object.fromEntries(METRICS.map(m=>[m,0])),returns:[],sides:[],ranges:[],sumReturn:0,older:{n:0,sharp:0,up:0,down:0},newer:{n:0,sharp:0,up:0,down:0},yearly:new Map()});
        const s=groups.get(group.key);s.n++;s.dates.add(r.date);s.years.add(r.year);s.counts[side]++;if(sharp){s.counts.sharp++;s.counts['sharp_'+side]++;}s.returns.push(r.return_pct);s.sides.push(side);s.ranges.push(r.range_pct);s.sumReturn+=r.return_pct;
        if(data.trend_study.split_date){const p=r.date<data.trend_study.split_date?s.older:s.newer;p.n++;p[side]=(p[side]||0)+1;p.sharp+=Number(sharp);}
        if(!s.yearly.has(r.year))s.yearly.set(r.year,{year:r.year,n:0,sharp_count:0,up_count:0,down_count:0,neutral_count:0});const y=s.yearly.get(r.year);y.n++;y[side+'_count']++;y.sharp_count+=Number(sharp);
      }
      const rows=[...groups.values()].sort((a,b)=>{for(const c of keys)if(a.values[c]!==b.values[c])return a.values[c]<b.values[c]?-1:1;return 0;}).map(s=>{const row={key:s.key,values:s.values,n:s.n,days:s.dates.size,years:s.years.size,observed_n:observed.get(s.key),excluded_n:observed.get(s.key)-s.n,low_sample:s.n<30,mean_return_pct:s.sumReturn/s.n,median_return_pct:quantile(s.returns,.5),median_range_pct:quantile(s.ranges,.5)};
        row.magnitude=Path.groups(s.returns,s.sides);
        for(const metric of METRICS){row[metric+'_count']=s.counts[metric];row[metric+'_pct']=s.counts[metric]/s.n*100;if(['sharp','up','down'].includes(metric))row[metric+'_wilson95_pct']=P.wilson(s.counts[metric],s.n);}
        for(const name of ['older','newer']){const p=s[name];row[name]={n:p.n,...Object.fromEntries(['sharp','up','down'].map(m=>[m+'_pct',p.n?p[m]/p.n*100:null]))};}
        row.yearly=[...s.yearly.values()].sort((a,b)=>a.year-b.year);return row;});
      const result={query:q,cohort_n:cohort,n,excluded_n:cohort-n,rows,p90_reference_pct:data.trend_study.units[q.event==='period'?q.unit:'native'].p90_range_pct,timezone:data.config.timezone,calendar:'gregorian',split_date:data.trend_study.split_date};return evidenceKey===undefined?result:{...result,evidence};
    }
  }
  function value(row,key){const sizes={magnitude_up_median:['up','median_return_pct'],magnitude_down_mean_abs:['down','mean_abs_return_pct'],magnitude_up_n:['up','n'],magnitude_down_n:['down','n'],magnitude_down_p10:['down','p10_return_pct'],magnitude_up_p90:['up','p90_return_pct']};if(key in sizes){const [side,metric]=sizes[key];return row.magnitude?.[side]?.[metric]??null;}if(key==='up_lower95')return row.up_wilson95_pct[0];if(key==='down_lower95')return row.down_wilson95_pct[0];if(key==='sharp_lower95')return row.sharp_wilson95_pct[0];if(key==='stability_gap')return row.older.up_pct===null||row.newer.up_pct===null?null:Math.abs(row.older.up_pct-row.newer.up_pct);return row[key]??null;}
  function select(rows,settings,label=r=>r.key){const normalize=v=>String(v).replace(/[۰-۹٠-٩]/g,c=>String('۰۱۲۳۴۵۶۷۸۹'.includes(c)?'۰۱۲۳۴۵۶۷۸۹'.indexOf(c):'٠١٢٣٤٥٦٧٨٩'.indexOf(c))).toLowerCase().trim(),search=normalize(settings.search||'');
    return rows.map((row,index)=>({row,index})).filter(({row})=>row.n>=(settings.min_n??1)&&row.years>=(settings.min_years??1)&&(!search||normalize(label(row)).includes(search))&&(settings.rules||[]).every(rule=>{const v=value(row,rule.metric);return typeof v==='number'&&Number.isFinite(v)&&(rule.op==='gte'?v>=rule.value:rule.op==='lte'?v<=rule.value:v===rule.value);})).sort((a,b)=>{for(const sort of settings.sorts||[]){const x=value(a.row,sort.metric),y=value(b.row,sort.metric);if(x===null&&y!==null)return 1;if(y===null&&x!==null)return -1;if(x!==y)return (sort.order==='asc'?1:-1)*(x-y);}return a.index-b.index;}).map(v=>v.row);}
  const api={Context,DEFAULT,AXES,KEYS,validate,select,value};if(typeof module!=='undefined'&&module.exports)module.exports=api;else globalThis.CandleScreen=api;
})();
