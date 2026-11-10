const {test}=require('node:test');
const assert=require('node:assert/strict');
const {escape,format,valueOf,filteredRows,rowsCSV}=require('../temporal_ui/dashboard.js');
const row=(label,range,profit,sufficient=true)=>({label,market:{mean_range_pct:range,candles:10,sufficient},trades:{entry:{all:{net_profit:profit,trades:2,win_rate_pct:50}},exit:{all:{net_profit:-profit,trades:1}}}});
test('calendar order is stable; descending rankings keep missing values last',()=>{
  const rows=[row('A',null,2),row('B',2,3),row('C',4,-1),row('D',2,9)];
  assert.deepEqual(filteredRows(rows,{metric:'calendar'}),rows);
  assert.deepEqual(filteredRows(rows,{metric:'mean_range_pct'}).map(r=>r.label),['C','B','D','A']);
  assert.deepEqual(filteredRows(rows,{metric:'profit',basis:'entry',side:'all',journal:true}).map(r=>r.label),['D','B','A','C']);
  assert.equal(rows[0].label,'A');
});
test('cohort and side selection never silently replace missing journal data with zero',()=>{
  const value=row('A',1,4);
  assert.equal(valueOf(value,'profit','entry','all',true),4);
  assert.equal(valueOf(value,'profit','exit','all',true),-4);
  assert.equal(valueOf(value,'profit','entry','short',true),null);
  assert.equal(valueOf(value,'profit','entry','all',false),null);
  assert.equal(valueOf(value,'mean_range_pct','entry','all',false),1);
});
test('filters preserve evidence thresholds and CSV exports entire filtered table',()=>{
  const rows=[row('12:00–12:15',1,4),row('12:15–12:30',2,-3,false),row('13:00–13:15',3,7)];
  const filtered=filteredRows(rows,{metric:'calendar',sufficient:true,search:'12:'});
  assert.equal(filtered.length,1);
  const csv=rowsCSV(filtered,'entry','all',true);
  assert.match(csv,/12:00–12:15/);
  assert.doesNotMatch(csv,/13:00/);
  assert.match(rowsCSV([row('=cmd,evil',1,-5)],'entry','all'),/"'=cmd,evil"/);
  assert.equal(filteredRows(rows,{metric:'calendar',minimumTrades:3,basis:'entry',side:'all',journal:true}).length,0);
});
test('unavailable and unbounded numbers remain distinguishable and labels are escaped',()=>{
  assert.equal(format(null),'—');assert.equal(format(0),'0.00');assert.equal(format('inf'),'∞');
  assert.equal(escape('<script>"&'), '&lt;script&gt;&quot;&amp;');
});
