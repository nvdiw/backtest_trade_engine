/* Final provenance, offline links and expanded-help layout checks. */
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),vm=require('node:vm'),{pathToFileURL}=require('node:url');
async function main(){
 const root=path.resolve(process.argv[2]||'outputs/market/candle_priorities_20261103'),out=path.resolve(process.argv[3]||'outputs/verification/candle_priorities_20261103');fs.mkdirSync(out,{recursive:true});
 const manifest=JSON.parse(fs.readFileSync(path.join(root,'manifest.json'),'utf8')),hash=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
 assert.equal(manifest.schema_version,11);assert.equal(manifest.artifacts.length,27);
 for(const a of manifest.artifacts){const f=path.join(root,a.file);assert.equal(fs.statSync(f).size,a.bytes);assert.equal(hash(f),a.sha256);}
 assert.equal(hash(manifest.source.path),manifest.source.sha256);
 const prior=JSON.parse(fs.readFileSync('outputs/market/candle_recurring_20261103/manifest.json','utf8')),priorCSVs=prior.artifacts.filter(a=>a.file.endsWith('.csv'));
 assert.equal(priorCSVs.length,24);for(const a of priorCSVs)assert.equal(hash(path.join(root,a.file)),a.sha256,a.file+' changed');
 const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1512,height:1100}}),errors=[],network=[],widths=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))network.push(r.url());});
 let links,chartValues;
 try{
  await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);await page.waitForFunction(()=>window.candlePriorityResult&&document.querySelector('#time-conclusions').getAttribute('aria-busy')==='false',null,{timeout:180000});
  links=await page.evaluate(()=>{const ids=[...document.querySelectorAll('[id]')].map(e=>e.id),missing=[...document.querySelectorAll('a[href^="#"]')].map(e=>e.getAttribute('href').slice(1)).filter(id=>id&&!document.getElementById(id));return {duplicateIds:ids.filter((id,i)=>ids.indexOf(id)!==i),missing};});assert.deepEqual(links,{duplicateIds:[],missing:[]});
  const scripts=await page.locator('script').evaluateAll(es=>es.filter(e=>!e.type||e.type==='text/javascript'||/compute/.test(e.id)).map(e=>({id:e.id,text:e.textContent})));for(const script of scripts)new vm.Script(script.text,{filename:script.id||'embedded-view'});
  chartValues=await page.locator('#time-conclusions svg').evaluateAll(es=>({count:es.length,invalid:es.some(e=>/NaN|Infinity/.test(e.outerHTML)),medians:[...document.querySelectorAll('#priority-distribution circle')].map(e=>Number(e.getAttribute('cx')))}));assert.equal(chartValues.count,2);assert.equal(chartValues.invalid,false);assert.ok(chartValues.medians.every(x=>x>=70&&x<=810));
  await page.locator('[data-section-help="priorities"]').evaluate(e=>e.open=true);await page.locator('.priority-settings').evaluate(e=>e.open=true);
  for(const width of [320,360,390,768,1024,1512]){await page.setViewportSize({width,height:1000});const scrollWidth=await page.evaluate(()=>document.documentElement.scrollWidth);assert.ok(scrollWidth<=width,`${width}: ${scrollWidth}`);widths.push({width,scrollWidth});}
  await page.locator('[data-section-help="priorities"]').evaluate(e=>e.open=false);await page.locator('.priority-settings').evaluate(e=>e.open=false);await page.locator('#time-conclusions').evaluate(e=>e.scrollIntoView({block:'start'}));await page.screenshot({path:path.join(out,'final_overview.png')});assert.deepEqual(errors,[]);assert.deepEqual(network,[]);
 }finally{await browser.close();}
 const files=['candle_study.py','candle_daily.py','candle_hourly.py','candle_direction.py','candle_probability.py','candle_trend.py','candle_screen.py','candle_path.py','candle_seasonality.py','candle_priorities.py','candle_report.py','docs/CANDLE_STUDY_FA.md','docs/CANDLE_PRIORITIES_FA.md',...fs.readdirSync('candle_ui').filter(f=>fs.statSync('candle_ui/'+f).isFile()).map(f=>'candle_ui/'+f),'tests/test_candle_priorities.py','tests/candle_priorities.test.js','tests/test_candle_study.py','tools/audit_candle_priorities.py','tools/verify_candle_priorities.js','tools/verify_candle_range.js','tools/verify_candle_resilience.js','tools/finalize_candle_priorities.js'];
 fs.writeFileSync(path.join(out,'source_hashes.json'),JSON.stringify(Object.fromEntries(files.map(f=>[f,hash(f)])),null,2));
 const result={status:'passed',artifacts:27,unchangedCSVs:24,sourceSHA256:manifest.source.sha256,links,chartValues,widths,errors,network};fs.writeFileSync(path.join(out,'final_checks.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
