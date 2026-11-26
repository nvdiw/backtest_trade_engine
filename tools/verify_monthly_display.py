"""Local Chrome rendering and actual DOM interactions; no optimization runs."""
from pathlib import Path
import json
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    output=ROOT/'outputs/verification/monthly_evaluation_20261118'
    reports=ROOT/'outputs/ma/monthly_display_20261118'
    page=(reports/'demo_12_months/monthly_evaluation.html').read_text(encoding='utf-8')
    # Exercise the renderer in Chromium's real DOM. Report navigation only;
    # deliberately no requests or calls to optimizer execution endpoints.
    checks="""
    <script>
    (()=>{
      const host=document.getElementById('monthly-root'), checks=[];
      const header=()=>host.querySelector('.me-selector h3').textContent;
      checks.push(['starts_at_last_month',header().includes('اکتبر')]);
      host.querySelector('[data-step="-1"]').click();
      checks.push(['previous_month_changes_window',header().includes('سپتامبر')]);
      host.querySelector('[data-month-index="0"]').click();
      checks.push(['historical_month_selectable',header().includes('نوامبر')]);
      const update=JSON.parse(JSON.stringify(host._monthlyData));
      update.updated_at='a-new-report-only-update';
      MonthlyEvaluation.mount(host,update);
      checks.push(['polling_preserves_selected_history',header().includes('نوامبر')]);
      host.querySelector('[data-follow]').click();
      checks.push(['follow_returns_to_latest',header().includes('اکتبر')]);
      const activeBar=host.querySelector('.me-bar-button.selected').getBoundingClientRect();
      const barArea=host.querySelector('.me-bars').getBoundingClientRect();
      checks.push(['latest_bar_visible',activeBar.left>=barArea.left-1 && activeBar.right<=barArea.right+1]);
      checks.push(['no_page_horizontal_overflow',document.documentElement.scrollWidth<=window.innerWidth]);
      checks.push(['twelve_bars_present',host.querySelectorAll('.me-bar-button').length===12]);
      checks.push(['demo_is_visible',host.querySelector('.me-demo').textContent.includes('ساختگی')]);
      document.body.insertAdjacentHTML('beforeend','<pre id="qa-result">'+JSON.stringify({checks,width:window.innerWidth})+'</pre>');
    })();
    </script>
    """
    fixture=output/'browser_interaction_fixture.html'
    fixture.write_text(page.replace('</html>',checks+'</html>'),encoding='utf-8')
    chrome=Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
    results=[]
    for label,width,height in [('desktop',1440,2000),('narrow',500,1800)]:
        profile=ROOT/f'outputs/_tmp/monthly_chrome_{label}'
        command=[str(chrome),'--headless=new','--no-first-run','--disable-background-networking',
                 '--disable-extensions','--user-data-dir='+str(profile),f'--window-size={width},{height}',
                 '--virtual-time-budget=1500','--dump-dom',fixture.as_uri()]
        process=subprocess.run(command,capture_output=True,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
        html=process.stdout.decode('utf-8',errors='replace')
        (output/f'chrome_{label}.log').write_bytes(process.stderr)
        matches=re.findall(r'<pre id="qa-result">(.*?)</pre>',html,re.S)
        if process.returncode or not matches:
            raise RuntimeError(f'{label}: Chrome failed or report JS did not run')
        result=json.loads(matches[-1])
        result['viewport']=label
        results.append(result)
        if any(not passed for _,passed in result['checks']):
            raise AssertionError(result)
        screenshot=[str(chrome),'--headless=new','--no-first-run','--disable-background-networking',
                    '--disable-extensions','--user-data-dir='+str(profile),f'--window-size={width},{height}',
                    '--virtual-time-budget=2000','--screenshot='+str(reports/f'{label}_verified.png'),
                    (reports/'demo_12_months/monthly_evaluation.html').as_uri()]
        rendered=subprocess.run(screenshot,capture_output=True,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
        if rendered.returncode:
            raise RuntimeError(f'{label}: screenshot failed')
    (output/'browser_verification.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(results,ensure_ascii=False))


if __name__=='__main__':
    main()
