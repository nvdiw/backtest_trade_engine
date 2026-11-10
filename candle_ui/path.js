/* Exact UTC-step forward windows and elapsed-day distributions, independent of UI. */
(function(){
  'use strict';
  const P=typeof module!=='undefined'&&module.exports?require('./probability.js'):globalThis.CandleProbability;
  const STEP=900000,SIDES=['up','down','neutral'],DEFAULT={anchor:'start',hour:17,minute:0,horizons:[15,30,60,120]};
  function stats(values){const a=[...values].sort((a,b)=>a-b),n=a.length;const q=p=>{if(!n)return null;const at=(n-1)*p;return a[Math.floor(at)]+(a[Math.ceil(at)]-a[Math.floor(at)])*(at-Math.floor(at));};
    return {n,mean_return_pct:n?a.reduce((s,v)=>s+v,0)/n:null,median_return_pct:q(.5),p10_return_pct:q(.1),p90_return_pct:q(.9),mean_abs_return_pct:n?a.reduce((s,v)=>s+Math.abs(v),0)/n:null,min_return_pct:n?a[0]:null,max_return_pct:n?a.at(-1):null};}
  const direction=(value,model,band)=>{const t=model==='raw'?0:band;return value>t?'up':value< -t?'down':'neutral';};
  const groups=(values,sides)=>({all:stats(values),...Object.fromEntries(SIDES.map(s=>[s,stats(values.filter((v,i)=>sides[i]===s))]))});
  function options(value={}){const o={...DEFAULT,...value};if(!['start','end','clock'].includes(o.anchor)||!Number.isInteger(o.hour)||o.hour<0||o.hour>23||![0,15,30,45].includes(o.minute)||!Array.isArray(o.horizons)||o.horizons.some(h=>![15,30,60,120].includes(h)))throw Error('مرجع زمان یا افق بررسی معتبر نیست.');o.horizons=[...new Set(o.horizons)].sort((a,b)=>a-b);return o;}
  const shift=date=>new Date(Date.parse(date+'T00:00:00Z')+86400000).toISOString().slice(0,10);
  class Context{
    constructor(data){this.data=data;this.raw=data.raw_candles.rows;this.epochs=this.raw.map(r=>Date.parse(r[0]));this.index=new Map(this.epochs.map((t,i)=>[t,i]));this.byDate=new Map();this.byClock=new Map();
      this.raw.forEach((r,i)=>{for(const [map,key] of [[this.byDate,r[0].slice(0,10)],[this.byClock,r[0].slice(0,16)]]){if(!map.has(key))map.set(key,[]);map.get(key).push(i);}});
      const table=data.trend_study.periods.day;this.days=new Map(table.rows.map(row=>[row[0],Object.fromEntries(table.columns.map((k,i)=>[k,row[i]]))]));}
    analyze(members,unit='day',model='raw',settings={}){const o=options(settings),included=members.filter(r=>r.included),anchors=new Map(),issues=[],band=this.data.config.direction_neutral_pct;let duplicates=0;
      for(const r of included){let requests;if(o.anchor==='clock'){const ids=this.byClock.get(r.time.slice(0,10)+'T'+String(o.hour).padStart(2,'0')+':'+String(o.minute).padStart(2,'0'))||[];if(!ids.length){issues.push({source_key:r.key,status:'missing_clock_anchor'});continue;}requests=ids.map(i=>[this.epochs[i],this.raw[i][1]]);
        }else{const t=o.anchor==='end'?Date.parse(r.end_time||new Date(Date.parse(r.time)+STEP).toISOString()):Date.parse(r.time);if(o.anchor==='end'&&!r.complete){issues.push({source_key:r.key,status:'incomplete_close_anchor'});continue;}
          const previous=this.index.get(t-STEP);if(o.anchor==='end'&&(previous===undefined||Boolean(this.raw[previous][6]))){issues.push({source_key:r.key,status:'unreliable_close_anchor'});continue;}
          if(o.anchor==='start'&&!this.index.has(t)){issues.push({source_key:r.key,status:'missing_start_anchor'});continue;}requests=[[t,o.anchor==='end'?r.close:r.open]];}
        for(const [t,price] of requests){if(anchors.has(t)){duplicates++;continue;}anchors.set(t,{time:this.index.has(t)?this.raw[this.index.get(t)][0]:r.end_time||new Date(t).toISOString(),epoch_ms:t,price,source_key:r.key});}}
      const evidence=[],forward=[],end=this.epochs.at(-1)+STEP;
      for(const horizon of o.horizons){const valid=[],statuses={valid:0,after_end:0,missing_candles:0,early_close:0};for(const [t,a] of [...anchors].sort((a,b)=>a[0]-b[0])){const stop=t+horizon*60000,ids=[];for(let at=t;at<stop;at+=STEP)ids.push(this.index.get(at));
          const status=stop>end?'after_end':ids.some(i=>i===undefined)?'missing_candles':ids.some(i=>Boolean(this.raw[i][6]))?'early_close':'valid';
          const row={anchor_time:a.time,source_key:a.source_key,anchor_price:a.price,horizon_minutes:horizon,end_utc:new Date(stop).toISOString(),status,close_bar_time:null,close:null,return_pct:null,peak_pct:null,trough_pct:null,direction:null};
          if(status==='valid'){const last=this.raw[ids.at(-1)],change=(last[4]/a.price-1)*100;Object.assign(row,{close_bar_time:last[0],close:last[4],return_pct:change,peak_pct:(Math.max(a.price,...ids.map(i=>this.raw[i][2]))/a.price-1)*100,trough_pct:(Math.min(a.price,...ids.map(i=>this.raw[i][3]))/a.price-1)*100,direction:direction(change,model,band)});valid.push(row);}statuses[status]++;evidence.push(row);}
        const n=valid.length,counts=Object.fromEntries(SIDES.map(s=>[s,valid.filter(r=>r.direction===s).length]));forward.push({horizon_minutes:horizon,candidates:anchors.size,n,status_counts:statuses,counts,rates_pct:Object.fromEntries(SIDES.map(s=>[s,n?counts[s]/n*100:null])),wilson95_pct:Object.fromEntries(SIDES.map(s=>[s,P.wilson(counts[s],n)])),magnitude:groups(valid.map(r=>r.return_pct),valid.map(r=>r.direction)),median_peak_pct:stats(valid.map(r=>r.peak_pct)).median_return_pct,median_trough_pct:stats(valid.map(r=>r.trough_pct)).median_return_pct});}
      const dates=new Set();for(const r of included){if(unit==='week'||unit==='month'){for(let key=r.time.slice(0,10);key<r.end_time.slice(0,10);key=shift(key))if(key>=this.raw[0][0].slice(0,10)&&key<=this.raw.at(-1)[0].slice(0,10))dates.add(key);}else dates.add(r.time.slice(0,10));}
      const values=new Map(),dayRows=[];let eligible=0;
      for(const key of [...dates].sort()){const day=this.days.get(key),ids=this.byDate.get(key)||[],status=!day?'missing_day':!day.complete?'partial_day':ids.some(i=>Boolean(this.raw[i][6]))?'early_close':'valid';dayRows.push({date:key,status,candles:ids.length,expected_candles:day?.expected_candles??null,open:day?.open??null});if(status!=='valid')continue;
        eligible++;const first=this.epochs[ids[0]],price=this.raw[ids[0]][1];if(!values.has(0))values.set(0,[]);values.get(0).push(0);for(const i of ids){const minute=(this.epochs[i]-first)/60000+15;if(!values.has(minute))values.set(minute,[]);values.get(minute).push((this.raw[i][4]/price-1)*100);}}
      const points=[...values].sort((a,b)=>a[0]-b[0]).map(([minute,returns])=>{const n=returns.length,counts=Object.fromEntries(SIDES.map(s=>[s,returns.filter(v=>direction(v,model,band)===s).length]));return {elapsed_minutes:minute,...stats(returns),rates_pct:Object.fromEntries(SIDES.map(s=>[s,counts[s]/n*100])),low_sample:n<30};});
      return {options:o,unit,model,timezone:this.data.config.timezone,observations:members.length,included_observations:included.length,unique_anchors:anchors.size,duplicate_anchor_requests:duplicates,anchor_issues:issues,forward,evidence,daily:{requested_days:dates.size,eligible_days:eligible,status_counts:Object.fromEntries(['valid','partial_day','missing_day','early_close'].map(s=>[s,dayRows.filter(r=>r.status===s).length])),points,days:dayRows}};
    }
  }
  const api={Context,stats,groups,direction,options,DEFAULT};if(typeof module!=='undefined'&&module.exports)module.exports=api;else globalThis.CandlePath=api;
})();
