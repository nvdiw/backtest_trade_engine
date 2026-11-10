const test=require('node:test');
const assert=require('node:assert/strict');
const P=require('../candle_ui/probability.js');
test('Wilson includes uncertainty even when every observed event succeeded',()=>{
  assert.deepEqual(P.wilson(0,0),[null,null]);
  assert.ok(Math.abs(P.wilson(10,10)[0]-72.2467200137)<1e-8);
  assert.ok(P.wilson(9,10)[0]<P.wilson(900,1000)[0]);
});
test('selected event preserves its denominator and exact colour model',()=>{
  const row={n:10,models:{raw:{counts:{up:9},rates_pct:{up:90},wilson95_pct:{up:P.wilson(9,10)}},band:{counts:{up:4},rates_pct:{up:40},wilson95_pct:{up:P.wilson(4,10)}}}};
  assert.equal(P.selected(row,'raw','up').events,9);assert.equal(P.selected(row,'band','up').events,4);
  assert.equal(P.selected(row,'raw','up').n,10);
});
