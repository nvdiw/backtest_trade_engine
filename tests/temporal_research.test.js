const {test}=require('node:test');
const assert=require('node:assert/strict');
const {FIELDS,PROFILES,profileRows,eventMatches}=require('../temporal_ui/research.js');
const {valueOf,filteredRows,rowsCSV}=require('../temporal_ui/dashboard.js');
test('all seven visible metric families reference declared columns',()=>{
  assert.equal(Object.keys(PROFILES).length,7);
  for(const [profile,keys] of Object.entries(PROFILES)){
    assert.ok(keys.length>=12,profile);
    for(const key of keys)assert.ok(FIELDS[key],key);
  }
});
test('compact monthly evidence reconstructs by its declared columns',()=>{
  const data={research:{period_profiles:{columns:['month','candles','mean_range_pct'],dimensions:{slot:{'720':[['2025-01',31,.4],['2025-02',28,.3]]}}}}};
  assert.deepEqual(profileRows(data,'slot','720'),[{month:'2025-01',candles:31,mean_range_pct:.4},{month:'2025-02',candles:28,mean_range_pct:.3}]);
  assert.deepEqual(profileRows(data,'slot','735'),[]);
});
test('actual journal filtering uses the chosen entry/exit calendar and retains genuine zero profit',()=>{
  const event={side:'long',profit:0,trade_id:'abc',reason:'signal',entry_calendar:{half:1},exit_calendar:{half:2}};
  const options={side:'all',basis:'entry',group:{values:{half:1}},columns:['half'],outcome:'flat'};
  assert.equal(eventMatches(event,options),true);
  assert.equal(eventMatches(event,{...options,basis:'exit'}),false);
  assert.equal(eventMatches(event,{...options,side:'short'}),false);
  assert.equal(eventMatches(event,{...options,outcome:'win'}),false);
  assert.equal(eventMatches(event,{...options,query:'missing'}),false);
});
test('extended trade metrics sort both ways, keep missing values last and export selected fields',()=>{
  const row=(label,pf)=>({label,market:{sufficient:true},trades:{entry:{all:{profit_factor:pf,mean_loss:2}}}});
  const rows=[row('a',null),row('b',2),row('c','inf'),row('d',1)];
  const options={metric:'trade:profit_factor',basis:'entry',side:'all',journal:true};
  assert.deepEqual(filteredRows(rows,options).map(r=>r.label),['c','b','d','a']);
  assert.deepEqual(filteredRows(rows,{...options,ascending:true}).map(r=>r.label),['d','b','c','a']);
  assert.equal(valueOf(rows[0],'trade:mean_loss','entry','all',false),null);
  assert.match(rowsCSV(rows,'entry','all',true,['label','trade:profit_factor']),/label,trade:profit_factor/);
});
