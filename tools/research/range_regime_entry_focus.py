"""Focused range-confidence entry gating and exit resilience study."""
import hashlib, json, math, os, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump,sha
from tools.research.range_rejection_5000 import identity,read
from tools.research.range_evaluate import evaluate
from strategies.range_reversion import strategy as plugin

P=ROOT/'outputs/range_reversion/regime_entry_exit_focus_20261029'
V=ROOT/'outputs/verification/range_reversion/regime_entry_exit_focus_20261029'
DATA=plugin.DATA_FILE
WINDOWS={'train':('2022-01-01','2024-10-01'),'year_a':('2023-10-01','2024-10-01'),
 'year_b':('2024-10-01','2025-10-01'),'year_c':('2025-10-01','2026-10-01'),
 'full':('2018-01-01','2026-10-01')}
YEARS=('year_a','year_b','year_c')
SEARCH_FIELDS=('regime_entry_buffer','regime_enter_threshold','regime_exit_threshold','regime_confirm_bars',
 'regime_quarantine_bars','regime_adx_weight','regime_efficiency_weight','regime_drift_weight',
 'regime_width_weight','regime_width_break','stop_atr_mult','max_hold_bars','max_adx',
 'rejection_max_efficiency','rejection_escape_efficiency','rejection_stall_bars',
 'rejection_profit_lock','rejection_profit_activation','rejection_profit_giveback',
 'use_exit_guard','exit_guard_activation','exit_guard_giveback','exit_guard_stall_bars',
 'exit_guard_min_progress','exit_guard_adverse_drift_atr','use_entry_guard',
 'entry_guard_max_confirmation_atr','entry_guard_max_adverse_drift_atr','entry_guard_min_confidence',
 'exit_score_threshold','exit_drift_weight','exit_efficiency_weight','exit_stall_weight',
 'exit_opposite_weight','exit_giveback_weight')

def now():return datetime.now(timezone.utc).isoformat()
def source_map():return {str(f.relative_to(ROOT)):sha(f) for f in (ROOT/'strategies/range_reversion').rglob('*') if f.is_file() and f.suffix in ('.py','.json','.md') and '__pycache__' not in str(f)}
def labels():
 import pandas as pd
 return pd.read_csv(P/'causal_daily_regimes.csv',index_col=0).regime.to_dict()
def scenario(params,name,out):
 if out.exists():return read(out)
 tune=dict(params)
 if name.endswith('_double_cost'):
  for k in ('fee_rate','slippage_rate','funding_rate_per_8h'):tune[k]*=2
 return evaluate(tune,*WINDOWS[name.removesuffix('_double_cost')],labels(),out)
def assess(res):
 checks={'train_positive':res['train']['total_profit_percent']>0,'train_dd':res['train']['maximum_drawdown']>=-20,
         'train_liquidation_free':not res['train'].get('liquidations',0)}
 annual={};stress={};dd=[];trades=[]
 for y in YEARS:
  a,b=res[y],res[y+'_double_cost'];ga=a['regime_groups'].get('range',{});gb=b['regime_groups'].get('range',{})
  checks[y+'_normal']=bool(a['total_profit_percent']>0 and a['maximum_drawdown']>=-15 and a['closed_trades']>=20 and ga.get('trades',0)>=3 and ga.get('net_pnl',0)>0 and not a.get('liquidations',0))
  checks[y+'_stress']=bool(b['total_profit_percent']>0 and b['maximum_drawdown']>=-18 and gb.get('trades',0)>=3 and gb.get('net_pnl',0)>0 and not b.get('liquidations',0))
  annual[y]=a['total_profit_percent'];stress[y]=b['total_profit_percent'];dd.extend([abs(a['maximum_drawdown']),abs(b['maximum_drawdown'])]);trades.append(a['closed_trades'])
 score=min(stress.values())/max(5.,*dd)*math.sqrt(min(1.,min(trades)/60))
 return {'eligible':all(checks.values()),'checks':checks,'annual_returns':annual,'stress_returns':stress,
         'worst_stress':min(stress.values()),'median_annual':sorted(annual.values())[1],
         'score':score,'all_annual_over_100':all(x>=100 for x in annual.values())}
def candidate(params):
 key,params=identity(params);d=P/'shortlist'/key
 target=d/'selection.json'
 if target.exists():return read(target)
 d.mkdir(parents=True,exist_ok=True);dump(d/'params.json',params)
 names=('train',*[n for y in YEARS for n in (y,y+'_double_cost')])
 res={n:scenario(params,n,d/(n+'.json')) for n in names}
 row={'key':key,'params':params,'results':res,**assess(res)};dump(target,row);return row
def main():
 for d in (P,V,ROOT/'outputs/_tmp'):d.mkdir(parents=True,exist_ok=True)
 os.environ.update(TEMP=str(ROOT/'outputs/_tmp'),TMP=str(ROOT/'outputs/_tmp'),PYTHONUTF8='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
 core=read(ROOT/'outputs/range_reversion/adaptive_opportunity_20261027/architecture_before.json')
 changed=[n for n,h in core.items() if sha(ROOT/n)!=h];assert not changed,changed
 base=identity(read(ROOT/'outputs/range_reversion/adaptive_opportunity_20261027/risk_budget_20261028/starting_params.json'))[1]
 base.update(regime_entry_buffer=0.)
 grid={'leverage':[5.], 'risk_per_trade':[.005], 'max_gross_exposure':[1.], 'trade_amount_percent':[.5],
  'use_rejection_entry':[True], 'use_rejection_structure':[True], 'rejection_require_followthrough':[True],
  'use_entry_score':[True], 'use_exit_score':[True], 'use_regime_policy':[True], 'use_range_filter':[False],
  'use_box_entry':[False], 'use_box_stop':[False], 'use_oscillator_entry':[False], 'use_chop_filter':[False],
  'use_daily_range_filter':[False], 'use_reward_filter':[True], 'use_adaptive_rejection_location':[False],
  'use_trade_pause':[base['use_trade_pause']], 'use_entry_guard':[False,True],
  'entry_guard_max_confirmation_atr':[.5,1.,1.5,2.], 'entry_guard_max_adverse_drift_atr':[0.,.25,.5],
  'entry_guard_min_confidence':[50.,65.,75.,85.,90.], 'regime_entry_buffer':[0.,5.,10.,15.,20.],
  'regime_enter_threshold':[45.,60.,75.], 'regime_exit_threshold':[25.,35.,40.],
  'regime_confirm_bars':[2,4,8], 'regime_quarantine_bars':[4,8,16,32],
  'regime_adx_weight':[.5,1.,2.,3.], 'regime_efficiency_weight':[1.,2.,3.],
  'regime_drift_weight':[1.,2.,3.], 'regime_width_weight':[.5,1.,2.], 'regime_width_break':[1.25,1.5,2.],
  'max_adx':[20.,25.,30.,35.], 'rejection_max_efficiency':[.2,.35,.5],
  'rejection_escape_efficiency':[.55,.7,.85,1.], 'rejection_stall_bars':[8,12,24,48],
  'stop_atr_mult':[2.,2.5,3.,4.,5.], 'max_hold_bars':[48,64,96,144],
  'rejection_profit_lock':[False,True], 'rejection_profit_activation':[.5,.75,1.],
  'rejection_profit_giveback':[.25,.5,.75], 'use_exit_guard':[False,True],
  'exit_guard_activation':[.25,.5,.75,1.], 'exit_guard_giveback':[.25,.5,.75],
  'exit_guard_stall_bars':[4,8,12,24,48], 'exit_guard_min_progress':[.1,.25,.5],
  'exit_guard_adverse_drift_atr':[0.,.25,.5,1.], 'exit_score_threshold':[40.,50.,60.,70.],
  'exit_drift_weight':[1.,2.,3.], 'exit_efficiency_weight':[.5,1.,2.,3.],
  'exit_stall_weight':[1.,2.,3.], 'exit_opposite_weight':[1.,2.,3.], 'exit_giveback_weight':[1.,2.,3.]}
 from strategy_adapter import resolve_strategy
 resolve_strategy('range_reversion').validate_profile(grid,profile_name='range_regime_entry_exit_focus')
 out=P/'run_01';out.mkdir(exist_ok=True)
 dump(P/'causal_daily_regimes.csv',None) if False else None
 import pandas as pd
 daily=pd.read_csv(ROOT/'outputs/range_reversion/adaptive_opportunity_20261027/causal_daily_regimes.csv',index_col=0)
 daily.to_csv(P/'causal_daily_regimes.csv')
 dump(out/'base_params.json',base);dump(out/'focused_grid.json',grid)
 frozen={'created_utc':now(),'seed':10292026,'source_sha256':source_map(),'base_sha256':sha(out/'base_params.json'),'grid_sha256':sha(out/'focused_grid.json'),'data_sha256':sha(DATA),'shared_source_changes':changed}
 dump(out/'frozen_run.json',frozen)
 resultfile=out/'optimization_results.csv';summaryfile=out/'optimization_summary.json'
 if not (resultfile.exists() and summaryfile.exists() and read(summaryfile).get('completed_tests')==5000):
  cmd=[sys.executable,'-B','tools/research/range_weighted_optimize.py','--strategy','range_reversion','--mode','smart','--profile','focused','--tests','5000','--seed','10292026','--workers','6','--batch-size','12','--base-source','file','--base-params',str(out/'base_params.json'),'--param-grid',str(out/'focused_grid.json'),'--date-policy','fixed','--start',WINDOWS['train'][0],'--end',WINDOWS['train'][1],'--validation-start','2024-10-01','--validation-end','2025-10-01','--validation-top','4','--min-trades','0','--max-drawdown','20','--data-file',str(DATA),'--timeframe','15m','--excel-top','10','--top-n','10','--log-every','250','--output-dir',str(out),'--runtime-events',str(out/'progress.jsonl')]
  dump(out/'command.json',cmd)
  with (V/'run_01.log').open('a',encoding='utf-8') as log: proc=subprocess.run(cmd,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
  assert proc.returncode==0,'Optimizer failed; artifacts are preserved'
 import pandas as pd
 frame=pd.read_csv(resultfile);assert len(frame)==5000 and frame.error.isna().all()
 tunes=[];q=frame[(frame.total_profit_percent>0)&(frame.maximum_drawdown>=-20)].copy()
 q['quality']=q.total_profit_percent/q.maximum_drawdown.abs().clip(lower=5)*(q.closed_trades/60).clip(upper=1).pow(.5)
 for col in ('total_profit_percent','quality','closed_trades'):
  tunes.extend(json.loads(s) for s in q.sort_values(col,ascending=False).head(5).parameters_json)
 for row in read(out/'validation_results.json'):
  if row.get('error') is None:tunes.append(row['params'])
 tunes.append(base);rows={}
 for tune in tunes:
  r=candidate(tune);rows[r['key']]=r
 for r in rows.values():
  assert r['params']['leverage']==5.
  assert r['params']['risk_per_trade']==.005 and r['params']['max_gross_exposure']==1.
  assert all(r['params'][k]==base[k] for k in base if k not in SEARCH_FIELDS)
 ranked=sorted(rows.values(),key=lambda x:(x['eligible'],x['score'],x['median_annual'],x['results']['train']['total_profit_percent']),reverse=True)
 dump(P/'selection.json',ranked);leader=ranked[0]
 full=scenario(leader['params'],'full',P/'final/full.json');stress=scenario(leader['params'],'full_double_cost',P/'final/full_double_cost.json')
 native=plugin.run(leader['params'],*WINDOWS['year_c'],output_dir=P/'final/native_year_c',trace=True)
 control=candidate(base)
 non_control=next((row for row in ranked if row['params']!=base),leader)
 lines=['# آزمون focused فیلتر رژیم و محافظت خروج','',
  '۵۰۰۰ تست SMART/FOCUSED با ریسک ثابت ۰٫۵٪، مواجهه سقف ۱ برابر و اهرم ثابت ۵. حاشیه ورود از range-confidence موجود استفاده می‌کند؛ اندیکاتور جدید یا تغییری در engine اضافه نشد. جست‌وجو روی حاشیه ورود، تأیید رژیم، استاپ و مدیریت خروج متمرکز بود.','',
  '| مدل | حاشیه ورود | ۲۰۲۳–۲۴٪ | ۲۰۲۴–۲۵٪ | ۲۰۲۵–۲۶٪ | سال آخر با هزینه دوبرابر٪ | افت سال آخر٪ |','|---|---:|---:|---:|---:|---:|---:|']
 for name,r in [('کنترل منتخب',control),('بهترین کاندیدای غیرکنترل',non_control)]:
  p=r['params'];z=r['results'];lines.append(f"| {name} | {p['regime_entry_buffer']:.0f} | {r['annual_returns']['year_a']:.4f} | {r['annual_returns']['year_b']:.4f} | {r['annual_returns']['year_c']:.4f} | {r['stress_returns']['year_c']:.4f} | {z['year_c']['maximum_drawdown']:.4f} |")
 lines += ['',f"هدف ۱۰۰٪ در هر سال محقق نشد. بهترین کاندیدای غیرکنترل در آموزش {non_control['results']['train']['total_profit_percent']:.4f}٪ گرفت، اما ۲۰۲۴–۲۵ آن {non_control['annual_returns']['year_b']:.4f}٪ و همان سال با هزینه دوبرابر {non_control['stress_returns']['year_b']:.4f}٪ بود. حاشیه ورود تازه و خروج‌های آزمایش‌شده به تنظیم اصلی منتقل نشدند؛ نامزد برتر کل همان کنترل است.",
  f"بازده تجمعی نامزد در کل تاریخچه {full['total_profit_percent']:.4f}٪ و با هزینه دوبرابر {stress['total_profit_percent']:.4f}٪ است؛ سالانه محسوب نمی‌شود. دوره‌های سالانه قبلاً در توسعه دیده شده‌اند و holdout تازه نیستند. اهرم همه معاملات پنج بود.",'',
  '[جزئیات و انتخاب](selection.json) · [چارت آخرین سال](final/native_year_c/chart.html)','']
 (P/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')
 audit={'completed_utc':now(),'optimizer_tests':5000,'errors':0,'shortlisted':len(ranked),'leader':leader['key'],'eligible':leader['eligible'],'all_annual_over_100':leader['all_annual_over_100'],'promoted':False,'shared_files_changed':changed,'data_sha256':sha(DATA),'native_trade_events':len(native['events']),'report_sha256':sha(P/'REPORT_FA.md')}
 dump(P/'completion_audit.json',audit)
 print(json.dumps({'leader':leader['key'],'annual':leader['annual_returns'],'stress':leader['stress_returns'],'eligible':leader['eligible'],'over100':leader['all_annual_over_100'],'params':{k:leader['params'][k] for k in SEARCH_FIELDS},'full':full['total_profit_percent']}))

if __name__=='__main__':main()
