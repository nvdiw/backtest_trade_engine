/* Optional browser verification: requires Playwright and installed Chrome. */
const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');

async function main(){
  const file=path.resolve(process.argv[2]||'outputs/ma/temporal_atlas_v2_20261101/temporal_report.html');
  const output=path.resolve(process.argv[3]||'outputs/verification/temporal_atlas_v2_20261101');
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const page=await browser.newPage({viewport:{width:1512,height:1050},deviceScaleFactor:1});
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  try{
    await page.goto(pathToFileURL(file).href);
    await page.locator('#kpis .kpi').first().waitFor();
    await page.addStyleTag({content:'html{scroll-behavior:auto!important}'});
    assert.equal(await page.locator('#kpis .kpi').count(),8);
    assert.equal(await page.locator('.heat-cell').count(),672);
    assert.equal(await page.locator('#half-cards article').count(),2);
    assert.equal(await page.locator('#threshold-table tbody tr').count(),13);
    assert.equal(await page.locator('#follow-table tbody tr').count(),4);
    assert.equal(await page.locator('#weekly-calendar tbody tr').count(),13);
    assert.ok(await page.locator('#half-matrix tbody tr').count()>20);
    await page.screenshot({path:path.join(output,'desktop.png')});
    await page.locator('#movement').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(output,'movement.png')});
    await page.locator('#calendar').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(output,'weekly_calendar.png')});
    await page.locator('#dimension').selectOption('slot');
    await page.locator('#search').fill('12:00–12:15');
    assert.equal(await page.locator('#explorer-table tbody tr').count(),1);
    assert.match(await page.locator('#explorer-table tbody').innerText(),/12:00/);
    await page.locator('#explorer-table [data-detail]').first().click();
    assert.equal(await page.locator('#detail').evaluate(el=>el.open),true);
    assert.match(await page.locator('#detail-title').innerText(),/12:00/);
    await page.screenshot({path:path.join(output,'slot_detail.png')});
    await page.locator('#close-detail').click();
    const expectedMonths=await page.evaluate(()=>globalThis.temporalAtlasData.research.period_profiles.dimensions.slot['720'].length);
    assert.equal(await page.locator('#history-table tbody tr').count(),expectedMonths);
    await page.locator('#selected-group').evaluate(el=>el.scrollIntoView({block:'start'}));
    await page.screenshot({path:path.join(output,'monthly_history.png')});
    await page.locator('#column-profile').selectOption('strategy');
    assert.match(await page.locator('#explorer-table thead').innerText(),/سود پیش از هزینه/);
    await page.locator('#column-profile').selectOption('direction');
    assert.match(await page.locator('#explorer-table thead').innerText(),/سایهٔ بالا/);
    await page.locator('#column-profile').selectOption('market');
    await page.locator('#search').fill('');
    for(const ascending of [false,true]){
      await page.locator('#explorer-table [data-sort="mean_range_pct"]').click();
      const expected=await page.evaluate(ascending=>[...globalThis.temporalAtlasData.dimensions.slot.rows]
        .sort((a,b)=>ascending?a.market.mean_range_pct-b.market.mean_range_pct:b.market.mean_range_pct-a.market.mean_range_pct)[0].label,ascending);
      assert.equal(await page.locator('#explorer-table [data-detail]').first().innerText(),expected);
    }
    const hasJournal=await page.evaluate(()=>globalThis.temporalAtlasData.journal.status!=='unavailable');
    if(hasJournal){
      await page.locator('#journal-scope').selectOption('selected');
      const count=await page.evaluate(()=>globalThis.temporalAtlasData.research.trade_events.filter(r=>r.entry_calendar.slot===720).length);
      assert.equal(await page.locator('#journal-table tbody tr').count(),Math.min(count,40));
      await page.locator('#journal-scope').selectOption('all');
    }
    const firstId=await page.evaluate(()=>globalThis.temporalAtlasData.research.trade_events[0]?.trade_id);
    if(firstId){await page.locator('#journal-search').fill(firstId);assert.equal(await page.locator('#journal-table tbody tr').count(),1);await page.locator('#journal-search').fill('');}
    await page.locator('#basis').selectOption('exit');
    await page.locator('#side').selectOption('short');
    await page.locator('#heat-metric').selectOption('profit');
    await page.locator('#search').fill('');
    await page.locator('#dimension').selectOption('weekday_slot');
    await page.locator('#sample').selectOption('trades');
    const eligible=await page.evaluate(()=>{
      const data=globalThis.temporalAtlasData;
      return data.journal.status==='unavailable'?0:data.dimensions.weekday_slot.rows.filter(
        row=>row.trades.exit.short.trades>=data.config.minimum_trades).length;
    });
    assert.match(await page.locator('#row-count').innerText(),new RegExp('^'+eligible+' '));
    await page.locator('#sample').selectOption('all');
    await page.locator('#next').click();
    assert.match(await page.locator('#page-label').innerText(),/2 \/ /);
    const downloadPromise=page.waitForEvent('download');
    await page.locator('#export-csv').click();
    const download=await downloadPromise;
    await download.saveAs(path.join(output,'ui_export.csv'));
    assert.match(fs.readFileSync(path.join(output,'ui_export.csv'),'utf8'),/label,candles/);
    assert.equal(fs.readFileSync(path.join(output,'ui_export.csv'),'utf8').split('\r\n').length,673);
    await page.locator('#theme').click();
    assert.equal(await page.locator('html').getAttribute('data-theme'),'dark');
    await page.locator('#heatmap').scrollIntoViewIfNeeded();
    await page.screenshot({path:path.join(output,'heatmap_dark.png')});
    await page.locator('.heat-cell[data-cell="0|720"]').click();
    assert.equal(await page.locator('#detail').evaluate(el=>el.open),true);
    await page.keyboard.press('Escape');
    await page.setViewportSize({width:390,height:844});
    await page.locator('#theme').click();
    await page.evaluate(()=>window.scrollTo(0,0));
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true);
    await page.screenshot({path:path.join(output,'mobile.png')});
    await page.locator('#search').fill('unmatched-query');
    assert.match(await page.locator('#explorer-table').innerText(),/هیچ گروهی/);
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({status:'passed',pageErrors:errors,heatmapCells:672,
      checks:['desktop','mobile','no horizontal body overflow','slot search','detail dialog',
        'entry/exit and direction controls','heatmap profit','pagination','CSV download','dark theme','empty filter',
        '13 sharp criteria','4 forward horizons','weekly calendar','half comparison matrix','monthly group history',
        'visible strategy/direction metric families','actual journal search','header sort in both directions',
        'selected group journal scope']},null,2));
  }finally{await browser.close();}
}
main().catch(error=>{console.error(error);process.exitCode=1;});
