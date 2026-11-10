const test=require('node:test');const assert=require('node:assert/strict');const T=require('../candle_ui/trend.js');
test('a huge range with a small body is not an impulse',()=>{
  const row=T.metrics({open:100,high:120,low:80,close:100.1});const flags=T.shape(row,'native',{direction_body_min_share:60},40);
  assert.equal(flags.range,true);assert.equal(flags.p90,true);assert.equal(flags.impulse,false);
});
test('a bearish impulse needs both meaningful body and close near the low',()=>{
  const row=T.metrics({open:100,high:100.1,low:94.9,close:95});assert.equal(T.shape(row,'hour',{direction_body_min_share:60},5).impulse,true);
  assert.equal(T.outcome(row,'raw',{}),'down');assert.equal(T.outcome(row,'band',{direction_neutral_pct:6}),'neutral');
});
test('Saturday week anchors and the month calendar are explicit',()=>{
  const row=T.attributes({time:'2025-01-03T17:00:00+03:30'});assert.equal(row.week,'2024-12-28');assert.equal(row.weekday,6);
  const first=T.attributes({time:'2025-01-04T00:00:00+03:30'});assert.equal(first.week,'2025-01-04');assert.equal(first.week_of_year,1);
});
