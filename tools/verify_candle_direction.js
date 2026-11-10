const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
async function main(){
  const root=path.resolve(process.argv[2]||'outputs/market/candle_direction_20261101'),out=path.resolve(process.argv[3]||'outputs/verification/candle_direction_20261101');fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1512,height:1100}}),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  async function shot(id,file){await page.locator(id).evaluate(el=>el.scrollIntoView({block:'start'}));await page.screenshot({path:path.join(out,file)});}
  async function download(button,file){const promise=page.waitForEvent('download');await button.click();const item=await promise;await item.saveAs(path.join(out,file));}
  try{
    await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);await page.locator('#direction-table [data-dir-focus]').first().waitFor();
    assert.equal(await page.locator('#direction-unit').inputValue(),'hour');assert.equal(await page.locator('#direction-mode').inputValue(),'all');
    assert.equal(await page.locator('#direction-neutral').inputValue(),'0.05');
    assert.equal(await page.locator('#direction-table [data-dir-focus]').count(),24);
    assert.equal(await page.locator('#direction-composition rect').count(),72);
    const initial=await page.evaluate(()=>({hour:candleStudyData.direction_study.units.hour.profiles.complete.find(row=>row.key==='17'),raw:candleStudyData.hourly_study.profiles.complete[17].mean_range_pct,candles:candleStudyData.overall.candles}));
    const counts=initial.hour.counts;assert.equal(counts.up+counts.down+counts.neutral,initial.hour.n);
    await shot('#direction-research','direction_table.png');
    await page.locator('#direction-mode').selectOption('up');
    const upRow=page.locator('#direction-table tr').filter({has:page.locator('[data-dir-focus="17"]')});
    assert.equal(await upRow.locator('td').nth(1).innerText(),initial.hour.n.toLocaleString('en-US'));
    assert.equal(await upRow.locator('td').nth(2).innerText(),counts.up.toLocaleString('en-US'));
    assert.ok(counts.up<initial.hour.n);
    await page.locator('#direction-focus').selectOption('17');
    assert.match(await page.locator('#direction-definition').innerText(),/پس از بسته‌شدن/);
    assert.equal(await page.locator('#direction-period-table tbody tr').count(),2);
    assert.equal(await page.locator('#direction-month-table tbody tr').count(),initial.hour.monthly.length);
    await shot('#direction-focus-section','direction_stability.png');
    await page.locator('#direction-mode').selectOption('down');await shot('#direction-research','bearish_table.png');
    await page.locator('#direction-unit').selectOption('weekday_hour');
    assert.equal(await page.locator('#direction-table [data-dir-focus]').count(),168);
    assert.equal(await page.locator('#direction-composition tbody tr').count(),7);
    await page.locator('#direction-focus').selectOption('0|17');
    await shot('#direction-research','weekday_hour_direction.png');
    await page.locator('#direction-unit').selectOption('day');assert.equal(await page.locator('#direction-table [data-dir-focus]').count(),31);
    await page.locator('#direction-focus').selectOption('3');await shot('#direction-research','day_number_direction.png');
    await page.locator('#direction-unit').selectOption('weekday');assert.equal(await page.locator('#direction-table [data-dir-focus]').count(),7);
    await download(page.locator('#export-direction-table'),'weekday_direction.csv');
    const csv=fs.readFileSync(path.join(out,'weekday_direction.csv'),'utf8');assert.equal(csv.split('\r\n').length,8);assert.match(csv,/views__down__n/);
    await page.locator('#direction-neutral').fill('0.1');await page.locator('#direction-body-min').selectOption('70');
    await page.locator('#apply-direction-definition').click();
    await page.waitForFunction(()=>candleStudyData.config.direction_neutral_pct===.1&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',null,{timeout:120000});
    assert.equal(await page.evaluate(()=>candleStudyData.config.direction_body_min_share),70);
    assert.equal(await page.evaluate(()=>candleStudyData.overall.candles),initial.candles);
    assert.ok(Math.abs(await page.evaluate(()=>candleStudyData.hourly_study.profiles.complete[17].mean_range_pct)-initial.raw)<1e-12);
    const after=await page.evaluate(()=>candleStudyData.direction_study.units.hour.profiles.complete.find(row=>row.key==='17'));
    assert.ok(after.counts.neutral>=initial.hour.counts.neutral);assert.ok(after.body_dominant_count<=initial.hour.body_dominant_count);
    await page.locator('#start-date').fill('2025-02-01');await page.locator('#end-date').fill('2025-02-28');await page.locator('#apply-range').click();
    await page.waitForFunction(()=>candleStudyData.selection?.end_date==='2025-02-28'&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',null,{timeout:120000});
    assert.equal(await page.evaluate(()=>candleStudyData.config.direction_neutral_pct),.1);
    assert.equal(await page.evaluate(()=>candleStudyData.config.direction_body_min_share),70);
    await page.locator('#direction-unit').selectOption('hour');await page.locator('#direction-focus').selectOption('17');
    const subset=await page.evaluate(()=>candleStudyData.direction_study.units.hour.profiles.complete.find(row=>row.key==='17'));
    assert.equal(subset.n,28);assert.equal(await page.locator('#direction-month-table tbody tr').count(),1);
    await download(page.locator('#export-direction-months'),'direction_february.csv');assert.equal(fs.readFileSync(path.join(out,'direction_february.csv'),'utf8').split('\r\n').length,2);
    await download(page.locator('#save-report'),'saved_direction.html');
    const second=await browser.newPage();second.on('pageerror',error=>errors.push(error.message));
    await second.goto(pathToFileURL(path.join(out,'saved_direction.html')).href);await second.locator('#direction-table [data-dir-focus]').first().waitFor();
    assert.equal(await second.locator('#direction-mode').inputValue(),'down');assert.equal(await second.locator('#direction-neutral').inputValue(),'0.1');
    assert.equal(await second.locator('#direction-body-min').inputValue(),'70');assert.equal(await second.locator('#direction-focus').inputValue(),'17');
    assert.equal(await second.locator('#direction-nav').count(),1);await second.close();
    await page.locator('#start-date').fill('2025-02-01');await page.locator('#end-date').fill('2025-02-01');await page.locator('#apply-range').click();
    await page.waitForFunction(()=>candleStudyData.selection?.end_date==='2025-02-01'&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false');
    await page.locator('#direction-min-sample').check();assert.equal(await page.locator('#direction-table [data-dir-focus]').count(),0);assert.equal(await page.locator('#export-direction-table').isDisabled(),true);
    await page.locator('#direction-min-sample').uncheck();await page.locator('#reset-range').click();
    await page.waitForFunction(n=>candleStudyData.overall.candles===n&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',initial.candles,{timeout:120000});
    assert.equal(await page.evaluate(()=>candleStudyData.config.direction_neutral_pct),.1);
    await page.locator('#direction-unit').selectOption('hour');await page.locator('#direction-mode').selectOption('all');
    await page.setViewportSize({width:390,height:844});await shot('#direction-research','mobile_direction.png');
    const overflow=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));assert.ok(overflow.scroll<=overflow.width,JSON.stringify(overflow));
    await page.locator('#theme').click();await shot('#direction-research','dark_direction.png');assert.deepEqual(errors,[]);
    console.log(JSON.stringify({status:'passed',hour17:initial.hour,checks:['direction partition','conditional vs total denominators','bull/bear/neutral controls',
      'four scopes','month and older/newer detail','CSV summary/month exports','definition recalculation','date range retains definition',
      'saved HTML controls','low sample handling','reset','mobile overflow','dark theme'],pageErrors:errors},null,2));
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
