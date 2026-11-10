const test=require('node:test'),assert=require('node:assert/strict'),C=require('../candle_ui/priorities.js');
test('priority settings reject coercion and invalid statistical gates',()=>{
 for(const q of [{train_pct:true},{min_n:0},{min_years:1.5},{exclude_large:1},{min_stable_pct:NaN},{min_lift_pp:-1},{move_threshold_pct:0},{model:'unknown'}])assert.throws(()=>C.validate(q));
 assert.equal(C.validate({train_pct:80}).train_pct,80);assert.equal(C.DEFAULT.train_pct,70);
});
test('selection is separate from the newer-data diagnostic',()=>{
 const train={n:100,eligible_years:4,matched_lift_pp:5,rate_pct:65,median_favorable_pct:1,stable_years_pct:75,wilson95_pct:[55,74]};
 const good={n:30,matched_lift_pp:2,rate_pct:60,median_favorable_pct:.5},bad={...good,rate_pct:30,matched_lift_pp:-5};
 assert.equal(C.assess(train,good,C.DEFAULT).eligible,true);assert.equal(C.assess(train,bad,C.DEFAULT).eligible,true);assert.equal(C.assess(train,bad,C.DEFAULT).validation_status,'not_aligned');
 assert.equal(C.assess(train,{...good,n:1},C.DEFAULT).validation_status,'insufficient');
});
test('a 100 percent rate without a comparator or enough years is not a recommendation',()=>{
 const r=C.assess({n:2,eligible_years:0,matched_lift_pp:null,rate_pct:100,median_favorable_pct:3,stable_years_pct:null,wilson95_pct:[34,100]},{n:0,matched_lift_pp:null},C.DEFAULT);
 assert.equal(r.eligible,false);assert.equal(r.training_status,'insufficient');assert.ok(r.reasons.includes('baseline'));assert.ok(r.reasons.includes('years'));
});
