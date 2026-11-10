/* Daily OHLC, day-of-month patterns, filtered reports and saved view state. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
async function main(){
  const root=path.resolve(process.argv[2]||'outputs/market/candle_daily_20261101'),out=path.resolve(process.argv[3]||'outputs/verification/candle_daily_20261101');
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const page=await browser.newPage({viewport:{width:1512,height:1100}}),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  async function download(button,file){const pending=page.waitForEvent('download');await button.click();const item=await pending;await item.saveAs(path.join(out,file));return item;}
  try{
    await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);
    await page.locator('#day-profile-table tbody tr').first().waitFor();
    assert.equal(await page.locator('#day-metric').inputValue(),'median_day_range_pct');
    assert.equal(await page.locator('#day-sample').inputValue(),'complete');
    assert.equal(await page.locator('#day-profile-table tbody tr').count(),31);
    const baseline=await page.evaluate(()=>({daily:candleStudyData.daily.length,
      best:candleStudyData.daily_study.profiles.complete.reduce((a,b)=>a.median_day_range_pct>=b.median_day_range_pct?a:b).day}));
    assert.equal(Number(await page.locator('#day-profile-table [data-day]').first().getAttribute('data-day')),baseline.best);
    assert.equal(await page.locator('#monthday-grid button').count(),baseline.daily);
    assert.match(await page.locator('#day-data-review').innerText(),/2018-07-07/);
    await page.locator('#monthdays').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'day_rankings.png')});
    await page.locator('#day-profile-table [data-day="3"]').click();
    assert.equal(await page.locator('#day-history-select').inputValue(),'3');
    const thirds=await page.evaluate(()=>candleStudyData.daily.filter(row=>row.values.day===3).length);
    assert.equal(await page.locator('#day-history-table tbody tr').count(),thirds);
    await page.locator('#day-occurrences').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'third_day_history.png')});
    await page.locator('#day-heat-metric').selectOption('day_body_pct');
    await page.locator('#monthday-grid').evaluate(el=>el.closest('.panel').scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'months_by_day.png')});
    await page.locator('#monthday-grid [data-daily="2025-03-03"]').click();
    assert.equal(await page.locator('#detail').evaluate(el=>el.open),true);
    assert.equal(await page.locator('#detail-title').innerText(),'2025-03-03');
    const detail=await page.locator('#detail-body').innerText();
    assert.match(detail,/Open روز/);assert.match(detail,/High روز/);assert.match(detail,/زمان شروع کندل سقف/);
    const prices=await page.evaluate(()=>{const day=candleStudyData.daily.find(row=>row.key==='2025-03-03');return [day.daily_open,day.daily_high,day.daily_low,day.daily_close].map(n=>n.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}));});
    for(const price of prices)assert.ok(detail.includes(price));
    await page.screenshot({path:path.join(out,'daily_detail.png')});await page.locator('#close-detail').click();
    await page.locator('#daily-month').selectOption('2025-02');
    assert.equal(await page.locator('#daily-ohlc-table tbody tr').count(),28);
    await download(page.locator('#export-daily'),'february_2025.csv');
    const csv=fs.readFileSync(path.join(out,'february_2025.csv'),'utf8');
    assert.equal(csv.split('\r\n').length,29);assert.match(csv,/daily_open/);assert.doesNotMatch(csv,/2025-02-29/);
    await page.locator('#daily-month').selectOption('2024-02');assert.equal(await page.locator('#daily-ohlc-table tbody tr').count(),29);
    await page.locator('#daily-ohlc').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'daily_ohlc.png')});
    await page.locator('#day-metric').selectOption('daily_rate');await page.locator('#day-threshold').selectOption('5');
    const bestSharp=await page.evaluate(()=>candleStudyData.daily_study.profiles.complete.reduce((a,b)=>a.daily_events_5/a.sample_days>=b.daily_events_5/b.sample_days?a:b).day);
    assert.equal(Number(await page.locator('#day-profile-table [data-day]').first().getAttribute('data-day')),bestSharp);
    await page.locator('#day-sample').selectOption('observed');
    await download(page.locator('#export-dayprofile'),'day_profile_observed.csv');
    const profile=fs.readFileSync(path.join(out,'day_profile_observed.csv'),'utf8');
    assert.equal(profile.split('\r\n').length,32);assert.match(profile,/observed/);assert.match(profile,/daily_sharp_rate_pct/);
    await page.locator('#start-date').fill('2025-01-15');await page.locator('#end-date').fill('2025-02-05');await page.locator('#apply-range').click();
    await page.waitForFunction(()=>candleStudyData.selection?.end_date==='2025-02-05'&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false');
    assert.equal(await page.evaluate(()=>candleStudyData.daily.length),22);
    assert.equal(await page.evaluate(()=>candleStudyData.daily_study.complete_reference_months),0);
    assert.ok(await page.evaluate(()=>candleStudyData.daily.every(row=>row.month_day_rank===null)));
    assert.equal(await page.locator('#day-data-review').innerText(),'');
    assert.equal(await page.locator('#monthday-grid button').count(),22);
    await page.locator('#day-history-select').selectOption('3');
    assert.equal(await page.locator('#day-history-table tbody tr').count(),1);
    await page.locator('#day-threshold').selectOption('p90');
    await page.screenshot({path:path.join(out,'selected_interval.png')});
    await download(page.locator('#save-report'),'saved_daily_view.html');
    const second=await browser.newPage();second.on('pageerror',error=>errors.push(error.message));
    await second.goto(pathToFileURL(path.join(out,'saved_daily_view.html')).href);await second.locator('#day-profile-table tbody tr').first().waitFor();
    assert.equal(await second.locator('#day-history-select').inputValue(),'3');
    assert.equal(await second.locator('#day-sample').inputValue(),'observed');
    assert.equal(await second.locator('#day-metric').inputValue(),'daily_rate');
    assert.equal(await second.locator('#day-threshold').inputValue(),'p90');await second.close();
    await page.locator('#reset-range').click();
    assert.equal(await page.evaluate(()=>candleStudyData.daily.length),baseline.daily);
    await page.setViewportSize({width:390,height:844});await page.locator('#monthdays').evaluate(el=>el.scrollIntoView({block:'start'}));
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.screenshot({path:path.join(out,'mobile_daily.png')});assert.deepEqual(errors,[]);
    console.log(JSON.stringify({status:'passed',dailyObservations:baseline.daily,historyDay3:thirds,defaultMedianLeader:baseline.best,
      checks:['daily OHLC dialog matches payload','31 recurring day profiles','all month-day cells','separate day sharp threshold',
        'observed and complete samples','per-number monthly history','February leap/non-leap','filtered daily CSV',
        'profile CSV','date interval recalculates daily profiles','complete-month reference exclusion',
        'source outlier visible and preserved','saved daily view state','reset','mobile overflow'],pageErrors:errors},null,2));
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
