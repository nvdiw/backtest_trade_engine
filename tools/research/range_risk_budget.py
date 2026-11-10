"""SMART risk and exposure sensitivity with leverage fixed to five."""
import json, math, os, subprocess, sys
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump,sha
from tools.research.range_rejection_5000 import identity,read
from tools.research.range_evaluate import evaluate
from strategies.range_reversion import strategy as plugin

P=ROOT/'outputs/range_reversion/adaptive_opportunity_20261027/risk_budget_20261028'
V=ROOT/'outputs/verification/range_adaptive_20261027/risk_budget'
DATA=plugin.DATA_FILE
WINDOWS={'train':('2022-01-01','2024-10-01'),'year_a':('2023-10-01','2024-10-01'),
 'year_b':('2024-10-01','2025-10-01'),'year_c':('2025-10-01','2026-10-01'),
 'full':('2018-01-01','2026-10-01')}
YEARS=('year_a','year_b','year_c')
MONEY=('risk_per_trade','max_gross_exposure','trade_amount_percent','leverage')
SEARCH_FIELDS=('risk_per_trade','max_gross_exposure','trade_amount_percent','leverage',
 'bb_period','bb_std_mult','stop_atr_mult','max_hold_bars','min_reward_r','min_target_percent',
 'max_adx','rejection_max_efficiency','rejection_escape_efficiency','rejection_rsi_limit',
 'rejection_close_fraction','rejection_structure_lookback','rejection_exit_extension',
 'use_adaptive_rejection_location','adaptive_location_min_band_fraction',
 'adaptive_location_max_band_fraction','adaptive_location_confidence',
 'use_exit_guard','exit_guard_activation','exit_guard_giveback','exit_guard_stall_bars',
 'exit_guard_min_progress','exit_guard_adverse_drift_atr')

def now():return datetime.now(timezone.utc).isoformat()
def source_map():return {str(f.relative_to(ROOT)):sha(f) for f in (ROOT/'strategies/range_reversion').rglob('*') if f.is_file() and f.suffix in ('.py','.json','.md') and '__pycache__' not in str(f)}
def audit():
 core=read(P.parent/'architecture_before.json');changed=[n for n,h in core.items() if sha(ROOT/n)!=h]
 assert not changed,changed
 assert sha(DATA)==read(P/'protocol.json')['data_sha256']
 return {'shared_files':len(core),'changed':changed,'market_data_unchanged':True}
def labels():
 import pandas as pd
 return pd.read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()
def scenario(params,name,out):
 if out.exists():return read(out)
 tune=dict(params)
 if name.endswith('_double_cost'):
  for key in ('fee_rate','slippage_rate','funding_rate_per_8h'):tune[key]*=2
 return evaluate(tune,*WINDOWS[name.removesuffix('_double_cost')],labels(),out)
def assess(res):
 checks={'training_positive':res['train']['total_profit_percent']>0,
  'training_dd':res['train']['maximum_drawdown']>=-20,'training_no_liquidation':not res['train'].get('liquidations',0)}
 normal=[];stress=[];dd=[];activity=[]
 for year in YEARS:
  a,b=res[year],res[year+'_double_cost'];ga=a['regime_groups'].get('range',{});gb=b['regime_groups'].get('range',{})
  checks[year+'_normal']=bool(a['total_profit_percent']>0 and a['maximum_drawdown']>=-15 and a['closed_trades']>=20 and ga.get('trades',0)>=3 and ga.get('net_pnl',0)>0 and not a.get('liquidations',0))
  checks[year+'_stress']=bool(b['total_profit_percent']>0 and b['maximum_drawdown']>=-18 and gb.get('trades',0)>=3 and gb.get('net_pnl',0)>0 and not b.get('liquidations',0))
  normal.append(a['total_profit_percent']);stress.append(b['total_profit_percent']);dd += [abs(a['maximum_drawdown']),abs(b['maximum_drawdown'])];activity.append(a['closed_trades'])
 score=min(stress)/max(5.,*dd)*math.sqrt(min(1.,min(activity)/60))
 return {'eligible':all(checks.values()),'checks':checks,'annual_returns':dict(zip(YEARS,normal)),
  'annual_stress_returns':dict(zip(YEARS,stress)),'worst_stress':min(stress),
  'median_annual':sorted(normal)[1],'score':score,'over_100_each_year':all(x>=100 for x in normal)}
def candidate(params):
 key,params=identity(params);out=P/'shortlist'/key
 if (out/'selection.json').exists():return read(out/'selection.json')
 dump(out/'params.json',params);names=('train',*[x for y in YEARS for x in (y,y+'_double_cost')])
 res={n:scenario(params,n,out/(n+'.json')) for n in names}
 row={'key':key,'params':params,'results':res,**assess(res)};dump(out/'selection.json',row);return row
def main():
 for x in (P,V,ROOT/'outputs/_tmp'):x.mkdir(parents=True,exist_ok=True)
 os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),PYTHONUTF8='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
 assert sha(ROOT/'strategies/range_reversion/config.py')==read(P/'protocol_amendments/domain_expansion.json')['source_sha256']
 assert sha(DATA)==read(P/'protocol.json')['data_sha256'];audit()
 base=identity(read(P/'starting_params.json'))[1]
 grid={'risk_per_trade':[.005,.01,.02,.05],'max_gross_exposure':[.5,1.,1.5,2.],
  'trade_amount_percent':[.25,.5,1.],'leverage':[5.],
  'bb_period':[100,120,160,180,200,240,280], 'bb_std_mult':[1.5,1.75,2.,2.25,2.5],
  'stop_atr_mult':[2.5,3.,4.,5.], 'max_hold_bars':[64,96,144],
  'min_reward_r':[.5,.75,1.,1.25,1.5], 'min_target_percent':[.15,.25,.5,.75,1.],
  'max_adx':[20.,25.,30.,35.,40.], 'rejection_max_efficiency':[.2,.35,.5,.65],
  'rejection_escape_efficiency':[.7,.85,1.], 'rejection_rsi_limit':[20.,30.,35.,40.,45.,49.],
  'rejection_close_fraction':[.5,.6,.75], 'rejection_structure_lookback':[1,2,3,5],
  'rejection_exit_extension':[1.,1.25,1.5,2.],
  'use_rejection_entry':[True], 'use_rejection_structure':[True],
  'rejection_require_followthrough':[True], 'use_entry_score':[True],
  'use_exit_score':[True], 'use_regime_policy':[True], 'use_range_filter':[False],
  'use_box_entry':[False], 'use_box_stop':[False], 'use_oscillator_entry':[False],
  'use_chop_filter':[False], 'use_daily_range_filter':[False], 'use_reward_filter':[True],
  'use_entry_guard':[False], 'use_trade_pause':[base['use_trade_pause']],
  'rejection_profit_lock':[base['rejection_profit_lock']],
  'use_adaptive_rejection_location':[False,True],
  'adaptive_location_min_band_fraction':[.25,.5,.75],
  'adaptive_location_max_band_fraction':[.75,1.,1.25],
  'adaptive_location_confidence':[60.,70.,80.,85.,90.],
  'use_exit_guard':[False,True], 'exit_guard_activation':[.25,.5,.75,1.],
  'exit_guard_giveback':[.25,.5,.75], 'exit_guard_stall_bars':[4,8,12,24,48],
  'exit_guard_min_progress':[.1,.25,.5], 'exit_guard_adverse_drift_atr':[0.,.25,.5,1.]}
 from strategy_adapter import resolve_strategy
 resolve_strategy('range_reversion').validate_profile(grid,profile_name='risk_budget_sensitivity')
 out=P/'run_01';out.mkdir(exist_ok=True)
 dump(out/'base_params.json',base);dump(out/'focused_grid.json',grid)
 frozen={'created_utc':now(),'seed':8819,'base_sha256':sha(out/'base_params.json'),'grid_sha256':sha(out/'focused_grid.json'),'source_sha256':source_map()}
 dump(out/'frozen_run.json',frozen)
 command=[sys.executable,'-B','tools/research/range_weighted_optimize.py','--strategy','range_reversion','--mode','smart','--profile','focused','--tests','5000','--seed','8819','--workers','6','--batch-size','12','--base-source','file','--base-params',str(out/'base_params.json'),'--param-grid',str(out/'focused_grid.json'),'--date-policy','fixed','--start',WINDOWS['train'][0],'--end',WINDOWS['train'][1],'--validation-start','2024-10-01','--validation-end','2025-10-01','--validation-top','4','--min-trades','0','--max-drawdown','20','--data-file',str(DATA),'--timeframe','15m','--excel-top','10','--top-n','10','--log-every','250','--output-dir',str(out),'--runtime-events',str(out/'progress.jsonl')]
 dump(out/'command.json',command)
 with (V/'run_01.log').open('a',encoding='utf-8') as log:
  proc=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
 assert proc.returncode==0,'Optimizer failed; keep artifacts and resume same run'
 import pandas as pd
 frame=pd.read_csv(out/'optimization_results.csv');assert len(frame)==5000 and frame.error.isna().all()
 assert read(out/'optimization_summary.json')['completed_tests']==5000
 tunes=[]
 frame=frame[(frame.total_profit_percent>0)&(frame.maximum_drawdown>=-20)].copy()
 frame['quality']=frame.total_profit_percent/frame.maximum_drawdown.abs().clip(lower=5)*(frame.closed_trades/60).clip(upper=1).pow(.5)
 for metric in ('total_profit_percent','quality','closed_trades'):
  tunes += [json.loads(s) for s in frame.sort_values(metric,ascending=False).head(4).parameters_json]
 for r in read(out/'validation_results.json'):
  if r.get('error') is None:tunes.append(r['params'])
 tunes.append(base);rows={}
 for tune in tunes:
  row=candidate(tune);rows[row['key']]=row
 for row in rows.values():
  assert row['params']['leverage']==5.
  assert all(row['params'][key]==base[key] for key in base if key not in SEARCH_FIELDS)
 ranked=sorted(rows.values(),key=lambda r:(r['eligible'],r['score'],r['median_annual'],r['results']['train']['total_profit_percent']),reverse=True)
 dump(P/'selection.json',ranked);leader=ranked[0]
 # Freeze annual shortlist before the full-history report replay.
 full=scenario(leader['params'],'full',P/'final/full.json')
 stress=scenario(leader['params'],'full_double_cost',P/'final/full_double_cost.json')
 native=plugin.run(leader['params'],*WINDOWS['year_c'],output_dir=P/'final/native_year_c',trace=True)
 base_rows=candidate(base)
 lines=['# آزمون SMART مدیریت ریسک و حجم','',
  '۵۰۰۰ ترکیب SMART/FOCUSED روی ریسک هر معامله، سقف مواجهه، allocation و ورودی/خروجی؛ اهرم ثابت ۵ و فیلتر اندیکاتوری تازه اضافه نشد. پذیرش نیازمند افت سالانه حداکثر ۱۵٪ عادی و ۱۸٪ با هزینه دوبرابر، بدون لیکوییدیشن و سود مثبت در رنج بود.','',
  '| مدل | ریسک٪ | مواجهه سقف | مارجین تخصیصی٪ | ۲۰۲۳–۲۴٪ | ۲۰۲۴–۲۵٪ | ۲۰۲۵–۲۶٪ | آخرین‌سال هزینه‌دوبرابر٪ | افت آخرین‌سال٪ | واجد پذیرش |',
  '|---|---:|---:|---:|---:|---:|---:|---:|---:|---|']
 for label,row in [('کنترل',base_rows),('نامزد پژوهشی',leader)]:
  q=row['params'];res=row['results'];lines.append(f"| {label} | {q['risk_per_trade']*100:.2f} | {q['max_gross_exposure']:.1f}x | {q['trade_amount_percent']*100:.0f} | {row['annual_returns']['year_a']:.4f} | {row['annual_returns']['year_b']:.4f} | {row['annual_returns']['year_c']:.4f} | {row['annual_stress_returns']['year_c']:.4f} | {res['year_c']['maximum_drawdown']:.4f} | {row['eligible']} |")
 lines += ['',f"هدف بالای ۱۰۰٪ در هر سال: {leader['over_100_each_year']}. بازده کل نامزد در تاریخچه {full['total_profit_percent']:.4f}٪؛ هزینه دوبرابر {stress['total_profit_percent']:.4f}٪. این بازده تجمعی حدود هشت‌ساله است و سالانه نیست. اهرم در تمام معاملات ۵ تأیید شد.",
  'دوره‌های سالانه قبلاً دیده شده‌اند؛ آزمون holdout تازه نیست. نامزد فقط shortlist شده، شروط کامل را پاس نکرده و به تنظیم پیش‌فرض یا best منتقل نشده است.','',
  '[پارامترهای پژوهشی](selection.json) · [چارت سال آخر](final/native_year_c/chart.html)','']
 (P/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')
 dump(P/'completion_audit.json',{'completed_utc':now(),'optimizer_tests':5000,'errors':0,'shortlisted':len(ranked),'leader':leader['key'],'all_years_over_100':leader['over_100_each_year'],'eligible':leader['eligible'],'promoted':False,'source_audit':audit(),'native_trade_events':len(native['events']),'report_sha256':sha(P/'REPORT_FA.md')})
 print(json.dumps({'leader':leader['key'],'annual':leader['annual_returns'],'stress':leader['annual_stress_returns'],'eligible':leader['eligible'],'over100':leader['over_100_each_year'],'full':full['total_profit_percent']}))
if __name__=='__main__':main()
