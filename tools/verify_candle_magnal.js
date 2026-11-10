/* Magnal identity, readable theme colors, offline assets and saved appearance. */
const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
async function main(){
 const root=path.resolve(process.argv[2]||'outputs/market/candle_magnal_20261104'),out=path.resolve(process.argv[3]||'outputs/verification/candle_magnal_20261104');fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'chrome',headless:true}),context=await browser.newContext({viewport:{width:1512,height:1100},acceptDownloads:true,reducedMotion:'reduce'}),page=await context.newPage(),errors=[],network=[],contrasts=[],widths=[],checks=[];
 context.on('page',p=>p.on('pageerror',e=>errors.push(e.message)));page.on('pageerror',e=>errors.push(e.message));context.on('request',r=>{if(/^https?:/.test(r.url()))network.push(r.url());});
 const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
 async function ready(p=page){await p.waitForFunction(()=>window.candlePriorityResult&&document.querySelector('#time-conclusions').getAttribute('aria-busy')==='false',null,{timeout:180000});await p.evaluate(()=>document.fonts.ready);}
 async function save(file){const event=page.waitForEvent('download');await page.locator('#save-report').click();const d=await event;await d.saveAs(path.join(out,file));assert.equal(await d.failure(),null);}
 async function contrast(selector){const value=await page.locator(selector).first().evaluate(el=>{
  const canvas=document.createElement('canvas');canvas.width=canvas.height=1;const c=canvas.getContext('2d');
  function rgb(css){c.clearRect(0,0,1,1);c.fillStyle=css;c.fillRect(0,0,1,1);return [...c.getImageData(0,0,1,1).data].map((v,i)=>i===3?v/255:v);}
  function blend(a,b){return a.slice(0,3).map((v,i)=>v*a[3]+b[i]*(1-a[3])).concat(1);}
  function bg(node){if(!node)return [8,15,29,1];const color=rgb(getComputedStyle(node).backgroundColor);return color[3]===1?color:blend(color,bg(node.parentElement));}
  const back=bg(el),fore=blend(rgb(getComputedStyle(el).color),back),lum=col=>col.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0),a=lum(back),b=lum(fore);
  return {ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),color:getComputedStyle(el).color,background:back};
 });assert.ok(value.ratio>=4.5,selector+': '+JSON.stringify(value));return value;}
 try{
  await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);await ready();
  assert.equal(await page.locator('html').getAttribute('data-theme'),'dark');assert.equal(await page.locator('#theme').innerText(),'حالت روشن');assert.equal(await page.locator('#theme').getAttribute('aria-pressed'),'true');
  const identity=await page.locator('.magnal-study-brand img').evaluate(e=>({src:e.src,loaded:e.complete&&e.naturalWidth>0,width:e.getBoundingClientRect().width}));assert.ok(identity.loaded);assert.equal(identity.width,56);assert.equal(hash(Buffer.from(identity.src.split(',')[1],'base64')),hash(fs.readFileSync('candle_ui/brand/magnal-mark.webp')));assert.equal(hash(fs.readFileSync('candle_ui/brand/magnal-mark.webp')),hash(fs.readFileSync('../magnal/static/trading/img/magnal-mark.webp')));
  const tokens=await page.locator('body').evaluate(e=>Object.fromEntries(['--magnal-bg','--magnal-panel','--magnal-accent','--magnal-positive','--magnal-negative'].map(k=>[k,getComputedStyle(e).getPropertyValue(k).trim()])));assert.deepEqual(tokens,{'--magnal-bg':'#080f1d','--magnal-panel':'#101d30','--magnal-accent':'#b9adff','--magnal-positive':'#83e2b2','--magnal-negative':'#ff9aab'});
  assert.ok(await page.locator('body').evaluate(e=>getComputedStyle(e).fontFamily.includes('Vazirmatn')));await page.evaluate(()=>{window.themeDataRef=candleStudyData;window.themeStatsRef=candlePriorityResult;scrollTo(0,0);});await page.screenshot({path:path.join(out,'magnal_initial.png')});checks.push('exact Magnal logo and current shared tokens are embedded offline; dark is the initial theme and its button label is correct');
  for(const mode of ['dark','light']){
   if(await page.locator('html').getAttribute('data-theme')!==mode)await page.locator('#theme').click();assert.equal(await page.locator('#theme').getAttribute('aria-pressed'),String(mode==='dark'));
   await page.locator('#study-tab-summary').click();await page.setViewportSize({width:1512,height:1100});
   for(const selector of ['#apply-range','#start-date','#study-summary-status','.study-candidate-name','.study-summary-panel .priority-aligned','.study-summary-panel .priority-not_aligned','.study-summary-panel .dir-down'])contrasts.push({mode,selector,...await contrast(selector)});
   await page.locator('#study-summary').evaluate(e=>e.scrollIntoView({block:'start'}));await page.screenshot({path:path.join(out,'magnal_summary_'+mode+'.png'),animations:'disabled'});
   await page.locator('[data-summary-select="weekday|up|0"]').click();assert.ok(await page.locator('#study-details').isVisible());assert.equal(await page.locator('#priority-distribution [stroke="#159b97"]').evaluate(e=>getComputedStyle(e).stroke),mode==='dark'?'rgb(131, 226, 178)':'rgb(8, 107, 77)');await page.screenshot({path:path.join(out,'magnal_details_'+mode+'.png'),animations:'disabled'});
   for(const width of [320,390,768,1512]){await page.setViewportSize({width,height:900});for(const view of ['summary','details','research']){await page.locator('#study-tab-'+view).click();assert.ok(await page.locator('#study-'+view).isVisible());assert.equal(await page.locator('#study-tab-'+view).getAttribute('aria-selected'),'true');assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),mode+'/'+view+'/'+width);widths.push({mode,view,width});}}
   await page.setViewportSize({width:390,height:844});await page.locator('#study-tab-summary').click();await page.screenshot({path:path.join(out,'magnal_mobile_'+mode+'.png'),animations:'disabled'});
   assert.ok(await page.evaluate(()=>themeDataRef===candleStudyData&&themeStatsRef===candlePriorityResult));
  }
  checks.push('both palettes have readable controls, statuses and direction colors; all panes fit 320–1512 px and appearance changes do not recompute facts');
  await page.locator('#start-date').fill('2025-01-01');await page.locator('#end-date').fill('2025-01-31');await page.locator('#apply-range').click();await page.waitForFunction(()=>candleStudyData.selection?.end_date==='2025-01-31'&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',null,{timeout:180000});await ready();await save('saved_magnal_light.html');
  const second=await context.newPage();await second.goto(pathToFileURL(path.join(out,'saved_magnal_light.html')).href);await ready(second);assert.equal(await second.locator('html').getAttribute('data-theme'),'light');assert.equal(await second.locator('#theme').innerText(),'حالت تیره');assert.equal(await second.locator('#theme').getAttribute('aria-pressed'),'false');assert.ok(await second.locator('.magnal-study-brand img').evaluate(e=>e.complete&&e.naturalWidth>0));await second.locator('#theme').click();assert.equal(await second.locator('html').getAttribute('data-theme'),'dark');assert.equal(await second.locator('#theme').innerText(),'حالت روشن');await second.close();checks.push('saved light HTML retains its palette, correct toggle state and embedded mark and can switch back to dark');
  assert.deepEqual(errors,[]);assert.deepEqual(network,[]);
  const sourceFiles=['candle_report.py','candle_ui/magnal.css','candle_ui/brand/magnal-mark.webp','candle_ui/report.html','candle_ui/view.js','docs/CANDLE_MAGNAL_THEME_FA.md','tools/verify_candle_magnal.js'];
  fs.writeFileSync(path.join(out,'theme_source_hashes.json'),JSON.stringify(Object.fromEntries(sourceFiles.map(f=>[f,hash(fs.readFileSync(f))])),null,2));
  const referenceFiles=['static/trading/interface.css','static/trading/product-experience.css','static/trading/brand.css','static/trading/img/magnal-mark.webp'];fs.writeFileSync(path.join(out,'magnal_reference_hashes.json'),JSON.stringify(Object.fromEntries(referenceFiles.map(f=>[f,hash(fs.readFileSync(path.join('../magnal',f)))])),null,2));
  const result={status:'passed',checks,tokens,contrasts,widths,errors,network};fs.writeFileSync(path.join(out,'theme_result.json'),JSON.stringify(result,null,2));console.log(JSON.stringify({status:'passed',checks,minimumContrast:Math.min(...contrasts.map(v=>v.ratio))}));
 }catch(e){await page.screenshot({path:path.join(out,'theme_failure.png')}).catch(()=>{});throw e;}finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
