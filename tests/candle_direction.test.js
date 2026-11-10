const {test}=require('node:test');
const assert=require('node:assert/strict');
const {classify,basic,flatten}=require('../candle_ui/direction.js');
test('direction deadband is inclusive and raw sign is available at zero',()=>{
  assert.deepEqual([1,-1,.05,-.05,0].map(value=>classify(value,.05)),['up','down','neutral','neutral','neutral']);
  assert.equal(classify(1e-10,0),'up');assert.equal(classify(-1e-10,0),'down');
});
test('neutral movement and range sharpness do not imply a dominant body',()=>{
  const config={direction_neutral_pct:.05,direction_body_min_share:60,direction_wick_max_share:30};
  const result=basic([{return_pct:1,body_share_pct:80,range_pct:2},{return_pct:-1,body_share_pct:20,range_pct:5},
    {return_pct:.01,body_share_pct:1,range_pct:10},{return_pct:0,body_share_pct:null,range_pct:0}],config);
  assert.deepEqual(result.counts,{up:1,down:1,neutral:2});assert.equal(result.body_dominant_count,1);
  assert.equal(result.wick_dominant_count,2);assert.equal(result.flat_count,1);assert.equal(result.rates.neutral,50);
});
test('direction CSV flattens conditional metrics while monthly arrays stay in JSON',()=>{
  assert.deepEqual(flatten({n:2,views:{down:{n:1,median_return_pct:-1}},monthly:[[2024,2]]}),{n:2,views__down__n:1,views__down__median_return_pct:-1});
});
