/* Final render/provenance check for an already built screener bundle. */
const {chromium}=require('playwright');
const {pathToFileURL}=require('node:url');
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
async function main(){
  const root='outputs/market/candle_screen_20261102',out='outputs/verification/candle_screen_20261102';
  const manifest=JSON.parse(fs.readFileSync(root+'/manifest.json','utf8'));
  for(const a of manifest.artifacts){const bytes=fs.readFileSync(root+'/'+a.file);if(bytes.length!==a.bytes||crypto.createHash('sha256').update(bytes).digest('hex')!==a.sha256)throw Error('Artifact mismatch '+a.file);}
  const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1512,height:1150}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  async function ready(){await page.waitForFunction(()=>window.candleScreenResult&&document.querySelector('#time-screen').getAttribute('aria-busy')==='false',null,{timeout:120000});}
  async function shot(name){await page.locator('#time-screen').evaluate(e=>e.scrollIntoView({block:'start'}));await page.screenshot({path:out+'/'+name});}
  try{
    await page.goto(pathToFileURL(path.resolve(root+'/candle_report.html')).href);await page.locator('#screen-table tbody [data-screen-focus]').first().waitFor();await ready();await shot('screen_weekdays.png');
    await page.locator('#screen-saturdays').click();await ready();await shot('screen_saturdays.png');
    await page.locator('[data-screen-preset="month_weekday"]').click();await ready();await page.locator('.screen-cohort summary').click();
    for(let w=1;w<=6;w++)await page.locator('#screen-weekdays input[value="'+w+'"]').uncheck();
    await page.locator('#screen-apply').click();await ready();if(await page.locator('#screen-table tbody [data-screen-focus]').count()!==12)throw Error('Expected twelve Saturday/month groups');
    await page.locator('.screen-cohort summary').click();await shot('screen_saturday_months.png');
    await page.locator('#screen-unit').selectOption('native');await page.locator('#screen-reset').click();await ready();
    if(await page.evaluate(()=>candleScreenResult.query.unit)!=='native')throw Error('Reset changed observation unit');
    if(await page.evaluate(()=>candleScreenResult.n)!==306188)throw Error('Reset failed to clear cohort filters');
    await page.locator('[data-screen-preset="weekday"]').click();await ready();await page.locator('#theme').click();await shot('screen_dark_desktop.png');
    await page.setViewportSize({width:390,height:844});await shot('screen_dark.png');if(!await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))throw Error('Mobile overflow');
    if(errors.length)throw Error(errors.join(';'));
  }finally{await browser.close();}
  const files=['candle_study.py','candle_daily.py','candle_hourly.py','candle_direction.py','candle_probability.py','candle_trend.py','candle_screen.py','candle_report.py','docs/CANDLE_STUDY_FA.md','chart_ui/fonts/Vazirmatn-VF.woff2','chart_ui/fonts/OFL.txt',
    ...fs.readdirSync('candle_ui').filter(f=>fs.statSync('candle_ui/'+f).isFile()).map(f=>'candle_ui/'+f),'tests/test_candle_screen.py','tests/candle_screen.test.js','tests/test_candle_study.py','tools/verify_candle_screen.js','tools/audit_candle_screen.py','tools/verify_candle_range.js','tools/finalize_candle_screen.js'];
  fs.writeFileSync(out+'/source_hashes.json',JSON.stringify(Object.fromEntries(files.map(f=>[f,crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex')])),null,2));
  fs.writeFileSync(out+'/final_checks.json',JSON.stringify({status:'passed',artifacts:manifest.artifacts.length,saturdayMonthGroups:12,resetPreservesUnit:true,pageErrors:errors},null,2));
  console.log('Final screener loaded; twelve Saturday/month groups and reset behavior passed; 20 artifact hashes verified.');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
