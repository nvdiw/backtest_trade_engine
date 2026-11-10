const test=require('node:test'),assert=require('node:assert/strict'),C=require('../candle_ui/seasonality.js');
test('recurring thresholds reject invalid types and preserve a sorted independent list',()=>{
 for(const thresholds of [[],[0],[-1],[NaN],[Infinity],[true],['1'],Array(13).fill(1)])assert.throws(()=>C.validate({thresholds}));
 const a=C.validate({thresholds:[2,.5,1,2]});assert.deepEqual(a.thresholds,[.5,1,2]);a.thresholds.push(10);assert.deepEqual(C.DEFAULT.thresholds,[.25,.5,1,2,3,5,10]);
 assert.throws(()=>C.validate({unit:'month',axis:'weekday_slot'}));assert.throws(()=>C.validate({measure:'unknown'}));
});
test('threshold metric lookup and CSV flatten keep zero, null and nested counts honest',()=>{
 const row={n:10,rates_pct:{sharp:0,up:60},thresholds:[{threshold_pct:1,counts:{over:4},rates_pct:{over:40}}]};
 assert.equal(C.metric(row,'sharp'),0);assert.equal(C.metric(row,'over:1'),40);assert.equal(C.metric(row,'over:2'),null);assert.equal(C.metric(row,'n'),10);
 assert.equal(C.flatten(row).thresholds__0__counts__over,4);assert.equal(C.flatten({value:null}).value,null);
});
