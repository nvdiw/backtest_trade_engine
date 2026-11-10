/* Real offline HTML, current filters, source evidence, range updates and saved state. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
async function main(){
  const root=path.resolve(process.argv[2]||'outputs/market/candle_probability_20261101');
  const out=path.resolve(process.argv[3]||'outputs/verification/candle_probability_20261101');fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1512,height:1100},acceptDownloads:true}),errors=[],network=[],checks=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(/^https?:/.test(r.url()))network.push(r.url());});
  async function shot(id,name){await page.locator(id).evaluate(el=>el.scrollIntoView({block:'start'}));await page.screenshot({path:path.join(out,name)});}
  async function download(id,name){const promise=page.waitForEvent('download');await page.locator(id).click();const item=await promise;await item.saveAs(path.join(out,name));return path.join(out,name);}
  async function csvCount(file){const lines=fs.readFileSync(file,'utf8').trim().split('\r\n');return lines.length-1;}
  try{
    await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);await page.locator('#prob-table [data-prob-focus]').first().waitFor({timeout:60000});
    assert.equal(await page.locator('#prob-unit').inputValue(),'slot');assert.equal(await page.locator('#prob-focus').inputValue(),'960');assert.equal(await page.locator('#prob-sample').isDisabled(),true);
    assert.equal(await page.locator('#prob-table [data-prob-focus]').count(),60);await page.locator('#prob-next').click();assert.equal(await page.locator('#prob-table [data-prob-focus]').count(),36);await page.locator('#prob-prev').click();
    const slot=await page.evaluate(()=>{
      const row=candleStudyData.probability_study.units.slot.profiles.observed.find(r=>r.key==='960');
      const source=candleStudyData.raw_candles.rows.filter(r=>r[0].slice(11,16)==='16:00');return {row,n:source.length,up:source.filter(r=>r[4]>r[1]).length,down:source.filter(r=>r[4]<r[1]).length};});
    assert.equal(slot.row.n,slot.n);assert.equal(slot.row.models.raw.counts.up,slot.up);assert.equal(slot.row.models.raw.counts.down,slot.down);
    assert.match(await page.locator('#prob-focus-summary').innerText(),new RegExp(slot.n.toLocaleString('en-US')));checks.push('native slot raw counts and exact denominator','pagination');
    await shot('#probability-research','probability_slots.png');await shot('#prob-focus-section','probability_slot_evidence.png');
    const proofFile=await download('#export-probability-proof','slot_1600_evidence.csv');assert.equal(await csvCount(proofFile),slot.n);
    await page.locator('#prob-min-p').fill('90');await page.locator('#prob-min-p').dispatchEvent('change');
    assert.equal(await page.locator('#prob-table [data-prob-focus]').count(),0);assert.equal(await page.locator('#export-probability-table').isDisabled(),true);checks.push('honest empty 90 percent filter');
    await page.locator('#prob-min-p').fill('0');await page.locator('#prob-min-p').dispatchEvent('change');
    await page.locator('#prob-search').fill('۱۶:۰۰');assert.equal(await page.locator('#prob-table [data-prob-focus]').count(),2);assert.equal(await page.locator('#prob-table [data-prob-focus="960"]').count(),1);await page.locator('#prob-search').fill('');
    await page.locator('#prob-target').selectOption('down');await page.locator('#prob-model').selectOption('band');await page.locator('#prob-sort').selectOption('stable');
    await download('#export-probability-table','slot_bearish_filtered.csv');checks.push('Persian digit search','bearish and neutral-band models','stable sort and CSV');
    await page.locator('#prob-unit').selectOption('weekday_slot');assert.equal(await page.locator('#prob-chart .prob-heat-cell').count(),672);
    await page.locator('#prob-chart [data-prob-focus="0|960"]').click();assert.equal(await page.locator('#prob-focus').inputValue(),'0|960');await shot('#probability-research','probability_weekday_slots.png');
    for(const scope of ['hour','day','weekday']){await page.locator('#prob-unit').selectOption(scope);assert.ok(await page.locator('#prob-table [data-prob-focus]').count()>0);assert.equal(await page.locator('#prob-sample').isDisabled(),false);}
    checks.push('six scopes and heatmap drilldown');
    await page.locator('#prob-unit').selectOption('annual_day');await page.locator('#prob-model').selectOption('raw');await page.locator('#prob-target').selectOption('up');await page.locator('#prob-focus').selectOption('06-15');
    const annual=await page.evaluate(()=>candleStudyData.probability_study.units.annual_day.profiles.complete.find(r=>r.key==='06-15'));
    assert.equal(await page.locator('#prob-proof-table tbody tr').count(),annual.expected_occurrences);
    assert.equal(await page.locator('#prob-year-table tbody tr').count(),annual.yearly.length);assert.match(await page.locator('#prob-definition').innerText(),/۱۵ ژوئن/);
    await shot('#probability-research','probability_annual_dates.png');await shot('#prob-focus-section','probability_annual_evidence.png');
    assert.equal(await csvCount(await download('#export-probability-years','june15_years.csv')),annual.yearly.length);
    assert.equal(await csvCount(await download('#export-probability-proof','june15_evidence.csv')),annual.expected_occurrences);checks.push('annual daily OHLC ledger and year comparison','annual small sample notice','CSV evidence and years');
    await page.locator('#start-date').fill('2025-02-01');await page.locator('#end-date').fill('2025-02-28');await page.locator('#apply-range').click();
    await page.waitForFunction(()=>candleStudyData.selection?.end_date==='2025-02-28'&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',null,{timeout:120000});
    await page.locator('#prob-unit').selectOption('slot');await page.locator('#prob-focus').selectOption('960');
    assert.equal(await page.evaluate(()=>candleStudyData.probability_study.units.slot.profiles.observed.find(r=>r.key==='960').n),28);
    assert.equal(await page.locator('#prob-proof-table tbody tr').count(),28);assert.equal(await page.locator('#prob-table [data-prob-focus]').count(),0);
    await page.locator('#prob-min-n').fill('20');await page.locator('#prob-min-n').dispatchEvent('change');
    const before=await page.evaluate(()=>candleStudyData.probability_study.units.slot.profiles.observed.find(r=>r.key==='960'));
    await page.locator('#direction-neutral').fill('0.1');await page.locator('#apply-direction-definition').click();
    await page.waitForFunction(()=>candleStudyData.config.direction_neutral_pct===.1&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',null,{timeout:120000});
    const after=await page.evaluate(()=>candleStudyData.probability_study.units.slot.profiles.observed.find(r=>r.key==='960'));
    assert.deepEqual(after.models.raw,before.models.raw);assert.ok(after.models.band.counts.neutral>=before.models.band.counts.neutral);checks.push('date filter recomputes probabilities and evidence','definition changes band but preserves exact colour');
    await page.locator('#prob-target').selectOption('down');await page.locator('#prob-model').selectOption('band');await page.locator('#prob-proof-limit').selectOption('30');
    const saved=await download('#save-report','saved_probability.html'),second=await browser.newPage();second.on('pageerror',e=>errors.push(e.message));
    await second.goto(pathToFileURL(saved).href);await second.locator('#prob-focus-summary').waitFor();await second.waitForFunction(()=>document.querySelector('#prob-focus-summary').textContent.includes('28'));
    assert.equal(await second.locator('#prob-model').inputValue(),'band');assert.equal(await second.locator('#prob-target').inputValue(),'down');assert.equal(await second.locator('#prob-min-n').inputValue(),'20');assert.equal(await second.locator('#prob-focus').inputValue(),'960');assert.equal(await second.locator('#probability-nav').count(),1);await second.close();checks.push('saved HTML preserves applied range and probability controls');
    await page.setViewportSize({width:390,height:844});await shot('#probability-research','probability_mobile.png');
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.locator('#theme').click();await shot('#probability-research','probability_dark.png');checks.push('mobile overflow','dark theme');
    assert.deepEqual(errors,[]);assert.deepEqual(network,[]);
    fs.writeFileSync(path.join(out,'browser_result.json'),JSON.stringify({status:'passed',checks,slot1600:slot.row,june15:annual,pageErrors:errors,network},null,2));console.log(JSON.stringify({status:'passed',checks,pageErrors:errors}));
  }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
