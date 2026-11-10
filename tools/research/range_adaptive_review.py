"""Read-only financial follow-up and final audit for the adaptive study."""
import json
from pathlib import Path
import sys
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump,sha
from tools.research.range_rejection_5000 import read
from tools.research.range_adaptive_opportunity import (P,WINDOWS,YEARS,scenario,source_map,audit)

def main():
 completion=read(P/'completion_audit.json');assert completion['optimizer_evaluations']==10000
 leader=read(P/'research_leader.json');params=leader['params']
 control=read(P/'starting_params.json')
 assert params['leverage']==control['leverage']==5
 assert params['risk_per_trade']==control['risk_per_trade']==.005
 assert params['max_gross_exposure']==control['max_gross_exposure']==1
 assert params['trade_amount_percent']==control['trade_amount_percent']==.5
 names=('year_a','year_b','year_c','year_a_double_cost','year_b_double_cost','year_c_double_cost')
 ablation={}
 for label,tune in (('control',control),('leader',params),
                   ('same_parameters_adaptive_on',{**params,'use_adaptive_rejection_location':True})):
  ablation[label]={name:scenario(tune,name,P/'final/ablation'/label/(name+'.json')) for name in names}
 # Replay the original control's full history under both cost schedules.
 full={name:scenario(control,name,P/'control'/(name+'.json'))
       for name in ('full','full_double_cost')}
 native=read(P/'final/native.json')
 expected=leader['results']['year_c']
 equal={key:bool(native[key]==expected[key]) for key in
        ('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance')}
 assert all(equal.values()),equal
 files=[]
 for n in (1,2):
  out=P/f'stage_{n:02d}'/f'run_{n:02d}'
  completed=read(out/'completed.json');summary=read(out/'optimization_summary.json')
  frame=pd.read_csv(out/'optimization_results.csv')
  assert completed['tests']==summary['completed_tests']==5000 and completed['errors']==0
  assert len(frame)==5000 and frame.error.isna().all()
  assert completed['enabled_candidates']>0 and completed['disabled_candidates']>0
  files.append({'run':n,'tests':5000,'errors':completed['errors'],
    'enabled':completed['enabled_candidates'],'disabled':completed['disabled_candidates'],
    'csv_sha256':sha(out/'optimization_results.csv')})
 assert source_map()==read(P/'financial_source_frozen.json')
 core=audit();assert not core['shared_files_changed'] and core['market_data_unchanged']
 study={'optimizer_runs':files,'optimizer_tests':10000,'source_audit':core,
  'financial_source_sha256':source_map(),'native_equals_annual_evaluator':equal,
  'adaptive_feature_on_off_same_parameters':ablation,
  'full_history_control':full,'full_history_leader':{
    'normal':read(P/'final/full.json'),'double_cost':read(P/'final/full_double_cost.json')},
  'leader_parameters':params,'target_annual_percent':100,
  'target_achieved':leader['all_years_over_100_percent'],
  'financially_qualified':leader['eligible'],'promoted':False}
 dump(P/'final_review_audit.json',study)
 lines=(P/'REPORT_FA.md').read_text(encoding='utf-8').rstrip().splitlines()
 lines += ['', '## کنترل کامل و اثر ناحیهٔ تطبیقی', '',
  '| مدل | کل تاریخچه٪ | کل تاریخچه با هزینه دوبرابر٪ |', '|---|---:|---:|']
 leader_full={'full':study['full_history_leader']['normal'],
              'full_double_cost':study['full_history_leader']['double_cost']}
 for label,row in [('کنترل',full),('نامزد پژوهشی',leader_full)]:
  lines.append(f"| {label} | {row['full']['total_profit_percent']:.4f} | {row['full_double_cost']['total_profit_percent']:.4f} |")
 lines += ['', 'اثر قابلیت ناحیهٔ تطبیقی با ثابت بودن همهٔ پارامترهای نامزد پژوهشی:', '',
  '| نسخه | ۲۰۲۵–۲۶٪ | هزینه دوبرابر٪ | تعداد معاملات |', '|---|---:|---:|---:|']
 for label,title in [('leader','همان پارامترها، قابلیت خاموش'),('same_parameters_adaptive_on','همان پارامترها، قابلیت روشن')]:
  a=ablation[label]['year_c'];b=ablation[label]['year_c_double_cost']
  lines.append(f"| {title} | {a['total_profit_percent']:.4f} | {b['total_profit_percent']:.4f} | {a['closed_trades']} |")
 lines += ['', 'نامزد انتخاب‌شده از shortlist محدود بهبود بسیار کمی نسبت به کنترل دارد؛ در سال ۲۰۲۴–۲۵ با هزینهٔ دوبرابر هنوز منفی است، پس واجد پذیرش نیست. انتخاب نیز قابلیت تطبیقی را خاموش کرده است. نتایج روشن/خاموشِ بالا اثر همان قابلیت را جدا می‌کنند. هیچ مدل به تنظیم فعال یا best منتقل نشد.', '',
  '[ممیزی نهایی و آزمون روشن/خاموش](final_review_audit.json)']
 (P/'REPORT_FA.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
 completion.update({'final_review_sha256':sha(P/'REPORT_FA.md'),
  'final_audit_sha256':sha(P/'final_review_audit.json'),
  'shared_engine_files_unchanged':core['shared_files_changed']==[],
  'market_data_unchanged':True,'promoted':False})
 dump(P/'completion_audit.json',completion)
 print(json.dumps({'leader':leader['annual_returns'],'leader_stress':leader['annual_stress_returns'],
  'target':leader['all_years_over_100_percent'],'qualified':leader['eligible'],
  'full_control':{k:v['total_profit_percent'] for k,v in full.items()},
  'full_leader':{k:study['full_history_leader'][name]['total_profit_percent']
                 for k,name in (('full','normal'),('double_cost','double_cost'))},
  'adaptive_on':{k:ablation['same_parameters_adaptive_on'][k]['total_profit_percent'] for k in ('year_c','year_c_double_cost')},
  'core':core},indent=2))

if __name__=='__main__':main()
