const {test}=require('node:test');
const assert=require('node:assert/strict');
const {rate,count,metric,orderRows,wilson,escape,normalize}=require('../candle_ui/view.js');
test('sharp rates normalize unequal numbers of candles',()=>{
  const a={candles:150,events_range_050:30},b={candles:160,events_range_050:31};
  assert.equal(rate(a,'range_050'),20);
  assert.ok(rate(a,'range_050')>rate(b,'range_050'));
  assert.equal(count(b,'range_050'),31);
  assert.equal(rate(undefined,'range_050'),null);
  assert.equal(rate({candles:0,events_range_050:0},'range_050'),null);
});
test('rule switching uses the corresponding raw event count',()=>{
  const row={candles:10,events_range_050:4,events_body_030:2,mean_range_pct:.7};
  assert.equal(metric(row,'rate','range_050'),40);
  assert.equal(metric(row,'rate','body_030'),20);
  assert.equal(metric(row,'mean_range_pct','body_030'),.7);
});
test('ranking handles missing values and preserves source order on ties',()=>{
  const rows=[{key:'a',candles:10,events_range_050:2},{key:'b',candles:10,events_range_050:4},{key:'c',candles:10,events_range_050:2}];
  assert.deepEqual(orderRows(rows,'rate','range_050').map(r=>r.key),['b','a','c']);
  assert.deepEqual(orderRows(rows,'rate','range_050',true).map(r=>r.key),['a','c','b']);
  assert.deepEqual(orderRows(rows,'calendar','range_050'),rows);
});
test('descriptive interval and unsafe labels retain their intended meaning',()=>{
  const [lower,upper]=wilson(20,100);assert.ok(lower<20&&upper>20);
  assert.deepEqual(wilson(0,0),[null,null]);
  assert.equal(escape('<script>"&'),'&lt;script&gt;&quot;&amp;');
});
test('explorer search treats Persian, Arabic and Latin digits consistently',()=>{
  assert.equal(normalize(' روز ۳ ماه '),normalize('روز 3 ماه'));
  assert.equal(normalize('١٧:٠٠'),normalize('۱۷:۰۰'));
  assert.equal(normalize(null),'');
});
