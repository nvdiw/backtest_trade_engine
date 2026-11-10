/* Regression checks for saved state, failed computations and concurrent range changes. */
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),{pathToFileURL}=require('node:url');
async function main(){
 const root=path.resolve(process.argv[2]||'outputs/market/candle_audit_20261102'),out=path.resolve(process.argv[3]||'outputs/verification/candle_audit_20261102/resilience');fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'chrome',headless:true}),context=await browser.newContext({viewport:{width:1512,height:1150},acceptDownloads:true}),errors=[],network=[],checks=[];
 context.on('page',p=>p.on('pageerror',e=>errors.push(e.message)));context.on('request',r=>{if(/^https?:/.test(r.url()))network.push(r.url());});
 await context.addInitScript(()=>{
  const RealWorker=window.Worker;window.auditWorkers=[];
  window.Worker=class extends RealWorker{
   constructor(...args){super(...args);window.auditWorkers.push(this);}
   postMessage(message,...args){
    if(message.type==='init')this.auditRole=message.base?'range':'screen';
    if(this.auditHold&&message.type==='query')return;
    if(this.auditFail===message.type){this.auditFail=null;queueMicrotask(()=>this.onerror?.({message:'Injected worker interruption'}));return;}
    super.postMessage(message,...args);
   }
  };
 });
 const page=await context.newPage();
 const screenReady=()=>page.waitForFunction(()=>document.querySelector('#time-screen').getAttribute('aria-busy')==='false',null,{timeout:180000});
 const pathReady=()=>page.waitForFunction(()=>document.querySelector('#path-research').getAttribute('aria-busy')==='false',null,{timeout:180000});
 async function range(start,end){await page.locator('#start-date').fill(start);await page.locator('#end-date').fill(end);await page.locator('#apply-range').click();await page.waitForFunction(({start,end})=>candleStudyData.selection?.start_date===start&&candleStudyData.selection?.end_date===end&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',{start,end},{timeout:180000});await screenReady();await pathReady();}
 async function apply(){await page.locator('#screen-apply').click();await screenReady();await pathReady();}
 const workerFlag=(key,value)=>page.evaluate(({key,value})=>{const w=auditWorkers.filter(w=>w.auditRole==='screen').at(-1);if(!w)throw Error('Missing screener worker');w[key]=value;},{key,value});
 try{
  await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);await screenReady();await pathReady();if(await page.locator('#study-tab-research').count())await page.locator('#study-tab-research').click();
  await range('2025-01-01','2025-01-31');
  const controls={'dimension':'day','sort':'p90_range_pct','sample':'all','hour-mode':'full','heat-metric':'mean_body_pct','calendar-limit':'26','history-dimension':'weekday','history-group':'1','month-year':'2025'};
  for(const [id,value] of Object.entries(controls))await page.locator('#'+id).selectOption(value);await page.locator('#search').fill('۳');
  const snapshot=await page.locator('#explorer-table').innerText();assert.ok(await page.locator('#explorer-table [data-group="3"]').count());
  const event=page.waitForEvent('download');await page.locator('#save-report').click();const d=await event,file=path.join(out,'saved_state.html');await d.saveAs(file);
  const reopened=await context.newPage();await reopened.goto(pathToFileURL(file).href);await reopened.waitForFunction(()=>window.candleStudyData&&document.querySelector('#kpis .kpi'),null,{timeout:90000});
  for(const [id,value]of Object.entries({...controls,search:'۳'}))assert.equal(await reopened.locator('#'+id).inputValue(),value,id);assert.equal(await reopened.locator('#explorer-table').innerText(),snapshot);
  for(const id of ['direction-neutral','direction-body-min','apply-direction-definition'])assert.equal(await reopened.locator('#'+id).isDisabled(),false,id+' must remain usable after saving');
  await reopened.locator('#direction-neutral').fill('0.1');await reopened.locator('#apply-direction-definition').click();await reopened.waitForFunction(()=>candleStudyData.config.direction_neutral_pct===.1&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',null,{timeout:180000});
  await reopened.close();checks.push('all core filters, header-sort metric, history, year, clock mode and calendar settings survive save/reopen');checks.push('direction definition controls remain enabled and a new definition can be applied in saved HTML');
  await page.locator('#screen-shape').selectOption('p90');await apply();assert.equal(await page.evaluate(()=>candleScreenResult.query.shape),'p90');
  await range('2018-01-01','2018-01-01');assert.ok(await page.locator('#screen-error').isVisible());assert.equal(await page.evaluate(()=>candleScreenResult),null);assert.equal(await page.locator('#screen-table [data-screen-focus]').count(),0);assert.equal(await page.locator('#screen-export').isDisabled(),true);assert.equal(await page.evaluate(()=>candlePathResult),null);assert.equal(await page.locator('#screen-apply').isDisabled(),false);
  await page.locator('.screen-result-filters > summary').click();await page.locator('#screen-min-n').fill('2');await page.locator('#screen-min-n').dispatchEvent('change');checks.push('failed query after Start/End change never displays statistics from the old date range');
  await page.locator('#screen-reset').click();await screenReady();await page.locator('#screen-shape').selectOption('range');await page.locator('#screen-sample').selectOption('observed');await apply();
  const valid=await page.evaluate(()=>candleScreenResult);assert.equal(valid.n,1);
  await page.locator('#screen-shape').selectOption('p90');await page.locator('#screen-sample').selectOption('complete');await apply();
  assert.deepEqual(await page.evaluate(()=>candleScreenResult),valid);assert.equal(await page.locator('#screen-export').isDisabled(),false);assert.ok((await page.locator('#path-forward').innerText()).length>0);checks.push('failed new filters preserve the last valid table, selected-group details and exports');
  await page.locator('[data-screen-preset="weekday"]').click();await screenReady();await range('2025-01-01','2025-01-07');
  await workerFlag('auditHold',true);await page.locator('#screen-apply').click();assert.equal(await page.locator('#time-screen').getAttribute('aria-busy'),'true');
  await range('2025-01-08','2025-01-14');assert.equal(await page.locator('#screen-apply').isDisabled(),false);assert.equal(await page.evaluate(()=>candleScreenResult.n),7);checks.push('range changes cancel pending screen queries and leave Apply enabled on the refreshed seed result');
  await workerFlag('auditFail','query');await apply();assert.ok(await page.locator('#screen-error').isVisible());assert.equal(await page.evaluate(()=>candleScreenResult.n),7);await apply();assert.equal(await page.locator('#screen-error').isVisible(),false);checks.push('a stopped screener worker is replaced and a retry succeeds');
  const oldPath=await page.evaluate(()=>candlePathResult);await workerFlag('auditFail','path');await page.locator('#path-anchor').selectOption('clock');await page.locator('#path-hour').fill('17');await page.locator('#path-apply').click();await pathReady();
  assert.deepEqual(await page.evaluate(()=>candlePathResult),oldPath);assert.equal(await page.locator('#path-export-forward').isDisabled(),false);assert.match(await page.locator('#path-status').innerText(),/آخرین تنظیمات/);
  await page.locator('#path-apply').click();await pathReady();assert.equal(await page.evaluate(()=>candlePathResult.options.anchor),'clock');assert.equal(await page.evaluate(()=>candlePathResult.options.hour),17);checks.push('path interruption preserves the applied result and its exports; retry applies the new reference');
  assert.deepEqual(errors,[]);assert.deepEqual(network,[]);await page.locator('#time-screen').evaluate(el=>el.scrollIntoView({block:'start'}));await page.screenshot({path:path.join(out,'resilience.png')});
  fs.writeFileSync(path.join(out,'result.json'),JSON.stringify({status:'passed',checks,errors,network},null,2));console.log(JSON.stringify({status:'passed',checks}));
 }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
