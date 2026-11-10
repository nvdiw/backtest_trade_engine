const test=require('node:test'),assert=require('node:assert/strict'),P=require('../candle_ui/path.js');
test('conditional direction sizes preserve negative signs and do not fabricate empty means',()=>{
  const s=P.groups([1,3,-2,-6],['up','up','down','down']);assert.equal(s.up.mean_return_pct,2);assert.equal(s.down.mean_return_pct,-4);assert.equal(s.down.mean_abs_return_pct,4);assert.equal(s.neutral.n,0);assert.equal(s.neutral.mean_return_pct,null);
});
test('quantiles use interpolation, not min/max or confidence intervals',()=>{const s=P.stats([0,10]);assert.equal(s.p10_return_pct,1);assert.equal(s.p90_return_pct,9);assert.equal(s.median_return_pct,5);});
test('reference and horizon settings are validated and deduplicated',()=>{assert.deepEqual(P.options({horizons:[120,15,15]}).horizons,[15,120]);assert.throws(()=>P.options({horizons:[45]}));assert.throws(()=>P.options({hour:24}));});
test('neutral-band direction is applied to the return from the reference',()=>{assert.equal(P.direction(.03,'raw',.05),'up');assert.equal(P.direction(.03,'band',.05),'neutral');assert.equal(P.direction(-.2,'band',.05),'down');});
test('magnitude filters use the conditional sample count and keep empty sides missing',()=>{const S=require('../candle_ui/screen.js'),magnitude=P.groups([1,3,-2],['up','up','down']),row={key:'x',n:3,years:1,magnitude};assert.equal(S.value(row,'magnitude_up_median'),2);assert.equal(S.select([row],{rules:[{metric:'magnitude_down_n',op:'gte',value:2}]}).length,0);});
