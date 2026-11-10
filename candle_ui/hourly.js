/* Pure clock-hour statistics shared by offline range calculations and Node tests. */
(function(){
  'use strict';
  const EVENTS=['range_025','range_050','range_100','range_200','body_030','range_p90','directional'];
  const THRESHOLDS=[['025',.25],['050',.5],['100',1],['200',2]];
  const COLUMNS=['time','end_time','open','high','low','close','volume','candles','range_pct','body_pct','return_pct',
    'body_share_pct','upper_wick_pct','lower_wick_pct','up_excursion_pct','down_excursion_pct','close_position_pct',
    'high_time','low_time','first_time','last_time','above_day_median','day_hour_rank','day_reference_hours',...EVENTS.map(key=>'events_'+key)];
  const mean=values=>{const valid=values.filter(value=>value!==null);return valid.length?valid.reduce((sum,n)=>sum+n,0)/valid.length:null;};
  function quantile(values,q){if(!values.length)return null;const sorted=[...values].sort((a,b)=>a-b),at=(sorted.length-1)*q,lo=Math.floor(at),hi=Math.ceil(at);return sorted[lo]+(sorted[hi]-sorted[lo])*(at-lo);}
  const pct=(count,total)=>total?count/total*100:null;
  function summarize(records,config,p90){
    const n=records.length,days=new Set(records.map(row=>row.date)),months=new Set(records.map(row=>row.month));
    const ranges=records.map(row=>row.range_pct),reference=records.filter(row=>row.above_day_median!==null);
    const up=records.filter(row=>row.return_pct>0).length,down=records.filter(row=>row.return_pct<0).length;
    const result={sample_hours:n,sample_days:days.size,sample_months:months.size,repeated_hour_observations:n-days.size,
      sufficient:days.size>=config.minimum_days&&months.size>=config.minimum_months,
      mean_range_pct:mean(ranges),median_range_pct:quantile(ranges,.5),p90_range_pct:quantile(ranges,.9),
      max_range_pct:ranges.length?Math.max(...ranges):null,mean_body_pct:mean(records.map(row=>row.body_pct)),
      mean_return_pct:mean(records.map(row=>row.return_pct)),mean_body_share_pct:mean(records.map(row=>row.body_share_pct)),
      up_hours:up,down_hours:down,flat_hours:n-up-down,up_rate_pct:pct(up,n),mean_open_index:n?100:null,
      mean_high_index:mean(records.map(row=>row.high/row.open*100)),mean_low_index:mean(records.map(row=>row.low/row.open*100)),
      mean_close_index:mean(records.map(row=>row.close/row.open*100)),reference_hours:reference.length,
      reference_days:new Set(reference.map(row=>row.date)).size,
      above_day_median_rate_pct:pct(reference.filter(row=>row.above_day_median).length,reference.length),
      day_win_rate_pct:pct(reference.filter(row=>row.day_hour_rank===1).length,reference.length),
      candles:records.reduce((sum,row)=>sum+row.candles,0)};
    for(const key of EVENTS)result['events_'+key]=records.reduce((sum,row)=>sum+row['events_'+key],0);
    for(const [key,threshold] of [...THRESHOLDS,['p90',p90]]){const hits=records.filter(row=>threshold!==null&&row.range_pct>0&&row.range_pct>=threshold);
      result['hour_events_'+key]=threshold===null?null:hits.length;result['sharp_days_'+key]=threshold===null?null:new Set(hits.map(row=>row.date)).size;}
    return result;
  }
  function analyzeHours(items,daily,calendar,config,stamp){
    const bins=new Map();for(const item of items){const key=item.epoch-(item.slot%60)*60000;if(!bins.has(key))bins.set(key,[]);bins.get(key).push(item);}
    const records=[];
    for(const [epoch,group] of bins){const first=group[0],last=group.at(-1),high=group.reduce((a,b)=>b.high>a.high?b:a,first),low=group.reduce((a,b)=>b.low<a.low?b:a,first),span=high.high-low.low;
      const time=stamp(epoch),row={time,end_time:stamp(epoch+3600000),date:time.slice(0,10),month:time.slice(0,7),hour:Number(time.slice(11,13)),weekday:first.weekday,
        open:first.open,high:high.high,low:low.low,close:last.close,volume:first.volume===null?null:group.reduce((sum,item)=>sum+item.volume,0),candles:group.length,
        range_pct:span/first.open*100,body_pct:Math.abs(last.close-first.open)/first.open*100,return_pct:(last.close/first.open-1)*100,
        body_share_pct:span?Math.abs(last.close-first.open)/span*100:null,upper_wick_pct:(high.high-Math.max(first.open,last.close))/first.open*100,
        lower_wick_pct:(Math.min(first.open,last.close)-low.low)/first.open*100,up_excursion_pct:(high.high/first.open-1)*100,
        down_excursion_pct:(1-low.low/first.open)*100,close_position_pct:span?(last.close-low.low)/span*100:null,
        high_time:high.time,low_time:low.time,first_time:first.time,last_time:last.time};
      EVENTS.forEach((key,i)=>row['events_'+key]=group.reduce((sum,item)=>sum+item.events[i],0));records.push(row);
    }
    const byDate=new Map();for(const row of records){if(!byDate.has(row.date))byDate.set(row.date,[]);if(row.candles===4)byDate.get(row.date).push(row);}
    const completeDates=new Set(daily.filter(row=>row.complete).map(row=>row.key));
    const medians=new Map([...byDate].map(([date,rows])=>[date,quantile(rows.map(row=>row.range_pct),.5)]));
    for(const row of records){const reference=byDate.get(row.date),comparable=row.candles===4&&completeDates.has(row.date);
      row.above_day_median=comparable?row.range_pct>medians.get(row.date)+1e-12:null;
      row.day_hour_rank=comparable?1+reference.filter(r=>r.range_pct>row.range_pct+1e-12).length:null;
      row.day_reference_hours=comparable?reference.length:null;}
    const complete=records.filter(row=>row.candles===4),p90=quantile(complete.map(row=>row.range_pct),.9);
    const availableCalendar=calendar.filter(day=>day.date>=items[0].date&&day.date<=items.at(-1).date),profiles={},weekdayProfiles={},monthly={};
    for(const mode of ['complete','observed']){
      const selected=mode==='complete'?complete:records,byHour=new Map(),byWeekday=new Map(),byMonth=new Map();
      for(const row of selected){for(const [groups,key] of [[byHour,row.hour],[byWeekday,row.weekday+'|'+row.hour],[byMonth,row.month+'|'+row.hour]]){if(!groups.has(key))groups.set(key,[]);groups.get(key).push(row);}}
      profiles[mode]=Array.from({length:24},(_,hour)=>({hour,observed_hours:records.filter(row=>row.hour===hour).length,
        incomplete_hours:records.filter(row=>row.hour===hour&&row.candles!==4).length,expected_hours:availableCalendar.reduce((sum,day)=>sum+day.expected[hour],0),
        ...summarize(byHour.get(hour)||[],config,p90)}));
      weekdayProfiles[mode]=[...byWeekday].map(([key,rows])=>{const [weekday,hour]=key.split('|').map(Number);return {weekday,hour,...summarize(rows,config,p90)};}).sort((a,b)=>a.weekday-b.weekday||a.hour-b.hour);
      monthly[mode]=[...byMonth].map(([key,rows])=>{const [month,hour]=key.split('|');return {month,hour:Number(hour),...summarize(rows,config,p90)};}).sort((a,b)=>a.month.localeCompare(b.month)||a.hour-b.hour);
    }
    return {unit:'clock_hour_ohlc',timezone:config.timezone,default_hour:17,default_sample:'complete',thresholds:THRESHOLDS.map(([key,percent])=>({key,percent})),
      percentile90_range_pct:p90,complete_hours:complete.length,incomplete_hours:records.length-complete.length,calendar:availableCalendar,
      records:{columns:COLUMNS,rows:records.map(row=>COLUMNS.map(key=>row[key]))},profiles,weekday_profiles:weekdayProfiles,monthly,
      quality_review:records.filter(row=>row.range_pct>=100).map(row=>({time:row.time,range_pct:row.range_pct}))};
  }
  const api={analyzeHours};if(typeof module!=='undefined'&&module.exports)module.exports=api;else self.CandleHourly=api;
})();
