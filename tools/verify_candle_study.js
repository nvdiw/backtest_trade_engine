/* Standalone candle dashboard verification; optional Playwright + Chrome. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');

async function main(){
  const file=path.resolve(process.argv[2]||'outputs/market/candle_study_20261101/candle_report.html');
  const out=path.resolve(process.argv[3]||'outputs/verification/candle_study_20261101');
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const page=await browser.newPage({viewport:{width:1512,height:1050},deviceScaleFactor:1});
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  try{
    await page.goto(pathToFileURL(file).href);
    await page.locator('#kpis .kpi').first().waitFor();
    assert.equal(await page.locator('#kpis .kpi').count(),6);
    const text=await page.locator('main').innerText();
    assert.doesNotMatch(text,/استراتژی|اندیکاتور|سود|ATR|RSI|MACD/);
    assert.equal(await page.locator('.heat-cell').count(),672);
    assert.equal(await page.locator('#weekday-table tbody tr').count(),7);
    assert.equal(await page.locator('#hour-table tbody tr').count(),24);
    assert.equal(await page.locator('#slot-table tbody tr').count(),96);
    await page.screenshot({path:path.join(out,'overview.png')});
    await page.locator('#rule').selectOption('body_030');
    const expectedBody=await page.evaluate(()=>globalThis.candleStudyData.overall.events_body_030.toLocaleString('en-US'));
    assert.equal(await page.locator('#kpis .kpi').nth(1).locator('strong').innerText(),expectedBody);
    await page.locator('#rule').selectOption('range_050');
    await page.locator('#month-year').selectOption('2025');
    assert.equal(await page.locator('#month-table tbody tr').count(),12);
    await page.locator('#month-year').selectOption('all');
    await page.locator('#months').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'month_halves.png')});
    await page.locator('#hour-mode').selectOption('full');
    assert.match(await page.locator('#hour-note').innerText(),/۴ کندل/);
    const hourCount=await page.evaluate(()=>globalThis.candleStudyData.hourly_candles.rows[0].candles.toLocaleString('en-US'));
    assert.equal(await page.locator('#hour-table tbody tr').first().locator('td').nth(1).innerText(),hourCount);
    await page.locator('#hour-table [data-group]').first().click();
    assert.match(await page.locator('#detail-body').innerText(),/یک‌ساعته/);
    assert.doesNotMatch(await page.locator('#detail-body').innerText(),/۱۵ دقیقه‌ای/);
    await page.locator('#close-detail').click();
    await page.locator('#hour-mode').selectOption('quarter');
    await page.locator('#weekdays').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'weekdays.png')});
    await page.locator('#dimension').selectOption('slot');
    await page.locator('#search').fill('12:00–12:15');
    assert.equal(await page.locator('#explorer-table tbody tr').count(),1);
    await page.locator('#explorer-table [data-group]').first().click();
    assert.equal(await page.locator('#detail').evaluate(el=>el.open),true);
    assert.match(await page.locator('#detail-title').innerText(),/12:00/);
    await page.locator('#close-detail').click();
    assert.equal(await page.locator('#history-group').inputValue(),'720');
    await page.locator('#history').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'quarter_history.png')});
    await page.locator('.heat-cell[data-cell="0|720"]').click();
    assert.equal(await page.locator('#history-dimension').inputValue(),'weekday_slot');
    assert.equal(await page.locator('#history-group').inputValue(),'0|720');
    const months=await page.evaluate(()=>globalThis.candleStudyData.monthly_history.dimensions.weekday_slot['0|720'].length);
    assert.equal(await page.locator('#history-table tbody tr').count(),months);
    await page.locator('#search').fill('');
    await page.locator('#sort').selectOption('calendar');
    for(const ascending of [false,true]){
      await page.locator('#explorer-table [data-sort="rate"]').click();
      const expected=await page.evaluate(ascending=>[...globalThis.candleStudyData.dimensions.slot.rows].sort((a,b)=>{
        const delta=a.events_range_050/a.candles-b.events_range_050/b.candles;return ascending?delta:-delta;
      })[0].label,ascending);
      assert.equal(await page.locator('#explorer-table [data-group]').first().innerText(),expected);
    }
    const downloadPromise=page.waitForEvent('download');await page.locator('#export-table').click();
    const download=await downloadPromise;await download.saveAs(path.join(out,'export.csv'));
    const csv=fs.readFileSync(path.join(out,'export.csv'),'utf8');
    assert.equal(csv.split('\r\n').length,97);assert.doesNotMatch(csv,/profit|trade|atr/i);
    await page.locator('#theme').click();
    assert.equal(await page.locator('html').getAttribute('data-theme'),'dark');
    await page.locator('#slots').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(out,'heatmap_dark.png')});
    await page.setViewportSize({width:390,height:844});await page.locator('#theme').click();
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.screenshot({path:path.join(out,'mobile.png')});
    const overflow=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,
      elements:[...document.querySelectorAll('body *')].filter(el=>{
        const r=el.getBoundingClientRect();return r.width>0&&(r.left<0||r.right>innerWidth);
      }).slice(0,15).map(el=>({tag:el.tagName,id:el.id,class:el.className,
        width:el.getBoundingClientRect().width,left:el.getBoundingClientRect().left}))}));
    assert.ok(overflow.scroll<=overflow.width,JSON.stringify(overflow));
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({status:'passed',pageErrors:errors,heatmapCells:672,
      checks:['candle-only visible content','rule switching','monthly year filter','complete-hour aggregation',
        'quarter lookup','detail dialog','monthly history','heatmap group selection','sorting both directions',
        'complete CSV export','dark theme','mobile overflow']},null,2));
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
