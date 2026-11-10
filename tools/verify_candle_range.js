/* End-to-end offline date selection, compared with a direct Python CSV run. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');

function compare(actual,expected,key='root'){
  if(typeof expected==='number')assert.ok(Math.abs(actual-expected)<=1e-9*Math.max(1,Math.abs(expected)),`${key}: ${actual} != ${expected}`);
  else if(Array.isArray(expected)){assert.equal(actual.length,expected.length,key);expected.forEach((value,i)=>compare(actual[i],value,key+'['+i+']'));}
  else if(expected&&typeof expected==='object'){for(const [field,value] of Object.entries(expected))compare(actual[field],value,key+'.'+field);}
  else assert.equal(actual,expected,key);
}
async function main(){
  const root=path.resolve(process.argv[2]||'outputs/market/candle_range_20261101');
  const out=path.resolve(process.argv[3]||'outputs/verification/candle_range_20261101');fs.mkdirSync(out,{recursive:true});
  const expected=JSON.parse(fs.readFileSync(path.join(root,'year_2025/candle_analysis.json'),'utf8'));
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const page=await browser.newPage({viewport:{width:1512,height:1150},deviceScaleFactor:1});
  const errors=[],network=[],timings={};
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{if(/^https?:/.test(request.url()))network.push(request.url());});
  async function apply(start,end){
    await page.locator('#start-date').fill(start);await page.locator('#end-date').fill(end);
    const at=Date.now();await page.locator('#apply-range').click();
    await page.waitForFunction(({start,end})=>globalThis.candleStudyData.selection?.start_date===start&&
      globalThis.candleStudyData.selection?.end_date===end&&document.querySelector('.range-panel').getAttribute('aria-busy')==='false',
      {start,end},{timeout:120000});
    return (Date.now()-at)/1000;
  }
  try{
    await page.goto(pathToFileURL(path.join(root,'candle_report.html')).href);
    await page.locator('#kpis .kpi').first().waitFor({state:'attached'});
    if(await page.locator('#study-tab-research').count())await page.locator('#study-tab-research').click();
    const original=await page.evaluate(()=>({candles:candleStudyData.overall.candles,
      start:candleStudyData.raw_candles.rows[0][0].slice(0,10),end:candleStudyData.raw_candles.rows.at(-1)[0].slice(0,10),
      firstDay:candleStudyData.raw_candles.rows.filter(row=>row[0].slice(0,10)===candleStudyData.raw_candles.rows[0][0].slice(0,10)).length}));
    assert.equal(await page.locator('#start-date').inputValue(),original.start);
    assert.equal(await page.locator('#end-date').inputValue(),original.end);
    await page.screenshot({path:path.join(out,'range_controls.png')});
    timings.year2025=await apply('2025-01-01','2025-12-31');
    const selected=await page.evaluate(()=>candleStudyData);
    for(const key of ['overall','rules','dimensions','daily','daily_study','hourly_study','direction_study','probability_study','trend_study','screen_study','path_study','seasonality_study','priorities_study','hourly_candles','monthly_history',
      'paired_halves','extremes','distribution','period_summary','raw_candles'])compare(selected[key],expected[key],key);
    assert.equal(await page.locator('#month-table tbody tr').count(),12);
    assert.equal(selected.source.candles,expected.source.candles);
    assert.ok(selected.extremes.every(row=>row.time.startsWith('2025')));
    if(await page.locator('#study-data-context').count())await page.locator('#study-data-context').evaluate(e=>e.open=true);
    assert.match(await page.locator('#period-summary').innerText(),/قیمت از/);
    await page.screenshot({path:path.join(out,'year_2025.png')});
    await page.locator('#rule').selectOption('body_030');
    const jsonPromise=page.waitForEvent('download');await page.locator('#download-json').click();
    const jsonDownload=await jsonPromise;await jsonDownload.saveAs(path.join(out,'selected.json'));
    const downloaded=JSON.parse(fs.readFileSync(path.join(out,'selected.json'),'utf8'));
    assert.equal(downloaded.overall.candles,expected.overall.candles);
    assert.equal(downloaded.config.primary_rule,'body_030');
    assert.equal(downloaded.raw_candles.rows.at(-1)[0].slice(0,10),'2025-12-31');
    const csvPromise=page.waitForEvent('download');await page.locator('.downloads a[href="candle_month_halves.csv"]').click();
    const csvDownload=await csvPromise;await csvDownload.saveAs(path.join(out,'selected_halves.csv'));
    const csv=fs.readFileSync(path.join(out,'selected_halves.csv'),'utf8');
    assert.equal(csv.split('\r\n').length,25);assert.doesNotMatch(csv,/2018-/);
    const htmlPromise=page.waitForEvent('download');await page.locator('#save-report').click();
    const htmlDownload=await htmlPromise;
    assert.equal(htmlDownload.suggestedFilename(),'candle_report_2025-01-01_2025-12-31.html');
    const saved=path.join(out,'saved_2025.html');await htmlDownload.saveAs(saved);
    const second=await browser.newPage();second.on('pageerror',error=>errors.push(error.message));
    await second.goto(pathToFileURL(saved).href);await second.locator('#kpis .kpi').first().waitFor({state:'attached'});
    assert.equal(await second.locator('#start-date').getAttribute('min'),'2025-01-01');
    assert.equal(await second.locator('#end-date').getAttribute('max'),'2025-12-31');
    assert.equal(await second.locator('#rule').inputValue(),'body_030');
    assert.equal(await second.evaluate(()=>candleStudyData.overall.candles),expected.overall.candles);
    await second.locator('#start-date').fill('2025-01-01');await second.locator('#end-date').fill('2025-01-01');
    await second.locator('#apply-range').click();
    await second.waitForFunction(()=>candleStudyData.selection?.end_date==='2025-01-01'&&candleStudyData.overall.days===1);
    assert.equal(await second.evaluate(()=>candleStudyData.overall.candles),96);
    await second.close();
    timings.singleDay=await apply('2025-01-01','2025-01-01');
    assert.equal(await page.evaluate(()=>candleStudyData.overall.candles),96);
    assert.equal(await page.evaluate(()=>candleStudyData.hourly_candles.candles),24);
    await page.locator('#start-date').fill('2025-01-02');await page.locator('#apply-range').click();
    await page.locator('#range-error').waitFor({state:'visible'});
    assert.match(await page.locator('#range-error').innerText(),/شروع/);
    assert.equal(await page.evaluate(()=>candleStudyData.overall.candles),96);
    assert.equal(await page.evaluate(()=>candleStudyData.selection.start_date),'2025-01-01');
    await page.screenshot({path:path.join(out,'invalid_range.png')});
    await page.locator('#start-date').fill('2017-01-01');
    assert.equal(await page.locator('#start-date').evaluate(el=>el.checkValidity()),false);
    await page.locator('#reset-range').click();
    assert.equal(await page.evaluate(()=>candleStudyData.overall.candles),original.candles);
    assert.equal(await page.locator('#range-error').isHidden(),true);
    const nextDay=new Date(Date.parse(original.start+'T00:00:00Z')+86400000).toISOString().slice(0,10);
    timings.nearlyAll=await apply(nextDay,original.end);
    assert.equal(await page.evaluate(()=>candleStudyData.overall.candles),original.candles-original.firstDay);
    await page.locator('#reset-range').click();
    await page.setViewportSize({width:390,height:844});await page.evaluate(()=>scrollTo(0,0));
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    await page.screenshot({path:path.join(out,'mobile.png')});
    assert.deepEqual(errors,[]);assert.deepEqual(network,[]);
    console.log(JSON.stringify({status:'passed',timings_seconds:timings,python_parity_candles:expected.overall.candles,
      checks:['all sections match direct Python study','inclusive last day','single day','p90 recalculation',
        'filtered JSON','filtered CSV','saved HTML reopens and filters offline','saved sharp rule',
        'reversed range retains last successful data','outside range validation','reset','large range','mobile overflow','no network requests'],pageErrors:errors},null,2));
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
