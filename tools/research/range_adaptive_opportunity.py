"""Two finite SMART/FOCUSED searches for confidence-adaptive range entries."""
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump,sha
from tools.research.range_rejection_5000 import identity,read
from tools.research.range_evaluate import evaluate
from strategies.range_reversion import strategy as plugin
from strategy_adapter import resolve_strategy

P=ROOT/'outputs/range_reversion/adaptive_opportunity_20261027'
V=ROOT/'outputs/verification/range_adaptive_20261027'
DATA=plugin.DATA_FILE
WINDOWS={'train':('2022-01-01','2024-10-01'),
 'year_a':('2023-10-01','2024-10-01'),'year_b':('2024-10-01','2025-10-01'),
 'year_c':('2025-10-01','2026-10-01'),'full':('2018-01-01','2026-10-01')}
YEARS=('year_a','year_b','year_c')
MONEY=('balance','risk_per_trade','max_gross_exposure','leverage','trade_amount_percent',
 'fee_rate','slippage_rate','funding_rate_per_8h')
FLAGS=('use_adaptive_rejection_location',)
KEYS=('total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance')

def now():return datetime.now(timezone.utc).isoformat()

def source_map():
 return {str(f.relative_to(ROOT)):sha(f) for f in (ROOT/'strategies/range_reversion').rglob('*')
  if f.is_file() and f.suffix in ('.py','.json','.md') and '__pycache__' not in str(f)}

def audit():
 core=read(P/'architecture_before.json')
 changed=[name for name,digest in core.items() if sha(ROOT/name)!=digest]
 assert not changed,changed
 assert sha(DATA)==read(P/'protocol.json')['data_sha256']
 return {'shared_engine_files':len(core),'shared_files_changed':changed,'market_data_unchanged':True}

def labels():
 import pandas as pd
 return pd.read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()

def scenario(params,name,target):
 if target.exists():return read(target)
 tune=dict(params)
 if name.endswith('_double_cost'):
  for key in ('fee_rate','slippage_rate','funding_rate_per_8h'):tune[key]*=2
 return evaluate(tune,*WINDOWS[name.removesuffix('_double_cost')],labels(),target)

def assess(results):
 checks={'train_positive':results['train']['total_profit_percent']>0,
         'train_drawdown':results['train']['maximum_drawdown']>=-20,
         'train_no_liquidation':not results['train'].get('liquidations',0)}
 normal=[];stress=[];drawdowns=[];activity=[]
 for year in YEARS:
  a,b=results[year],results[year+'_double_cost'];group=a['regime_groups'].get('range',{})
  stressed_group=b['regime_groups'].get('range',{})
  checks[year+'_normal']=bool(a['total_profit_percent']>0 and a['maximum_drawdown']>=-15
   and a['closed_trades']>=20 and group.get('trades',0)>=3 and group.get('net_pnl',0)>0
   and not a.get('liquidations',0))
  checks[year+'_stress']=bool(b['total_profit_percent']>0 and b['maximum_drawdown']>=-18
   and stressed_group.get('trades',0)>=3 and stressed_group.get('net_pnl',0)>0
   and not b.get('liquidations',0))
  normal.append(a['total_profit_percent']);stress.append(b['total_profit_percent'])
  drawdowns.extend((abs(a['maximum_drawdown']),abs(b['maximum_drawdown'])))
  activity.append(a['closed_trades'])
 score=min(stress)/max(5.,*drawdowns)*math.sqrt(min(1.,min(activity)/60))
 return {'eligible':all(checks.values()),'checks':checks,
  'all_years_over_100_percent':all(r>=100 for r in normal),
  'all_stressed_years_over_100_percent':all(r>=100 for r in stress),
  'worst_stressed_year_return':min(stress),'median_year_return':sorted(normal)[1],
  'score':score,'annual_returns':dict(zip(YEARS,normal)),
  'annual_stress_returns':dict(zip(YEARS,stress))}

def evaluated_candidate(params):
 key,params=identity(params);out=P/'annual_candidates'/key
 if (out/'selection.json').exists():return read(out/'selection.json')
 dump(out/'params.json',params)
 names=('train',*[v for y in YEARS for v in (y,y+'_double_cost')])
 results={name:scenario(params,name,out/(name+'.json')) for name in names}
 row={'key':key,'params':params,'results':results,**assess(results)}
 dump(out/'selection.json',row);return row

def proposal_grid(params,run_number,stage):
 fields={
  'bb_period':[100,120,160,180,200,240,280,320], 'bb_std_mult':[1.5,1.75,2.,2.25,2.5],
  'stop_atr_mult':[2.,2.5,3.,4.,5.], 'max_hold_bars':[64,96,144],
  'cooldown_bars':[0,2,4,8,12,24], 'max_adx':[20.,25.,30.,35.,40.],
  'max_mean_drift_atr':[.25,.5,1.,2.], 'min_reward_r':[.5,.75,1.,1.25,1.5,2.],
  'min_target_percent':[.15,.25,.5,.75,1.],
  'rejection_efficiency_period':[24,48,96,192], 'rejection_max_efficiency':[.2,.35,.5,.65],
  'rejection_rsi_period':[2,3,5,7,14], 'rejection_rsi_limit':[20.,30.,35.,40.,45.,49.],
  'rejection_close_fraction':[.5,.6,.75], 'rejection_cost_multiple':[2.,3.,4.],
  'rejection_escape_efficiency':[.7,.85,1.], 'rejection_stall_bars':[4,8,12,24,48],
  'rejection_structure_lookback':[1,2,3,5], 'rejection_stop_buffer_atr':[.1,.25,.5,.75],
  'rejection_width_growth_limit':[1.,1.25,1.5,2.,4.,99.],
  'rejection_reward_floor_atr':[0.,1.,1.5,2.,3.],
  'rejection_followthrough_fraction':[.25,.5,.75,1.], 'rejection_followthrough_atr':[0.,.05,.1,.2],
  'rejection_profit_activation':[.5,.75,1.], 'rejection_profit_giveback':[.25,.5,.75],
  'rejection_exit_extension':[1.,1.25,1.5,2.],
  'entry_score_threshold':[50.,62.5,75.,87.5],
  'entry_rsi_weight':[.5,1.,2.,3.], 'entry_close_weight':[.5,1.,2.,3.],
  'entry_confirmation_weight':[.5,1.,2.,3.], 'entry_reward_weight':[.5,1.,2.,3.],
  'entry_calm_weight':[.5,1.,2.,3.],
  'use_adaptive_rejection_location':[False,True],
  'adaptive_location_min_band_fraction':[.25,.5,.75],
  'adaptive_location_max_band_fraction':[.75,1.,1.25],
  'adaptive_location_confidence':[60.,70.,80.,90.],
  'use_entry_guard':[False,True], 'entry_guard_max_confirmation_atr':[.5,1.,1.5,2.,3.,4.],
  'entry_guard_max_adverse_drift_atr':[0.,.25,.5,1.,2.], 'entry_guard_min_confidence':[0.,50.,65.,75.,85.,90.],
  'use_exit_guard':[False,True], 'exit_guard_activation':[.25,.5,.75,1.],
  'exit_guard_giveback':[.25,.5,.75], 'exit_guard_stall_bars':[4,8,12,24,48],
  'exit_guard_min_progress':[.1,.25,.5], 'exit_guard_adverse_drift_atr':[0.,.25,.5,1.],
  'exit_score_threshold':[40.,50.,60.,70.,80.],
  'regime_enter_threshold':[45.,60.,75.], 'regime_exit_threshold':[25.,35.,40.],
  'regime_confirm_bars':[2,4,8], 'regime_quarantine_bars':[4,8,16,32],
  'regime_width_break':[1.25,1.5,2.]}
 if run_number:
  import pandas as pd
  training_source=(stage/'run_01/optimization_results.csv' if run_number==0 else
                   P/'stage_01/run_01/optimization_results.csv')
  frame=pd.read_csv(training_source)
  valid=frame[frame.error.isna() & (frame.maximum_drawdown>=-20)]
  normalized=pd.json_normalize(valid.parameters_json.map(json.loads));normalized['_return']=valid.total_profit_percent.to_numpy()
  effects=[]
  for name in fields:
   if name not in normalized:continue
   grouped=normalized.groupby(name)['_return'].agg(['median','count']);grouped=grouped[grouped['count']>=10]
   if len(grouped)>1:effects.append({'parameter':name,'median_return_span':float(grouped['median'].max()-grouped['median'].min())})
  effects.sort(key=lambda x:x['median_return_span'],reverse=True)
  chosen=['use_adaptive_rejection_location']+[r['parameter'] for r in effects if r['parameter']!='use_adaptive_rejection_location']
  selected={}
  for name in chosen:
   vals=fields[name]
   current=min(range(len(vals)),key=lambda i:abs(float(vals[i])-float(params[name])) if isinstance(vals[i],(float,int)) else vals[i]!=params[name])
   selected[name]=sorted(set(vals[max(0,current-1):current+2]+[params[name]]),key=lambda x:(str(type(x)),x))
   if len(selected)>=8 and math.prod(map(len,selected.values()))>=5000:break
  if math.prod(map(len,selected.values()))>=5000:fields=selected
  dump(stage/'training_focus.json',{'training_only':True,'confounded_marginal_spans':effects,
   'causal_importance_claimed':False,'fields':list(fields),'grid_size':math.prod(map(len,fields.values()))})
 grid={name:sorted(set(vals+[params[name]]),key=lambda x:(str(type(x)),x)) for name,vals in fields.items()}
 for name in ('risk_per_trade','max_gross_exposure','leverage','trade_amount_percent'):
  grid[name]=[params[name]]
 grid.update(use_rejection_entry=[True],use_rejection_structure=[True],
  rejection_require_followthrough=[True],use_entry_score=[True],use_regime_policy=[True],
  use_box_entry=[False],use_box_stop=[False],use_oscillator_entry=[False],use_range_filter=[False],
  use_chop_filter=[False],use_daily_range_filter=[False],use_reward_filter=[True],
  use_exit_score=[True],use_trade_pause=[params['use_trade_pause']],
  rejection_profit_lock=[params['rejection_profit_lock']])
 # Guard constraints are indivisible when confidence screening is enabled.
 if params['use_entry_guard']:
  grid['use_regime_policy']=[True]
 resolve_strategy('range_reversion').validate_profile(grid,profile_name='adaptive_opportunity')
 assert math.prod(map(len,grid.values()))>=5000
 return grid

def run_optimizer(stage,number,params):
 out=stage/f'run_{number+1:02d}';out.mkdir(parents=True,exist_ok=True)
 if (out/'completed.json').exists():return
 grid=proposal_grid(params,number,stage)
 dump(out/'base_params.json',params);dump(out/'focused_grid.json',grid)
 frozen={'created_utc':now(),'seed':4201+number*31,'base_sha256':sha(out/'base_params.json'),
  'grid_sha256':sha(out/'focused_grid.json'),'source_sha256':source_map()}
 dump(out/'frozen_run.json',frozen)
 command=[sys.executable,'-B','tools/research/range_weighted_optimize.py','--strategy','range_reversion',
  '--mode','smart','--profile','focused','--tests','5000','--seed',str(frozen['seed']),
  '--workers','6','--batch-size','12','--base-source','file','--base-params',str(out/'base_params.json'),
  '--param-grid',str(out/'focused_grid.json'),'--date-policy','fixed','--start',WINDOWS['train'][0],
  '--end',WINDOWS['train'][1],
  '--validation-start','2024-10-01','--validation-end','2025-10-01','--validation-top','4',
  '--min-trades','0','--max-drawdown','20','--data-file',str(DATA),'--timeframe','15m',
  '--excel-top','10','--top-n','10','--log-every','250','--output-dir',str(out),
  '--runtime-events',str(out/'progress.jsonl')]
 dump(out/'command.json',command)
 with (V/f'run_{number+1:02d}.log').open('a',encoding='utf-8') as log:
  proc=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
 assert proc.returncode==0,'Optimizer failed; preserve run and resume its exact command'
 import pandas as pd
 frame=pd.read_csv(out/'optimization_results.csv')
 assert len(frame)==frame.test_index.nunique()==5000 and frame.error.isna().all()
 assert read(out/'optimization_summary.json')['completed_tests']==5000
 keys=set();flags=[]
 for raw in frame.parameters_json:
  key,tune=identity(json.loads(raw));keys.add(key);flags.append(tune[FLAGS[0]])
  assert all(tune[k]==params[k] for k in MONEY) and tune['leverage']==5 and tune['risk_per_trade']==.005
 assert len(keys)==5000 and any(flags) and not all(flags)
 dump(out/'completed.json',{'completed_utc':now(),'tests':5000,'errors':0,
  'enabled_candidates':sum(flags),'disabled_candidates':len(flags)-sum(flags),
  'financial_source_sha256':source_map()})

def shortlist(out,base):
 import pandas as pd
 frame=pd.read_csv(out/'optimization_results.csv')
 frame=frame[frame.error.isna() & (frame.total_profit_percent>0) & (frame.maximum_drawdown>=-20)].copy()
 frame['quality']=frame.total_profit_percent/frame.maximum_drawdown.abs().clip(lower=5)*(frame.closed_trades/60).clip(upper=1).pow(.5)
 tunes=[]
 for metric in ('total_profit_percent','quality','closed_trades'):
  tunes += [json.loads(x) for x in frame.sort_values(metric,ascending=False).head(4).parameters_json]
 enabled=frame[frame.parameters_json.map(lambda s:json.loads(s)[FLAGS[0]])]
 tunes += [json.loads(x) for x in enabled.sort_values('quality',ascending=False).head(4).parameters_json]
 for row in read(out/'validation_results.json'):
  if row.get('error') is None:tunes.append(row['params'])
 tunes += [base,read(out/'base_params.json')]
 return tunes

def main():
 P.mkdir(parents=True,exist_ok=True);V.mkdir(parents=True,exist_ok=True);(ROOT/'outputs/_tmp').mkdir(parents=True,exist_ok=True)
 os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),PYTHONUTF8='1',
  OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
 assert source_map()==read(P/'financial_source_frozen.json'),'Strategy sources changed after freeze'
 audit();base=identity(read(P/'starting_params.json'))[1]
 baseline={name:scenario(base,name,P/'control'/(name+'.json'))
  for name in ('train',*[v for y in YEARS for v in (y,y+'_double_cost')])}
 dump(P/'control/summary.json',baseline)
 # Each SMART run uses the prior eligible selection; if no eligible candidate
 # exists, use the best positive training risk-adjusted sample, clearly diagnostic.
 parent=base;previous=[];manifest=[]
 for number in range(2):
  stage=P/f'stage_{number+1:02d}';stage.mkdir(parents=True,exist_ok=True)
  run_optimizer(stage,number,parent);out=stage/f'run_{number+1:02d}'
  tunes=shortlist(out,base)
  rows={}
  for tune in tunes:
   row=evaluated_candidate(tune);rows[row['key']]=row
  ranked=sorted(rows.values(),key=lambda r:(r['eligible'],r['score'],r['median_year_return'],r['results']['train']['total_profit_percent']),reverse=True)
  dump(stage/'annual_shortlist.json',ranked)
  eligible=[r for r in ranked if r['eligible']]
  if eligible:parent=eligible[0]['params']
  else:
   safe=[r for r in ranked if r['results']['train']['total_profit_percent']>0 and r['results']['train']['maximum_drawdown']>=-20]
   parent=(safe or ranked)[0]['params'] if ranked else parent
  dump(stage/'research_parent.json',{'params':parent,'eligible':bool(eligible),
   'research_only':True,'promotion':False,'all_years_over_100':bool(eligible and eligible[0]['all_years_over_100_percent'])})
  manifest.append({'run':number+1,'optimizer_tests':5000,'shortlisted':len(rows),
   'eligible':len(eligible),'parent_key':identity(parent)[0],'parent_eligible':bool(eligible),
   'leader_year_returns':ranked[0]['annual_returns'] if ranked else {},
   'leader_stress_returns':ranked[0]['annual_stress_returns'] if ranked else {}})
  dump(P/'progress.json',{'updated_utc':now(),'runs':manifest,'complete_runs':number+1,'target_annual_percent':100})
 previous=manifest
 final=[]
 for stage in (P/'stage_01',P/'stage_02'):
  final.extend(read(stage/'annual_shortlist.json'))
 # Descriptive best eligible; if none, best composite among eligible safety
 # checks, with the original model retained independently as control.
 final.sort(key=lambda r:(r['eligible'],r['score'],r['median_year_return'],r['key']),reverse=True)
 winner=final[0] if final else evaluated_candidate(base)
 dump(P/'research_leader.json',winner)
 # Full history only after all annual candidates are frozen.
 full=scenario(winner['params'],'full',P/'final/full.json')
 fullstress=scenario(winner['params'],'full_double_cost',P/'final/full_double_cost.json')
 dump(P/'final/native.json',plugin.run(winner['params'],*WINDOWS['year_c'],output_dir=P/'final/native_year_c',trace=True))
 report=['# محافظ تطبیقی ورود و جست‌وجوی بازده سالانه','',
  'دو جست‌وجوی SMART/FOCUSED، هرکدام ۵۰۰۰ تست واقعی با اهرم ۵ و ریسک ثابت اجرا شدند. قابلیت تازه از اطمینان رنج موجود برای گسترش تدریجی ناحیه برگشت استفاده می‌کند؛ اندیکاتور تازه ندارد.','',
  '| مدل | ۲۰۲۳–۲۴٪ | ۲۰۲۴–۲۵٪ | ۲۰۲۵–۲۶٪ | ۲۰۲۵–۲۶ با هزینه دوبرابر٪ | افت آخرین سال٪ | معاملات آخرین سال |','|---|---:|---:|---:|---:|---:|---:|']
 for name,row in [('کنترل',evaluated_candidate(base)),('نامزد پژوهشی',winner)]:
  rr=row['results'];report.append(f"| {name} | {rr['year_a']['total_profit_percent']:.4f} | {rr['year_b']['total_profit_percent']:.4f} | {rr['year_c']['total_profit_percent']:.4f} | {rr['year_c_double_cost']['total_profit_percent']:.4f} | {rr['year_c']['maximum_drawdown']:.4f} | {rr['year_c']['closed_trades']} |")
 report += ['',f"آزمون هدف ۱۰۰٪ در هر سه سال: {winner['all_years_over_100_percent']}; هدف ۱۰۰٪ در هر سه سال هزینه‌دوبرابر: {winner['all_stressed_years_over_100_percent']}.",
  f"بازده کل تاریخچه برای نامزد پژوهشی {full['total_profit_percent']:.4f}٪، هزینه دوبرابر {fullstress['total_profit_percent']:.4f}٪ است؛ این اعداد بازده سالانه نیستند.",
  'تمام پنجره‌های سالانه قبلاً بررسی شده‌اند و دوره اول با آموزش همپوشانی دارد؛ این‌ها holdout تازه نیستند. نمونه برنده از shortlist محدود است و همه شروط/پارامترها در JSON باقی مانده‌اند. نسخه خودکار تأیید یا به best منتقل نشده است.','',
  '[پارامتر پژوهشی](research_leader.json) · [چارت سال آخر](final/native_year_c/chart.html) · [فهرست ارزیابی‌ها](progress.json)','']
 (P/'REPORT_FA.md').write_text('\n'.join(report),encoding='utf-8')
 dump(P/'completion_audit.json',{'completed_utc':now(),'runs':manifest,'optimizer_evaluations':10000,
  'final_candidate':winner['key'],'annual_target_hit':winner['all_years_over_100_percent'],
  'qualified':winner['eligible'],'promoted':False,'source_audit':audit(),
  'financial_source_sha256':source_map(),'report_sha256':sha(P/'REPORT_FA.md')})
 print('COMPLETE 2 SMART/FOCUSED runs / 10000 tests',flush=True)

if __name__=='__main__':main()
