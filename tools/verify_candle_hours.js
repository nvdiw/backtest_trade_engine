const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
async function main(){
  const root=path.resolve(process.argv[2]||'outputs/market/candle_hours_tehran_20261101'),out=path.resolve(process.argv[3]||'outputs/verification/candle_hours_tehran_20261101');
  fs.mkdirSync(out,{recursive:true});const browser=await chromium.launch({channel:'chrome',headless:true});
  const page=await browser.newPage({viewport:{width:1512,height:1100}}),errors=[];page.on('pageerror',error=>errors.push(error.message));
  async function shot(id,name){await page.locator(id).evaluate(el=>el.scrollIntoView({block:'start'}));await page.screenshot({path:path.join(out,name)});}
  async function download(button,file){const wait=page.waitForEvent('download');await button.click();const item=await wait;await item.saveAs(path.join(out,file));}
  try{
    await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);await page.locator('#hour-profile-table tbody tr').first().waitFor();
    assert.equal(await page.locator('#hour-zone').innerText(),'Asia/Tehran');assert.equal(await page.locator('#hour-focus').inputValue(),'17');
    assert.equal(await page.locator('#hour-profile-table tbody tr').count(),24);
    assert.equal(await page.locator('#weekday-hour-average tbody tr').count(),7);
    assert.equal(await page.locator('#hour-average-chart rect').count(),48);
    assert.equal(await page.locator('#hour-mean-candles rect').count(),24);
    assert.equal(await page.locator('#day-mean-shapes rect').count(),31);
    const expected=await page.evaluate(()=>candleStudyData.hourly_study.profiles.complete[17]);
    const answer=await page.locator('#hour-answer').innerText();
    for(const value of [expected.sharp_days_050,expected.sample_days,expected.sample_days-expected.sharp_days_050])assert.ok(answer.includes(value.toLocaleString('en-US')));
    assert.ok(expected.sharp_days_050<expected.sample_days);
    await shot('#hour-patterns','hourly_averages.png');await shot('#hour-mean-candles','mean_hour_candles.png');
    await page.locator('#hour-month').selectOption('2025-02');
    assert.equal(await page.locator('#date-hour-grid [data-hour-cell]').count(),28*24);
    await shot('#date-hour-grid','day_by_hour.png');
    await page.locator('#date-hour-grid [data-hour-cell="2025-02-01|17"]').click();
    assert.equal(await page.locator('#detail').evaluate(el=>el.open),true);
    assert.match(await page.locator('#detail-title').innerText(),/17:00–18:00/);
    const detail=await page.locator('#detail-body').innerText();assert.match(detail,/2025-02-01T17:00:00\+03:30/);assert.match(detail,/Open ساعت/);
    await page.screenshot({path:path.join(out,'hourly_ohlc_detail.png')});await page.locator('#close-detail').click();
    await shot('#hour-focus-section','five_pm_history.png');
    await download(page.locator('#export-hour-history'),'five_pm.csv');
    const csv=fs.readFileSync(path.join(out,'five_pm.csv'),'utf8');assert.equal(csv.split('\r\n').length,expected.observed_hours+1);
    assert.match(csv,/range_pct/);assert.match(csv,/17:00:00\+04:30/);assert.match(csv,/17:00:00\+03:30/);
    await page.locator('#hour-threshold').selectOption('100');
    assert.ok((await page.locator('#hour-answer').innerText()).includes(expected.sharp_days_100.toLocaleString('en-US')));
    await page.locator('#hour-profile-metric').selectOption('mean_range_pct');
    const leader=await page.evaluate(()=>candleStudyData.hourly_study.profiles.complete.reduce((a,b)=>a.mean_range_pct>=b.mean_range_pct?a:b).hour);
    assert.equal(Number(await page.locator('#hour-profile-table [data-hour-focus]').first().getAttribute('data-hour-focus')),leader);
    await page.locator('#hour-sample').selectOption('observed');await download(page.locator('#export-hour-profile'),'hour_profile_observed.csv');
    assert.equal(fs.readFileSync(path.join(out,'hour_profile_observed.csv'),'utf8').split('\r\n').length,25);
    await page.locator('#hour-month').selectOption('2018-03');
    const gap=await page.locator('#date-hour-grid [title*="2018-03-22"][title*="00:00"]').first().getAttribute('title');assert.match(gap,/وجود ندارد/);
    await page.locator('#hour-month').selectOption('2018-09');
    const fold=await page.locator('#date-hour-grid [data-hour-cell="2018-09-21|23"]');assert.match(await fold.innerText(),/×2/);
    await fold.click();assert.equal(await page.locator('#detail-body .panel').count(),2);await page.locator('#close-detail').click();
    await page.locator('#hour-focus').selectOption('17');await page.locator('#hour-threshold').selectOption('050');await page.locator('#hour-sample').selectOption('complete');
    await page.locator('#start-date').fill('2025-02-01');await page.locator('#end-date').fill('2025-02-28');await page.locator('#apply-range').click();
    await page.waitForFunction(()=>candleStudyData.selection?.end_date==='2025-02-28'&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',null,{timeout:120000});
    const selected=await page.evaluate(()=>candleStudyData.hourly_study.profiles.complete[17]);assert.equal(selected.sample_days,28);
    assert.equal(await page.locator('#date-hour-grid [data-hour-cell]').count(),28*24);
    assert.equal(await page.locator('#hour-nav').count(),1);
    await download(page.locator('#save-report'),'saved_february_hours.html');
    const second=await browser.newPage();second.on('pageerror',error=>errors.push(error.message));
    await second.goto(pathToFileURL(path.join(out,'saved_february_hours.html')).href);await second.locator('#hour-profile-table tbody tr').first().waitFor();
    assert.equal(await second.locator('#hour-focus').inputValue(),'17');assert.equal(await second.locator('#hour-profile-metric').inputValue(),'mean_range_pct');
    assert.equal(await second.locator('#hour-nav').count(),1);await second.close();
    await page.locator('#reset-range').click();assert.equal(await page.evaluate(()=>candleStudyData.hourly_study.profiles.complete[17].sample_days),expected.sample_days);
    await page.setViewportSize({width:390,height:844});await shot('#hour-patterns','mobile_hours.png');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);assert.deepEqual(errors,[]);
    console.log(JSON.stringify({status:'passed',hour17:expected,pageErrors:errors,
      checks:['Tehran clock and 17:00 default','mean and median profiles','normalized mean candles hours and days',
        'day-hour matrix','OHLC detail local offset','sharp and non-sharp day counts','history CSV DST offsets',
        'threshold switching','mean ranking','observed sample export','spring missing hour','autumn repeated hour',
        'Start/End recalculation','saved view controls and single navigation link','reset','mobile overflow']},null,2));
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
