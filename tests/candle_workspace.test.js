const {test}=require('node:test'),assert=require('node:assert/strict');
const {normalize,summaryRows}=require('../candle_ui/workspace.js');
function fixture(){const rejected={key:'2',eligible:true,validation_status:'not_aligned'},later={key:'17',eligible:true,validation_status:'aligned'};return {scopes:Object.fromEntries(['month','day','weekday','hour'].map(scope=>[scope,{best:{up:'2',down:null},rows:{up:[rejected,later],down:[{key:'1',eligible:false,validation_status:'aligned'}]}}]))};}
test('a failed newer diagnostic never promotes the next training candidate',()=>{
 const data=fixture(),before=JSON.stringify(data),rows=summaryRows(data,'aligned');
 assert.equal(rows.length,4);for(const row of rows){assert.equal(row.cells[0].row.key,'2');assert.equal(row.cells[0].accepted,false);assert.equal(row.cells[1].row,null);assert.equal(row.cells[1].accepted,false);}assert.equal(JSON.stringify(data),before);
});
test('displaying older-eligible candidates retains their independent newer status',()=>{
 const rows=summaryRows(fixture(),'eligible');assert.equal(rows[0].cells[0].accepted,true);assert.equal(rows[0].cells[0].row.validation_status,'not_aligned');
 const missing=summaryRows(null);assert.ok(missing.every(r=>r.cells.every(c=>c.row===null&&!c.accepted)));
});
test('an inconsistent best key cannot turn an ineligible group into a recommendation',()=>{
 const data=fixture();data.scopes.month.best.down='1';assert.equal(summaryRows(data,'eligible')[0].cells[1].row,null);
});
test('saved workspace state accepts a valid selection and rejects invalid routes and filters',()=>{
 const q={view:'details',direction:'down',evidence:'eligible',selection:{scope:'slot',side:'down',key:'285'}};
 assert.deepEqual(normalize(q),q);assert.notEqual(normalize(q).selection,q.selection);
 assert.deepEqual(normalize({view:'unknown',direction:'wrong',evidence:'loose',selection:{scope:'random',side:'up',key:'1'}}),normalize());assert.deepEqual(normalize(null),normalize());
});
