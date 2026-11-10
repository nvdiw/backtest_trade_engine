const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
async function main(){
  const root='outputs/market/candle_path_20261102',out='outputs/verification/candle_path_20261102';const manifest=JSON.parse(fs.readFileSync(root+'/manifest.json','utf8'));
  for(const a of manifest.artifacts){const bytes=fs.readFileSync(root+'/'+a.file);assert.equal(bytes.length,a.bytes);assert.equal(crypto.createHash('sha256').update(bytes).digest('hex'),a.sha256);}
  assert.equal(manifest.artifacts.length,25);
  const browser=await chromium.launch({channel:'chrome',headless:true}),page=await browser.newPage({viewport:{width:1512,height:1150}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
  async function ready(){await page.waitForFunction(()=>window.candlePathResult&&document.querySelector('#path-research').getAttribute('aria-busy')==='false',null,{timeout:180000});}
  async function shot(id,name){await page.locator(id).evaluate(e=>e.scrollIntoView({block:'start'}));await page.screenshot({path:out+'/'+name});}
  let curveCheck;
  try{
    await page.goto(pathToFileURL(path.resolve(root+'/candle_report.html')).href);await ready();await shot('#path-research','path_magnitudes.png');await shot('#path-day-answer','path_daily_profile.png');
    curveCheck=await page.locator('#path-day-chart').evaluate(el=>{const lines=[...el.querySelectorAll('polyline')],ys=lines.flatMap(line=>line.getAttribute('points').trim().split(/\s+/).map(p=>Number(p.split(',')[1])));return {lines:lines.length,minY:Math.min(...ys),maxY:Math.max(...ys),markers:el.querySelectorAll('circle').length};});
    assert.ok(curveCheck.minY>=29.999&&curveCheck.maxY<=255.001,JSON.stringify(curveCheck));assert.ok(curveCheck.lines>=4);assert.equal(curveCheck.markers,await page.evaluate(()=>candlePathResult.daily.points.length));assert.match(await page.locator('#path-day-answer').innerText(),/حرکت بسیار بزرگ/);
    await page.locator('#path-anchor').selectOption('clock');await page.locator('#path-hour').fill('17');await page.locator('#path-apply').click();await ready();await shot('#path-form','path_forward_17.png');
    await page.setViewportSize({width:390,height:844});await shot('#path-form','path_mobile.png');assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.locator('#theme').click();await shot('#path-form','path_dark.png');assert.deepEqual(errors,[]);
  }finally{await browser.close();}
  const files=['candle_study.py','candle_daily.py','candle_hourly.py','candle_direction.py','candle_probability.py','candle_trend.py','candle_screen.py','candle_path.py','candle_report.py','docs/CANDLE_STUDY_FA.md','chart_ui/fonts/Vazirmatn-VF.woff2','chart_ui/fonts/OFL.txt',...fs.readdirSync('candle_ui').filter(f=>fs.statSync('candle_ui/'+f).isFile()).map(f=>'candle_ui/'+f),'tests/test_candle_path.py','tests/candle_path.test.js','tests/test_candle_study.py','tools/verify_candle_path.js','tools/audit_candle_path.py','tools/verify_candle_range.js','tools/finalize_candle_path.js'];
  fs.writeFileSync(out+'/source_hashes.json',JSON.stringify(Object.fromEntries(files.map(f=>[f,crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex')])),null,2));
  fs.writeFileSync(out+'/final_checks.json',JSON.stringify({status:'passed',artifacts:25,curveCheck,pageErrors:errors},null,2));console.log('Final charts and mobile width passed; 25 artifact hashes verified; displayed means stay inside plot bounds.');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
