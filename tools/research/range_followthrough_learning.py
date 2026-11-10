"""Continue the frozen structural model with a finite search objective.

The final activity gate remains 600 training/100 validation trades. Only the
public optimizer's search gate becomes zero, so infeasible parents have a
continuous score instead of all tying at negative infinity. No engine edits.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research import range_structural_5000 as model

study=model.study
selection=model.selection_driver
read,dump,sha,identity=model.read,model.dump,model.sha,model.identity
PREDECESSOR=model.CAMPAIGN
CAMPAIGN=ROOT/'outputs/range_reversion/followthrough_learning_5000_20261024'
VERIFY=ROOT/'outputs/verification/range_followthrough_learning_20261024'
WRITE_MODEL_REPORT=model.write_report


def setup():
    CAMPAIGN.mkdir(parents=True,exist_ok=True)
    VERIFY.mkdir(parents=True,exist_ok=True)
    assert read(PREDECESSOR/'completion_audit.json')['optimizer_evaluations']==5000
    assert read(PREDECESSOR/'run_01/optimization_summary.json')['status']=='no_qualified_candidate'
    if not (CAMPAIGN/'seed_training_params.json').exists():
        for name in ('before','probes','followthrough_probes','pilots'):
            shutil.copytree(PREDECESSOR/name,CAMPAIGN/name,dirs_exist_ok=True)
        for name in ('starting_params.json','causal_daily_regimes.csv','preflight_followthrough.json'):
            shutil.copyfile(PREDECESSOR/name,CAMPAIGN/name)
        shutil.copyfile(model.VERIFY/'strategy_tests_followthrough.log',VERIFY/'strategy_tests_followthrough.log')
        frame=pd.read_csv(PREDECESSOR/'run_01/optimization_results.csv',usecols=[
            'test_index','parameters_json','error','total_profit_percent','closed_trades','maximum_drawdown'])
        eligible=frame[frame.error.isna() & (frame.closed_trades>=600) & (frame.maximum_drawdown>=-25)]
        assert eligible.empty
        source=frame[frame.error.isna() & (frame.maximum_drawdown>=-25)].sort_values(
            ['total_profit_percent','test_index'],ascending=[False,True],kind='stable').iloc[0]
        params=identity(json.loads(source.parameters_json))[1]
        dump(CAMPAIGN/'seed_training_params.json',params)
        dump(CAMPAIGN/'seed_training_selection.json',dict(created_utc=datetime.now(timezone.utc).isoformat(),
            source=str(PREDECESSOR/'run_01/optimization_results.csv'),source_sha256=sha(PREDECESSOR/'run_01/optimization_results.csv'),
            training_only=True,test_index=int(source.test_index),training_return=float(source.total_profit_percent),
            training_trades=int(source.closed_trades),training_drawdown=float(source.maximum_drawdown),
            eligible_predecessor_candidates=0,
            reason='Exploratory seed only. Best training return with DD<=25; not accepted because activity was below 600. Neither validation nor 2026 selects this seed.',
            parameter_sha256=sha(CAMPAIGN/'seed_training_params.json')))
        dump(CAMPAIGN/'copied_provenance.json',dict(before_snapshot_origin=str(PREDECESSOR/'before'),
            before_is_original_turn_snapshot=True,probes_copied_unchanged=True,probes_rerun=False,
            financial_model_unchanged=True,technical_tests_rerun=False))


def base_params():
    return read(CAMPAIGN/'seed_training_params.json')


def grid():
    params=base_params()
    varying=dict(rejection_stop_buffer_atr=[.25,.5,.75],stop_atr_mult=[2.,3.,4.],
        rejection_width_growth_limit=[1.25,1.5,2.,4.],bb_period=[80,120,160,220],
        rejection_reward_floor_atr=[1.,1.5,2.],min_reward_r=[.5,.75,1.],
        max_hold_bars=[96,144,192],min_target_percent=[.15,.25,.5,.75],
        rejection_cost_multiple=[2.,3.,4.],rejection_rsi_limit=[30.,40.,49.])
    fixed={name:[params[name]] for name in ('leverage','use_rejection_entry','use_rejection_structure',
        'rejection_require_followthrough','use_oscillator_entry','use_box_entry','use_box_stop',
        'use_range_filter','use_chop_filter','use_daily_range_filter','use_reward_filter',
        'rejection_structure_lookback','take_profit_r','rejection_max_efficiency','rejection_stall_bars')}
    return {**fixed,**varying}


def prepare():
    target=CAMPAIGN/'protocol.json'
    sources={str(p.relative_to(ROOT)):sha(p) for p in study.source_files()}
    assert sources==read(PREDECESSOR/'protocol.json')['source_sha256']
    if target.exists():
        saved=read(target)
        assert saved['source_sha256']==sources
        assert saved['base_sha256']==sha(CAMPAIGN/'run_01/base_params.json')
        assert saved['grid_sha256']==sha(CAMPAIGN/'run_01/focused_grid.json')
        return
    params=base_params()
    from strategies._shared.config import RISK_DOMAINS
    allowed={**RISK_DOMAINS,**model.plugin.CANONICAL_PARAMETER_DOMAINS}
    for field,values in grid().items():
        assert params[field] in values,(field,params[field])
        if field in allowed:
            assert all(value in allowed[field] for value in values),(field,values,allowed[field])
        for value in values:
            model.plugin.build_strategy_config({**params,field:value})
    dump(CAMPAIGN/'run_01/base_params.json',params)
    dump(CAMPAIGN/'run_01/focused_grid.json',grid())
    for p in study.source_files():
        out=CAMPAIGN/'source'/p.relative_to(ROOT)
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(p,out)
    dependencies=[Path(__file__),Path(model.__file__),Path(study.__file__),Path(selection.__file__)]
    for p in dependencies:
        shutil.copyfile(p,CAMPAIGN/p.name)
    protocol=read(PREDECESSOR/'protocol.json')
    protocol.update(created_utc=datetime.now(timezone.utc).isoformat(),seed=433,
        predecessor=str(PREDECESSOR),changed_trading_source=False,source_sha256=sources,
        base_sha256=sha(CAMPAIGN/'run_01/base_params.json'),grid_sha256=sha(CAMPAIGN/'run_01/focused_grid.json'),
        research_driver_sha256=sha(Path(__file__)),
        research_dependencies={str(p.relative_to(ROOT)):sha(p) for p in dependencies},
        free_parameters=[k for k,v in grid().items() if len(v)>1],
        search_constraints=dict(min_trades=0,max_drawdown=25),
        acceptance_constraints=dict(training_min_trades=600,validation_min_trades=100,
            training_max_drawdown=25,validation_max_drawdown=15),
        search_change='Predecessor had zero feasible candidates, so hard min-trades produced no finite search scores; its native finalists remained first observations. Use existing CLI --min-trades 0 for continuous guidance while preserving strict research selection and adoption gates. Risk, costs and financial source unchanged.',
        copied_evidence='before/ and probe folders are unchanged copies of the original turn snapshot and mechanism studies, not new repetitions. Their historical metadata remains unchanged.')
    dump(target,protocol)
    gates=read(PREDECESSOR/'adoption_gates.json')
    gates.update(created_utc=datetime.now(timezone.utc).isoformat(),before_new_secondary=True,
        activity_gate_unchanged=True,training_min_trades=600,validation_min_trades=100)
    dump(CAMPAIGN/'adoption_gates.json',gates)


def optimize():
    prepare()
    out=CAMPAIGN/'run_01'
    if (out/'completed.json').exists():
        return
    command=[sys.executable,'-B','optimize.py','--strategy','range_reversion',
        '--mode','smart','--profile','focused','--tests','5000','--seed','433',
        '--workers','6','--batch-size','12','--base-source','file',
        '--base-params',str(out/'base_params.json'),'--param-grid',str(out/'focused_grid.json'),
        '--date-policy','fixed','--start','2018-01-01','--end','2025-01-01',
        '--validation-start','2025-01-01','--validation-end','2026-01-01',
        '--validation-top','8','--min-trades','0','--max-drawdown','25',
        '--data-file',str(study.DATA),'--timeframe','15m','--excel-top','10','--top-n','10',
        '--log-every','250','--output-dir',str(out),'--runtime-events',str(out/'progress.jsonl')]
    if (out/'optimization_results.csv').exists():
        command.append('--resume')
    dump(out/'command.json',command)
    started=time.perf_counter()
    print('START 5000 | finite search objective | acceptance still 600/100 | six workers',flush=True)
    with (VERIFY/'optimizer_5000.log').open('a',encoding='utf-8') as log:
        process=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
    if process.returncode:
        assert (out/'optimization_summary.json').exists(), 'Optimizer did not start; inspect optimizer_5000.log'
        assert read(out/'optimization_summary.json')['completed_tests']==5000
        study.recover_reporting()
    else:
        counts=model.validate_optimizer_records(out)
        dump(out/'completed.json',dict(**counts,seconds=time.perf_counter()-started,
            search_min_trades=0,acceptance_training_min_trades=600,acceptance_validation_min_trades=100))
    audit_search_guidance()


def audit_search_guidance():
    out=CAMPAIGN/'run_01'
    frame=pd.read_csv(out/'optimization_results.csv',usecols=['objective_score','closed_trades','maximum_drawdown','total_profit_percent'])
    score=pd.to_numeric(frame.objective_score,errors='coerce')
    assert score.notna().any(),'Search still has no finite guidance'
    feasible=frame[(frame.closed_trades>=600)&(frame.maximum_drawdown>=-25)]
    dump(out/'search_guidance_audit.json',dict(finite_search_scores=int(score.notna().sum()),
        actual_training_eligible=len(feasible),positive_training_eligible=int((feasible.total_profit_percent>0).sum()),
        search_min_trades=0,acceptance_training_min_trades=600,acceptance_validation_min_trades=100))


def write_report(result):
    WRITE_MODEL_REPORT(result)
    path=CAMPAIGN/'REPORT_FA.md'
    text=path.read_text(encoding='utf-8').replace('seed=421','seed=433')
    text=text.replace('اعتبارسنجی داخلی CLI حداقل ۶۰۰ معامله را در هر پنجره اعمال می‌کند؛ شرط اولیهٔ پژوهش در سال ۲۰۲۵ حداقل ۱۰۰ است.',
        'حداقل معاملهٔ داخلی CLI برای هدایت پیوستهٔ جست‌وجو صفر است؛ شرط پذیرش پژوهش همچنان ۶۰۰ معاملهٔ آموزش و ۱۰۰ معاملهٔ ۲۰۲۵ باقی مانده است.')
    heading,body=text.split('\n',1)
    explanation='\n\nاین دور ادامهٔ مدل ثابتِ تأیید کندل بعدی است؛ سورس مالی عوض نشد. در دور قبل، همهٔ امتیازهای جست‌وجو به‌علت شرط سخت فعالیت نامعتبر بودند. این بار با گزینهٔ موجود CLI، حداقل معاملهٔ جست‌وجو صفر شد تا smart امتیاز پیوسته داشته باشد؛ شرط پذیرش ۶۰۰/۱۰۰ و سقف ریسک تغییر نکردند. پایه فقط از بهترین بازده آموزشِ دور قبلی انتخاب شد: +۳۳٫۰۶۷٪، ۲۶۳ معامله، افت ۸٫۱۱۴٪؛ آن پایه به‌تنهایی پذیرفته نبود.\n\nبررسی‌های مکانیزم و ۳۸ تست فنی از مطالعهٔ قبلی بدون تغییر کپی شده‌اند؛ دوباره اجرا نشده‌اند. این دور ۵۰۰۰ ارزیابی optimizer تازه دارد. همهٔ تاریخچه قبلاً دیده شده است.\n'
    path.write_text(heading+explanation+body,encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase',choices=('all','optimize','final','audit','recover'),default='all')
    args=parser.parse_args()
    setup()
    study.CAMPAIGN,study.VERIFY=CAMPAIGN,VERIFY
    model.CAMPAIGN,model.VERIFY=CAMPAIGN,VERIFY
    model.grid,model.base_params=grid,base_params
    study.prepare,study.grid,study.base_params=prepare,grid,base_params
    study.validate_optimizer_records=model.validate_optimizer_records
    study.native_report=model.native_report
    study.write_report=write_report
    selection.CAMPAIGN,selection.base_params=CAMPAIGN,base_params
    study.review=selection.review
    study.initialize()
    prepare()
    if args.phase in ('all','optimize'):
        optimize()
    if args.phase=='recover':
        study.recover_reporting()
        audit_search_guidance()
    if args.phase in ('all','final'):
        study.finalize()
        review=read(CAMPAIGN/'structural_review.json')
        audit=read(CAMPAIGN/'completion_audit.json')
        audit.update(all_stability_gates_passed=review['all_stability_gates_passed'],promoted=False)
        dump(CAMPAIGN/'completion_audit.json',audit)
    if args.phase=='audit':
        print(json.dumps(study.audit()),flush=True)


if __name__=='__main__':
    main()
