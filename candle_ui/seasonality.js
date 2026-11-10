/* Recurring calendar samples: one observation per period, never rounded threshold tests. */
(function(){
 'use strict';
 const node=typeof module!=='undefined'&&module.exports,S=node?require('./screen.js'):globalThis.CandleScreen,P=node?require('./probability.js'):globalThis.CandleProbability,Path=node?require('./path.js'):globalThis.CandlePath;
 const KEYS={weekday:['weekday'],day:['day'],month_of_year:['month_of_year'],week_of_year:['week_of_year'],hour:['hour'],slot:['slot'],weekday_hour:['weekday','hour'],weekday_slot:['weekday','slot'],month_weekday:['month_of_year','weekday'],month_day:['month_of_year','day'],month_hour:['month_of_year','hour'],month_slot:['month_of_year','slot'],day_hour:['day','hour'],day_slot:['day','slot']};
 const AXES={native:Object.keys(KEYS),hour:Object.keys(KEYS).filter(k=>!k.includes('slot')),day:['weekday','day','month_of_year','week_of_year','month_weekday','month_day'],week:['week_of_year','month_of_year'],month:['month_of_year']};
 const DEFAULT={...S.DEFAULT,measure:'range',thresholds:[.25,.5,1,2,3,5,10]},PRESETS={weekday:{unit:'day',axis:'weekday'},day:{unit:'day',axis:'day'},month:{unit:'month',axis:'month_of_year'},hour:{unit:'hour',axis:'hour'},slot:{unit:'native',axis:'slot'},week:{unit:'week',axis:'week_of_year'},month_weekday:{unit:'day',axis:'month_weekday'},month_day:{unit:'day',axis:'month_day'},weekday_hour:{unit:'hour',axis:'weekday_hour'},weekday_slot:{unit:'native',axis:'weekday_slot'}};
 function validate(query={}){const q={...DEFAULT,...query};if(!AXES[q.unit]?.includes(q.axis))throw Error('واحد مشاهده و تقویم سازگار نیستند.');
  const base=S.validate({...Object.fromEntries(Object.keys(S.DEFAULT).map(k=>[k,q[k]])),axis:S.AXES[q.unit][0]});
  if(!['range','body'].includes(q.measure)||!Array.isArray(q.thresholds)||q.thresholds.length<1||q.thresholds.length>12||q.thresholds.some(t=>typeof t!=='number'||!Number.isFinite(t)||t<=0||t>1000))throw Error('از ۱ تا ۱۲ آستانهٔ درصدی مثبت و حداکثر ۱۰۰۰ وارد کنید.');
  return {...base,axis:q.axis,measure:q.measure,thresholds:[...new Set(q.thresholds)].sort((a,b)=>a-b)};
 }
 class Context{
  constructor(data,screen){this.data=data;this.screen=screen||new S.Context(data);this.cached=null;}
  query(query={},evidenceKey){const q=validate(query),signature=JSON.stringify(q),unit=q.unit;
   if(this.cached?.signature!==signature){const reference=q.event==='period'?unit:'native';if(q.shape==='p90'&&this.data.trend_study.units[reference].p90_range_pct===null)throw Error('برای صدک ۹۰ این واحد مشاهدهٔ کامل وجود ندارد؛ آستانهٔ ثابت را انتخاب کنید.');
    const groups=new Map(),keys=KEYS[q.axis],hitMap=q.event==='native_any'&&unit!=='native'?this.screen.hitMap(unit,q.shape):null;let cohort=0,n=0;
    for(const r of this.screen.source(unit)){
     if(!q.months.includes(r.month_of_year)||q.year!=='all'&&r.year!==Number(q.year))continue;
     if(['native','hour','day'].includes(unit)&&(!q.weekdays.includes(r.weekday)||r.day<q.day_min||r.day>q.day_max))continue;
     if(['native','hour'].includes(unit)&&(r.hour<q.hour_min||r.hour>q.hour_max))continue;if(unit==='native'&&q.quarter!=='all'&&r.slot%60!==q.quarter)continue;
     cohort++;const values=Object.fromEntries(keys.map(k=>[k,k==='week_of_year'?Math.floor((Date.parse(r.week+'T00:00:00Z')-Date.parse(r.week.slice(0,4)+'-01-01T00:00:00Z'))/86400000/7)+1:r[k]])),key=keys.map(k=>values[k]).join('|');if(!groups.has(key))groups.set(key,{key,values,members:[],used:[]});const g=groups.get(key);g.members.push(r);
     if(unit==='native'||q.sample==='observed'||r.complete){g.used.push(r);n++;}
    }
    const rows=[...groups.values()].sort((a,b)=>{for(const k of keys)if(a.values[k]!==b.values[k])return a.values[k]-b.values[k];return 0;}).map(g=>{
     const used=g.used,n=used.length,sides=used.map(r=>r[q.model]),counts=Object.fromEntries(['up','down','neutral'].map(side=>[side,sides.filter(s=>s===side).length]));counts.sharp=used.filter(r=>hitMap?(hitMap.get(r.key)||0)>0:r.flags[q.shape]).length;
     const magnitude=Path.groups(used.map(r=>r.return_pct),sides),range=Path.stats(used.map(r=>r.range_pct)),body=Path.stats(used.map(r=>r.body_pct));
     const row={key:g.key,values:g.values,n,observed_n:g.members.length,excluded_n:g.members.length-n,days:new Set(used.map(r=>r.date)).size,years:new Set(used.map(r=>r.year)).size,low_sample:n<30,counts,rates_pct:Object.fromEntries(Object.entries(counts).map(([k,v])=>[k,n?v/n*100:null])),wilson95_pct:Object.fromEntries(Object.entries(counts).map(([k,v])=>[k,P.wilson(v,n)])),magnitude,mean_range_pct:range.mean_return_pct,median_range_pct:range.median_return_pct,mean_body_pct:body.mean_return_pct,median_body_pct:body.median_return_pct,mean_return_pct:magnitude.all.mean_return_pct,median_return_pct:magnitude.all.median_return_pct,thresholds:[]};
     row.max_range_pct=range.max_return_pct;row.large_range_count=used.filter(r=>r.range_pct>=100).length;
     for(const threshold of q.thresholds){const hits={over:0,over_up:0,over_down:0,net_up:0,net_down:0};for(let i=0;i<n;i++){const r=used[i],limit=r.open*threshold/100,change=r.close-r.open,span=q.measure==='range'?r.high-r.low:Math.abs(change),over=span>limit;hits.over+=Number(over);hits.over_up+=Number(over&&sides[i]==='up');hits.over_down+=Number(over&&sides[i]==='down');hits.net_up+=Number(change>limit);hits.net_down+=Number(change< -limit);}
      row.thresholds.push({threshold_pct:threshold,counts:hits,rates_pct:Object.fromEntries(Object.entries(hits).map(([k,v])=>[k,n?v/n*100:null])),wilson95_pct:P.wilson(hits.over,n)});}
     return row;
    });
    this.cached={signature,groups,hitMap,result:{query:q,timezone:this.data.config.timezone,calendar:'gregorian',threshold_operator:'>',cohort_n:cohort,n,excluded_n:cohort-n,p90_reference_pct:this.data.trend_study.units[reference].p90_range_pct,rows}};
   }
   const {result,groups,hitMap}=this.cached;if(evidenceKey===undefined)return result;
   const evidence=(groups.get(evidenceKey)?.members||[]).map(r=>({key:r.key,time:r.time,end_time:r.end_time??null,open:r.open,high:r.high,low:r.low,close:r.close,return_pct:r.return_pct,range_pct:r.range_pct,body_pct:r.body_pct,direction:r[q.model],sharp:hitMap?(hitMap.get(r.key)||0)>0:r.flags[q.shape],candles:r.candles,complete:r.complete,included:unit==='native'||q.sample==='observed'||r.complete}));return {...result,evidence};
  }
 }
 const build=(data,screen)=>{const c=new Context(data,screen);return {default_query:validate(),presets:PRESETS,views:Object.fromEntries(Object.entries(PRESETS).map(([key,q])=>[key,c.query(q)]))};};
 const metric=(row,key)=>{if(key.includes(':')){const [field,threshold]=key.split(':'),t=row.thresholds.find(t=>t.threshold_pct===Number(threshold));return t?.rates_pct[field]??null;}return row.rates_pct[key]??row[key]??null;};
 function flatten(value,prefix=''){const result={};for(const [key,item] of Object.entries(value)){const name=prefix?prefix+'__'+key:key;if(item!==null&&typeof item==='object')Object.assign(result,flatten(item,name));else result[name]=item;}return result;}
 const api={Context,validate,build,metric,flatten,DEFAULT,PRESETS,AXES,KEYS};if(node)module.exports=api;else globalThis.CandleSeasonality=api;
})();
