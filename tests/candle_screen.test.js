const test=require('node:test');const assert=require('node:assert/strict');const S=require('../candle_ui/screen.js');
const row=(key,n,sharp,up,down)=>({key,n,years:3,sharp_pct:sharp,up_pct:up,down_pct:down,up_wilson95_pct:[up-5,up+5],older:{up_pct:up-2},newer:{up_pct:up+2}});
test('combined result rules use AND without changing group denominators',()=>{
  const rows=[row('Saturday',100,80,40,60),row('Sunday',200,80,60,40),row('Monday',20,90,30,70)];
  const out=S.select(rows,{min_n:50,rules:[{metric:'sharp_pct',op:'gte',value:70},{metric:'down_pct',op:'gte',value:55}]});
  assert.deepEqual(out.map(r=>r.key),['Saturday']);assert.equal(out[0].n,100);
});
test('multi-key sorting is stable and supports both directions',()=>{
  const rows=[row('a',100,80,40,60),row('b',200,80,50,50),row('c',100,80,40,60)];
  assert.deepEqual(S.select(rows,{sorts:[{metric:'sharp_pct',order:'desc'},{metric:'up_pct',order:'asc'}]}).map(r=>r.key),['a','c','b']);
});
test('confidence filters, Persian digits and empty cohorts have honest handling',()=>{
  const r=row('17:00',10,100,60,40);assert.equal(S.select([r],{search:'۱۷:۰۰',rules:[{metric:'up_lower95',op:'gte',value:55}]}).length,1);
  assert.equal(S.select([r],{rules:[{metric:'down_pct',op:'gte',value:90}]}).length,0);
  assert.equal(S.select([],{sorts:[]}).length,0);assert.throws(()=>S.validate({day_min:20,day_max:2}));
  assert.throws(()=>new S.Context({trend_study:{units:{week:{p90_range_pct:null}}}}).query({unit:'week',axis:'week_of_year',shape:'p90'}));
});
test('year validation matches the Python query contract without coercing other types',()=>{
  for(const year of [2025,true,null,{},['2025']])assert.throws(()=>S.validate({year}));
  assert.equal(S.validate({year:'2025'}).year,'2025');
});
